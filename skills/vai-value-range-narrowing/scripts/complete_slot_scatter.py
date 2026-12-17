# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Prove a complete scalar-selected slot overwrite and preserve its index ABI."""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
from apply_rewrite_plan import captured_values
from onnx import TensorProto as T
from onnx import helper, numpy_helper

SIGNED = {T.INT32, T.INT64}
COPIES = {"Identity", "Reshape", "Expand", "Tile", "Squeeze", "Unsqueeze"}


def _producer(g: Any, value: str, kind: str | None = None) -> tuple[int, Any] | None:
    index = g.producer.get(value)
    if index is None:
        return None
    n = g.nodes[index]
    if (
        n.domain not in ("", "ai.onnx")
        or len(n.output) != 1
        or (kind is not None and n.op_type != kind)
    ):
        return None
    return index, n


def _shape(g: Any, value: str) -> tuple[int, ...] | None:
    shape = g.shapes.get(value)
    if shape is None or any(
        (not isinstance(d, int) or isinstance(d, bool)) or d <= 0 for d in shape
    ):
        return None
    return tuple(shape)


def _literal(g: Any, value: str, expected: Any, dtype: int | None = None) -> bool:
    a = g.constants.get(value)
    return (
        a is not None
        and (dtype is None or g.types.get(value) == dtype)
        and a.shape == np.asarray(expected).shape
        and np.array_equal(a, np.asarray(expected))
    )


def _scalar_source(g: Any, value: str) -> dict[str, Any] | None:
    views = []
    for _ in range(9):
        shape = _shape(g, value)
        kind = g.types.get(value)
        if shape is None or kind not in SIGNED:
            return None
        found = _producer(g, value)
        if found is not None and found[1].op_type in COPIES:
            index, n = found
            if (
                not n.input
                or any(v not in g.constants for v in n.input[1:])
                or g.types.get(n.input[0]) != kind
            ):
                return None
            views.append(g.identity(index))
            value = n.input[0]
            continue
        if math.prod(shape) != 1:
            return None
        known = g.scalar(value)
        if known is not None and (
            (not isinstance(known, int) or isinstance(known, bool))
            or not -64 <= known < 64
        ):
            return None
        return {"value": value, "dtype": kind, "shape": list(shape), "views": views}
    return None


def _grid(
    g: Any, value: str, rows: int, cols: int, *, first: int, count: int
) -> dict[str, Any] | None:
    a = g.constants.get(value)
    if (
        a is None
        or g.types.get(value) not in SIGNED
        or a.shape != (1, rows, cols, count)
    ):
        return None
    expected = []
    for row in range(rows):
        for col in range(cols):
            for field in range(first, first + count):
                expected.append(0 if field == 0 else row if field == 2 else col)
    if not np.array_equal(a.reshape(-1), np.asarray(expected)):
        return None
    return {
        "value": value,
        "shape": list(a.shape),
        "dtype": g.types[value],
        "sha256": hashlib.sha256(a.tobytes()).hexdigest(),
        "first_field": first,
        "components": count,
    }


