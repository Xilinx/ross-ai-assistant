# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Keep logical integer carriers separate from a qualified native lowering."""

from __future__ import annotations

import copy
from typing import Any

from onnx import defs
from rewrite_plan import allowed, binding

RULE = "exact_u16_extension_positive_constant_divmod"
REPRESENTATION = {"type": "int32", "native_type": "uint16", "rule": RULE}


def representation_rules(profile: dict[str, Any]) -> list[str]:
    rules = profile.get("logical_representation_rules", [])
    if not isinstance(rules, list) or any(r != RULE for r in rules) or len(rules) > 1:
        raise ValueError("Unknown or duplicate logical representation rule")
    return rules


def eligible(recipe: dict[str, Any], graph: Any, stage: dict[str, Any]) -> bool:
    """Match the existing proof and an immutable positive U16 divisor."""
    from complete_slot_scatter import preserved_schema_indices
    from shape_controls import exclusive_shape_controls

    ident = recipe["node"]
    index = ident["index"]
    if (
        graph is None
        or not 0 <= index < len(graph.nodes)
        or graph.identity(index) != ident
        or ident["op_type"] not in {"Div", "Mod"}
        or ident["domain"] not in ("", "ai.onnx")
        or recipe["status"] != "proven"
        or recipe["operation"] != "retarget_integer_ports"
        or recipe.get("requires")
        or recipe.get("fixed_inputs")
        or recipe.get("fixed_outputs")
        or recipe.get("attributes")
        or recipe.get("application", {}).get("action")
        == "preserve_static_native_target_region"
        or recipe.get("target_assessment", {}).get("preference_condition_met") is False
        or index
        in set(preserved_schema_indices(graph)) | exclusive_shape_controls(graph)
    ):
        return False
    definition = stage.get("policy", {}).get("target_profile", {}).get("definition", {})
    entry = definition.get("operators", {}).get(ident["op_type"], {})
    if "uint16" not in entry.get("preferred_types", []) or "uint16" in entry.get(
        "excluded_types", {}
    ):
        return False
    node = graph.nodes[index]
    if len(node.input) != 2 or len(node.output) != 1:
        return False
    if any(a.name != "fmod" or a.i != 0 for a in node.attribute):
        return False
    runtime = {v.name for v in graph.model.graph.input}
    divisor = node.input[1]
    producer = graph.producer.get(divisor)
    immutable = divisor in {v.name for v in graph.model.graph.initializer} or (
        producer is not None
        and graph.nodes[producer].op_type == "Constant"
        and graph.nodes[producer].domain in ("", "ai.onnx")
    )
    value = graph.scalar(divisor)
    if divisor in runtime or not immutable or value is None or not 1 <= value <= 65535:
        return False
    schema = defs.get_schema(node.op_type, stage["source"]["opsets"].get("", 1), "")
    ports = recipe["ports"]
    if len(ports) != 3 or {(p["direction"], p["port"]) for p in ports} != {
        ("input", 0),
        ("input", 1),
        ("output", 0),
    }:
        return False
    for port in ports:
        limits = port.get("range", {})
        if (
            port["type"] != "uint16"
            or port.get("native_type")
            or limits.get("min") is None
            or limits.get("max") is None
            or not 0 <= limits["min"] <= limits["max"] <= 65535
            or "tensor(int32)"
            not in allowed(
                schema, binding(schema, port["port"], port["direction"] == "output")
            )
        ):
            return False
    for literal in recipe.get("constant_inputs", []):
        if (
            literal.get("port") != 1
            or literal.get("scalar") != value
            or literal.get("type") != "uint16"
        ):
            return False
    divisor_proof = next(
        p["range"] for p in ports if p["direction"] == "input" and p["port"] == 1
    )
    return bool(divisor_proof == {"min": value, "max": value})


def annotate(recipe: dict[str, Any], witness: bool = True) -> None:
    recipe["logical_representation"] = copy.deepcopy(REPRESENTATION)
    for port in recipe["ports"]:
        port["type"] = "int32"
        if witness and port["direction"] == "input" and port["port"] == 0:
            port["native_type"] = "uint16"
    for edge in recipe["boundary_casts"]:
        if "input" in edge["at"]:
            edge["to"] = "int32"
        elif "output" in edge["at"]:
            edge["from"] = "int32"
    for literal in recipe.get("constant_inputs", []):
        literal["type"] = "int32"
    assessment = recipe.setdefault("target_assessment", {})
    assessment["selected_output_types"] = ["int32"]
    assessment["selected_native_output_types"] = ["uint16"]
    assessment["backend_obligation"] = RULE


