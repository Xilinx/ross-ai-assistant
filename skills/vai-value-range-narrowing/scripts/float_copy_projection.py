# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Commute an existing float32 observation through bounded integer copies."""
from __future__ import annotations

import copy
import hashlib
import math
from typing import Any

import numpy as np
from onnx import TensorProto as T

OPERATION = "float32_copy_observation"
COPY_OPS = {"Expand", "Tile", "Unsqueeze"}
MAX_RANK = 8
MAX_ELEMENTS = 1024 * 1024
MAX_CHAIN = 8


def _digest(node: Any) -> str:
    return hashlib.sha256(node.SerializeToString()).hexdigest()


def _bounded(shape: tuple[int, ...]) -> bool:
    return (
        len(shape) <= MAX_RANK
        and all(d > 0 for d in shape)
        and math.prod(shape) <= MAX_ELEMENTS
    )


def _step(g: Any, node: Any, shape: tuple[int, ...]) -> Any:
    if (
        node.domain not in ("", "ai.onnx")
        or node.op_type not in COPY_OPS
        or len(node.input) != 2
        or len(node.output) != 1
        or not node.output[0]
        or node.attribute
        or node.input[1] in g.inputs
        or g.types.get(node.input[0]) != T.INT64
        or g.types.get(node.output[0]) != T.INT64
    ):
        return None
    control = g.constants.get(node.input[1])
    if (
        control is None
        or control.dtype != np.dtype("int64")
        or control.ndim != 1
        or not 1 <= control.size <= MAX_RANK
    ):
        return None
    values = [int(v) for v in control]
    if node.op_type == "Expand":
        if any(v <= 0 for v in values):
            return None
        rank = max(len(shape), len(values))
        left = (1,) * (rank - len(shape)) + shape
        right = (1,) * (rank - len(values)) + tuple(values)
        if any(a != b and 1 not in (a, b) for a, b in zip(left, right)):
            return None
        result = tuple(max(a, b) for a, b in zip(left, right))
    elif node.op_type == "Tile":
        if len(values) != len(shape) or any(v <= 0 for v in values):
            return None
        result = tuple(a * b for a, b in zip(shape, values))
    else:
        rank = len(shape) + len(values)
        if any(v < -rank or v >= rank for v in values):
            return None
        axes = {v % rank for v in values}
        if len(axes) != len(values):
            return None
        source = iter(shape)
        result = tuple(1 if i in axes else next(source) for i in range(rank))
    if not _bounded(result):
        return None
    return {
        "value": node.input[1],
        "dtype": "int64",
        "shape": list(control.shape),
        "values": values,
        "sha256": hashlib.sha256(control.tobytes()).hexdigest(),
        "output_shape": list(result),
    }


def propose(g: Any, analysis: Any = None) -> list[dict[str, Any]]:
    """Use source interface geometry and immutable controls, never value bounds."""
    version = g.opsets.get("", 0)
    if not 13 <= version <= 23:
        return []
    inputs = {v.name: v for v in g.model.graph.input}
    result = []
    for index, cast in enumerate(g.nodes):
        attrs = g.attrs(cast)
        if (
            cast.domain not in ("", "ai.onnx")
            or cast.op_type != "Cast"
            or len(cast.input) != 1
            or len(cast.output) != 1
            or not cast.output[0]
            or g.types.get(cast.input[0]) != T.INT64
            or g.types.get(cast.output[0]) != T.FLOAT
            or attrs.get("to") != T.FLOAT
            or len(attrs) != len(cast.attribute)
            or set(attrs) - ({"to", "saturate"} if version >= 19 else {"to"})
            or any(a.type != a.INT for a in cast.attribute)
            or attrs.get("saturate", 1) not in (0, 1)
        ):
            continue
        value = cast.input[0]
        chain: list[int] = []
        seen = set()
        while value in g.producer and len(chain) < MAX_CHAIN:
            parent = g.producer[value]
            node = g.nodes[parent]
            if parent in seen or node.op_type not in COPY_OPS or not node.input:
                break
            seen.add(parent)
            chain.append(parent)
            value = node.input[0]
        if not chain or value not in inputs or value in g.producer:
            continue
        if analysis is not None:
            from range_analysis import fits

            if fits(analysis.get(value)):
                continue
        root = inputs[value].type.tensor_type
        if root.elem_type != T.INT64 or not root.HasField("shape"):
            continue
        if any(not d.HasField("dim_value") for d in root.shape.dim):
            continue
        shape = tuple(d.dim_value for d in root.shape.dim)
        if not _bounded(shape):
            continue
        steps = []
        for parent in reversed(chain):
            control = _step(g, g.nodes[parent], shape)
            if control is None:
                break
            steps.append(
                {
                    "node": g.identity(parent),
                    "node_sha256": _digest(g.nodes[parent]),
                    "input_shape": list(shape),
                    "control": control,
                }
            )
            shape = tuple(control["output_shape"])
        if len(steps) != len(chain):
            continue
        result.append(
            {
                "operation": OPERATION,
                "node": g.identity(index),
                "cast_sha256": _digest(cast),
                "source": value,
                "source_dtype": "int64",
                "source_shape": [d.dim_value for d in root.shape.dim],
                "observation_dtype": "float32",
                "steps": steps,
                "candidate_dead_nodes": chain,
                "proof": "Expand, Tile and Unsqueeze only select or replicate elements independently of data values. Commute the identical pointwise int64-to-float32 Cast through a private copy path; retain all original wide observers. No int32 intermediate or input value bound.",
                "native_mapping_obligations": [
                    {
                        "kind": "preserve_existing_float32_conversion",
                        "source_type": "int64",
                        "conversion_type": "float32",
                        "cast_sha256": _digest(cast),
                        "coverage_certified": False,
                        "requirement": "Qualify input conversion, float copies and layout with the same Cast rounding/attributes. Do not substitute a narrower float conversion or remove the existing float32 rounding step.",
                    }
                ],
            }
        )
    return result


def emit(g: Any, spec: dict[str, Any], nodes: list[Any], fresh: Any) -> None:
    expected = next((r for r in propose(g) if r["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("Float copy observation source or proof changed")
    old_cast = g.nodes[spec["node"]["index"]]
    cast = copy.deepcopy(old_cast)
    cast.name = str(fresh())
    cast.input[0] = spec["source"]
    cast.output[0] = str(fresh())
    nodes.append(cast)
    value = cast.output[0]
    for offset, step in enumerate(spec["steps"]):
        node = copy.deepcopy(g.nodes[step["node"]["index"]])
        node.name = str(fresh())
        node.input[0] = value
        node.output[0] = (
            old_cast.output[0] if offset == len(spec["steps"]) - 1 else str(fresh())
        )
        nodes.append(node)
        value = node.output[0]
