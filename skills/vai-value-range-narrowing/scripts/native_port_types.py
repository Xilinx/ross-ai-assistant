# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Select independently proven native ports without changing ONNX schemas."""

from __future__ import annotations

from typing import Any

from native_integer_types import NATIVE_BOUNDS
from onnx import TensorProto as T
from onnx import defs
from rewrite_plan import INDEX_PORTS, allowed, binding

VIEWS = {
    "Identity",
    "Reshape",
    "Flatten",
    "Transpose",
    "Squeeze",
    "Unsqueeze",
    "Tile",
    "Expand",
}
FIXED = {"TopK", "ArgMax", "ArgMin", "NonZero"}


def validate_port_preferences(operators: dict[str, Any]) -> bool:
    present = False
    for op, entry in operators.items():
        ports = entry.get("preferred_ports", {})
        if not isinstance(ports, dict):
            raise ValueError(f"Invalid preferred_ports for {op}")
        for key, choices in ports.items():
            present = True
            if not isinstance(key, str) or key.count(":") != 1:
                raise ValueError("Port preference must name input:N or output:N")
            direction, number = key.split(":")
            if (
                direction not in {"input", "output"}
                or not number.isdecimal()
                or str(int(number)) != number
            ):
                raise ValueError("Port preference must name input:N or output:N")
            if (
                not isinstance(choices, list)
                or not choices
                or any(
                    not isinstance(x, str) or x.lower() not in NATIVE_BOUNDS
                    for x in choices
                )
            ):
                raise ValueError("Port preferences require native integer types")
    return present


