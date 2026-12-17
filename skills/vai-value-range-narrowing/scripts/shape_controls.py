# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Keep exclusively structural shape calculations in their ONNX representation."""

from __future__ import annotations

from typing import Any

from onnx import TensorProto as T

# These inputs describe tensor geometry. Gather/Scatter indices are deliberately
# absent: those are data-dependent compute targets of integer narrowing.
CONTROL_PORTS = {
    "Reshape": {1},
    "Expand": {1},
    "ConstantOfShape": {0},
    "Slice": {1, 2, 3, 4},
    "Squeeze": {1},
    "Unsqueeze": {1},
    "Split": {1},
    "Tile": {1},
    "Resize": {3},
    "TopK": {1},
}
SHAPE_OPERATORS = {
    "Shape",
    "Size",
    "Gather",
    "Slice",
    "Concat",
    "Cast",
    "Identity",
    "Squeeze",
    "Unsqueeze",
    "Reshape",
    "Transpose",
    "Add",
    "Sub",
    "Mul",
    "Div",
    "Mod",
    "Min",
    "Max",
    "Clip",
    "Neg",
    "Abs",
    "ReduceMin",
    "Where",
}
SHAPE_COMPARISONS = {"Equal", "Less", "LessOrEqual", "Greater", "GreaterOrEqual"}


def exclusive_shape_controls(graph: Any) -> set[int]:
    """Find integer Shape/Size-derived regions whose every use is structural.

    This is an application-cost decision, not a new numerical fact. Preserve
    whole regions so that a shared output or lexical capture cannot leave a
    dangling native-to-schema conversion at their boundary.
    """
    from apply_rewrite_plan import captured_values

    captured = set().union(*(captured_values(n) for n in graph.nodes))
    candidates = {
        i
        for i, n in enumerate(graph.nodes)
        if n.domain in ("", "ai.onnx")
        and n.op_type in SHAPE_OPERATORS | SHAPE_COMPARISONS
        and len(n.output) == 1
        and (
            graph.types.get(n.output[0])
            in {
                T.INT8,
                T.INT16,
                T.INT32,
                T.INT64,
                T.UINT8,
                T.UINT16,
                T.UINT32,
                T.UINT64,
            }
            or n.op_type in SHAPE_COMPARISONS
            and graph.types.get(n.output[0]) == T.BOOL
        )
        and (
            n.op_type != "Cast"
            or graph.types.get(n.input[0])
            in {
                T.INT8,
                T.INT16,
                T.INT32,
                T.INT64,
                T.UINT8,
                T.UINT16,
                T.UINT32,
                T.UINT64,
            }
        )
        and n.output[0] not in graph.outputs
        and n.output[0] not in captured
        and graph.uses.get(n.output[0])
    }

    def terminal(index: int, port: int) -> bool:
        node = graph.nodes[index]
        return node.domain in ("", "ai.onnx") and port in CONTROL_PORTS.get(
            node.op_type, set()
        )

    # Inspect whole connected components in linear time. One data observer
    # disqualifies its component, including upstream Shape/Size producers.
    neighbors: dict[int, set[int]] = {i: set() for i in candidates}
    for i in candidates:
        node = graph.nodes[i]
        if node.op_type in {"Shape", "Size"}:
            continue
        for port, value in enumerate(node.input):
            if terminal(i, port):
                continue
            producer = graph.producer.get(value)
            if producer is not None and producer in candidates:
                neighbors[i].add(producer)
                neighbors[producer].add(i)
    retained: set[int] = set()
    while neighbors:
        pending = [next(iter(neighbors))]
        component: set[int] = set()
        while pending:
            index = pending.pop()
            if index in component:
                continue
            component.add(index)
            pending.extend(neighbors.pop(index))
        if any(graph.nodes[i].op_type in {"Shape", "Size"} for i in component) and all(
            (j in component and not (graph.nodes[j].op_type == "Gather" and port == 1))
            or terminal(j, port)
            for i in component
            for j, port in graph.uses[graph.nodes[i].output[0]]
        ):
            retained.update(component)
    retained.update(_exclusive_resize_sizes(graph, captured))
    return retained


def _exclusive_resize_sizes(graph: Any, captured: set[str]) -> set[int]:
    """Preserve private schema-i64 Resize controls, without preserving arithmetic.

    This is an application-cost policy, not a numerical proof. A narrow SSA
    value may enter through its existing widening Cast; its producer remains
    eligible for narrowing. Other roots must be integer inputs or constants.
    """
    structural = {
        "Cast",
        "Concat",
        "Identity",
        "Reshape",
        "Squeeze",
        "Unsqueeze",
        "Transpose",
        "Slice",
    }
    integers = {
        T.INT8,
        T.INT16,
        T.INT32,
        T.INT64,
        T.UINT8,
        T.UINT16,
        T.UINT32,
        T.UINT64,
    }
    narrow = integers - {T.INT64, T.UINT64}
    constants = {t.name for t in graph.model.graph.initializer}
    constants.update(
        value
        for node in graph.nodes
        if node.domain in ("", "ai.onnx") and node.op_type == "Constant"
        for value in node.output
    )
    candidates = {
        i
        for i, node in enumerate(graph.nodes)
        if node.domain in ("", "ai.onnx")
        and node.op_type in structural
        and len(node.output) == 1
        and graph.types.get(node.output[0]) == T.INT64
        and (node.op_type != "Cast" or graph.types.get(node.input[0]) in integers)
        and node.output[0] not in graph.outputs | captured
        and graph.uses.get(node.output[0])
    }
    neighbors: dict[int, set[int]] = {i: set() for i in candidates}
    for i in candidates:
        for value in graph.nodes[i].input:
            producer = graph.producer.get(value)
            if producer in candidates:
                neighbors[i].add(producer)
                neighbors[producer].add(i)
    retained: set[int] = set()
    while neighbors:
        pending = [next(iter(neighbors))]
        component: set[int] = set()
        while pending:
            index = pending.pop()
            if index not in component:
                component.add(index)
                pending.extend(neighbors.pop(index))
        exclusive = all(
            user in component
            or (
                graph.nodes[user].domain in ("", "ai.onnx")
                and graph.nodes[user].op_type == "Resize"
                and port == 3
            )
            for i in component
            for user, port in graph.uses[graph.nodes[i].output[0]]
        )
        rooted = all(
            graph.types.get(value) in integers
            and (
                value in graph.inputs
                or value in constants
                or (
                    node.op_type == "Cast"
                    and port == 0
                    and graph.types.get(value) in narrow
                )
            )
            for i in component
            for node in [graph.nodes[i]]
            for port, value in enumerate(node.input)
            if value and graph.producer.get(value) not in component
        )
        if exclusive and rooted:
            retained.update(component)
    return retained
