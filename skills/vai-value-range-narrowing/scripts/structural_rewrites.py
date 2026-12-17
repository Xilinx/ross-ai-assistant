# ruff: noqa: E721
# Exact type checks exclude bool from integer shape and range proofs.
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Expose proof-checked exact ONNX DAG simplifications before native typing."""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np
from apply_rewrite_plan import captured_values
from lane_overwrites import lane_source
from observation_rewrites import integer_minmax_half
from onnx import TensorProto as T
from onnx import defs, helper, numpy_helper


def nonnegative_floor_corrections(g: Any, analysis: Any) -> list[dict[str, Any]]:
    """Prove an exported floor-division correction is identically zero."""
    result: list[dict[str, Any]] = []

    def producer(value: str, op: str) -> tuple[int, Any] | None:
        index = g.producer.get(value)
        if index is None:
            return None
        node = g.nodes[index]
        if (
            node.domain not in ("", "ai.onnx")
            or node.op_type != op
            or len(node.output) != 1
            or len(node.input)
            != {
                "Div": 2,
                "Cast": 1,
                "And": 2,
                "Not": 1,
                "Equal": 2,
                "Mod": 2,
                "Sign": 1,
            }[op]
        ):
            return None
        return index, node

    for index, sub in enumerate(g.nodes):
        if (
            sub.domain not in ("", "ai.onnx")
            or sub.op_type != "Sub"
            or len(sub.input) != 2
            or len(sub.output) != 1
        ):
            continue
        quotient = producer(sub.input[0], "Div")
        correction = producer(sub.input[1], "Cast")
        if quotient is None or correction is None:
            continue
        _, div = quotient
        correction_index, correction_cast = correction
        x, divisor = div.input
        kind = g.types.get(x)
        c = g.scalar(divisor)
        if (
            kind not in {T.INT8, T.INT16, T.INT32, T.INT64}
            or type(c) is not int
            or c <= 0
        ):
            continue
        facts = analysis.get(x)
        if facts.is_bottom or facts.lo is None or facts.lo < 0:
            continue
        if g.attrs(correction_cast).get("to") != kind:
            continue
        conjunction = producer(correction_cast.input[0], "And")
        if conjunction is None:
            continue
        and_index, and_node = conjunction
        for sign_guard, remainder_guard in (
            and_node.input,
            list(reversed(and_node.input)),
        ):
            negation = producer(sign_guard, "Not")
            remainder_cast = producer(remainder_guard, "Cast")
            if negation is None or remainder_cast is None:
                continue
            not_index, not_node = negation
            bool_index, bool_cast = remainder_cast
            if g.attrs(bool_cast).get("to") != T.BOOL:
                continue
            equality = producer(not_node.input[0], "Equal")
            remainder = producer(bool_cast.input[0], "Mod")
            if equality is None or remainder is None:
                continue
            equal_index, equal = equality
            mod_index, mod = remainder
            if (
                mod.input[0] != x
                or g.scalar(mod.input[1]) != c
                or g.attrs(mod).get("fmod", 0) != 0
            ):
                continue
            sign_match = None
            for value, one in (equal.input, list(reversed(equal.input))):
                sign = producer(value, "Sign")
                if (
                    sign is not None
                    and sign[1].input[0] == x
                    and g.scalar(one) == 1
                    and g.types.get(one) == kind
                ):
                    sign_match = sign
                    break
            if sign_match is None:
                continue
            sign_index, sign_node = sign_match
            integer_values = [
                *div.input,
                *div.output,
                *mod.input,
                *mod.output,
                *sign_node.input,
                *sign_node.output,
                *correction_cast.output,
                *sub.output,
            ]
            boolean_values = [
                *equal.output,
                *not_node.output,
                *bool_cast.output,
                *and_node.output,
            ]
            if any(g.types.get(v) != kind for v in integer_values) or any(
                g.types.get(v) != T.BOOL for v in boolean_values
            ):
                continue
            shape = g.shapes.get(x)
            if shape is None or any(
                g.shapes.get(v) != shape
                for v in [
                    *div.output,
                    *mod.output,
                    *sign_node.output,
                    *correction_cast.output,
                    *sub.output,
                    *boolean_values,
                ]
            ):
                continue
            result.append(
                {
                    "operation": "nonnegative_floor_correction",
                    "node": g.identity(index),
                    "quotient": sub.input[0],
                    "value": x,
                    "positive_divisor": c,
                    "nonnegative_source_min": facts.lo,
                    "candidate_dead_nodes": [
                        correction_index,
                        and_index,
                        not_index,
                        bool_index,
                        equal_index,
                        mod_index,
                        sign_index,
                    ],
                    "proof": "For x>=0 and c>0, Sign(x)!=1 only at x=0, where Mod(x,c)=0. Their boolean conjunction and integer correction are zero. Preserve shared quotient/remainder and guard users.",
                }
            )
            break
    return result


def canonical_integer_clamps(g: Any) -> list[dict[str, Any]]:
    """Reuse the observation recognizer to emit integer-only Min/Max or Clip."""
    kinds = {T.INT8, T.INT16, T.INT32, T.INT64, T.UINT8, T.UINT16, T.UINT32, T.UINT64}
    version = max(
        (x.version for x in g.model.opset_import if x.domain in ("", "ai.onnx")),
        default=1,
    )

    def admits(op: str, kind: int) -> bool:
        try:
            schema = defs.get_schema(op, version, "")
        except defs.SchemaError:
            return False
        return any(
            f"tensor({T.DataType.Name(kind).lower()})" in c.allowed_type_strs
            for c in schema.type_constraints
        )

    def half(index: int) -> dict[str, Any] | None:
        found = integer_minmax_half(g, index)
        if found is None:
            return None
        node = g.nodes[index]
        kind = g.types.get(node.output[0])
        if kind not in kinds:
            return None
        data_inputs = node.input[1:] if node.op_type == "Where" else node.input
        if any(g.types.get(v) != kind for v in data_inputs):
            return None
        if node.op_type == "Where":
            predicate = g.nodes[g.producer[node.input[0]]]
            if g.types.get(node.input[0]) != T.BOOL or any(
                g.types.get(v) != kind for v in predicate.input
            ):
                return None
        shapes = [
            g.shapes.get(v)
            for v in [found["value"], found["constant_tensor"], node.output[0]]
        ]
        if any(
            shape is None or any(type(d) is not int for d in shape) for shape in shapes
        ):
            return None
        if tuple(np.broadcast_shapes(shapes[0], shapes[1])) != shapes[2]:
            return None
        return {**found, "dtype": kind}

    result: list[dict[str, Any]] = []
    for index, node in enumerate(g.nodes):
        outer = half(index)
        if outer is None:
            continue
        inner_index = g.producer.get(outer["value"])
        inner = half(inner_index) if inner_index is not None else None
        if (
            inner is not None
            and inner["kind"] != outer["kind"]
            and inner["dtype"] == outer["dtype"]
        ):
            lo = inner["constant"] if inner["kind"] == "Max" else outer["constant"]
            hi = inner["constant"] if inner["kind"] == "Min" else outer["constant"]
            if (
                lo <= hi
                and g.shapes.get(inner["value"]) == g.shapes.get(node.output[0])
                and admits("Clip", outer["dtype"])
            ):
                result.append(
                    {
                        "operation": "integer_clip_region",
                        "node": g.identity(index),
                        "value": inner["value"],
                        "lo": lo,
                        "hi": hi,
                        "dtype": outer["dtype"],
                        "candidate_dead_nodes": sorted(
                            (inner["nodes"] | outer["nodes"]) - {index}
                        ),
                        "proof": "Integer Min(Max(x,lo),hi) or Max(Min(x,hi),lo) equals Clip(x,lo,hi) for lo<=hi; preserve all shared interior users and exact output shape.",
                    }
                )
                continue
        if node.op_type == "Where" and admits(outer["kind"], outer["dtype"]):
            result.append(
                {
                    "operation": "integer_where_minmax",
                    "node": g.identity(index),
                    "kind": outer["kind"],
                    "value": outer["value"],
                    "constant_tensor": outer["constant_tensor"],
                    "candidate_dead_nodes": sorted(outer["nodes"] - {index}),
                    "proof": "An integer comparison against the same selected scalar constant is exactly Min/Max; data broadcasting and output shape are unchanged. No floating-point case is transformed.",
                }
            )
    return result


def propose(g: Any, analysis: Any = None) -> Any:
    wide = {T.INT64, T.UINT64, T.UINT32}
    result = []
    for idx, proof in g.lane_overwrites.items():
        n = g.nodes[idx]
        if g.types.get(n.input[0]) not in wide:
            continue
        sources = []
        for lane in range(proof["shape"][-1]):
            if lane == proof["lane"]:
                sources.append({"value": n.input[2], "lane": 0, "width": 1})
            else:
                sources.append(lane_source(g, n.input[0], lane))
        if any(s is None for s in sources):
            continue
        result.append(
            {
                "operation": "full_lane_scatter_to_concat",
                "node": g.identity(idx),
                "shape": proof["shape"],
                "rows": proof["rows"],
                "lanes": sources,
                "proof": "constant normalized tuples enumerate each prefix row exactly once at the stated last-axis lane",
            }
        )
    for idx, n in enumerate(g.nodes):
        if (
            n.domain not in ("", "ai.onnx")
            or n.op_type != "Gather"
            or g.types.get(n.output[0]) not in wide
        ):
            continue
        shape = g.shapes.get(n.input[0])
        output = g.shapes.get(n.output[0])
        lane = g.scalar(n.input[1])
        if (
            not shape
            or not output
            or type(lane) is not int
            or any(type(d) is not int or d <= 0 for d in (*shape, *output))
        ):
            continue
        if (
            g.attrs(n).get("axis", 0) % len(shape) != len(shape) - 1
            or not -shape[-1] <= lane < shape[-1]
        ):
            continue
        source = lane_source(g, n.input[0], lane % shape[-1])
        if (
            source
            and source.get("changed")
            and math.prod(output) == math.prod(shape[:-1])
        ):
            result.append(
                {
                    "operation": "select_overwritten_lane",
                    "node": g.identity(idx),
                    "shape": list(output),
                    "rows": math.prod(output),
                    "source": source,
                    "proof": "same ordered column through proven full-lane overwrites and order-preserving views",
                }
            )
    floor_rules = (
        nonnegative_floor_corrections(g, analysis) if analysis is not None else []
    )
    floor_aliases = {r["node"]["outputs"][0]: r for r in floor_rules}
    if analysis is not None and any(
        i.domain in ("", "ai.onnx") and i.version >= 10 for i in g.model.opset_import
    ):
        integer_types = {
            T.INT8,
            T.INT16,
            T.INT32,
            T.INT64,
            T.UINT8,
            T.UINT16,
            T.UINT32,
            T.UINT64,
        }
        for idx, n in enumerate(g.nodes):
            if (
                n.domain not in ("", "ai.onnx")
                or n.op_type != "Sub"
                or len(n.input) != 2
            ):
                continue
            x = n.input[0]
            kind = g.types.get(x)
            if kind not in integer_types or g.types.get(n.output[0]) != kind:
                continue
            value_range = analysis.get(x)
            if value_range.is_bottom or value_range.lo is None or value_range.lo < 0:
                continue
            mul_index = g.producer.get(n.input[1])
            if mul_index is None:
                continue
            mul = g.nodes[mul_index]
            if mul.domain not in ("", "ai.onnx") or mul.op_type != "Mul":
                continue
            for quotient, multiplier in (mul.input, list(reversed(mul.input))):
                floor_alias = floor_aliases.get(quotient)
                quotient_source = (
                    floor_alias["quotient"] if floor_alias is not None else quotient
                )
                div_index = g.producer.get(quotient_source)
                if div_index is None:
                    continue
                div = g.nodes[div_index]
                if (
                    div.domain not in ("", "ai.onnx")
                    or div.op_type != "Div"
                    or div.input[0] != x
                ):
                    continue
                c = g.scalar(div.input[1])
                if type(c) is not int or c <= 0 or g.scalar(multiplier) != c:
                    continue
                if any(
                    g.types.get(v) != kind
                    for v in [*div.input, *div.output, *mul.input, *mul.output]
                ):
                    continue
                shape = g.shapes.get(x)
                if shape is None or any(
                    g.shapes.get(v) != shape
                    for v in [*div.output, *mul.output, *n.output]
                ):
                    continue
                rule: dict[str, Any] = {
                    "operation": "nonnegative_quotient_remainder",
                    "node": g.identity(idx),
                    "value": x,
                    "divisor": div.input[1],
                    "positive_divisor": c,
                    "nonnegative_source_min": value_range.lo,
                    "candidate_dead_nodes": [div_index, mul_index],
                    "proof": "For nonnegative integer x and positive constant c, x-trunc(x/c)*c equals Mod(x,c,fmod=0); quotient and product lie between zero and x. Shared source users are preserved.",
                }
                if floor_alias is not None:
                    rule["candidate_dead_nodes"].append(floor_alias["node"]["index"])
                    rule["quotient_alias_proof"] = {
                        "operation": floor_alias["operation"],
                        "node": floor_alias["node"],
                        "quotient": quotient_source,
                    }
                result.append(rule)
                break
    from complete_channel_suffix_scatter import propose as channel_suffix_scatters
    from control_and_copy_rewrites import propose as control_and_copy
    from float_copy_projection import propose as float_copy_projections
    from observed_onehot import propose as observed_onehot

    result.extend(channel_suffix_scatters(g))
    result.extend(control_and_copy(g))
    result.extend(observed_onehot(g))
    result.extend(float_copy_projections(g, analysis))
    result.extend(canonical_integer_clamps(g))
    if analysis is not None:
        result.extend(floor_rules)
        from filtered_scatter import propose as filtered_scatters

        result.extend(filtered_scatters(g, bool(analysis.assume_defined)))
        from guarded_coordinates import propose as guarded_coordinates

        result.extend(guarded_coordinates(g, bool(analysis.assume_defined)))
        from complete_slot_scatter import propose as complete_slot_scatters

        result.extend(complete_slot_scatters(g, bool(analysis.assume_defined)))
    return result


def apply(g: Any, rewrites: Any) -> Any:
    m = copy.deepcopy(g.model)
    nodes = []
    counter = 0
    used = (
        {v for n in g.nodes for v in [*n.input, *n.output, *captured_values(n)]}
        | {v.name for v in g.model.graph.input}
        | {v.name for v in g.model.graph.output}
        | {v.name for v in g.model.graph.initializer}
    )

    def reserve_nested(graph: Any) -> None:
        used.update(
            v.name
            for v in [
                *graph.input,
                *graph.output,
                *graph.value_info,
                *graph.initializer,
            ]
        )
        used.update(v.values.name for v in graph.sparse_initializer)
        for node in graph.node:
            used.update([*node.input, *node.output])
            for attr in node.attribute:
                if attr.type == attr.GRAPH:
                    reserve_nested(attr.g)
                elif attr.type == attr.GRAPHS:
                    for child in attr.graphs:
                        reserve_nested(child)

    reserve_nested(g.model.graph)

    def fresh() -> Any:
        nonlocal counter
        while True:
            name = f"__vr_column_{counter}"
            counter += 1
            if name not in used:
                used.add(name)
                return name

    def const(v: Any) -> Any:
        name = fresh()
        m.graph.initializer.append(
            numpy_helper.from_array(np.asarray(v, np.int64), name)
        )
        return name

    def emit(op: Any, inputs: Any, **attrs: Any) -> Any:
        out = fresh()
        nodes.append(helper.make_node(op, inputs, [out], name=fresh(), **attrs))
        return out

    def column(source: Any, rows: Any) -> Any:
        if source["width"] == 1:
            return emit("Reshape", [source["value"], const([rows, 1])])
        matrix = emit("Reshape", [source["value"], const([rows, source["width"]])])
        return emit(
            "Slice",
            [matrix, const([source["lane"]]), const([source["lane"] + 1]), const([1])],
        )

    from control_and_copy_rewrites import OPERATIONS as scoped_operations

    scoped = [r for r in rewrites if r["operation"] in scoped_operations]
    mapping = {
        r["node"]["index"]: r
        for r in rewrites
        if r["operation"] not in scoped_operations
    }
    removable = set()
    for idx, n in enumerate(g.nodes):
        spec = mapping.get(idx)
        if not spec:
            nodes.append(copy.deepcopy(n))
            continue
        if spec["operation"] == "float32_copy_observation":
            from float_copy_projection import emit as emit_float_copy

            emit_float_copy(g, spec, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "complete_channel_suffix_scatter":
            from complete_channel_suffix_scatter import emit as emit_channel_suffix

            emit_channel_suffix(g, spec, m, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "complete_slot_scatter":
            from complete_slot_scatter import emit as emit_complete_slot_scatter

            emit_complete_slot_scatter(g, spec, m, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "observed_four_class_onehot":
            from observed_onehot import emit as emit_observed_onehot

            emit_observed_onehot(g, spec, m, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "guarded_coordinate_observation":
            from guarded_coordinates import emit as emit_guarded_coordinates

            emit_guarded_coordinates(g, spec, m, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "filtered_additive_scatter":
            from filtered_scatter import emit as emit_filtered_scatter

            emit_filtered_scatter(g, spec, m, nodes, fresh)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] in {"integer_where_minmax", "integer_clip_region"}:
            replacement = copy.deepcopy(n)
            replacement.ClearField("input")
            replacement.ClearField("attribute")
            if spec["operation"] == "integer_where_minmax":
                replacement.op_type = spec["kind"]
                replacement.input.extend([spec["value"], spec["constant_tensor"]])
            else:
                bounds = []
                for bound in [spec["lo"], spec["hi"]]:
                    name = fresh()
                    m.graph.initializer.append(
                        numpy_helper.from_array(
                            np.asarray(
                                bound,
                                dtype=helper.tensor_dtype_to_np_dtype(spec["dtype"]),
                            ),
                            name,
                        )
                    )
                    bounds.append(name)
                replacement.op_type = "Clip"
                replacement.input.extend([spec["value"], *bounds])
            nodes.append(replacement)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "nonnegative_floor_correction":
            replacement = copy.deepcopy(n)
            replacement.op_type = "Identity"
            replacement.ClearField("input")
            replacement.input.append(spec["quotient"])
            replacement.ClearField("attribute")
            nodes.append(replacement)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "nonnegative_quotient_remainder":
            replacement = copy.deepcopy(n)
            replacement.op_type = "Mod"
            replacement.ClearField("input")
            replacement.input.extend([spec["value"], spec["divisor"]])
            replacement.ClearField("attribute")
            replacement.attribute.append(helper.make_attribute("fmod", 0))
            nodes.append(replacement)
            removable.update(spec["candidate_dead_nodes"])
            continue
        if spec["operation"] == "full_lane_scatter_to_concat":
            cols = [column(s, spec["rows"]) for s in spec["lanes"]]
            value = emit("Concat", cols, axis=1)
        else:
            value = column(spec["source"], spec["rows"])
        nodes.append(
            helper.make_node(
                "Reshape", [value, const(spec["shape"])], list(n.output), name=n.name
            )
        )
    candidate_outputs = {v for i in removable for v in g.nodes[i].output}
    while True:
        used_values = {
            v for node in nodes for v in [*node.input, *captured_values(node)]
        } | g.outputs
        retained = [
            node
            for node in nodes
            if not (
                bool(node.output)
                and set(node.output) <= candidate_outputs
                and not any(v in used_values for v in node.output)
            )
        ]
        if len(retained) == len(nodes):
            break
        nodes = retained
    m.graph.ClearField("node")
    m.graph.node.extend(nodes)
    if scoped:
        from control_and_copy_rewrites import apply as apply_scoped

        apply_scoped(g, scoped, m, fresh)
    keys = {p.key for p in m.metadata_props}
    key = "integer_structural_source"
    suffix = 1
    while key in keys:
        key = f"integer_structural_source_{suffix}"
        suffix += 1
    prop = m.metadata_props.add()
    prop.key = key
    prop.value = g.source_sha256
    return m
