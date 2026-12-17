# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Clone bounded coordinate observations without constraining raw producers."""
from __future__ import annotations

import copy
from typing import Any

import numpy as np
from onnx import TensorProto as T
from onnx import helper, numpy_helper

FLOATS = {T.FLOAT16, T.FLOAT, T.DOUBLE}
VIEWS = {"Identity", "Reshape", "Transpose", "Flatten", "Squeeze", "Unsqueeze"}
I32_MIN, I32_MAX = -(2**31), 2**31 - 1


def _integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _uniform(g: Any, value: str) -> int | None:
    a = g.constants.get(value)
    if a is None or a.size == 0 or g.types.get(value) != T.INT64:
        return None
    first = a.reshape(-1)[0].item()
    return int(first) if _integer(first) and np.all(a == first) else None


def _node(g: Any, value: str) -> tuple[int, Any] | None:
    index = g.producer.get(value)
    if index is None:
        return None
    n = g.nodes[index]
    if n.domain not in ("", "ai.onnx") or len(n.output) != 1:
        return None
    return index, n


def _static(g: Any, value: str) -> bool:
    shape = g.shapes.get(value)
    return shape is not None and all(_integer(d) and d > 0 for d in shape)


def _projection(g: Any, value: str, depth: int = 0) -> dict[str, Any] | None:
    found = _node(g, value)
    if found is None or depth > 32 or g.types.get(value) != T.INT64:
        return None
    index, n = found
    if not _static(g, value):
        return None
    if n.op_type == "Cast" and len(n.input) == 1:
        source = n.input[0]
        if (
            g.types.get(source) in FLOATS
            and g.attrs(n).get("to") == T.INT64
            and g.shapes.get(source) == g.shapes.get(value)
        ):
            return {
                "kind": "source",
                "value": source,
                "dtype": g.types[source],
                "node": index,
            }
        return None
    if n.op_type in VIEWS and n.input:
        if any(v not in g.constants for v in n.input[1:]):
            return None
    elif n.op_type == "Gather" and len(n.input) == 2:
        shape = g.shapes.get(n.input[0])
        column = g.scalar(n.input[1])
        if (
            not shape
            or not _static(g, n.input[0])
            or len(shape) != 2
            or g.attrs(n).get("axis", 0) not in (1, -1)
            or g.shapes.get(n.input[1]) != ()
            or not _integer(column)
            or not -shape[1] <= column < shape[1]
        ):
            return None
    else:
        return None
    inner = _projection(g, n.input[0], depth + 1)
    if inner is None:
        return None
    return {"kind": "view", "node": index, "input": inner, "dtype": inner["dtype"]}


def _exact_endpoint(value: int, dtype: int) -> bool:
    with np.errstate(over="ignore", invalid="ignore"):
        converted = np.asarray(
            value, dtype=helper.tensor_dtype_to_np_dtype(dtype)
        ).item()
    return bool(np.isfinite(converted) and converted == value)


def _storage_obligation(projections: dict[str, Any]) -> dict[str, Any]:
    endpoints = sorted({x for p in projections.values() for x in p["clip"]})
    # bf16 has eight significant binary digits, including its leading bit.
    bf16 = all(
        x == 0 or abs(x) % (1 << max(0, abs(x).bit_length() - 8)) == 0
        for x in endpoints
    )
    return {
        "kind": "private_clip_endpoint_storage_precision",
        "endpoints": endpoints,
        "source_precision_proven": True,
        "exact_in": {
            "bfloat16": bf16,
            "float16": all(_exact_endpoint(x, T.FLOAT16) for x in endpoints),
            "float32": all(_exact_endpoint(x, T.FLOAT) for x in endpoints),
        },
        "selected_target_storage": None,
        "coverage_certified": False,
        "requirement": "Native mapping must preserve every private Clip endpoint exactly in the selected physical floating type. The source ONNX proof does not certify compiler floating conversion policy.",
    }


