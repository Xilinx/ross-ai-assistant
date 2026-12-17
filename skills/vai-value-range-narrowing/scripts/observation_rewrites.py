# ruff: noqa: E721
# Exact type checks exclude bool from integer shape and range proofs.
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Private saturation proofs for integer observations of floating values."""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np
from float_bounds import FLOAT_TYPES, directed
from lattice import Interval
from onnx import TensorProto as T
from onnx import helper, numpy_helper
from range_analysis import COMPARE, INT_TYPES, SELECTIONS, VIEWS, fits

PRECISION = {T.BFLOAT16: 8, T.FLOAT16: 11, T.FLOAT: 24, T.DOUBLE: 53}
TRANSPARENT = VIEWS | {
    "Gather",
    "GatherElements",
    "GatherND",
    "Slice",
    "Expand",
    "Tile",
    "Concat",
    "Split",
}


def integral_float(g: Any, value: Any, seen: Any = None) -> Any:
    seen = set() if seen is None else seen
    if value in seen:
        return False
    seen = seen | {value}
    c = g.constants.get(value)
    if c is not None:
        return bool(c.size and np.isfinite(c).all() and np.equal(c, np.trunc(c)).all())
    idx = g.producer.get(value)
    if idx is None:
        return False
    n = g.nodes[idx]
    if n.domain not in ("", "ai.onnx"):
        return False
    if n.op_type in {"Floor", "Ceil", "Round"}:
        return True
    if n.op_type == "Cast":
        return g.types.get(n.input[0]) in INT_TYPES or integral_float(
            g, n.input[0], seen
        )
    if n.op_type in VIEWS | {"Gather", "Slice"}:
        return integral_float(g, n.input[0], seen)
    if n.op_type in {"Add", "Sub", "Mul"}:
        return all(integral_float(g, v, seen) for v in n.input)
    return False


def float_observers(g: Any) -> Any:
    groups: dict[str, Any] = {}
    for idx, n in enumerate(g.nodes):
        dtype = g.types.get(n.output[0]) if n.output else None
        if (
            n.domain not in ("", "ai.onnx")
            or n.op_type != "Cast"
            or dtype not in FLOAT_TYPES
        ):
            continue
        value = n.input[0]
        path: list[Any] = []
        arithmetic = 0
        while value in g.producer:
            pi = g.producer[value]
            p = g.nodes[pi]
            if p.domain not in ("", "ai.onnx"):
                break
            if (
                p.op_type == "Cast"
                and g.types.get(p.input[0]) in FLOAT_TYPES
                and g.types.get(p.output[0]) in {T.INT64, T.UINT64}
            ):
                source_dtype = g.types[p.input[0]]
                if PRECISION[source_dtype] <= PRECISION[dtype] and integral_float(
                    g, p.input[0]
                ):
                    groups.setdefault(pi, []).append(
                        {
                            "node": g.identity(idx),
                            "root_float": p.input[0],
                            "path": list(reversed(path)),
                            "dtype": dtype,
                            "proof": "integral floating source; exact widening; at most one correctly rounded arithmetic operation",
                        }
                    )
                break
            if p.op_type in VIEWS | {"Gather", "Slice"}:
                path.append({"node": pi, "data_port": 0})
                value = p.input[0]
                continue
            if p.op_type in {"Add", "Sub", "Mul"} and arithmetic == 0:
                found = False
                for port in (0, 1):
                    c = g.scalar(p.input[1 - port])
                    if (
                        type(c) is int
                        and directed(c, dtype, False) == directed(c, dtype, True) == c
                    ):
                        path.append({"node": pi, "data_port": port, "constant": c})
                        value = p.input[port]
                        arithmetic += 1
                        found = True
                        break
                if found:
                    continue
            break
    return groups


def integer_minmax_half(g: Any, idx: int) -> dict[str, Any] | None:
    n = g.nodes[idx]
    if n.domain not in ("", "ai.onnx") or len(n.output) != 1:
        return None
    if n.op_type in {"Min", "Max"} and len(n.input) == 2:
        for port in (0, 1):
            c = g.scalar(n.input[1 - port])
            if type(c) is int:
                return {
                    "kind": n.op_type,
                    "value": n.input[port],
                    "constant": c,
                    "constant_tensor": n.input[1 - port],
                    "nodes": {idx},
                }
    if n.op_type != "Where" or len(n.input) != 3 or n.input[0] not in g.producer:
        return None
    ci = g.producer[n.input[0]]
    c = g.nodes[ci]
    if (
        c.domain not in ("", "ai.onnx")
        or c.op_type not in COMPARE - {"Equal"}
        or len(c.input) != 2
    ):
        return None
    for port in (0, 1):
        threshold = g.scalar(c.input[1 - port])
        value = c.input[port]
        if type(threshold) is not int:
            continue
        op = c.op_type
        if port == 1:
            op = {
                "Less": "Greater",
                "LessOrEqual": "GreaterOrEqual",
                "Greater": "Less",
                "GreaterOrEqual": "LessOrEqual",
            }[op]
        if n.input[1] == value and g.scalar(n.input[2]) == threshold:
            constant_tensor = n.input[2]
            kind = "Min" if op in {"Less", "LessOrEqual"} else "Max"
        elif n.input[2] == value and g.scalar(n.input[1]) == threshold:
            constant_tensor = n.input[1]
            kind = "Max" if op in {"Less", "LessOrEqual"} else "Min"
        else:
            continue
        return {
            "kind": kind,
            "value": value,
            "constant": threshold,
            "constant_tensor": constant_tensor,
            "nodes": {idx, ci},
        }
    return None


def clip_regions(g: Any) -> Any:
    def half(idx: Any) -> Any:
        return integer_minmax_half(g, idx)

    result = []
    for i, n in enumerate(g.nodes):
        if n.domain not in ("", "ai.onnx"):
            continue
        if n.op_type == "Clip" and len(n.input) >= 3:
            lo, hi = g.scalar(n.input[1]), g.scalar(n.input[2])
            if type(lo) is int and type(hi) is int and lo <= hi:
                result.append(
                    {
                        "value": n.input[0],
                        "lo": lo,
                        "hi": hi,
                        "nodes": {i},
                        "output": n.output[0],
                    }
                )
        outer = half(i)
        if not outer or outer["value"] not in g.producer:
            continue
        inner = half(g.producer[outer["value"]])
        if not inner or inner["kind"] == outer["kind"]:
            continue
        lo = inner["constant"] if inner["kind"] == "Max" else outer["constant"]
        hi = inner["constant"] if inner["kind"] == "Min" else outer["constant"]
        nodes = outer["nodes"] | inner["nodes"]
        # Interior values must not escape: their pre-clamp truth/value may be
        # different outside the retained interval.
        if lo > hi or any(
            o in g.outputs or any(u not in nodes for u, _ in g.uses.get(o, []))
            for j in nodes
            if j != i
            for o in g.nodes[j].output
        ):
            continue
        result.append(
            {
                "value": inner["value"],
                "lo": lo,
                "hi": hi,
                "nodes": nodes,
                "output": n.output[0],
            }
        )
    return result


def saturation_for_root(g: Any, a: Any, root: Any, observers: Any, regions: Any) -> Any:
    node = g.nodes[root]
    value = node.output[0]
    demands = []
    preserved = {v for o in observers for v in o["node"]["outputs"]}
    affected = {root}
    seen = set()
    failures = []
    observer_ids = {o["node"]["index"] for o in observers}
    dependent_cache: dict[str, bool] = {}

    def dependent(v: Any) -> Any:
        if v == value:
            return True
        if v in dependent_cache:
            return dependent_cache[v]
        idx = g.producer.get(v)
        answer = idx is not None and any(dependent(x) for x in g.nodes[idx].input)
        dependent_cache[v] = answer
        return answer

    def element(v: Any) -> Any:
        if v == value:
            return True
        idx = g.producer.get(v)
        return (
            idx is not None
            and g.nodes[idx].op_type in (VIEWS | SELECTIONS)
            and element(g.nodes[idx].input[0])
        )

    def covered(v: Any, constraints: Any, used: Any) -> Any:
        if not dependent(v):
            return True
        if v in constraints and element(v):
            iv = constraints[v].meet(a.get(v))
            if fits(iv):
                used.append((iv.lo - 1, iv.hi + 1))
                return True
        idx = g.producer.get(v)
        if idx is None or v == value:
            return False
        n = g.nodes[idx]
        if n.domain not in ("", "ai.onnx") or n.op_type not in TRANSPARENT | {
            "Add",
            "Sub",
            "Mul",
        }:
            return False
        return all(covered(x, constraints, used) for x in n.input if dependent(x))

    def filtered_rows(n: Any) -> Any:
        if n.op_type != "GatherND" or g.attrs(n).get("batch_dims", 0) != 0:
            return None
        pi = g.producer.get(n.input[1])
        permutation = g.nodes[pi] if pi is not None else None
        if (
            permutation is None
            or permutation.op_type != "Transpose"
            or g.attrs(permutation).get("perm", [1, 0]) != [1, 0]
        ):
            return None
        ni = g.producer.get(permutation.input[0])
        nz = g.nodes[ni] if ni is not None else None
        if nz is None or nz.op_type != "NonZero":
            return None
        mask = g.shapes.get(nz.input[0])
        data = g.shapes.get(n.input[0])
        if (
            not mask
            or len(mask) != 1
            or not data
            or len(data) != 2
            or mask[0] != data[0]
            or not isinstance(data[1], int)
        ):
            return None
        constraints = a.guard_constraints(nz.input[0], True)
        from lane_overwrites import lane_source

        observations = []
        for v, iv in constraints.items():
            j = g.producer.get(v)
            sel = g.nodes[j] if j is not None else None
            if sel is None or sel.op_type != "Gather":
                continue
            ds = g.shapes.get(sel.input[0])
            lane = g.scalar(sel.input[1])
            if (
                not ds
                or type(lane) is not int
                or g.attrs(sel).get("axis", 0) % len(ds) != len(ds) - 1
            ):
                continue
            if not -ds[-1] <= lane < ds[-1]:
                continue
            origin = lane_source(g, sel.input[0], lane % ds[-1])
            if origin:
                observations.append((origin, iv.meet(a.get(v))))
        needed = []
        for lane in range(data[1]):
            origin = lane_source(g, n.input[0], lane)
            if origin is None:
                return None
            if not dependent(origin["value"]):
                continue
            if origin["value"] != value:
                return None
            matches = [
                iv
                for desc, iv in observations
                if all(desc[k] == origin[k] for k in ["value", "lane", "width"])
                and fits(iv)
            ]
            if not matches:
                return None
            iv = matches[0]
            needed.append((iv.lo - 1, iv.hi + 1))
        return needed or None

    def request(lo: Any, hi: Any, coef: Any, bias: Any) -> Any:
        if coef is None or coef == 0:
            return False
        # Integer division, not float endpoints, keeps large scalar offsets exact.
        from fractions import Fraction

        x, y = Fraction(lo - bias, coef), Fraction(hi - bias, coef)
        demands.append((math.floor(min(x, y)), math.ceil(max(x, y))))
        return True

    def walk(v: Any, coef: Any = 1, bias: Any = 0) -> Any:
        state = (v, coef, bias)
        if state in seen:
            return True
        seen.add(state)
        if v in g.outputs:
            failures.append("exact integer export")
            return False
        for idx, port in g.uses.get(v, []):
            n = g.nodes[idx]
            if idx in observer_ids:
                continue
            region = next(
                (r for r in regions if r["value"] == v and idx in r["nodes"]), None
            )
            if region:
                if not request(region["lo"], region["hi"], coef, bias):
                    return False
                preserved.add(region["output"])
                affected.update(region["nodes"])
                continue
            if n.domain not in ("", "ai.onnx"):
                return False
            op = n.op_type
            if op in COMPARE:
                c = g.scalar(n.input[1 - port])
                if type(c) is not int or not request(c - 1, c + 1, coef, bias):
                    return False
                preserved.update(n.output)
                affected.add(idx)
                continue
            if op == "Cast" and g.types.get(n.output[0]) == T.BOOL:
                if not request(-1, 1, coef, bias):
                    return False
                preserved.update(n.output)
                affected.add(idx)
                continue
            if (
                op
                in {
                    "Gather",
                    "GatherElements",
                    "ScatterElements",
                    "GatherND",
                    "ScatterND",
                }
                and port == 1
            ):
                iv = a.get(v)
                if not fits(iv) or not request(iv.lo, iv.hi, coef, bias):
                    return False
                continue
            if op == "GatherND" and port == 0:
                needed = filtered_rows(n)
                if needed is not None:
                    demands.extend(needed)
                    preserved.update(n.output)
                    affected.add(idx)
                    continue
            if op in TRANSPARENT and (port == 0 or op in {"Concat"}):
                affected.add(idx)
                if not all(walk(o, coef, bias) for o in n.output):
                    return False
                continue
            if op in {"Add", "Sub", "Mul"}:
                c = g.scalar(n.input[1 - port])
                aa, bb = coef, bias
                if type(c) is int and coef is not None:
                    if op == "Add":
                        bb += c
                    elif op == "Sub":
                        aa, bb = (aa, bb - c) if port == 0 else (-aa, c - bb)
                    else:
                        aa *= c
                        bb *= c
                    if aa == 0:
                        continue
                else:
                    aa = bb = None
                affected.add(idx)
                if not walk(n.output[0], aa, bb):
                    return False
                continue
            if op == "Where" and port in (1, 2):
                used: list[Any] = []
                constraints = a.guard_constraints(n.input[0], port == 1)
                if not covered(v, constraints, used) or not used:
                    return False
                demands.extend(used)
                preserved.update(n.output)
                affected.add(idx)
                continue
            return False
        return True

    if not walk(value) or not demands:
        return None
    lo = min(x[0] for x in demands)
    hi = max(x[1] for x in demands)
    dtype = g.types[node.input[0]]
    flo = directed(lo, dtype, False)
    fhi = directed(hi, dtype, True)
    if not all(math.isfinite(v) for v in [flo, fhi]) or not fits(
        Interval(math.trunc(flo), math.trunc(fhi))
    ):
        return None
    return {
        "operation": "saturate_float_integer_observation",
        "node": g.identity(root),
        "interval": [flo, fhi],
        "float_dtype": dtype,
        "observers": observers,
        "affected_nodes": sorted(affected),
        "preserved_observers": sorted(preserved),
        "proof": "all uses end in closed clamps, preserved comparisons, guarded observations, legal bounded indices, or exact float observers",
        "requires_defined_integer_behavior": True,
    }


def propose(g: Any, a: Any) -> Any:
    if not a.assume_defined or a.inconsistent:
        return []
    groups = float_observers(g)
    regions = clip_regions(g)
    result = []
    for idx, n in enumerate(g.nodes):
        if (
            n.domain in ("", "ai.onnx")
            and n.op_type == "Cast"
            and g.types.get(n.input[0]) in FLOAT_TYPES
            and g.types.get(n.output[0]) in {T.INT64, T.UINT64}
            and not fits(a.get(n.output[0]))
        ):
            candidate = saturation_for_root(g, a, idx, groups.get(idx, []), regions)
            if candidate:
                result.append(candidate)
    return result


def apply_pre_rewrites(g: Any, rewrites: Any) -> Any:
    if rewrites and rewrites[0]["operation"] in {
        "full_lane_scatter_to_concat",
        "select_overwritten_lane",
        "nonnegative_quotient_remainder",
        "nonnegative_floor_correction",
        "integer_where_minmax",
        "integer_clip_region",
        "filtered_additive_scatter",
        "guarded_coordinate_observation",
        "observed_four_class_onehot",
        "complete_slot_scatter",
        "complete_channel_suffix_scatter",
        "normalize_single_iteration_loop",
        "static_full_axis_reverse",
        "float32_copy_observation",
    }:
        from structural_rewrites import apply

        return apply(g, rewrites)
    m = copy.deepcopy(g.model)
    nodes = []
    counter = 0
    used = {v for n in g.nodes for v in [*n.input, *n.output]}

    def fresh() -> Any:
        nonlocal counter
        while True:
            name = f"__vr_observation_{counter}"
            counter += 1
            if name not in used:
                used.add(name)
                return name

    def constant(v: Any, dt: Any) -> Any:
        name = fresh()
        m.graph.initializer.append(
            numpy_helper.from_array(
                np.asarray(v, dtype=helper.tensor_dtype_to_np_dtype(dt)), name
            )
        )
        return name

    roots = {r["node"]["index"]: r for r in rewrites}
    observers = {o["node"]["index"]: o for r in rewrites for o in r["observers"]}
    for idx, node in enumerate(g.nodes):
        n = copy.deepcopy(node)
        if idx in roots:
            r = roots[idx]
            lo, hi = (constant(v, r["float_dtype"]) for v in r["interval"])
            out = fresh()
            nodes.append(
                helper.make_node("Clip", [n.input[0], lo, hi], [out], name=fresh())
            )
            n.input[0] = out
        if idx in observers:
            spec = observers[idx]
            v = spec["root_float"]
            dt = spec["dtype"]
            if g.types[v] != dt:
                out = fresh()
                nodes.append(helper.make_node("Cast", [v], [out], to=dt, name=fresh()))
                v = out
            for step in spec["path"]:
                old = g.nodes[step["node"]]
                clone = copy.deepcopy(old)
                clone.name = fresh()
                clone.input[step["data_port"]] = v
                if "constant" in step:
                    clone.input[1 - step["data_port"]] = constant(step["constant"], dt)
                clone.output[0] = fresh()
                nodes.append(clone)
                v = clone.output[0]
            # Integer zero converts to positive floating zero. A direct
            # floating bypass could otherwise retain -0, changing 1/result.
            zero = constant(0.0, dt)
            is_zero = fresh()
            nodes.append(helper.make_node("Equal", [v, zero], [is_zero], name=fresh()))
            n = helper.make_node(
                "Where", [is_zero, zero, v], list(node.output), name=node.name
            )
        nodes.append(n)
    m.graph.ClearField("node")
    m.graph.node.extend(nodes)
    prop = m.metadata_props.add()
    prop.key = "integer_observation_source"
    prop.value = g.source_sha256
    return m
