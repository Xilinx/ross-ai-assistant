# ruff: noqa: E721
# Exact type checks exclude bool from integer shape and range proofs.
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Schema-aware, per-node alternatives for an ONNX-aware future rewriter.

A recipe changes only named ports. Cast-back edges preserve unrelated users
and graph outputs. This module does not edit or execute a model.
"""

from __future__ import annotations

import math
from typing import Any

from extension_schemas import schema as extension_schema
from float_bounds import FLOAT_TYPES
from lattice import Interval
from onnx import TensorProto as T
from onnx import defs
from range_analysis import (
    ARITHMETIC,
    COMPARE,
    I32,
    INT_TYPES,
    REDUCTIONS,
    SELECTIONS,
    VIEWS,
    RangeAnalysis,
    bounds,
    ceil_div,
    fits,
    interval_json,
)

DATA_PORTS = {
    **{
        op: (0,)
        for op in VIEWS
        | SELECTIONS
        | REDUCTIONS
        | {"Pad", "Clip", "CumSum", "Neg", "Abs", "ArgMax", "ArgMin", "TopK", "Sign"}
    },
    **{
        op: (0, 1)
        for op in (ARITHMETIC - {"Neg", "Abs", "Sign"}) | COMPARE | {"And", "Or", "Xor"}
    },
    "Not": (0,),
    "Where": (1, 2),
    "ScatterElements": (0, 2),
    "ScatterND": (0, 2),
    "Concat": None,
    "Split": (0,),
    "Cast": (0,),
    "Range": (0, 1, 2),
    "GatherBlockQuantized": (1,),
}
# ONNX fixes these ports/outputs to int64. They are structural controls, not
# claims that an arbitrary int64 data operation has a native int32 kernel.
INDEX_PORTS = {
    "Gather": 1,
    "GatherElements": 1,
    "GatherND": 1,
    "ScatterElements": 1,
    "ScatterND": 1,
}
FIXED_OUTPUTS = {
    "ArgMax": (0,),
    "ArgMin": (0,),
    "TopK": (1,),
    "Shape": (0,),
    "Size": (0,),
    "NonZero": (0,),
    "NonMaxSuppression": (0,),
}
WIDE = {T.INT64, T.UINT64, T.UINT32}


def dtype_name(dtype: Any) -> Any:
    return T.DataType.Name(dtype).lower() if dtype else "unknown"


def binding(schema: defs.OpSchema, index: int, output: bool = False) -> str | None:
    formals = schema.outputs if output else schema.inputs
    if not formals:
        return None
    return formals[min(index, len(formals) - 1)].type_str


def allowed(schema: defs.OpSchema, variable: str | None) -> set[str]:
    if variable is None:
        return set()
    for c in schema.type_constraints:
        if c.type_param_str == variable:
            return set(c.allowed_type_strs)
    return {variable}


class RewritePlanner:
    def __init__(self, analysis: Any) -> None:
        self.a = analysis
        self.g = analysis.g
        self._conditional_cache: dict[Any, Any] = {}

    def schema(self, node: Any) -> Any:
        domain = node.domain if node.domain != "ai.onnx" else ""
        try:
            return defs.get_schema(node.op_type, self.g.opsets.get(domain, 1), domain)
        except defs.SchemaError:
            return extension_schema(node, self.g.opsets.get(domain, 1))

    def ports(self, node: Any) -> Any:
        op = node.op_type
        ports = (
            list(range(len(node.input)))
            if op == "Concat"
            else list(DATA_PORTS.get(op, ()) or ())
        )
        if op in INDEX_PORTS:
            ports.append(INDEX_PORTS[op])
        if op == "Clip":
            ports.extend(i for i in (1, 2) if i < len(node.input) and node.input[i])
        return sorted(
            set(
                i
                for i in ports
                if i < len(node.input)
                and node.input[i]
                and self.g.types.get(node.input[i]) in INT_TYPES
                and self.g.types.get(node.input[i]) != T.BOOL
            )
        )

    def suggest(self, value: Any, limit: Any, seen: Any = None) -> Any:
        """Sufficient universal input ranges, NOT proven bounds/demands.

        Refuse to extrapolate through partial observations, wrapping casts,
        multi-variable arithmetic or an unsupported node. Later conditional
        validation checks all affected arithmetic at the narrower width.
        """
        seen = (seen or set()) | {value}
        if fits(self.a.get(value), limit):
            return {}, []
        if value in self.g.inputs:
            return {value: limit.meet(self.a.get(value))}, []
        idx = self.g.producer.get(value)
        if idx is None:
            return {}, [value]
        n = self.g.nodes[idx]
        if n.domain not in ("", "ai.onnx"):
            return {}, [value]
        if n.op_type in VIEWS | SELECTIONS | {"Split"}:
            return self.suggest(n.input[0], limit, seen)
        if n.op_type == "Cast" and self.g.types.get(n.input[0]) in INT_TYPES:
            src = self.a.get(n.input[0])
            target = bounds(self.g.types.get(value))
            if fits(src, target):
                return self.suggest(n.input[0], limit, seen)
        if n.op_type in {"Add", "Sub", "Mul", "Neg"}:
            if n.op_type == "Neg":
                return self.suggest(n.input[0], Interval(-limit.hi, -limit.lo), seen)
            c0 = self.g.scalar(n.input[0])
            c1 = self.g.scalar(n.input[1])
            if type(c1) is int:
                c = c1
                var = n.input[0]
                left = False
            elif type(c0) is int:
                c = c0
                var = n.input[1]
                left = True
            else:
                return {}, [value]
            if n.op_type == "Add":
                want = Interval(limit.lo - c, limit.hi - c)
            elif n.op_type == "Sub":
                want = (
                    Interval(c - limit.hi, c - limit.lo)
                    if left
                    else Interval(limit.lo + c, limit.hi + c)
                )
            elif c:
                lo, hi = (limit.lo, limit.hi) if c > 0 else (limit.hi, limit.lo)
                want = Interval(ceil_div(lo, c), hi // c)
            else:
                return {}, []
            if var not in seen:
                return self.suggest(var, want, seen)
        if n.op_type == "ReduceSum":
            count = self.a.reduction_count(n)
            if count and count > 0:
                return self.suggest(
                    n.input[0],
                    Interval(ceil_div(limit.lo, count), limit.hi // count),
                    seen,
                )
        if n.op_type == "Concat":
            combined: dict[str, Interval] = {}
            unknown = []
            for inp in n.input:
                requests, u = self.suggest(inp, limit, seen)
                for k, v in requests.items():
                    combined[k] = combined.get(k, bounds(self.g.types[k])).meet(v)
                unknown.extend(u)
            return combined, unknown
        return {}, [value]

    def boundary_conversion(self, index: Any) -> Any:
        n = self.g.nodes[index]
        if n.domain not in ("", "ai.onnx") or n.op_type != "Cast":
            return None
        target = self.g.types.get(n.output[0])
        if target not in (set(INT_TYPES) | FLOAT_TYPES) - {T.INT64, T.UINT64}:
            return None
        # Prefer native producer composition when this edge is already bounded.
        # Moving a float cast to a shared wide input can needlessly create
        # conflicting physical boundary types.
        if fits(self.a.get(n.input[0])):
            return None
        value = n.input[0]
        path = []
        while value in self.g.producer:
            pi = self.g.producer[value]
            parent = self.g.nodes[pi]
            if (
                parent.domain not in ("", "ai.onnx")
                or parent.op_type not in VIEWS | SELECTIONS
                or len(parent.output) != 1
            ):
                break
            path.append(pi)
            value = parent.input[0]
        if (
            not path
            or value not in self.g.inputs
            or self.g.types.get(value) not in {T.INT64, T.UINT64}
        ):
            return None
        return {
            "id": f"node-{index}-boundary-conversion",
            "node": self.g.identity(index),
            "status": "proven",
            "operation": "boundary_conversion_through_movement",
            "input": value,
            "path": list(reversed(path)),
            "target_dtype": dtype_name(target),
            "requires": [],
            "preserve_other_uses": True,
            "proof": "an existing pointwise input conversion commutes with data movement; no input range asserted",
        }

    def comparison_projection(self, index: Any) -> Any:
        """Preserve small integer thresholds through an existing float observer."""
        n = self.g.nodes[index]
        if n.op_type not in COMPARE or n.domain not in ("", "ai.onnx"):
            return None

        def root(value: Any) -> Any:
            seen = set()
            while value in self.g.producer and value not in seen:
                seen.add(value)
                parent = self.g.nodes[self.g.producer[value]]
                if parent.domain not in (
                    "",
                    "ai.onnx",
                ) or parent.op_type not in VIEWS - {"Transpose"}:
                    break
                value = parent.input[0]
            return value

        for port in (0, 1):
            value, threshold = n.input[port], n.input[1 - port]
            if self.g.types.get(value) not in WIDE or threshold not in self.g.constants:
                continue
            ar = self.g.constants[threshold]
            # Neighboring integers must also be exact at minimum bf16
            # precision, so rounding cannot move a value across a threshold.
            if (
                ar.dtype.kind not in "iu"
                or not ar.size
                or int(ar.min()) < -255
                or int(ar.max()) > 255
            ):
                continue
            shape = self.g.shapes.get(value)
            if shape is None or any(d is None or d <= 0 for d in shape):
                continue
            for earlier in self.g.nodes[:index]:
                if earlier.domain not in ("", "ai.onnx") or earlier.op_type != "Cast":
                    continue
                dtype = self.g.types.get(earlier.output[0])
                if dtype not in {T.FLOAT, T.FLOAT16, T.DOUBLE, T.BFLOAT16}:
                    continue
                if self.g.types.get(earlier.input[0]) != self.g.types.get(
                    value
                ) or root(earlier.input[0]) != root(value):
                    continue
                return {
                    "id": f"node-{index}-float-observation",
                    "node": self.g.identity(index),
                    "status": "proven",
                    "operation": "integer_compare_via_existing_float_projection",
                    "varying_port": port,
                    "projection": earlier.output[0],
                    "projection_dtype": dtype_name(dtype),
                    "reshape": list(shape),
                    "proof": {
                        "threshold_min": int(ar.min()),
                        "threshold_max": int(ar.max()),
                        "minimum_significand_bits": 8,
                        "exact_threshold_and_neighbors": True,
                    },
                    "requires": [],
                    "preserve_other_uses": True,
                }
        return None

    def plan(self) -> Any:
        recipes = []
        blocked = []
        input_requests: dict[tuple[Any, ...], dict[str, Any]] = {}
        demands = []
        if self.a.inconsistent:
            return {
                "recipes": [],
                "blocked": [
                    {
                        "reason": "inconsistent_model_or_contracts",
                        "values": self.a.inconsistent,
                    }
                ],
                "input_requirements": [],
                "observation_demands": [],
            }
        for index, n in enumerate(self.g.nodes):
            if n.op_type in {"If", "Loop", "Scan"}:
                blocked.append(
                    {
                        "node": self.g.identity(index),
                        "reason": "control_flow_requires_separate_subgraph_analysis",
                    }
                )
                continue
            if (
                n.op_type == "Resize"
                and n.domain in ("", "ai.onnx")
                and not any(
                    self.g.types.get(v) in WIDE for v in [n.input[0], *n.output]
                )
            ):
                continue  # int64 sizes are structural controls
            if (
                n.op_type == "ConstantOfShape"
                and n.domain in ("", "ai.onnx")
                and all(v in self.g.types for v in n.output)
                and not any(self.g.types.get(v) in WIDE for v in n.output)
            ):
                continue  # the int64 input describes a shape, not integer data
            if not any(self.g.types.get(v) in WIDE for v in [*n.input, *n.output]):
                continue
            conversion = self.boundary_conversion(index)
            if conversion is not None:
                recipes.append(conversion)
                continue
            projection = self.comparison_projection(index)
            if projection is not None:
                recipes.append(projection)
                continue
            ident = self.g.identity(index)
            if n.op_type == "OneHot" and n.domain in ("", "ai.onnx"):
                blocked.append(
                    {"node": ident, "reason": "preserve_onehot_runtime_signature"}
                )
                continue
            schema = self.schema(n)
            if (
                (
                    n.domain not in ("", "ai.onnx")
                    and extension_schema(n, self.g.opsets.get(n.domain, 1)) is None
                )
                or schema is None
                or n.op_type not in set(DATA_PORTS) | set(FIXED_OUTPUTS)
            ):
                blocked.append(
                    {"node": ident, "reason": "no_reviewed_integer_lowering"}
                )
                continue
            if n.op_type in {"NonZero", "NonMaxSuppression"}:
                blocked.append(
                    {
                        "node": ident,
                        "reason": "dynamic_output_shape_requires_backend_support",
                    }
                )
                continue
            if n.op_type == "GatherND":
                candidate, reason = self.gathernd(index)
                if candidate:
                    recipes.append(candidate)
                else:
                    blocked.append({"node": ident, "reason": reason})
                continue
            # An existing integer input conversion is already legal at the
            # ABI boundary, including ONNX low-bit narrowing. It does not need
            # a fictitious proof that the original int64 input fits int32.
            if (
                n.op_type == "Cast"
                and n.input[0] in self.g.inputs
                and self.g.types.get(n.input[0]) in {T.INT64, T.UINT64}
                and self.g.types.get(n.output[0]) in INT_TYPES
                and self.g.types.get(n.output[0]) not in {T.INT64, T.UINT64}
            ):
                recipes.append(
                    {
                        "id": f"node-{index}-input-conversion",
                        "node": ident,
                        "status": "proven",
                        "operation": "existing_integer_input_conversion",
                        "to": dtype_name(self.g.types[n.output[0]]),
                        "requires": [],
                        "preserve_other_uses": True,
                    }
                )
                continue
            if (
                n.op_type == "Cast"
                and n.input[0] in self.g.inputs
                and self.g.types.get(n.input[0]) in {T.INT64, T.UINT64}
                and self.g.types.get(n.output[0]) in FLOAT_TYPES
            ):
                recipes.append(
                    {
                        "id": f"node-{index}-input-conversion",
                        "node": ident,
                        "status": "proven",
                        "operation": "existing_input_conversion",
                        "to": dtype_name(self.g.types[n.output[0]]),
                        "requires": [],
                        "preserve_other_uses": True,
                    }
                )
                continue
            ports = self.ports(n)
            if not (
                any(self.g.types.get(n.input[p]) in WIDE for p in ports)
                or any(self.g.types.get(v) in WIDE for v in n.output)
            ):
                continue  # int64 shape/axis controls are not integer dataflow
            active_bindings = {
                binding(schema, p)
                for p in ports
                if self.g.types.get(n.input[p]) in WIDE
            }
            active_bindings.update(
                binding(schema, p, True)
                for p, v in enumerate(n.output)
                if self.g.types.get(v) in WIDE
                and p not in FIXED_OUTPUTS.get(n.op_type, ())
            )
            ports = [p for p in ports if binding(schema, p) in active_bindings]
            if n.op_type == "Clip":
                demands.extend(self.clip_demand(index))
            # Floating arithmetic is outside this tool. An int64 index on a
            # floating Gather is still an integer port and can be adapted.
            if n.op_type in ARITHMETIC | REDUCTIONS and any(
                self.g.types.get(n.input[p]) not in INT_TYPES
                for p in range(min(1, len(n.input)))
            ):
                blocked.append(
                    {"node": ident, "reason": "float_or_fixed_point_out_of_scope"}
                )
                continue
            constant_inputs = []
            if n.op_type == "Clip":
                for port, bound in [(1, int(I32.lo)), (2, int(I32.hi))]:
                    if port >= len(n.input):
                        continue
                    c = self.g.scalar(n.input[port])
                    if type(c) is int and (
                        (port == 1 and c < bound) or (port == 2 and c > bound)
                    ):
                        constant_inputs.append(
                            {"port": port, "type": "int32", "scalar": bound}
                        )
            replaced_ports = {x["port"] for x in constant_inputs}
            selection_wrap = (
                n.op_type
                in {"Gather", "GatherElements", "Slice", "Expand", "Tile", "Split"}
                and self.g.types.get(n.input[0]) in WIDE
                and all(fits(self.a.get(v)) for v in n.output)
            )
            selection_proof = (
                {
                    "input": 0,
                    "outputs": list(range(len(n.output))),
                    "property": "cast_commutes_with_selection",
                    "other_source_elements_may_wrap": True,
                }
                if selection_wrap
                else None
            )
            needed: dict[str, Any] = {}
            interior = []
            constraints = []
            for p in ports:
                if (
                    p not in replaced_ports
                    and not (p == 0 and selection_wrap)
                    and self.g.types.get(n.input[p]) in WIDE
                ):
                    constraints.append(n.input[p])
            constraints.extend(
                v
                for p, v in enumerate(n.output)
                if self.g.types.get(v) in WIDE
                and p not in FIXED_OUTPUTS.get(n.op_type, ())
            )
            for value in dict.fromkeys(constraints):
                if fits(self.a.get(value)):
                    continue
                req, unresolved = self.suggest(value, I32)
                for k, iv in req.items():
                    needed[k] = needed.get(k, bounds(self.g.types[k])).meet(iv)
                interior.extend(unresolved)
            if any(v.is_bottom for v in needed.values()):
                interior.append("incompatible_input_requirements")
            status = "proven"
            effective = self.a
            if needed and not interior:
                supplied = {k: dict(v) for k, v in self.a.input_ranges.items()}
                for k, iv in needed.items():
                    if k in supplied:
                        iv = iv.meet(Interval(supplied[k]["min"], supplied[k]["max"]))
                    supplied[k] = interval_json(iv)
                key = tuple(
                    sorted((k, v["min"], v["max"]) for k, v in supplied.items())
                )
                effective = self._conditional_cache.get(key)
                if effective is None:
                    effective = RangeAnalysis(self.g, supplied, self.a.assume_defined)
                    if len(self._conditional_cache) >= 16:
                        del self._conditional_cache[next(iter(self._conditional_cache))]
                    self._conditional_cache[key] = effective
                status = "requires_input_contract"
            if (
                interior
                or effective.inconsistent
                or any(not fits(effective.get(v)) for v in constraints)
            ):
                blocked.append(
                    {
                        "node": ident,
                        "reason": "range_not_proven",
                        "values": sorted(
                            set(
                                interior
                                or [
                                    v for v in constraints if not fits(effective.get(v))
                                ]
                            )
                        ),
                    }
                )
                continue
            changes: list[dict[str, Any]] = []
            casts = []
            unsupported = []
            fixed_inputs = []
            for port in ports:
                value = n.input[port]
                dt = self.g.types.get(value)
                var = binding(schema, port)
                if "tensor(int32)" not in allowed(schema, var):
                    # An ONNX fixed-int64 consumer is not converted by simply
                    # casting back to int64 immediately before that consumer.
                    if dt in WIDE:
                        data_shape = self.g.shapes.get(n.input[0])
                        index_shape = self.g.shapes.get(n.input[port])
                        k = index_shape[-1] if index_shape else None
                        extents = (
                            data_shape[:k]
                            if data_shape
                            and isinstance(k, int)
                            and 0 < k <= len(data_shape)
                            else None
                        )
                        if (
                            INDEX_PORTS.get(n.op_type) == port
                            and var == "tensor(int64)"
                            and extents
                            and all(type(d) is int and d > 0 for d in extents)
                            and math.prod(extents) <= 2**31 - 1
                        ):
                            fixed_inputs.append(
                                {
                                    "port": port,
                                    "native_type": "int32",
                                    "onnx_type": "int64",
                                    "range": interval_json(effective.get(value)),
                                    "indexed_extents": list(extents),
                                    "requires_backend_fixed_input_lowering": True,
                                }
                            )
                        else:
                            unsupported.append({"port": port, "schema_type": var})
                    continue
                if dt != T.INT32 and port not in replaced_ports:
                    casts.append(
                        {
                            "tensor": value,
                            "at": {"node": index, "input": port},
                            "to": "int32",
                        }
                    )
                changes.append(
                    {
                        "direction": "input",
                        "port": port,
                        "type": "int32",
                        "range": (
                            {
                                "min": next(
                                    c["scalar"]
                                    for c in constant_inputs
                                    if c["port"] == port
                                ),
                                "max": next(
                                    c["scalar"]
                                    for c in constant_inputs
                                    if c["port"] == port
                                ),
                            }
                            if port in replaced_ports
                            else interval_json(effective.get(value))
                        ),
                    }
                )
            if unsupported:
                blocked.append(
                    {
                        "node": ident,
                        "reason": "fixed_int64_schema_port_needs_decomposition",
                        "ports": unsupported,
                        "suggestion": "linearize index tuples into int32 arithmetic and use Gather/ScatterElements; prove strides and intermediates first",
                    }
                )
                continue
            # Tied ONNX type variables require outputs to follow changed input
            # types, even when the original output already used a smaller type.
            tied = {binding(schema, c["port"]) for c in changes}
            fixed = []
            for p, value in enumerate(n.output):
                dt = self.g.types.get(value)
                if p in FIXED_OUTPUTS.get(n.op_type, ()):
                    if fits(effective.get(value)):
                        fixed.append(
                            {
                                "port": p,
                                "onnx_type": "int64",
                                "native_integer_range": interval_json(
                                    effective.get(value)
                                ),
                                "adapter_output_type": "int32",
                                "requires_backend_fixed_output_lowering": True,
                            }
                        )
                    continue
                if (
                    binding(schema, p, True) in tied
                    and dt in INT_TYPES
                    and dt != T.BOOL
                ):
                    changes.append(
                        {
                            "direction": "output",
                            "port": p,
                            "type": "int32",
                            "range": interval_json(effective.get(value)),
                        }
                    )
                    if dt != T.INT32:
                        casts.append(
                            {
                                "tensor": value,
                                "at": {"after_node": index, "output": p},
                                "from": "int32",
                                "to": dtype_name(dt),
                                "preserve_all_original_uses": True,
                            }
                        )
            # Cast's 'to' attribute, unlike a normal tied output, explicitly
            # controls its target type. Do not overwrite wrapping semantics.
            if n.op_type == "Cast":
                out = n.output[0]
                dt = self.g.types.get(out)
                if dt in WIDE:
                    if not fits(effective.get(out)):
                        blocked.append(
                            {"node": ident, "reason": "cast_result_not_representable"}
                        )
                        continue
                    changes.append(
                        {
                            "direction": "output",
                            "port": 0,
                            "type": "int32",
                            "range": interval_json(effective.get(out)),
                        }
                    )
                    casts.append(
                        {
                            "tensor": out,
                            "at": {"after_node": index, "output": 0},
                            "from": "int32",
                            "to": dtype_name(dt),
                            "preserve_all_original_uses": True,
                        }
                    )
            if not changes and not fixed and not fixed_inputs:
                blocked.append(
                    {"node": ident, "reason": "no_proven_int32_representation"}
                )
                continue
            # A bounded final Clip or small output cast cannot license a wider
            # overflowing arithmetic operation in the replacement region.
            if n.op_type in ARITHMETIC | REDUCTIONS | {"CumSum"}:
                result = effective.math_result(n, [effective.get(v) for v in n.input])
                if result is None or not fits(result):
                    blocked.append(
                        {
                            "node": ident,
                            "reason": "replacement_intermediate_overflow_or_unknown_extent",
                        }
                    )
                    continue
            req_ids = []
            for k, iv in needed.items():
                request_key = (k, iv.lo, iv.hi)
                if request_key not in input_requests:
                    rid = f"input-range-{len(input_requests)}"
                    input_requests[request_key] = {
                        "id": rid,
                        "tensor": k,
                        "range": interval_json(iv),
                        "accepted": False,
                        "reason": "sufficient range for this local rewrite; not a discovered fact",
                    }
                req_ids.append(input_requests[request_key]["id"])
            recipes.append(
                {
                    "id": f"node-{index}-int32",
                    "node": ident,
                    "status": status,
                    "operation": "retarget_integer_ports",
                    "ports": changes,
                    "constant_inputs": constant_inputs,
                    "selection_proof": selection_proof,
                    "boundary_casts": casts,
                    "fixed_outputs": fixed,
                    "fixed_inputs": fixed_inputs,
                    "attributes": (
                        {"to": T.INT32}
                        if n.op_type == "Cast" and self.g.types.get(n.output[0]) in WIDE
                        else {}
                    ),
                    "requires": req_ids,
                    "preserve_other_uses": True,
                }
            )
        # A conditional local recipe is not a model input requirement when
        # another proven rewrite removes that original data-movement path.
        boundary = {
            r["node"]["index"]
            for r in recipes
            if r["operation"] == "boundary_conversion_through_movement"
        }
        candidates = {
            j
            for r in recipes
            if r["operation"] == "boundary_conversion_through_movement"
            for j in r["path"]
        }
        candidates.update(i for i, n in enumerate(self.g.nodes) if n.op_type in VIEWS)
        redirected = {
            (r["node"]["index"], p["port"])
            for r in recipes
            if r["status"] == "proven" and r["operation"] == "retarget_integer_ports"
            for p in r["ports"]
            if p["direction"] == "input"
        }
        redirected.update(
            (r["node"]["index"], r["varying_port"])
            for r in recipes
            if r["status"] == "proven"
            and r["operation"] == "integer_compare_via_existing_float_projection"
        )
        dead = set()
        for i in sorted(candidates, reverse=True):
            n = self.g.nodes[i]
            if any(v in self.g.outputs for v in n.output):
                continue
            if all(
                (u in boundary and port == 0)
                or (u in dead and port == 0)
                or (u, port) in redirected
                for v in n.output
                for u, port in self.g.uses.get(v, [])
            ):
                dead.add(i)
        recipes = [
            r
            for r in recipes
            if r["status"] == "proven" or r["node"]["index"] not in dead
        ]
        blocked = [b for b in blocked if b.get("node", {}).get("index") not in dead]
        live_requirements = {rid for r in recipes for rid in r.get("requires", [])}
        input_requests = {
            k: v for k, v in input_requests.items() if v["id"] in live_requirements
        }
        return {
            "recipes": recipes,
            "blocked": blocked,
            "input_requirements": list(input_requests.values()),
            "observation_demands": demands,
            "observation_groups": self.observation_groups(demands),
            "input_queries": self.input_queries(blocked),
        }

    def observation_groups(self, demands: Any) -> Any:
        groups: dict[str, Any] = {}
        for d in demands:
            name = d["tensor"]
            iv = d["saturation_interval"]
            group = groups.setdefault(
                name,
                {
                    "tensor": name,
                    "saturation_interval": dict(iv),
                    "observers": [],
                    "covered_nodes": set(),
                    "path_nodes": set(),
                    "is_range_fact": False,
                    "rewrite_emitted": False,
                },
            )
            group["saturation_interval"]["min"] = min(
                group["saturation_interval"]["min"], iv["min"]
            )
            group["saturation_interval"]["max"] = max(
                group["saturation_interval"]["max"], iv["max"]
            )
            group["observers"].append(d["observer"]["index"])
            group["path_nodes"].update(d["path"])
            group["covered_nodes"].update([*d["path"], d["observer"]["index"]])
        for name, group in groups.items():
            covered = group.pop("covered_nodes")
            observed = {name}
            for index in group.pop("path_nodes"):
                observed.update(self.g.nodes[index].output)
            outsiders = {
                i
                for v in observed
                for i, _ in self.g.uses.get(v, [])
                if i not in covered
            }
            group["other_users"] = [self.g.identity(i) for i in sorted(outsiders)]
            group["exact_graph_outputs"] = [
                v for i in covered for v in self.g.nodes[i].input if v in self.g.outputs
            ]
            group["private_replacement_required"] = bool(
                group["other_users"] or group["exact_graph_outputs"]
            )
        return list(groups.values())

    def gathernd(self, index: Any) -> Any:
        n = self.g.nodes[index]
        attrs = self.g.attrs(n)
        shape = self.g.shapes.get(n.input[0])
        indices = self.g.shapes.get(n.input[1])
        if attrs.get("batch_dims", 0) != 0:
            return None, "gathernd_batch_dims_needs_decomposition"
        if (
            shape is None
            or indices is None
            or not indices
            or not isinstance(indices[-1], int)
        ):
            return None, "gathernd_dynamic_index_tuple"
        k = indices[-1]
        if not 1 <= k <= len(shape) or any(
            not isinstance(d, int) or d <= 0 for d in shape[:k]
        ):
            return None, "gathernd_unknown_indexed_extents"
        if any(not isinstance(d, int) for d in shape[k:]):
            return None, "gathernd_dynamic_tail_needs_runtime_reshape"
        total = math.prod(shape[:k])
        if total > I32.hi:
            return None, "gathernd_flattened_index_exceeds_int32"
        if self.g.opsets.get("", 1) < 13:
            return None, "gathernd_decomposition_requires_opset_13"
        index_range = self.a.get(n.input[1])
        all_axis_legal = Interval(-min(shape[:k]), min(shape[:k]) - 1)
        if not self.a.assume_defined and not fits(index_range, all_axis_legal):
            return None, "gathernd_requires_valid_tuple_contract_or_per_axis_proof"
        if not self.a.assume_defined and not fits(index_range):
            return None, "gathernd_index_range_not_proven"
        dtype = self.g.types.get(n.input[0])
        if dtype in WIDE and not fits(self.a.get(n.input[0])):
            return None, "gathernd_data_value_range_not_proven"
        strides = [math.prod(shape[j + 1 : k]) for j in range(k)]
        return {
            "id": f"node-{index}-flat-gather",
            "node": self.g.identity(index),
            "status": "proven",
            "operation": "gathernd_to_flat_gather",
            "indices_type": "int32",
            "indexed_extents": list(shape[:k]),
            "strides": strides,
            "negative_index_normalization": "add_extent_only_where_negative",
            "linear_index_reduction": {"axis": -1, "keepdims": 0, "type": "int32"},
            "data_reshape": [total, *shape[k:]],
            "gather_axis": 0,
            "data_type": ("int32" if dtype in WIDE else dtype_name(dtype)),
            "restore_output_type": dtype_name(dtype),
            "requires_defined_integer_behavior": self.a.assume_defined,
            "requires": [],
            "preserve_other_uses": True,
        }, None

    def input_queries(self, blocked: Any) -> Any:
        queries: dict[str, Any] = {}
        for item in blocked:
            if item["reason"] != "range_not_proven":
                continue
            todo = list(item.get("values", []))
            seen = set()
            while todo:
                value = todo.pop()
                if value in seen:
                    continue
                seen.add(value)
                if value in self.g.inputs:
                    if self.g.types.get(value) in INT_TYPES and not fits(
                        self.a.get(value)
                    ):
                        q = queries.setdefault(
                            value,
                            {
                                "tensor": value,
                                "provide": "inclusive_integer_min_and_max",
                                "known_range": interval_json(self.a.get(value)),
                                "blocked_nodes": [],
                            },
                        )
                        if item["node"]["index"] not in q["blocked_nodes"]:
                            q["blocked_nodes"].append(item["node"]["index"])
                    continue
                idx = self.g.producer.get(value)
                if idx is not None:
                    n = self.g.nodes[idx]
                    # Stop at a float boundary; this is an integer analysis.
                    todo.extend(v for v in n.input if self.g.types.get(v) in INT_TYPES)
        return list(queries.values())

    def clip_demand(self, index: Any) -> Any:
        n = self.g.nodes[index]
        if len(n.input) < 3:
            return []
        lo = self.g.scalar(n.input[1])
        hi = self.g.scalar(n.input[2])
        if type(lo) is not int or type(hi) is not int or lo > hi:
            return []
        value = n.input[0]
        iv = Interval(lo, hi)
        path = []
        while value in self.g.producer:
            j = self.g.producer[value]
            p = self.g.nodes[j]
            if p.op_type not in {"Add", "Sub", "Mul"} or len(p.input) != 2:
                break
            c = self.g.scalar(p.input[1])
            if type(c) is not int:
                break
            if p.op_type == "Add":
                iv = Interval(iv.lo - c, iv.hi - c)
            elif p.op_type == "Sub":
                iv = Interval(iv.lo + c, iv.hi + c)
            elif c > 0:
                iv = Interval(iv.lo // c, ceil_div(iv.hi, c))
            else:
                break
            path.append(j)
            value = p.input[0]
        return [
            {
                "observer": self.g.identity(index),
                "tensor": value,
                "saturation_interval": interval_json(iv),
                "path": path,
                "is_range_fact": False,
                "requires_defined_integer_behavior": True,
                "rewrite_emitted": False,
                "reason": "Private saturation can preserve this Clip observation; it is not an input bound. A native implementation of the clamp and all exact observers still need proof.",
            }
        ]