def propose(g: Any, assume_defined: bool) -> list[dict[str, Any]]:
    """Prove a private Where observation using complete integer coordinate guards."""
    if not assume_defined or g.opsets.get("", 0) < 13:
        return []
    result = []
    for index, where in enumerate(g.nodes):
        if (
            where.domain not in ("", "ai.onnx")
            or where.op_type != "Where"
            or len(where.input) != 3
            or len(where.output) != 1
            or g.types.get(where.output[0]) != T.INT64
        ):
            continue
        shape = g.shapes.get(where.output[0])
        sentinel = _uniform(g, where.input[2])
        if (
            not _static(g, where.output[0])
            or sentinel is None
            or not I32_MIN <= sentinel <= I32_MAX
            or g.shapes.get(where.input[0]) != shape
            or g.shapes.get(where.input[1]) != shape
        ):
            continue
        guards: dict[str, list[dict[str, Any]]] = {}
        owned: set[int] = set()
        visited: set[str] = set()
        pending = [where.input[0]]
        valid = True
        while pending:
            value = pending.pop()
            if value in visited:
                continue
            visited.add(value)
            found = _node(g, value)
            if (
                found is None
                or len(visited) > 128
                or g.types.get(value) != T.BOOL
                or g.shapes.get(value) != shape
            ):
                valid = False
                break
            gi, n = found
            owned.add(gi)
            if n.op_type == "And" and len(n.input) == 2:
                pending.extend(n.input)
                continue
            if (
                n.op_type not in {"Less", "LessOrEqual", "Greater", "GreaterOrEqual"}
                or len(n.input) != 2
            ):
                valid = False
                break
            lhs, rhs = n.input
            bound = _uniform(g, rhs)
            op = n.op_type
            if bound is None:
                lhs, rhs = rhs, lhs
                bound = _uniform(g, rhs)
                op = {
                    "Less": "Greater",
                    "LessOrEqual": "GreaterOrEqual",
                    "Greater": "Less",
                    "GreaterOrEqual": "LessOrEqual",
                }[op]
            if (
                bound is None
                or g.types.get(lhs) != T.INT64
                or g.shapes.get(lhs) != shape
            ):
                valid = False
                break
            guards.setdefault(lhs, []).append(
                {"node": gi, "op": op, "bound": bound, "constant": rhs}
            )
        if not valid or not guards or len(guards) > 8:
            continue
        projections: dict[str, Any] = {}
        for value, comparisons in guards.items():
            lower = [
                c["bound"] + (c["op"] == "Greater")
                for c in comparisons
                if c["op"] in {"Greater", "GreaterOrEqual"}
            ]
            upper = [
                c["bound"] - (c["op"] == "Less")
                for c in comparisons
                if c["op"] in {"Less", "LessOrEqual"}
            ]
            tree = _projection(g, value)
            if not lower or not upper or tree is None:
                valid = False
                break
            lo, hi = max(lower), min(upper)
            if (
                lo > hi
                or lo - 1 < I32_MIN
                or hi + 1 > I32_MAX
                or not all(I32_MIN <= c["bound"] <= I32_MAX for c in comparisons)
                or not all(_exact_endpoint(x, tree["dtype"]) for x in [lo - 1, hi + 1])
            ):
                valid = False
                break
            projections[value] = {
                "tree": tree,
                "bounds": [lo, hi],
                "clip": [lo - 1, hi + 1],
            }
            cursor = tree
            while True:
                owned.add(cursor["node"])
                if cursor["kind"] == "source":
                    break
                cursor = cursor["input"]
        if not valid:
            continue
        expressions: dict[str, Any] = {}
        active: set[str] = set()
        order: list[str] = []

        def expression(value: str, depth: int = 0) -> list[int] | None:
            if value in expressions:
                return [int(x) for x in expressions[value]["range"]]
            if (
                value in active
                or depth > 32
                or len(expressions) > 128
                or g.types.get(value) != T.INT64
            ):
                return None
            active.add(value)
            constant = _uniform(g, value)
            info: dict[str, Any]
            if constant is not None:
                info = {
                    "kind": "constant",
                    "value": constant,
                    "range": [constant, constant],
                }
            elif value in projections:
                info = {"kind": "coordinate", "range": projections[value]["clip"]}
            else:
                found = _node(g, value)
                if found is None:
                    return None
                ei, n = found
                if (
                    n.op_type not in {"Add", "Sub", "Mul"}
                    or len(n.input) != 2
                    or g.shapes.get(value) != shape
                    or (
                        n.op_type == "Mul"
                        and all(_uniform(g, v) is None for v in n.input)
                    )
                ):
                    return None
                a, b = (expression(v, depth + 1) for v in n.input)
                if a is None or b is None:
                    return None
                values = [
                    x + y
                    if n.op_type == "Add"
                    else x - y
                    if n.op_type == "Sub"
                    else x * y
                    for x in a
                    for y in b
                ]
                info = {
                    "kind": "binary",
                    "op": n.op_type,
                    "inputs": list(n.input),
                    "range": [min(values), max(values)],
                }
                owned.add(ei)
            if not I32_MIN <= info["range"][0] <= info["range"][1] <= I32_MAX:
                return None
            expressions[value] = info
            order.append(value)
            active.remove(value)
            return [int(x) for x in info["range"]]

        if expression(where.input[1]) is None:
            continue
        result.append(
            {
                "operation": "guarded_coordinate_observation",
                "node": g.identity(index),
                "condition": where.input[0],
                "value": where.input[1],
                "sentinel": sentinel,
                "projections": projections,
                "guards": guards,
                "expressions": expressions,
                "order": order,
                "candidate_dead_nodes": sorted(owned),
                "native_mapping_obligations": [_storage_obligation(projections)],
                "proof": "Complete conjunctive guards bound private coordinate observations; exact one-integer sentinels preserve truncation and rejected rows. Raw/shared/captured values and declared i64 output remain unchanged.",
            }
        )
    return result


