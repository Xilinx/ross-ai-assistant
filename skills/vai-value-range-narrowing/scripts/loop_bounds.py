# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Bound short constant-control loops without claiming native loop lowering."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import onnx
from graph_order import captured_values, stable_node_order
from onnx import TensorProto as T
from onnx import helper, numpy_helper


def evaluate(node: Any, values: Any) -> Any:
    op = node.op_type
    if op == "Identity":
        return values[0]
    if op in {"Add", "Sub", "Mul"} and all(v.dtype.kind in "iu" for v in values):
        a, b = (v.astype(object) for v in values)
        result = {"Add": np.add, "Sub": np.subtract, "Mul": np.multiply}[op](a, b)
        limits = np.iinfo(values[0].dtype)
        if np.any(result < limits.min) or np.any(result > limits.max):
            return None  # never prove termination from source integer overflow
        return np.asarray(result, dtype=values[0].dtype)
    if op == "Cast":
        target = next(a.i for a in node.attribute if a.name == "to")
        dtype = np.dtype(helper.tensor_dtype_to_np_dtype(target))
        if values[0].dtype.kind not in "iu" or np.any(
            np.abs(values[0].astype(object)) > 2**24
        ):
            return None
        if dtype.kind in "iu":
            limit = np.iinfo(dtype)
            if np.any(values[0] < limit.min) or np.any(values[0] > limit.max):
                return None
        elif dtype not in {np.dtype("float32"), np.dtype("float64")}:
            return None
        return values[0].astype(dtype)
    fn = {
        "Less": np.less,
        "LessOrEqual": np.less_equal,
        "Greater": np.greater,
        "GreaterOrEqual": np.greater_equal,
        "Equal": np.equal,
        "And": np.logical_and,
        "Or": np.logical_or,
        "Not": np.logical_not,
    }.get(op)
    return fn(*values) if fn else None


def iteration_bound(g: Any, node: Any, body: Any) -> Any:
    trip = g.constants.get(node.input[0]) if node.input[0] else None
    condition = g.constants.get(node.input[1]) if node.input[1] else np.array(True)
    if trip is None or trip.size != 1:
        return None
    maximum = max(0, int(trip.item()))
    carried = [g.constants.get(v) for v in node.input[2:]]
    try:
        order = stable_node_order(body, captured_values, captured_values(node))
    except ValueError:
        return None
    formals = {v.name for v in body.input}
    local = {
        t.name: numpy_helper.to_array(t)
        for t in body.initializer
        if t.data_location != T.EXTERNAL and t.name not in formals
    }
    for step in range(min(maximum, 16)):
        if condition is None or condition.size != 1:
            return None
        if not condition.item():
            return step
        # Body formals and definitions shadow outer names even when their
        # values are unknown. Never borrow a same-named outer constant.
        shadowed = {v.name for v in body.input}
        shadowed.update(t.name for t in body.initializer)
        shadowed.update(t.values.name for t in body.sparse_initializer)
        shadowed.update(v for n in body.node for v in n.output)
        env = {k: v for k, v in g.constants.items() if k not in shadowed}
        env.update(local)
        actual = [np.array(step, np.int64), condition, *carried]
        env.update(
            {formal.name: v for formal, v in zip(body.input, actual) if v is not None}
        )
        for index in order:
            n = body.node[index]
            if (
                n.domain not in ("", "ai.onnx")
                or len(n.output) != 1
                or not all(v in env for v in n.input)
            ):
                continue
            values = [env[v] for v in n.input]
            if any(v.size > 64 for v in values):
                continue
            try:
                result = evaluate(n, values)
            except (ValueError, TypeError, OverflowError):
                result = None
            if result is not None:
                env[n.output[0]] = result
        condition = env.get(body.output[0].name)
        carried = [env.get(v.name) for v in body.output[1 : 1 + len(carried)]]
        if condition is not None and condition.size == 1 and not condition.item():
            return step + 1
    return maximum if maximum <= 16 else None


def scan_shape(g: Any, node: Any, value: Any) -> Any:
    body = next((a.g for a in node.attribute if a.name == "body"), None)
    if body is None:
        return None
    count = iteration_bound(g, node, body)
    carried = len(node.input) - 2
    output = list(node.output).index(value)
    if count is None or output < carried:
        return None
    # Infer the per-iteration suffix without trusting sampled body outputs.
    b = copy.deepcopy(body)
    b.ClearField("value_info")
    for out in b.output:
        out.type.tensor_type.ClearField("shape")
    names = {v.name for v in b.input} | {t.name for t in b.initializer}
    names.update(v for n in b.node for v in n.output)
    captures = {v for n in b.node for v in n.input if v and v not in names}
    for name in captures:
        if name in g.constants:
            b.initializer.append(numpy_helper.from_array(g.constants[name], name))
        elif name in g.types:
            b.input.append(
                helper.make_tensor_value_info(name, g.types[name], g.shapes.get(name))
            )
        else:
            return None
    m = helper.make_model(b, opset_imports=list(g.model.opset_import))
    m.ir_version = g.model.ir_version
    try:
        from shape_facts import infer_shapes_without_input_defaults

        inferred = infer_shapes_without_input_defaults(
            m, strict_mode=True, data_prop=True
        )
    except (onnx.shape_inference.InferenceError, ValueError):
        return None
    shape = inferred.graph.output[output + 1].type.tensor_type
    if not shape.HasField("shape") or not all(
        d.HasField("dim_value") for d in shape.shape.dim
    ):
        return None
    return (count, *(d.dim_value for d in shape.shape.dim))


def dimension_bound(g: Any, node: Any, value: Any) -> Any:
    shape = scan_shape(g, node, value)
    return max(shape, default=1) if shape is not None else None