def propose(g: Any, assume_defined: bool) -> list[dict[str, Any]]:
    """Use this consumer's legal-slot obligation, never a raw input range fact."""
    if not assume_defined or g.opsets.get("", 0) < 13:
        return []
    result = []
    for index, n in enumerate(g.nodes):
        if (
            n.domain not in ("", "ai.onnx")
            or n.op_type != "ScatterND"
            or len(n.input) != 3
            or len(n.output) != 1
            or g.attrs(n).get("reduction", b"none") not in ("none", b"none")
        ):
            continue
        data, indices, updates = n.input
        shape = _shape(g, data)
        if (
            shape is None
            or len(shape) != 4
            or shape[:2] != (1, 64)
            or math.prod(shape[2:]) != 24
            or g.types.get(data) != T.FLOAT
            or g.types.get(updates) != T.FLOAT
            or _shape(g, updates) != (1, *shape[2:])
            or _shape(g, indices) != (1, *shape[2:], 4)
            or g.types.get(indices) != T.INT64
            or _shape(g, n.output[0]) != shape
            or g.types.get(n.output[0]) != T.FLOAT
        ):
            continue
        found = _producer(g, indices)
        adapter = None
        if found is not None and found[1].op_type == "Cast":
            ci, cast = found
            if (
                len(cast.input) != 1
                or g.types.get(cast.input[0]) != T.INT32
                or g.attrs(cast).get("to") != T.INT64
                or _shape(g, cast.input[0]) != _shape(g, indices)
            ):
                continue
            adapter = g.identity(ci)
            found = _producer(g, cast.input[0])
        if found is None:
            continue
        concat_index, concat = found
        if (
            concat.op_type != "Concat"
            or len(concat.input) not in (3, 4)
            or g.attrs(concat).get("axis") not in (-1, 3)
            or g.types.get(concat.output[0]) not in SIGNED
        ):
            continue
        rows, cols = shape[2:]
        fields = [_grid(g, concat.input[0], rows, cols, first=0, count=1)]
        if len(concat.input) == 4:
            fields.extend(
                [
                    _grid(g, concat.input[2], rows, cols, first=2, count=1),
                    _grid(g, concat.input[3], rows, cols, first=3, count=1),
                ]
            )
        else:
            fields.append(_grid(g, concat.input[2], rows, cols, first=2, count=2))
        if (
            any(p is None for p in fields)
            or any(
                g.types.get(v) != g.types.get(concat.output[0]) for v in concat.input
            )
            or _shape(g, concat.input[1]) != (1, rows, cols, 1)
        ):
            continue
        slot = _scalar_source(g, concat.input[1])
        if slot is None:
            continue
        dead = (
            [concat_index]
            + [v["index"] for v in slot["views"]]
            + ([adapter["index"]] if adapter is not None else [])
        )
        result.append(
            {
                "operation": "complete_slot_scatter",
                "node": g.identity(index),
                "data": data,
                "updates": updates,
                "shape": list(shape),
                "index_concat": g.identity(concat_index),
                "index_extension": adapter,
                "constant_fields": fields,
                "slot": slot,
                "candidate_dead_nodes": sorted(dead),
                "source_defined_behavior_required": True,
                "consumer_legal_index_obligation": {
                    "field": 1,
                    "logical_extent": 64,
                    "range": [-64, 63],
                    "scope": "This ScatterND execution only; no raw/shared input range fact or accepted numeric input contract",
                },
                "geometry": {
                    "logical_height": 64,
                    "logical_width": 24,
                    "physical_height": 128,
                    "physical_width": 32,
                    "updates_height": 2,
                    "dummy_row": 64,
                },
                "native_mapping_obligations": [
                    {
                        "kind": "padded_complete_slot_row_scatter",
                        "source_payload": "FLOAT, unchanged",
                        "physical_payload": "Target compiler-selected floating storage; no payload precision change in this rewrite",
                        "index_transport": "UINT16[2,1] with exact INT64 schema extension; existing backend lowers the unsigned transport",
                        "index_projection_exact_in": ["float32", "float16", "bfloat16"],
                        "logical_normalization_extent": 64,
                        "physical_shape": [128, 32],
                        "dummy_row": 64,
                        "selected_target_storage": None,
                        "coverage_certified": False,
                        "requirement": "Qualify float input conversion, normalization, Pad/Slice/reshape placement, unsigned schema-adapter folding and ScatterND2D geometry on the selected target.",
                    }
                ],
                "proof": "The ordered constant batch/row/column fields enumerate every position in one scalar-selected slot exactly once. Normalize valid negative slots against logical64, update one padded row and a disjoint discarded dummy row, crop to the original shape. Preserve all other source users.",
            }
        )
    return result


