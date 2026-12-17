# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Normalize closed singleton controls and small static copy permutations."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any

import numpy as np
import onnx
from loop_bounds import iteration_bound
from onnx import TensorProto as T
from onnx import helper, numpy_helper

OPERATIONS = {"normalize_single_iteration_loop", "static_full_axis_reverse"}
MAX_REVERSE_LENGTH = 4096


def _digest(node: Any) -> str:
    return hashlib.sha256(node.SerializeToString()).hexdigest()


def _constants(graph: Any, inherited: Any) -> dict[str, Any]:
    # Formals and all local definitions shadow captures, even when unknown.
    shadowed = {x.name for x in graph.input}
    shadowed.update(t.name for t in graph.initializer)
    shadowed.update(v for n in graph.node for v in n.output)
    env = {k: v for k, v in inherited.items() if k not in shadowed}
    formals = {x.name for x in graph.input}
    for t in graph.initializer:
        if (
            t.name not in formals
            and t.data_location != T.EXTERNAL
            and np.prod(t.dims, dtype=object) <= MAX_REVERSE_LENGTH
        ):
            env[t.name] = numpy_helper.to_array(t)
    for n in graph.node:
        if n.domain in ("", "ai.onnx") and n.op_type == "Constant":
            attrs = {a.name: a for a in n.attribute}
            a = attrs.get("value")
            if (
                len(n.output) == 1
                and a is not None
                and a.type == a.TENSOR
                and a.t.data_location != T.EXTERNAL
                and np.prod(a.t.dims, dtype=object) <= MAX_REVERSE_LENGTH
            ):
                env[n.output[0]] = numpy_helper.to_array(a.t)
    return env


def _singleton(n: Any, constants: Any) -> Any:
    if n.domain not in ("", "ai.onnx") or n.op_type != "Loop" or len(n.input) < 2:
        return None
    bodies = [a.g for a in n.attribute if a.name == "body" and a.type == a.GRAPH]
    if len(bodies) != 1:
        return None
    body = bodies[0]
    if (
        len(body.input) != len(n.input)
        or len(body.output) != len(n.output) + 1
        or len(n.output) < len(n.input) - 2
        or {x.name for x in body.input} & {t.name for t in body.initializer}
    ):
        return None
    trip, cond = (constants.get(v) for v in n.input[:2])
    if (
        trip is None
        or trip.shape != ()
        or trip.dtype != np.dtype("int64")
        or int(trip.item()) <= 0
        or cond is None
        or cond.shape != ()
        or cond.dtype != np.dtype("bool")
        or not bool(cond.item())
        or iteration_bound(SimpleNamespace(constants=constants), n, body) != 1
    ):
        return None
    return body


def _reverse(n: Any, constants: Any, shapes: Any) -> Any:
    if (
        n.domain not in ("", "ai.onnx")
        or n.op_type != "Slice"
        or not 3 <= len(n.input) <= 5
        or len(n.output) != 1
        or n.attribute
    ):
        return None
    shape = shapes.get(n.input[0])
    if not shape or any(
        not isinstance(d, int) or isinstance(d, bool) or d <= 0 for d in shape
    ):
        return None
    starts, ends = (constants.get(v) for v in n.input[1:3])
    if starts is None or ends is None:
        return None
    axes = (
        constants.get(n.input[3])
        if len(n.input) > 3 and n.input[3]
        else np.arange(starts.size, dtype=np.int64)
    )
    steps = (
        constants.get(n.input[4])
        if len(n.input) > 4 and n.input[4]
        else np.ones(starts.size, dtype=np.int64)
    )
    arrays = [starts, ends, axes, steps]
    if any(
        a is None or a.ndim != 1 or a.dtype not in (np.int32, np.int64) for a in arrays
    ):
        return None
    if len({a.size for a in arrays}) != 1:
        return None
    rank = len(shape)
    axis_values = [int(x) for x in axes]
    if any(x < -rank or x >= rank for x in axis_values):
        return None
    axis_values = [x % rank for x in axis_values]
    if len(set(axis_values)) != len(axis_values):
        return None
    reverse = []
    for start, end, axis, step in zip(starts, ends, axis_values, steps):
        if int(step) == 0:
            return None
        bounds = slice(int(start), int(end), int(step)).indices(shape[axis])
        if bounds == (shape[axis] - 1, -1, -1):
            reverse.append(axis)
        elif bounds != (0, shape[axis], 1):
            return None
    if len(reverse) != 1 or not 2 <= shape[reverse[0]] <= MAX_REVERSE_LENGTH:
        return None
    return {"shape": list(shape), "axis": reverse[0], "length": shape[reverse[0]]}


def _fresh_shapes(model: Any, constants: Any) -> Any:
    # Recompute intermediates rather than accepting traced value_info as proof.
    from shape_facts import infer_shapes_without_input_defaults, shape_inference_copy

    m = shape_inference_copy(model)

    def clear(graph: Any) -> None:
        graph.ClearField("value_info")
        for out in graph.output:
            if out.type.HasField("tensor_type"):
                out.type.tensor_type.ClearField("shape")
        for n in graph.node:
            for a in n.attribute:
                if a.type == a.GRAPH:
                    # Loop-carried shapes may vary. Only an immutable initial
                    # tensor supplies a first-iteration shape in this scope.
                    for i, formal in enumerate(a.g.input):
                        tt = formal.type.tensor_type
                        tt.ClearField("shape")
                        if n.op_type == "Loop" and a.name == "body":
                            value = (
                                constants.get(n.input[i]) if i < len(n.input) else None
                            )
                            shape = (
                                ()
                                if i < 2
                                else value.shape
                                if value is not None
                                else None
                            )
                            if shape is not None:
                                tt.shape.CopyFrom(
                                    helper.make_tensor_type_proto(
                                        tt.elem_type, shape
                                    ).tensor_type.shape
                                )
                    clear(a.g)
                elif a.type == a.GRAPHS:
                    for child in a.graphs:
                        clear(child)

    clear(m.graph)
    try:
        return infer_shapes_without_input_defaults(m, strict_mode=True, data_prop=True)
    except (onnx.shape_inference.InferenceError, ValueError):
        return None