def select_native_ports(
    stage: dict[str, Any], graph: Any, operators: dict[str, Any]
) -> None:
    """Use existing recipe ranges; schema-only widening is an explicit obligation."""
    if not validate_port_preferences(operators):
        return
    if graph is None:
        raise ValueError("Native port preferences require the original source")
    from complete_slot_scatter import preserved_schema_indices
    from shape_controls import exclusive_shape_controls

    barriers = set(preserved_schema_indices(graph)) | exclusive_shape_controls(graph)
    selections = []
    for recipe in stage.get("recipes", []):
        ident = recipe["node"]
        prefs = operators.get(ident["op_type"], {}).get("preferred_ports", {})
        if (
            not prefs
            or recipe["operation"] != "retarget_integer_ports"
            or recipe["status"] != "proven"
            or recipe.get("requires")
            or recipe.get("target_assessment", {}).get("preference_condition_met")
            is False
            or ident["index"] in barriers
            or recipe.get("application", {}).get("action")
            == "preserve_static_native_target_region"
        ):
            continue
        node = graph.nodes[ident["index"]]
        if node.domain not in ("", "ai.onnx"):
            continue
        schema = defs.get_schema(node.op_type, stage["source"]["opsets"].get("", 1), "")
        groups: dict[Any, Any] = {}
        for key, names in prefs.items():
            direction, number = key.split(":")
            port = int(number)
            output = direction == "output"
            if port >= len(node.output if output else node.input):
                raise ValueError(f"Preferred port {key} is absent from {node.op_type}")
            eligible = (
                (node.op_type in VIEWS and port == 0)
                or (
                    node.op_type in INDEX_PORTS
                    and not output
                    and port == INDEX_PORTS[node.op_type]
                )
                or (node.op_type in FIXED and output)
                or (
                    node.op_type == "Cast"
                    and not output
                    and port == 0
                    and graph.types.get(node.output[0])
                    in {T.FLOAT16, T.BFLOAT16, T.FLOAT, T.DOUBLE}
                )
            )
            if not eligible:
                # The Cast input preference describes integer-to-float
                # observations. Integer-result Casts in the same graph keep
                # their ordinary proven recipes.
                if node.op_type == "Cast" and not output and port == 0:
                    continue
                raise ValueError(
                    f"Unsupported native port preference {node.op_type} {key}"
                )
            variable = binding(schema, port, output)
            if variable is None:
                raise ValueError("Cannot resolve preferred ONNX type binding")
            group = (direction, port) if variable.startswith("tensor(") else variable
            item = groups.setdefault(
                group,
                {
                    "variable": variable,
                    "ports": [],
                    "choices": [x.lower() for x in names],
                },
            )
            item["ports"].append((direction, port))
            item["choices"] = [
                x for x in item["choices"] if x in [n.lower() for n in names]
            ]
            if not item["choices"]:
                raise ValueError("Conflicting preferences for one ONNX type binding")
        for group, item in groups.items():
            ports = [
                p
                for p in recipe["ports"]
                if (
                    (p["direction"], p["port"]) in item["ports"]
                    if isinstance(group, tuple)
                    else binding(schema, p["port"], p["direction"] == "output") == group
                )
            ]
            fixed = [
                p
                for p in recipe.get("fixed_outputs", [])
                if ("output", p["port"]) in item["ports"]
            ]
            if not ports and not fixed:
                continue
            ranges = [p.get("range", {}) for p in ports] + [
                p["native_integer_range"] for p in fixed
            ]
            for name in item["choices"]:
                # Existing exclusions describe output0's data binding. An
                # independent index (or Cast input) has a different binding.
                if item["variable"] == binding(schema, 0, True) and name in operators[
                    node.op_type
                ].get("excluded_types", {}):
                    continue
                lo, hi = NATIVE_BOUNDS[name]
                if any(
                    r.get("min") is None
                    or r.get("max") is None
                    or r["min"] < lo
                    or r["max"] > hi
                    for r in ranges
                ):
                    continue
                legal = allowed(schema, item["variable"])
                carrier = name
                if f"tensor({name})" not in legal:
                    if fixed:
                        carrier = "int64"
                    elif all(
                        p["direction"] == "input"
                        and p["port"] == INDEX_PORTS.get(node.op_type)
                        for p in ports
                    ):
                        # Prefer a legal int32 carrier when it contains the
                        # complete native type. uint32 still needs int64:
                        # folding its signed-int32 round trip would otherwise
                        # require an additional value-range proof in the compiler.
                        signed_lo, signed_hi = NATIVE_BOUNDS["int32"]
                        if (
                            "tensor(int32)" in legal
                            and signed_lo <= lo
                            and hi <= signed_hi
                        ):
                            carrier = "int32"
                        elif "tensor(int64)" in legal:
                            carrier = "int64"
                        else:
                            continue
                    else:
                        continue
                for p in ports:
                    p["type"] = carrier
                    if carrier != name:
                        p["native_type"] = name
                        p["requires_backend_index_adapter_folding"] = True
                for p in fixed:
                    p["adapter_output_type"] = name
                for edge in recipe.get("boundary_casts", []):
                    at = edge["at"]
                    for p in ports:
                        if p["direction"] == "input" and at.get("input") == p["port"]:
                            edge["to"] = p["type"]
                        elif (
                            p["direction"] == "output" and at.get("output") == p["port"]
                        ):
                            edge["from"] = p["type"]
                selections.append(
                    {
                        "recipe": recipe["id"],
                        "binding": item["variable"],
                        "native_type": name,
                        "schema_type": carrier,
                        "proof": "Existing port ranges fit the selected type; ONNX schema carriers remain legal. Kernel coverage is unqualified.",
                    }
                )
                if "target_assessment" in recipe:
                    recipe["target_assessment"]["selected_output_types"] = [
                        p["type"] for p in recipe["ports"] if p["direction"] == "output"
                    ]
                    recipe["target_assessment"]["excluded_selected_types"] = sorted(
                        set(recipe["target_assessment"]["selected_output_types"])
                        & set(operators[node.op_type].get("excluded_types", {}))
                    )
                break
    stage.setdefault("policy", {})["native_port_selection"] = selections