def emit(
    g: Any, spec: dict[str, Any], model: Any, nodes: list[Any], fresh: Any
) -> None:
    """Reconstruct the proof before cloning this observation's private computation."""
    expected = next((s for s in propose(g, True) if s["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("Guarded coordinate proof or source changed")

    def const(value: int, dtype: int) -> str:
        name = str(fresh())
        model.graph.initializer.append(
            numpy_helper.from_array(
                np.asarray(value, dtype=helper.tensor_dtype_to_np_dtype(dtype)), name
            )
        )
        return name

    def op(kind: str, inputs: list[str], **attrs: Any) -> str:
        value = str(fresh())
        nodes.append(
            helper.make_node(kind, inputs, [value], name=str(fresh()), **attrs)
        )
        return value

    def project(tree: dict[str, Any]) -> str:
        if tree["kind"] == "source":
            return str(tree["value"])
        clone = copy.deepcopy(g.nodes[tree["node"]])
        clone.input[0] = project(tree["input"])
        clone.name, clone.output[0] = str(fresh()), str(fresh())
        nodes.append(clone)
        return str(clone.output[0])

    mapping = {}
    condition = None
    for value, projection in spec["projections"].items():
        dtype = projection["tree"]["dtype"]
        low, high = projection["clip"]
        clipped = op(
            "Clip", [project(projection["tree"]), const(low, dtype), const(high, dtype)]
        )
        coordinate = op("Cast", [clipped], to=T.INT32)
        mapping[value] = coordinate
        # Only the complete conjunction is observed. Intersected bounds retain
        # its truth value even when individual shared comparisons would differ.
        lo, hi = projection["bounds"]
        inside = op(
            "And",
            [
                op("GreaterOrEqual", [coordinate, const(lo, T.INT32)]),
                op("LessOrEqual", [coordinate, const(hi, T.INT32)]),
            ],
        )
        condition = inside if condition is None else op("And", [condition, inside])
    for value in spec["order"]:
        expr = spec["expressions"][value]
        if expr["kind"] == "constant":
            mapping[value] = const(expr["value"], T.INT32)
        elif expr["kind"] == "binary":
            mapping[value] = op(expr["op"], [mapping[v] for v in expr["inputs"]])
    assert condition is not None
    observed = op(
        "Where", [condition, mapping[spec["value"]], const(spec["sentinel"], T.INT32)]
    )
    original = g.nodes[spec["node"]["index"]]
    nodes.append(
        helper.make_node(
            "Cast", [observed], list(original.output), name=original.name, to=T.INT64
        )
    )
