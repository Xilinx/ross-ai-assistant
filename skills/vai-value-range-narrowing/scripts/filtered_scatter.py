# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Prove guarded row compaction unnecessary for a private additive scatter.

Rejected rows are sent to an extra, cropped destination. Private clipped
coordinates make every intermediate representable without constraining inputs.
"""
from __future__ import annotations

import copy
import hashlib
import math
from pathlib import Path
from typing import Any, TypeGuard

import numpy as np
from apply_rewrite_plan import captured_values
from onnx import TensorProto as T
from onnx import helper, numpy_helper

FLOATS = {T.FLOAT16, T.FLOAT, T.DOUBLE}
I32_MIN, I32_MAX = -(2**31), 2**31 - 1
VIEWS = {"Identity", "Reshape", "Transpose", "Flatten", "Squeeze", "Unsqueeze"}


def _is_integer(value: object) -> TypeGuard[int]:
    """Boolean truth values must not become integer shape or endpoint proofs."""
    return isinstance(value, int) and not isinstance(value, bool)


def _producer(g: Any, value: str, kind: str) -> tuple[int, Any] | None:
    idx = g.producer.get(value)
    if idx is None:
        return None
    node = g.nodes[idx]
    if node.domain not in ("", "ai.onnx") or node.op_type != kind:
        return None
    if len(node.output) != 1:
        return None
    return idx, node


def _zero(g: Any, value: str) -> dict[str, Any] | None:
    """Prove positive-zero bits, streaming only a bounded external seed."""
    a = g.constants.get(value)
    if a is not None:
        if a.dtype.kind not in "iuf" or np.any(a != 0):
            return None
        if a.dtype.kind == "f" and np.any(np.signbit(a)):
            return None
        return {"kind": "inline_positive_zero"}
    tensor = next((t for t in g.model.graph.initializer if t.name == value), None)
    if tensor is None or tensor.data_location != T.EXTERNAL or not g.external_base:
        return None
    if tensor.data_type not in {T.INT64, T.FLOAT16, T.FLOAT, T.DOUBLE}:
        return None
    size = (
        math.prod(tensor.dims)
        * np.dtype(helper.tensor_dtype_to_np_dtype(tensor.data_type)).itemsize
    )
    if not 0 < size <= 64 * 1024**2:
        return None
    ext = {x.key: x.value for x in tensor.external_data}
    loc = ext.get("location", "")
    if not loc or Path(loc).is_absolute() or ".." in Path(loc).parts:
        return None
    base = Path(g.external_base).resolve()
    path = (base / loc).resolve()
    offset = int(ext.get("offset", 0))
    if not path.is_relative_to(base) or not path.is_file() or offset < 0:
        return None
    if int(ext.get("length", size)) < size or path.stat().st_size < offset + size:
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        stream.seek(offset)
        left = size
        while left:
            chunk = stream.read(min(left, 65536))
            if not chunk or any(chunk):
                return None
            digest.update(chunk)
            left -= len(chunk)
    return {
        "kind": "external_positive_zero",
        "tensor": value,
        "location": loc,
        "offset": offset,
        "length": size,
        "sha256": digest.hexdigest(),
    }


def _projection(
    g: Any, value: str, seen: frozenset[str] = frozenset()
) -> dict[str, Any] | None:
    if value in seen or len(seen) > 32:
        return None
    idx = g.producer.get(value)
    if idx is None:
        return None
    node = g.nodes[idx]
    if node.domain not in ("", "ai.onnx") or len(node.output) != 1:
        return None
    seen = seen | {value}
    if node.op_type == "Cast":
        source = node.input[0]
        if g.types.get(value) not in {T.INT32, T.INT64}:
            return None
        if g.types.get(source) in FLOATS:
            source_shape = g.shapes.get(source)
            if not source_shape or any(
                not _is_integer(d) or d <= 0 for d in source_shape
            ):
                return None
            return {"kind": "float_source", "value": source, "dtype": g.types[source]}
        if g.types.get(source) == T.INT32 and g.types.get(value) == T.INT64:
            return _projection(g, source, seen)
    if node.op_type in VIEWS and all(v in g.constants for v in node.input[1:]):
        inner = _projection(g, node.input[0], seen)
        if inner is not None:
            return {
                "kind": "view",
                "node": idx,
                "input": inner,
                "dtype": inner["dtype"],
            }
    return None


def _bounds(op: str, a: list[int], b: list[int]) -> list[int] | None:
    pairs = [(x, y) for x in a for y in b]
    values = [
        x + y if op == "Add" else x - y if op == "Sub" else x * y for x, y in pairs
    ]
    lo, hi = min(values), max(values)
    return [lo, hi] if I32_MIN <= lo <= hi <= I32_MAX else None


def propose(g: Any, assume_defined: bool) -> list[dict[str, Any]]:
    if not assume_defined or g.opsets.get("", 0) < 16:
        return []
    result = []
    for idx, scatter in enumerate(g.nodes):
        if (
            scatter.domain not in ("", "ai.onnx")
            or scatter.op_type != "ScatterElements"
        ):
            continue
        if len(scatter.input) != 3 or len(scatter.output) != 1:
            continue
        mode = g.attrs(scatter).get("reduction", b"none")
        shape = g.shapes.get(scatter.input[0])
        if (
            mode not in ("add", b"add")
            or not shape
            or len(shape) != 2
            or any(not _is_integer(x) or x <= 0 for x in shape)
            or g.attrs(scatter).get("axis", 0) not in (0, -2)
            or g.types.get(scatter.input[0]) not in FLOATS
        ):
            continue
        height, channels = shape
        if height >= I32_MAX:
            continue
        update = _producer(g, scatter.input[2], "GatherND")
        expand = _producer(g, scatter.input[1], "Expand")
        if (
            update is None
            or expand is None
            or g.attrs(update[1]).get("batch_dims", 0) != 0
        ):
            continue
        un = _producer(g, expand[1].input[0], "Unsqueeze")
        if un is None or list(g.constants.get(un[1].input[1], [])) != [1]:
            continue
        if list(g.constants.get(expand[1].input[1], [])) != [1, channels]:
            continue
        trans = _producer(g, update[1].input[1], "Transpose")
        if trans is None or g.attrs(trans[1]).get("perm") != [1, 0]:
            continue
        nz = _producer(g, trans[1].input[0], "NonZero")
        if nz is None:
            continue
        mask_shape = g.shapes.get(nz[1].input[0])
        payload = update[1].input[0]
        payload_shape = g.shapes.get(payload)
        if (
            not payload_shape
            or len(payload_shape) != 2
            or not _is_integer(payload_shape[0])
            or not 0 < payload_shape[0] <= I32_MAX
            or payload_shape[1] != channels
            or mask_shape != (payload_shape[0],)
            or g.types.get(payload) != g.types.get(scatter.input[0])
        ):
            continue
        count = payload_shape[0]
        selected = []
        for user, _ in g.uses.get(trans[1].output[0], []):
            other = g.nodes[user]
            if user != update[0]:
                selected.append((user, other))
        if (
            len(selected) != 1
            or selected[0][1].op_type != "GatherND"
            or selected[0][1].domain not in ("", "ai.onnx")
            or g.attrs(selected[0][1]).get("batch_dims", 0) != 0
            or selected[0][1].input[1] != trans[1].output[0]
        ):
            continue
        coordinate = selected[0]
        concat = _producer(g, coordinate[1].input[0], "Concat")
        if (
            concat is None
            or len(concat[1].input) != 2
            or g.attrs(concat[1]).get("axis") not in (1, -1)
            or g.shapes.get(concat[1].input[0]) != (count, 3)
            or g.shapes.get(concat[1].input[1]) != (count, 1)
            or g.types.get(concat[1].output[0]) != T.INT64
        ):
            continue
        projection = _projection(g, concat[1].input[0])
        if projection is None:
            continue
        matrix = concat[1].output[0]
        upper = [I32_MAX] * 3
        nonnegative = [False] * 3
        guard_seen: set[str] = set()

        def column(value: str, source: str) -> int | None:
            found = _producer(g, value, "Gather")
            if found is None or found[1].input[0] != source:
                return None
            if g.attrs(found[1]).get("axis", 0) not in (1, -1):
                return None
            lane = g.scalar(found[1].input[1])
            if (
                g.shapes.get(found[1].input[1]) != ()
                or not _is_integer(lane)
                or not 0 <= lane < 4
            ):
                return None
            return lane

        def guards(value: str) -> bool:
            if value in guard_seen:
                return True
            if len(guard_seen) > 64 or g.types.get(value) != T.BOOL:
                return False
            guard_seen.add(value)
            and_node = _producer(g, value, "And")
            if and_node is not None:
                return all(guards(v) for v in and_node[1].input)
            pi = g.producer.get(value)
            if pi is None:
                return False
            node = g.nodes[pi]
            if node.domain not in ("", "ai.onnx") or node.op_type not in {
                "Less",
                "GreaterOrEqual",
            }:
                return False
            lane = column(node.input[0], matrix)
            limit = g.scalar(node.input[1])
            if lane is None or lane >= 3 or not _is_integer(limit):
                return False
            if node.op_type == "GreaterOrEqual" and limit == 0:
                nonnegative[lane] = True
            elif node.op_type == "Less" and 0 < limit < I32_MAX:
                upper[lane] = min(upper[lane], limit)
            else:
                return False
            return True

        if (
            not guards(nz[1].input[0])
            or not all(nonnegative)
            or any(u == I32_MAX for u in upper)
        ):
            continue
        dtype = helper.tensor_dtype_to_np_dtype(projection["dtype"])
        if any(float(np.asarray(u, dtype=dtype)) != u for u in upper):
            continue
        expressions: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        owned = {idx, update[0], expand[0], un[0], trans[0], nz[0], coordinate[0]}
        active: set[str] = set()

        def linear(value: str) -> bool:
            if value in expressions:
                return True
            if value in active or len(active) > 32 or g.types.get(value) != T.INT64:
                return False
            active.add(value)
            lane = column(value, coordinate[1].output[0])
            constant = g.scalar(value)
            if lane is not None:
                full = [0, 0] if lane == 3 else [-1, upper[lane]]
                valid = [0, 0] if lane == 3 else [0, upper[lane] - 1]
                expr = {"kind": "column", "column": lane, "full": full, "valid": valid}
            elif (
                _is_integer(constant)
                and I32_MIN <= constant <= I32_MAX
                and len(g.shapes.get(value, (None, None))) <= 1
            ):
                expr = {
                    "kind": "constant",
                    "value": constant,
                    "full": [constant, constant],
                    "valid": [constant, constant],
                }
            else:
                pi = g.producer.get(value)
                if pi is None:
                    return False
                node = g.nodes[pi]
                if (
                    node.domain not in ("", "ai.onnx")
                    or node.op_type not in {"Add", "Sub", "Mul"}
                    or len(node.input) != 2
                    or not all(linear(v) for v in node.input)
                ):
                    return False
                lhs, rhs = (expressions[v] for v in node.input)
                full_result = _bounds(node.op_type, lhs["full"], rhs["full"])
                valid_result = _bounds(node.op_type, lhs["valid"], rhs["valid"])
                if full_result is None or valid_result is None:
                    return False
                expr = {
                    "kind": "binary",
                    "op": node.op_type,
                    "inputs": list(node.input),
                    "full": full_result,
                    "valid": valid_result,
                }
            expressions[value] = expr
            order.append(value)
            if expr["kind"] != "constant":
                owned.add(g.producer[value])
            active.remove(value)
            return True

        row = un[1].input[0]
        if (
            not linear(row)
            or expressions[row]["valid"][0] < 0
            or expressions[row]["valid"][1] >= height
        ):
            continue
        escapes = set(g.outputs) | {
            v
            for j, node in enumerate(g.nodes)
            if j not in owned
            for v in captured_values(node)
        }
        if any(
            v in escapes or any(user not in owned for user, _ in g.uses.get(v, []))
            for j in owned
            if j != idx
            for v in g.nodes[j].output
        ):
            continue
        seed_proof, tail_proof = _zero(g, scatter.input[0]), _zero(
            g, concat[1].input[1]
        )
        if seed_proof is None or tail_proof is None:
            continue
        # These old guards and integer projections may become dead. Treat
        # them only as candidates: shared outputs and nested captures remain.
        auxiliary: set[int] = set()
        pending = [nz[1].input[0], matrix]
        pure = VIEWS | {
            "Cast",
            "Concat",
            "Gather",
            "And",
            "Less",
            "GreaterOrEqual",
            "Constant",
        }
        while pending:
            value = pending.pop()
            pi = g.producer.get(value)
            if (
                pi is None
                or pi in auxiliary
                or g.types.get(value) not in {T.INT64, T.INT32, T.BOOL}
            ):
                continue
            node = g.nodes[pi]
            if node.domain not in ("", "ai.onnx") or node.op_type not in pure:
                continue
            auxiliary.add(pi)
            pending.extend(node.input)
        result.append(
            {
                "node": g.identity(idx),
                "operation": "filtered_additive_scatter",
                "count": count,
                "channels": channels,
                "height": height,
                "payload": payload,
                "projection": projection,
                "upper": upper,
                "row": row,
                "expressions": expressions,
                "order": order,
                "candidate_dead_nodes": sorted((owned | auxiliary) - {idx}),
                "seed_proof": seed_proof,
                "tail_proof": tail_proof,
                "requires_contract": "defined_integer_behavior",
                "proof": "Ordered surviving rows retain their original destinations and updates. Rejected rows use one cropped row. Integer endpoint clamps preserve guard truth and accepted coordinate casts; full private arithmetic and every accepted row fit int32.",
            }
        )
    return result


def emit(
    g: Any, spec: dict[str, Any], model: Any, nodes: list[Any], fresh: Any
) -> None:
    """Recheck the source-derived proof and emit only standard ONNX operations."""
    expected = next((s for s in propose(g, True) if s["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("Filtered scatter proof or source seed changed")

    def const(value: Any, dtype: int = T.INT64) -> str:
        name = fresh()
        model.graph.initializer.append(
            numpy_helper.from_array(
                np.asarray(value, dtype=helper.tensor_dtype_to_np_dtype(dtype)), name
            )
        )
        return str(name)

    def op(kind: str, inputs: list[str], **attrs: Any) -> str:
        value = str(fresh())
        nodes.append(
            helper.make_node(kind, inputs, [value], name=str(fresh()), **attrs)
        )
        return value

    def project(tree: dict[str, Any]) -> str:
        if tree["kind"] == "float_source":
            return str(tree["value"])
        original = g.nodes[tree["node"]]
        clone = copy.deepcopy(original)
        clone.input[0] = project(tree["input"])
        clone.name = str(fresh())
        clone.output[0] = str(fresh())
        nodes.append(clone)
        return str(clone.output[0])

    matrix = project(spec["projection"])
    columns = []
    valid = None
    fkind = spec["projection"]["dtype"]
    for lane, limit in enumerate(spec["upper"]):
        col = op("Gather", [matrix, const(lane)], axis=1)
        clip = op("Clip", [col, const(-1, fkind), const(limit, fkind)])
        col = op("Cast", [clip], to=T.INT32)
        columns.append(col)
        lower = op("GreaterOrEqual", [col, const(0, T.INT32)])
        higher = op("Less", [col, const(limit, T.INT32)])
        accepted = op("And", [lower, higher])
        valid = accepted if valid is None else op("And", [valid, accepted])
    mapping = {}
    for value in spec["order"]:
        expr = spec["expressions"][value]
        if expr["kind"] == "constant":
            mapping[value] = const(expr["value"], T.INT32)
        elif expr["kind"] == "column":
            mapping[value] = (
                const(0, T.INT32) if expr["column"] == 3 else columns[expr["column"]]
            )
        else:
            mapping[value] = op(expr["op"], [mapping[v] for v in expr["inputs"]])
    assert valid is not None
    row = op("Where", [valid, mapping[spec["row"]], const(spec["height"], T.INT32)])
    rows = op("Reshape", [row, const([spec["count"], 1])])
    indices = op("Expand", [rows, const([spec["count"], spec["channels"]])])
    seed = op(
        "ConstantOfShape",
        [const([spec["height"] + 1, spec["channels"]])],
        value=numpy_helper.from_array(
            np.asarray(
                [0],
                dtype=helper.tensor_dtype_to_np_dtype(
                    g.types[g.nodes[spec["node"]["index"]].input[0]]
                ),
            )
        ),
    )
    canvas = op(
        "ScatterElements", [seed, indices, spec["payload"]], axis=0, reduction="add"
    )
    original = g.nodes[spec["node"]["index"]]
    nodes.append(
        helper.make_node(
            "Slice",
            [canvas, const([0]), const([spec["height"]]), const([0]), const([1])],
            list(original.output),
            name=original.name,
        )
    )
