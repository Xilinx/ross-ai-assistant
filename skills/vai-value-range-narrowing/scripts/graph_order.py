# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Validate scoped ONNX dependencies while preserving original recipe indices."""
from __future__ import annotations

import copy
import heapq
from typing import Any, Callable

import onnx


def stable_node_order(
    graph: Any,
    captures: Callable[[Any], set[str]],
    outer: set[str] | None = None,
) -> list[int]:
    """Return a deterministic dependency order, with original-index tie breaks."""
    available = set(outer or ())
    local = {v.name for v in graph.input} | {v.name for v in graph.initializer}
    local.update(v.values.name for v in graph.sparse_initializer)
    available.update(local)
    producer: dict[str, int] = {}
    for index, node in enumerate(graph.node):
        for value in node.output:
            if not value:
                continue
            if value in producer or value in local:
                raise ValueError(f"Duplicate graph value definition: {value}")
            producer[value] = index
    predecessors: list[set[int]] = []
    users: list[list[int]] = [[] for _ in graph.node]
    for index, node in enumerate(graph.node):
        dependencies = set(node.input) | captures(node)
        dependencies.discard("")
        missing = dependencies - available - producer.keys()
        if missing:
            raise ValueError(f"Missing graph values: {sorted(missing)}")
        # A local definition shadows an outer value with the same name.
        previous = {producer[v] for v in dependencies if v in producer}
        predecessors.append(previous)
        for predecessor in previous:
            users[predecessor].append(index)
    missing = {v.name for v in graph.output} - available - producer.keys()
    if missing:
        raise ValueError(f"Missing graph outputs: {sorted(missing)}")
    ready = [i for i, previous in enumerate(predecessors) if not previous]
    heapq.heapify(ready)
    order = []
    while ready:
        index = heapq.heappop(ready)
        order.append(index)
        for user in users[index]:
            predecessors[user].remove(index)
            if not predecessors[user]:
                heapq.heappush(ready, user)
    if len(order) != len(graph.node):
        raise ValueError("Cycle in source graph dependencies")
    return order


def order_nested_graphs(
    node: Any, outer: set[str], captures: Callable[[Any], set[str]]
) -> None:
    """Order copied subgraphs within their lexical scope; never alter source."""
    for attr in node.attribute:
        graphs = (
            [attr.g]
            if attr.type == onnx.AttributeProto.GRAPH
            else list(attr.graphs)
            if attr.type == onnx.AttributeProto.GRAPHS
            else []
        )
        for graph in graphs:
            order = stable_node_order(graph, captures, outer)
            old = list(graph.node)
            available = (
                outer
                | {v.name for v in graph.input}
                | {v.name for v in graph.initializer}
            )
            available.update(v.values.name for v in graph.sparse_initializer)
            for index in order:
                order_nested_graphs(old[index], available, captures)
                available.update(v for v in old[index].output if v)
            graph.ClearField("node")
            graph.node.extend(old[index] for index in order)


def captured_values(node: Any) -> Any:
    def free(graph: Any) -> Any:
        defined = {v.name for v in graph.input} | {v.name for v in graph.initializer}
        defined.update(v.values.name for v in graph.sparse_initializer)
        defined.update(v for n in graph.node for v in n.output)
        used = {v.name for v in graph.output}
        for child in graph.node:
            used.update(v for v in child.input if v)
            used.update(captured_values(child))
        return used - defined

    result = set()
    for attr in node.attribute:
        if attr.type == onnx.AttributeProto.GRAPH:
            result.update(free(attr.g))
        elif attr.type == onnx.AttributeProto.GRAPHS:
            for graph in attr.graphs:
                result.update(free(graph))
    return result


def infer_shapes_in_dependency_order(model: Any, **options: Any) -> Any:
    """Infer on a dependency-ordered copy, returning original node indices."""

    def children(graph: Any) -> Any:
        for node in graph.node:
            for attr in node.attribute:
                if attr.type == onnx.AttributeProto.GRAPH:
                    yield attr.g
                elif attr.type == onnx.AttributeProto.GRAPHS:
                    yield from attr.graphs

    def layout(graph: Any, outer: set[str]) -> Any:
        order = stable_node_order(graph, captured_values, outer)
        available = outer | {v.name for v in graph.input}
        available.update(t.name for t in graph.initializer)
        available.update(t.values.name for t in graph.sparse_initializer)
        nested: list[Any] = []
        for index in order:
            node = graph.node[index]
            for attr in node.attribute:
                graphs = (
                    [attr.g]
                    if attr.type == onnx.AttributeProto.GRAPH
                    else list(attr.graphs)
                    if attr.type == onnx.AttributeProto.GRAPHS
                    else []
                )
                nested.extend(layout(child, available) for child in graphs)
            available.update(v for v in node.output if v)
        return {
            "order": order,
            "children": nested,
            "changed": order != list(range(len(order)))
            or any(c["changed"] for c in nested),
        }

    def reorder(graph: Any, spec: Any, restore: bool) -> None:
        if not restore:
            old = list(graph.node)
            graph.ClearField("node")
            graph.node.extend(old[i] for i in spec["order"])
        nested = list(children(graph))
        if len(nested) != len(spec["children"]) or len(graph.node) != len(
            spec["order"]
        ):
            raise ValueError("Shape inference changed graph structure")
        for child, child_spec in zip(nested, spec["children"]):
            reorder(child, child_spec, restore)
        if restore:
            old = list(graph.node)
            positions = {
                original: position for position, original in enumerate(spec["order"])
            }
            graph.ClearField("node")
            graph.node.extend(old[positions[i]] for i in range(len(old)))

    spec = layout(model.graph, set())
    if not spec["changed"]:
        return onnx.shape_inference.infer_shapes(model, **options)
    ordered = copy.deepcopy(model)
    reorder(ordered.graph, spec, False)
    inferred = onnx.shape_inference.infer_shapes(ordered, **options)
    reorder(inferred.graph, spec, True)
    return inferred