def emit(
    g: Any, spec: dict[str, Any], model: Any, nodes: list[Any], fresh: Any
) -> None:
    expected = next((r for r in propose(g, True) if r["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("Complete-slot scatter proof or source changed")

    def const(value: Any, dtype: Any) -> str:
        name = str(fresh())
        model.graph.initializer.append(
            numpy_helper.from_array(np.asarray(value, dtype=dtype), name)
        )
        return name

    def op(kind: str, inputs: list[str], **attrs: Any) -> str:
        out = str(fresh())
        nodes.append(helper.make_node(kind, inputs, [out], name=str(fresh()), **attrs))
        return out

    def reshape(value: str, shape: list[int]) -> str:
        return op("Reshape", [value, const(shape, np.int64)])

    projected = reshape(op("Cast", [spec["slot"]["value"]], to=T.FLOAT), [1])
    negative = op("Less", [projected, const(0, np.float32)])
    mask = op("Cast", [negative], to=T.FLOAT)
    offset = op("Mul", [mask, const(64, np.float32)])
    normalized = op("Add", [projected, offset])
    real = op("Cast", [normalized], to=T.UINT16)
    # A nontrivial reshape keeps the schema extension off the Concat's operands.
    vector = op("Concat", [real, const([64], np.uint16)], axis=0)
    transport = reshape(vector, [2, 1])
    indices = op("Cast", [transport], to=T.INT64)
    data = reshape(spec["data"], [64, 24])
    data = op(
        "Pad",
        [data, const([0, 0, 64, 8], np.int64), const(0, np.float32)],
        mode="constant",
    )
    updates = reshape(spec["updates"], [1, 24])
    updates = op(
        "Pad",
        [updates, const([0, 0, 1, 8], np.int64), const(0, np.float32)],
        mode="constant",
    )
    scattered = op("ScatterND", [data, indices, updates])
    cropped = op(
        "Slice",
        [
            scattered,
            const([0, 0], np.int64),
            const([64, 24], np.int64),
            const([0, 1], np.int64),
            const([1, 1], np.int64),
        ],
    )
    last = helper.make_node(
        "Reshape",
        [cropped, const(spec["shape"], np.int64)],
        list(g.nodes[spec["node"]["index"]].output),
        name=g.nodes[spec["node"]["index"]].name,
    )
    nodes.append(last)


def preserved_schema_indices(g: Any) -> dict[int, dict[str, Any]]:
    """Preserve only exact unsigned schema extensions of this padded row form.

    This changes no values or range facts. Generic int32 adapters would obscure
    the unsigned transport already present in the source graph. Recompute this
    structural predicate independently when applying a plan.
    """
    result = {}
    for index, n in enumerate(g.nodes):
        if (
            n.domain not in ("", "ai.onnx")
            or n.op_type != "ScatterND"
            or len(n.input) != 3
            or len(n.output) != 1
            or g.attrs(n).get("reduction", b"none") not in ("none", b"none")
            or _shape(g, n.input[0]) != (128, 32)
            or _shape(g, n.input[2]) != (2, 32)
            or _shape(g, n.output[0]) != (128, 32)
            or any(
                g.types.get(v) != T.FLOAT for v in [n.input[0], n.input[2], n.output[0]]
            )
        ):
            continue
        adapter = _producer(g, n.input[1], "Cast")
        if adapter is None:
            continue
        ai, cast = adapter
        if (
            len(cast.input) != 1
            or g.attrs(cast).get("to") != T.INT64
            or g.types.get(cast.output[0]) != T.INT64
            or g.types.get(cast.input[0]) != T.UINT16
            or _shape(g, cast.output[0]) != (2, 1)
            or _shape(g, cast.input[0]) != (2, 1)
            or cast.output[0] in g.outputs
        ):
            continue
        if any(cast.output[0] in captured_values(q) for q in g.nodes):
            continue
        users = [q for q in g.nodes if cast.output[0] in q.input]
        if len(users) != 1 or users[0] != n:
            continue
        view = _producer(g, cast.input[0], "Reshape")
        if (
            view is None
            or len(view[1].input) != 2
            or not _literal(g, view[1].input[1], [2, 1], T.INT64)
        ):
            continue
        joined = _producer(g, view[1].input[0], "Concat")
        if (
            joined is None
            or len(joined[1].input) != 2
            or g.attrs(joined[1]).get("axis") != 0
            or _shape(g, joined[1].output[0]) != (2,)
            or g.types.get(joined[1].output[0]) != T.UINT16
            or not _literal(g, joined[1].input[1], [64], T.UINT16)
        ):
            continue
        real = _producer(g, joined[1].input[0], "Cast")
        if (
            real is None
            or len(real[1].input) != 1
            or g.attrs(real[1]).get("to") != T.UINT16
            or g.types.get(real[1].input[0]) != T.FLOAT
            or _shape(g, real[1].output[0]) != (1,)
        ):
            continue
        reason = {
            "action": "preserve_native_unsigned_schema_index",
            "schema_extension": g.identity(ai),
            "consumer": g.identity(index),
            "source_type": "uint16",
            "schema_type": "int64",
            "shape": [2, 1],
            "physical_data_shape": [128, 32],
            "proof": "Exact unsigned widening retains an existing two-row ScatterND index transport; preserving it changes no semantics or source facts. Native coverage remains unqualified.",
        }
        result[ai] = reason
        result[index] = reason
    return result
