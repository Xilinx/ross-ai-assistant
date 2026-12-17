# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Private four-class OneHot floating observations; no raw-index range facts."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
from onnx import TensorProto as T
from onnx import helper, numpy_helper

INTS = {T.INT32, T.INT64}


def _node(g: Any, value: str) -> tuple[int, Any] | None:
    i = g.producer.get(value)
    if i is None:
        return None
    n = g.nodes[i]
    return (i, n) if n.domain in ("", "ai.onnx") and len(n.output) == 1 else None


def propose(g: Any) -> list[dict[str, Any]]:
    if g.opsets.get("", 0) < 11:
        return []
    result = []
    for i, n in enumerate(g.nodes):
        if (
            n.domain not in ("", "ai.onnx")
            or n.op_type != "Cast"
            or len(n.input) != 1
            or len(n.output) != 1
            or g.attrs(n).get("to") != T.FLOAT
            or g.types.get(n.output[0]) != T.FLOAT
            or g.shapes.get(n.output[0]) != (1, 1, 4)
        ):
            continue
        found = _node(g, n.input[0])
        adapter = None
        if found is None:
            continue
        hi, hot = found
        if hot.op_type == "Cast":
            if (
                len(hot.input) != 1
                or g.types.get(hot.input[0]) not in INTS
                or g.types.get(hot.output[0]) not in INTS
                or g.attrs(hot).get("to") != g.types.get(hot.output[0])
                or g.shapes.get(hot.input[0]) != (1, 1, 4)
                or g.shapes.get(hot.output[0]) != (1, 1, 4)
            ):
                continue
            adapter = hi
            found = _node(g, hot.input[0])
            if found is None:
                continue
            hi, hot = found
        if (
            hot.op_type != "OneHot"
            or len(hot.input) != 3
            or g.types.get(hot.input[0]) not in INTS
            or g.shapes.get(hot.input[0]) != (1, 1)
            or g.types.get(hot.output[0]) not in INTS
            or g.shapes.get(hot.output[0]) != (1, 1, 4)
            or g.attrs(hot).get("axis", -1) not in (-1, 2)
        ):
            continue
        depth = g.constants.get(hot.input[1])
        values = g.constants.get(hot.input[2])
        if (
            depth is None
            or depth.shape != ()
            or g.types.get(hot.input[1]) not in INTS
            or int(depth.item()) != 4
            or values is None
            or values.shape != (2,)
            or g.types.get(hot.input[2]) != g.types.get(hot.output[0])
            or not np.array_equal(values, np.asarray([0, 1], dtype=values.dtype))
        ):
            continue
        result.append(
            {
                "operation": "observed_four_class_onehot",
                "node": g.identity(i),
                "onehot": g.identity(hi),
                "indices": hot.input[0],
                "indices_type": int(g.types[hot.input[0]]),
                "adapter": g.identity(adapter) if adapter is not None else None,
                "candidate_dead_nodes": [hi]
                + ([adapter] if adapter is not None else []),
                "proof": "Only the private 0/1 floating observation changes. The eight valid integer keys and adjacent integers are exactly represented; monotone rounding cannot map any other integer to a key. Out-of-range OneHot is defined all-off. No raw range assumption.",
                "native_mapping_obligations": [
                    {
                        "kind": "integer_class_equality_projection",
                        "keys": list(range(-4, 4)),
                        "key_neighbors": list(range(-5, 5)),
                        "exact_in": {
                            "float32": True,
                            "float16": True,
                            "bfloat16": True,
                        },
                        "selected_target_storage": None,
                        "coverage_certified": False,
                        "runtime_input_conversion": {
                            "from": T.DataType.Name(g.types[hot.input[0]]),
                            "to": "FLOAT",
                            "exact_numeric_value_required": False,
                            "required_property": "Preserve equality to every integer key−4..3; standard monotone IEEE rounding with these keys and neighbors exact suffices.",
                        },
                        "requirement": "Qualify selected float storage, raw integer runtime conversion, compare broadcast/layout and bool output conversion. ONNX proof does not certify native coverage.",
                    }
                ],
            }
        )
    return result


def emit(
    g: Any, spec: dict[str, Any], model: Any, nodes: list[Any], fresh: Any
) -> None:
    expected = next((r for r in propose(g) if r["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("OneHot observation source or proof changed")

    def const(v: Any, dtype: Any) -> str:
        name = str(fresh())
        model.graph.initializer.append(
            numpy_helper.from_array(np.asarray(v, dtype=dtype), name)
        )
        return name

    def op(kind: str, inputs: list[str], **attrs: Any) -> str:
        out = str(fresh())
        nodes.append(helper.make_node(kind, inputs, [out], name=str(fresh()), **attrs))
        return out

    projected = op("Cast", [spec["indices"]], to=T.FLOAT)
    projected = op("Reshape", [projected, const([1, 1, 1], np.int64)])
    yes = op("Equal", [projected, const(np.arange(4).reshape(1, 1, 4), np.float32)])
    negative = op(
        "Equal", [projected, const(np.arange(-4, 0).reshape(1, 1, 4), np.float32)]
    )
    mask = op("Or", [yes, negative])
    last = copy.deepcopy(g.nodes[spec["node"]["index"]])
    last.input[0] = mask
    nodes.append(last)