def eligible_view(recipe: dict[str, Any], graph: Any, reached: dict[str, int]) -> bool:
    from complete_slot_scatter import preserved_schema_indices
    from range_analysis import VIEWS
    from shape_controls import exclusive_shape_controls

    ident = recipe["node"]
    index = ident["index"]
    if (
        graph.identity(index) != ident
        or ident["domain"] not in ("", "ai.onnx")
        or ident["op_type"] not in VIEWS | {"Tile", "Expand"}
        or recipe["status"] != "proven"
        or recipe["operation"] != "retarget_integer_ports"
        or recipe.get("requires")
        or recipe.get("fixed_outputs")
        or recipe.get("attributes")
        or recipe.get("application", {}).get("action")
        == "preserve_static_native_target_region"
        or index
        in set(preserved_schema_indices(graph)) | exclusive_shape_controls(graph)
    ):
        return False
    node = graph.nodes[index]
    if not node.input or len(node.output) != 1 or reached.get(node.input[0], 64) >= 64:
        return False
    ports = recipe["ports"]
    return (
        len(ports) == 2
        and {(p["direction"], p["port"]) for p in ports}
        == {("input", 0), ("output", 0)}
        and all(
            p["type"] == "uint16"
            and not p.get("native_type")
            and p.get("range", {}).get("min") is not None
            and p.get("range", {}).get("max") is not None
            and 0 <= p["range"]["min"] <= p["range"]["max"] <= 65535
            for p in ports
        )
    )


def select_logical_representations(
    stage: dict[str, Any], graph: Any, rules: list[str]
) -> None:
    if not rules:
        return
    from graph_order import captured_values, stable_node_order

    reached: dict[str, int] = {}
    recipes = {r["node"]["index"]: r for r in stage.get("recipes", [])}
    for index in stable_node_order(graph.model.graph, captured_values):
        recipe = recipes.get(index)
        if recipe is None:
            continue
        node = graph.nodes[index]
        if eligible(recipe, graph, stage):
            annotate(recipe)
            reached[node.output[0]] = 0
        elif eligible_view(recipe, graph, reached):
            annotate(recipe, witness=False)
            reached[node.output[0]] = reached[node.input[0]] + 1


def validate_logical_representations(stage: dict[str, Any], graph: Any) -> None:
    """Rematch carrier origins and copy paths against the bound source/profile."""
    identity = stage.get("policy", {}).get("target_profile")
    rules = representation_rules(identity["definition"]) if identity else []
    marked = False
    for recipe in stage.get("recipes", []):
        if "logical_representation" in recipe:
            marked = True
        elif recipe["node"]["op_type"] in {"Div", "Mod"} and any(
            p.get("native_type") for p in recipe.get("ports", [])
        ):
            raise ValueError("Missing logical representation instruction")
    if not marked:
        return
    expected = copy.deepcopy(stage)
    for recipe in expected.get("recipes", []):
        if "logical_representation" not in recipe:
            continue
        if not rules or recipe["logical_representation"] != REPRESENTATION:
            raise ValueError("Unapproved logical representation")
        del recipe["logical_representation"]
        for port in recipe["ports"]:
            port["type"] = "uint16"
            port.pop("native_type", None)
        for edge in recipe["boundary_casts"]:
            if "input" in edge["at"]:
                edge["to"] = "uint16"
            elif "output" in edge["at"]:
                edge["from"] = "uint16"
        for literal in recipe.get("constant_inputs", []):
            literal["type"] = "uint16"
        assessment = recipe.get("target_assessment", {})
        assessment["selected_output_types"] = ["uint16"]
        assessment.pop("selected_native_output_types", None)
        assessment.pop("backend_obligation", None)
    select_logical_representations(expected, graph, rules)
    if expected != stage:
        raise ValueError("Logical representation proof/source/ports were altered")
