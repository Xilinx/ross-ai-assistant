# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Apply an incomplete compiler target profile without adding numeric facts."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from native_integer_types import SUPPORTED, prefer_native_integer_types
from observation_rewrites import apply_pre_rewrites
from range_analysis import load_model


def apply_target_profile(
    plan: dict[str, Any],
    profile: dict[str, Any],
    source: Any = None,
    external_data_dir: Any = None,
    assume_no_nan_topk: bool = False,
) -> dict[str, Any]:
    """Select proof-safe preferences and retain unresolved target restrictions.

    A profile describes candidate implementations, not a type or coverage proof.
    Missing operators and unselected types remain explicitly unassessed. Shape,
    attribute and port-combination restrictions still require get_capability.
    """
    if not isinstance(profile, dict) or profile.get("schema_version") != 1:
        raise ValueError("Target profile requires schema_version 1")
    if not isinstance(profile.get("profile_id"), str) or not profile["profile_id"]:
        raise ValueError("Target profile requires a nonempty profile_id")
    if not isinstance(profile.get("target"), dict):
        raise ValueError("Target profile requires explicit target identity")
    from target_shapes import requires_static_native_ports

    static_ports_only = requires_static_native_ports(profile)
    if static_ports_only and source is None:
        raise ValueError("Static native-port policy requires the original source")
    from logical_representations import representation_rules

    carrier_rules = representation_rules(profile)
    if carrier_rules and source is None:
        raise ValueError("Logical representation policy requires the original source")
    operators = profile.get("operators")
    if not isinstance(operators, dict):
        raise ValueError("Target profile operators must be an object")
    preferences = {}
    normalize_signed_scatter = False
    for op, entry in operators.items():
        if not isinstance(op, str) or not op or not isinstance(entry, dict):
            raise ValueError(f"Unsupported target-profile operator {op}")
        if op == "ScatterND":
            normalization_keys = (
                "normalize_signed_single_axis_indices",
                "normalize_signed_rank_one_indices",
            )
            flags = [entry[key] for key in normalization_keys if key in entry]
            if any(not isinstance(flag, bool) for flag in flags):
                raise ValueError("Signed ScatterND normalization flags must be boolean")
            if len(set(flags)) > 1:
                raise ValueError("Conflicting signed ScatterND normalization flags")
            normalize_signed_scatter = any(flags)
        names = entry.get("preferred_types", [])
        excluded = entry.get("excluded_types", {})
        if not isinstance(names, list) or not isinstance(excluded, dict):
            raise ValueError(f"Invalid target-profile types for {op}")
        if set(names) & set(excluded):
            raise ValueError(f"Preferred and excluded target types overlap for {op}")
        if names and op in SUPPORTED:
            preferences[op] = names
    graph: Any = None
    if source is not None:
        graph = load_model(source, external_data_dir=external_data_dir)
        if graph.source_sha256 != plan["source"]["sha256"]:
            raise ValueError(
                "Target-profile condition source differs from analyzed model"
            )

    graphs: dict[str, Any] = {}
    if graph is not None:

        def register_stages(stage: dict[str, Any], stage_graph: Any) -> None:
            if stage_graph.source_sha256 != stage["source"][
                "sha256"
            ] or stage_graph.external_proofs != stage["source"].get(
                "external_constants", []
            ):
                raise ValueError(
                    "Target-profile source stage differs from analyzed plan"
                )
            graphs[stage_graph.source_sha256] = stage_graph
            if stage.get("after_pre_rewrites"):
                virtual = apply_pre_rewrites(stage_graph, stage["pre_rewrites"])
                register_stages(
                    stage["after_pre_rewrites"],
                    load_model(virtual, external_data_dir=stage_graph.external_base),
                )

        register_stages(plan, graph)

    def condition_met(
        recipe: dict[str, Any], entry: dict[str, Any], stage: dict[str, Any]
    ) -> bool:
        condition = entry.get("preferred_types_condition", {})
        if not condition:
            return True
        if set(condition) != {"scalar_constant_input"}:
            raise ValueError("Unknown target-profile preference condition")
        port = condition["scalar_constant_input"]
        if not isinstance(port, int) or isinstance(port, bool) or port < 0:
            raise ValueError("scalar_constant_input must be a nonnegative port")
        stage_graph = graphs.get(stage["source"]["sha256"])
        if stage_graph is None:
            return False
        ident = recipe["node"]
        index = ident["index"]
        if not 0 <= index < len(stage_graph.nodes):
            return False
        node = stage_graph.nodes[index]
        if node.op_type != ident["op_type"] or list(node.output) != ident["outputs"]:
            return False
        return (
            port < len(node.input) and stage_graph.scalar(node.input[port]) is not None
        )

    result = prefer_native_integer_types(plan, copy.deepcopy(preferences))

    # Preference eligibility is separate from range proof. Revert changes when
    # the required source structure is absent; downstream compilation remains authoritative.
    def restore_ineligible(before: dict[str, Any], after: dict[str, Any]) -> None:
        for index, recipe in enumerate(before.get("recipes", [])):
            entry = operators.get(recipe["node"]["op_type"], {})
            if not condition_met(recipe, entry, before):
                after["recipes"][index] = copy.deepcopy(recipe)
        if "after_pre_rewrites" in before:
            restore_ineligible(
                before["after_pre_rewrites"], after["after_pre_rewrites"]
            )

    restore_ineligible(plan, result)
    encoded = json.dumps(
        profile, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    identity = {
        "profile_id": profile["profile_id"],
        "sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        "definition": copy.deepcopy(profile),
        "coverage_certified": False,
    }

    def annotate(stage: dict[str, Any]) -> None:
        stage.setdefault("policy", {})["target_profile"] = copy.deepcopy(identity)
        from target_shapes import preserved_dynamic_regions

        stage_graph = graphs.get(stage["source"]["sha256"])
        preserved = (
            preserved_dynamic_regions(stage_graph, stage.get("recipes", []), profile)
            if static_ports_only
            else {}
        )
        for recipe in stage.get("recipes", []):
            if recipe["node"]["index"] in preserved:
                recipe["application"] = {
                    "action": "preserve_static_native_target_region",
                    "reason": preserved[recipe["node"]["index"]],
                }
            entry = operators.get(recipe["node"]["op_type"])
            if (
                recipe["node"]["op_type"] == "ScatterND"
                and recipe["node"]["domain"] in ("", "ai.onnx")
                and normalize_signed_scatter
                and stage_graph is not None
                and stage_graph.opsets.get("", stage_graph.opsets.get("ai.onnx", 0))
                >= 12
            ):
                for fixed_input in recipe.get("fixed_inputs", []):
                    extents = fixed_input["indexed_extents"]
                    limits = fixed_input["range"]
                    if (
                        len(extents) == 1
                        and limits is not None
                        and -extents[0] <= limits["min"] < 0
                        and limits["max"] < extents[0]
                    ):
                        fixed_input["normalization"] = {
                            "operation": "normalize_signed_index",
                            "axis_extent": extents[0],
                            "carrier": "uint32",
                        }
            outputs = [
                p["type"] for p in recipe.get("ports", []) if p["direction"] == "output"
            ]
            recipe["target_assessment"] = {
                "status": "unknown" if entry is None else "requires_get_capability",
                "selected_output_types": outputs,
                "preference_condition_met": condition_met(recipe, entry or {}, stage),
                "preference_recipe_supported": recipe["node"]["op_type"] in SUPPORTED,
                "excluded_selected_types": sorted(
                    set(outputs) & set((entry or {}).get("excluded_types", {}))
                ),
                "restrictions": copy.deepcopy((entry or {}).get("restrictions", [])),
                "coverage_certified": False,
            }
        if "after_pre_rewrites" in stage:
            annotate(stage["after_pre_rewrites"])

    annotate(result)
    from native_port_types import select_native_ports

    def select_ports(stage: dict[str, Any]) -> None:
        select_native_ports(stage, graphs.get(stage["source"]["sha256"]), operators)
        if "after_pre_rewrites" in stage:
            select_ports(stage["after_pre_rewrites"])

    select_ports(result)
    from integer_islands import co_select_integer_islands

    def select_islands(before: dict[str, Any], after: dict[str, Any]) -> None:
        co_select_integer_islands(
            before, after, graphs.get(after["source"]["sha256"]), operators
        )
        if "after_pre_rewrites" in before:
            select_islands(before["after_pre_rewrites"], after["after_pre_rewrites"])

    select_islands(plan, result)
    if carrier_rules:
        from logical_representations import select_logical_representations

        def select_carriers(stage: dict[str, Any]) -> None:
            select_logical_representations(
                stage, graphs.get(stage["source"]["sha256"]), carrier_rules
            )
            if "after_pre_rewrites" in stage:
                select_carriers(stage["after_pre_rewrites"])

        select_carriers(result)
    from topk_windows import annotate as annotate_topk_windows

    def select_windows(stage: dict[str, Any]) -> None:
        annotate_topk_windows(
            stage, graphs.get(stage["source"]["sha256"]), profile, assume_no_nan_topk
        )
        if "after_pre_rewrites" in stage:
            select_windows(stage["after_pre_rewrites"])

    select_windows(result)
    return result


def validate_profile_identity(identity: Any) -> None:
    """Reject altered or coverage-promoting profile provenance before applying a plan."""
    if (
        not isinstance(identity, dict)
        or identity.get("coverage_certified") is not False
    ):
        raise ValueError("Target profile must explicitly remain uncertified")
    definition = identity.get("definition")
    if not isinstance(definition, dict) or definition.get("schema_version") != 1:
        raise ValueError("Invalid serialized target profile definition")
    from logical_representations import representation_rules

    representation_rules(definition)
    from topk_windows import window_rule

    window_rule(definition)
    encoded = json.dumps(
        definition, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    if identity.get("profile_id") != definition.get("profile_id") or not identity.get(
        "profile_id"
    ):
        raise ValueError("Serialized target profile identity differs from definition")
    if identity.get("sha256") != hashlib.sha256(encoded.encode()).hexdigest():
        raise ValueError("Serialized target profile hash differs from definition")
