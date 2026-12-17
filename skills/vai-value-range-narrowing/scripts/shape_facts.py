# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Do not turn traced shape annotations into runtime shape-value contracts."""

from __future__ import annotations

import copy
from collections import deque
from typing import Any

import onnx
from graph_order import infer_shapes_in_dependency_order
from onnx import TensorProto as T
from onnx import helper, numpy_helper


def shape_inference_copy(model: Any, max_initializer_bytes: int = 64 * 1024) -> Any:
    """Keep large weights' types/shapes without copying their payloads.

    This copy is only for collecting inferred types/shapes. Large top-level
    initializers become unknown inputs, so value-dependent inference can lose
    precision but cannot assume replacement values. Never serialize it as the
    executable model or use its additional inputs as numerical contracts.
    Small shape controls and nested graphs are copied. The source model is intact.
    """
    if (
        not isinstance(max_initializer_bytes, int)
        or isinstance(max_initializer_bytes, bool)
        or max_initializer_bytes < 0
    ):
        raise ValueError("Initializer copy limit must be a nonnegative integer")

    def copy_fields(source: Any, target: Any, omitted: set[str]) -> None:
        for field, value in source.ListFields():
            if field.name in omitted:
                continue
            if field.is_repeated:
                getattr(target, field.name).extend(value)
            elif field.message_type is not None:
                getattr(target, field.name).CopyFrom(value)
            else:
                setattr(target, field.name, value)

    result = onnx.ModelProto()
    copy_fields(model, result, {"graph"})
    copy_fields(model.graph, result.graph, {"initializer"})
    inputs = {v.name for v in result.graph.input}
    for tensor in model.graph.initializer:
        if (
            tensor.data_location != T.EXTERNAL
            and tensor.ByteSize() > max_initializer_bytes
        ):
            if tensor.name not in inputs:
                result.graph.input.append(
                    helper.make_tensor_value_info(
                        tensor.name, tensor.data_type, list(tensor.dims)
                    )
                )
                inputs.add(tensor.name)
        else:
            result.graph.initializer.append(tensor)
    return result


def merge_inferred_annotations(original: Any, inferred: Any) -> None:
    """Copy inferred annotations without copying parameters or public ports."""
    pairs = []

    def match(graph: Any, facts: Any, nested: bool) -> None:
        if len(graph.node) != len(facts.node):
            raise ValueError("Shape inference changed node count")
        pairs.append((graph, facts, nested))
        for node, result in zip(graph.node, facts.node):
            if (
                node.domain,
                node.op_type,
                node.name,
                list(node.input),
                list(node.output),
            ) != (
                result.domain,
                result.op_type,
                result.name,
                list(result.input),
                list(result.output),
            ):
                raise ValueError("Shape inference changed node wiring")
            attributes = {a.name: a for a in result.attribute}
            for attr in node.attribute:
                if attr.type in (onnx.AttributeProto.GRAPH, onnx.AttributeProto.GRAPHS):
                    if (
                        attr.name not in attributes
                        or attributes[attr.name].type != attr.type
                    ):
                        raise ValueError("Shape inference changed graph scopes")
                    child_facts = attributes[attr.name]
                    if attr.type == onnx.AttributeProto.GRAPH:
                        match(attr.g, child_facts.g, True)
                    else:
                        if len(attr.graphs) != len(child_facts.graphs):
                            raise ValueError("Shape inference changed graph scopes")
                        for child, result_child in zip(attr.graphs, child_facts.graphs):
                            match(child, result_child, True)

    match(original.graph, inferred.graph, False)
    for graph, facts, nested in pairs:
        graph.ClearField("value_info")
        graph.value_info.extend(facts.value_info)
        if nested:
            for field in ("input", "output"):
                ports = {v.name: v for v in getattr(facts, field)}
                for value in getattr(graph, field):
                    if value.name in ports:
                        value.type.CopyFrom(ports[value.name].type)


def infer_shapes_without_input_defaults(model: Any, **options: Any) -> Any:
    """Keep overridable defaults in the model without using them as proofs."""

    def graphs(graph: Any) -> Any:
        yield graph
        for node in graph.node:
            for attr in node.attribute:
                if attr.type == onnx.AttributeProto.GRAPH:
                    yield from graphs(attr.g)
                elif attr.type == onnx.AttributeProto.GRAPHS:
                    for child in attr.graphs:
                        yield from graphs(child)

    def overridden(graph: Any) -> bool:
        inputs = {v.name for v in graph.input}
        return any(t.name in inputs for t in graph.initializer) or any(
            t.values.name in inputs for t in graph.sparse_initializer
        )

    if not any(overridden(g) for g in graphs(model.graph)):
        return infer_shapes_in_dependency_order(model, **options)
    inference = copy.deepcopy(model)
    for graph in graphs(inference.graph):
        inputs = {v.name for v in graph.input}
        immutable = [t for t in graph.initializer if t.name not in inputs]
        sparse = [t for t in graph.sparse_initializer if t.values.name not in inputs]
        graph.ClearField("initializer")
        graph.initializer.extend(immutable)
        graph.ClearField("sparse_initializer")
        graph.sparse_initializer.extend(sparse)
    inferred = infer_shapes_in_dependency_order(inference, **options)
    original_graphs, inferred_graphs = list(graphs(model.graph)), list(
        graphs(inferred.graph)
    )
    if len(original_graphs) != len(inferred_graphs):
        raise ValueError("Shape inference changed graph scopes")
    for original, graph in zip(original_graphs, inferred_graphs):
        graph.ClearField("initializer")
        graph.initializer.extend(original.initializer)
        graph.ClearField("sparse_initializer")
        graph.sparse_initializer.extend(original.sparse_initializer)
    return inferred