def _shapes(graph: Any, inherited: Any) -> dict[str, Any]:
    shadowed = {x.name for x in graph.input}
    shadowed.update(v for n in graph.node for v in n.output)
    result = {k: v for k, v in inherited.items() if k not in shadowed}
    for v in [*graph.input, *graph.output, *graph.value_info]:
        tt = v.type.tensor_type
        if tt.HasField("shape") and all(d.HasField("dim_value") for d in tt.shape.dim):
            result[v.name] = tuple(int(d.dim_value) for d in tt.shape.dim)
    return result


def propose(g: Any) -> list[dict[str, Any]]:
    if g.opsets.get("", 0) < 13:
        return []
    bodies = {
        i: _singleton(n, g.constants)
        for i, n in enumerate(g.nodes)
        if n.domain in ("", "ai.onnx") and n.op_type == "Loop"
    }
    needs_shapes = any(
        n.domain in ("", "ai.onnx") and n.op_type == "Slice" for n in g.nodes
    ) or any(
        body is not None
        and any(n.domain in ("", "ai.onnx") and n.op_type == "Slice" for n in body.node)
        for body in bodies.values()
    )
    inferred = _fresh_shapes(g.model, g.constants) if needs_shapes else None
    shapes = _shapes(inferred.graph, {}) if inferred is not None else {}
    result = []
    for i, n in enumerate(g.nodes):
        if n.domain not in ("", "ai.onnx") or n.op_type not in {"Loop", "Slice"}:
            continue
        owner = {"node": g.identity(i), "owner_sha256": _digest(n)}
        body = bodies.get(i)
        if body is not None:
            local = _constants(body, g.constants)
            yielded = local.get(body.output[0].name)
            already = int(g.constants[n.input[0]].item()) == 1 and (
                yielded is not None
                and yielded.shape == ()
                and yielded.dtype == np.bool_
                and bool(yielded.item())
            )
            if not already:
                result.append(
                    {
                        **owner,
                        "operation": "normalize_single_iteration_loop",
                        "scope": [],
                        "target_index": i,
                        "effective_iterations": 1,
                        "proof": "Immutable true entry and a closed checked constant control cone prove exactly one execution. M=1 makes continuation unobservable; preserve its other uses.",
                        "native_mapping_obligations": [
                            {
                                "kind": "existing_constant_loop_unroll",
                                "coverage_certified": False,
                            }
                        ],
                    }
                )
        contexts: list[Any] = [(n, [], i, g.constants, shapes)]
        if body is not None and inferred is not None:
            ib = next(a.g for a in inferred.graph.node[i].attribute if a.name == "body")
            bs = _shapes(ib, shapes)
            contexts.extend(
                (
                    child,
                    [{"node_index": i, "attribute": "body"}],
                    j,
                    _constants(body, g.constants),
                    bs,
                )
                for j, child in enumerate(body.node)
            )
        for target, scope, index, constants, context_shapes in contexts:
            reverse = _reverse(target, constants, context_shapes)
            if reverse is not None:
                result.append(
                    {
                        **owner,
                        "operation": "static_full_axis_reverse",
                        "scope": scope,
                        "target_index": index,
                        "target_sha256": _digest(target),
                        **reverse,
                        "proof": "A single static full-axis reversal is an exact copy permutation represented by descending nonnegative INT64 Gather indices. Other axes are unchanged.",
                        "native_mapping_obligations": [
                            {
                                "kind": "static_gather_layout",
                                "coverage_certified": False,
                            }
                        ],
                    }
                )
    return result


def apply(g: Any, specs: Any, model: Any, fresh: Any) -> None:
    expected = propose(g)
    for spec in specs:
        if spec not in expected:
            raise ValueError("Closed control or copy proof changed")
    # Resolve all original owners before either edit changes a shared owner body.
    owners = {}
    for spec in specs:
        index = spec["node"]["index"]
        if index not in owners:
            matches = [
                n for n in model.graph.node if _digest(n) == spec["owner_sha256"]
            ]
            if len(matches) != 1:
                raise ValueError("Scoped rewrite owner changed or is ambiguous")
            owners[index] = matches[0]
    for spec in specs:
        owner = owners[spec["node"]["index"]]
        if spec["operation"] == "normalize_single_iteration_loop":
            body = next(a.g for a in owner.attribute if a.name == "body")
            trip, cond = str(fresh()), str(fresh())
            model.graph.initializer.append(
                numpy_helper.from_array(np.array(1, np.int64), trip)
            )
            owner.input[0] = trip
            body.node.append(
                helper.make_node(
                    "Constant",
                    [],
                    [cond],
                    name=str(fresh()),
                    value=numpy_helper.from_array(np.array(True)),
                )
            )
            body.output[0].name = cond
        else:
            graph = (
                next(a.g for a in owner.attribute if a.name == "body")
                if spec["scope"]
                else model.graph
            )
            target = graph.node[spec["target_index"]] if spec["scope"] else owner
            indices = str(fresh())
            graph.initializer.append(
                numpy_helper.from_array(
                    np.arange(spec["length"] - 1, -1, -1, dtype=np.int64), indices
                )
            )
            replacement = helper.make_node(
                "Gather",
                [target.input[0], indices],
                list(target.output),
                name=target.name,
                axis=spec["axis"],
            )
            target.CopyFrom(replacement)
