# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Preserve host-only dynamic regions under an explicit static-native profile."""
from __future__ import annotations

from typing import Any

from onnx import TensorProto as T

INTEGER_KINDS = {
    T.INT8,
    T.INT16,
    T.INT32,
    T.INT64,
    T.UINT8,
    T.UINT16,
    T.UINT32,
    T.UINT64,
}
PRIVATE_VIEWS = {
    "Identity",
    "Flatten",
    "Reshape",
    "Transpose",
    "Squeeze",
    "Unsqueeze",
    "Cast",
}


def requires_static_native_ports(profile: dict[str, Any]) -> bool:
    policy = profile.get("application_policy", {})
    if not isinstance(policy, dict) or set(policy) - {"static_native_ports_only"}:
        raise ValueError("Unknown target application policy")
    value = policy.get("static_native_ports_only", False)
    if not isinstance(value, bool):
        raise ValueError("static_native_ports_only must be boolean")
    return value


def preserved_dynamic_regions(
    graph: Any, recipes: list[dict[str, Any]], profile: dict[str, Any]
) -> dict[int, str]:
    """Recheck actual stage shapes; recipe annotations are never sufficient."""
    if not requires_static_native_ports(profile):
        return {}
    from apply_rewrite_plan import captured_values
    from graph_order import stable_node_order
    from shape_controls import CONTROL_PORTS

    selected: dict[int, dict[str, Any]] = {}
    preserved: dict[int, str] = {}
    for recipe in recipes:
        ident = recipe["node"]
        index = ident["index"]
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < len(graph.nodes)
            or graph.identity(index) != ident
        ):
            raise ValueError("Target shape policy node differs from source")
        selected[index] = recipe
        if recipe.get("requires") or recipe["status"] != "proven":
            continue
        node = graph.nodes[index]
        for port in recipe.get("ports", []):
            values = node.input if port["direction"] == "input" else node.output
            value = values[port["port"]]
            if not value or graph.types.get(value) == T.DataType.Value(
                port["type"].upper()
            ):
                continue
            shape = graph.shapes.get(value)
            if shape is None or any(
                not isinstance(d, int) or isinstance(d, bool) or d <= 0 for d in shape
            ):
                preserved[
                    index
                ] = "Target requires static positive native ports; preserve original dynamic/unknown representation"
                break
    if not preserved:
        return {}
    captured = set().union(*(captured_values(node) for node in graph.nodes))

    def is_control_port(index: int, port: int) -> bool:
        node = graph.nodes[index]
        return node.domain in ("", "ai.onnx") and port in CONTROL_PORTS.get(
            node.op_type, set()
        )

    geometry_only: set[int] = set()
    for index in reversed(stable_node_order(graph.model.graph, captured_values)):
        node = graph.nodes[index]
        if (
            node.domain not in ("", "ai.onnx")
            or node.op_type not in PRIVATE_VIEWS | {"Add", "Sub", "Mul", "Div", "Mod"}
            or len(node.output) != 1
        ):
            continue
        value = node.output[0]
        users = graph.uses.get(value, ())
        if (
            graph.types.get(value) in INTEGER_KINDS
            and value not in graph.outputs
            and value not in captured
            and bool(users)
            and all(
                is_control_port(user, port) or user in geometry_only
                for user, port in users
            )
        ):
            geometry_only.add(index)

    changed = True
    while changed:
        changed = False
        for index in selected:
            if index in preserved:
                continue
            node = graph.nodes[index]
            if (
                any(
                    graph.producer.get(value) in preserved
                    and graph.types.get(value) in {T.INT64, T.UINT64}
                    for value in node.input
                )
                and index in geometry_only
            ):
                preserved[
                    index
                ] = "Wide result of a preserved dynamic region feeds only shape controls; avoid a narrow/restore pair"
                changed = True
                continue
            if (
                node.domain not in ("", "ai.onnx")
                or node.op_type not in PRIVATE_VIEWS
                or len(node.output) != 1
            ):
                continue
            value = node.output[0]
            if value in graph.outputs or value in captured or not graph.uses.get(value):
                continue
            if (
                graph.types.get(node.input[0]) not in INTEGER_KINDS
                or graph.types.get(value) not in INTEGER_KINDS
            ):
                continue
            if any(j in preserved for j, _ in graph.uses[value]) and all(
                j in preserved or is_control_port(j, port)
                for j, port in graph.uses[value]
            ):
                preserved[
                    index
                ] = "Private integer view/cast feeds only preserved dynamic regions or schema controls; avoid a restore boundary"
                changed = True
    return preserved