def refine_dynamic_shapes(g: Any) -> Any:
    dynamic = set()

    def known(n: Any, port: Any) -> Any:
        return port < len(n.input) and n.input[port] in g.constants

    for n in g.nodes:
        if n.domain not in ("", "ai.onnx"):
            continue
        op = n.op_type
        uncertain = False
        if op in {"Reshape", "Expand", "Tile", "ConstantOfShape", "TopK"}:
            uncertain = not known(n, 0 if op == "ConstantOfShape" else 1)
        elif op == "Resize":
            uncertain = not any(
                known(n, port) and g.constants[n.input[port]].size for port in (2, 3)
            )
        elif op == "Slice":
            uncertain = any(v and v not in g.constants for v in n.input[1:])
        elif op == "Split" and len(n.input) > 1 and n.input[1]:
            uncertain = not known(n, 1)
        elif op == "NonZero":
            uncertain = not known(n, 0)
        elif op in {"NonMaxSuppression", "Loop", "If", "Scan"}:
            uncertain = True
        if uncertain:
            dynamic.update(n.output)
    if not dynamic:
        return
    # Clearing the full dependency cone lets ONNX infer honest partial shapes,
    # e.g. GatherND rows remain unknown while their trailing width stays fixed.
    pending = deque(dynamic)
    while pending:
        value = pending.popleft()
        for index, _ in g.uses.get(value, ()):
            for output in g.nodes[index].output:
                if output and output not in dynamic:
                    dynamic.add(output)
                    pending.append(output)
    m = shape_inference_copy(g.model)
    keep = [v for v in m.graph.value_info if v.name not in dynamic]
    m.graph.ClearField("value_info")
    m.graph.value_info.extend(keep)
    for v in m.graph.output:
        if v.name in dynamic:
            v.type.tensor_type.ClearField("shape")
    for t in m.graph.initializer:
        value = g.constants.get(t.name)
        if t.data_location == T.EXTERNAL and value is not None and value.size <= 4096:
            t.CopyFrom(numpy_helper.from_array(value, t.name))
    # The runtime's default-domain RMSNorm extension is opaque to the host
    # checker/inference package. Retain its existing, unaffected interface.
    from model_validation import standard_extensions

    extensions = standard_extensions(m)
    if extensions:
        domain = "value_range_shape_extension"
        m.opset_import.append(helper.make_opsetid(domain, 1))
        for n in extensions:
            n.domain = domain
    try:
        m = infer_shapes_without_input_defaults(m, strict_mode=False, data_prop=True)
    except (onnx.shape_inference.InferenceError, ValueError):
        for name in dynamic:
            old = g.shapes.get(name)
            g.shapes[name] = tuple(None for _ in old) if old is not None else None
        return
    inferred = {v.name: v for v in [*m.graph.value_info, *m.graph.output]}
    for name in dynamic:
        v = inferred.get(name)
        if v is not None and v.type.tensor_type.HasField("shape"):
            g.shapes[name] = tuple(
                d.dim_value if d.HasField("dim_value") else None
                for d in v.type.tensor_type.shape.dim
            )
        else:
            old = g.shapes.get(name)
            g.shapes[name] = tuple(None for _ in old) if old is not None else None
    # The executable model's declared interface is unchanged. These are facts
    # used by the analyzer, not permission to specialize a runtime size input.

    # A small constant-control loop can have a known scan length even when its
    # maximum trip count is huge. Prove the control path, independently infer
    # the body suffix, then let standard shape inference propagate that fact.
    from loop_bounds import scan_shape

    proven = {}
    for n in g.nodes:
        if n.domain in ("", "ai.onnx") and n.op_type == "Loop":
            for name in n.output:
                shape = scan_shape(g, n, name)
                if shape is not None:
                    proven[name] = shape
    if proven:
        retained = [v for v in m.graph.value_info if v.name not in dynamic]
        m.graph.ClearField("value_info")
        m.graph.value_info.extend(retained)
        for out in m.graph.output:
            if out.name in dynamic:
                out.type.tensor_type.ClearField("shape")
        m.graph.value_info.extend(
            helper.make_tensor_value_info(name, g.types[name], shape)
            for name, shape in proven.items()
        )
        try:
            refined = infer_shapes_without_input_defaults(
                m, strict_mode=False, data_prop=True
            )
        except (onnx.shape_inference.InferenceError, ValueError):
            return
        for v in [*refined.graph.value_info, *refined.graph.output]:
            if v.name in dynamic and v.type.tensor_type.HasField("shape"):
                g.shapes[v.name] = tuple(
                    d.dim_value if d.HasField("dim_value") else None
                    for d in v.type.tensor_type.shape.dim
                )
