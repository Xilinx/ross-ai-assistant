# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Reduce representation adapters using existing profile and range proofs."""

from __future__ import annotations

import copy
from typing import Any

from native_integer_types import SUPPORTED, prefer_native_integer_types
from range_analysis import INT_TYPES, VIEWS


def co_select_integer_islands(
    before: dict[str, Any],
    stage: dict[str, Any],
    graph: Any,
    operators: dict[str, Any],
) -> None:
    """Make deterministic, strictly adapter-cost-decreasing type moves.

    This is a heuristic over independently proven recipe alternatives, not a
    kernel-cost model or a global optimum. Fixed schema ports, unassessed target
    types and preserved regions are anchors. Constants need no runtime adapter.
    """
    if graph is None:
        return
    from apply_rewrite_plan import captured_values
    from complete_slot_scatter import preserved_schema_indices
    from shape_controls import exclusive_shape_controls

    barriers = set(preserved_schema_indices(graph)) | exclusive_shape_controls(graph)
    active = {
        r["node"]["index"]: r
        for r in stage.get("recipes", [])
        if r["status"] == "proven"
        and not r.get("requires")
        and r["node"]["index"] not in barriers
        and r.get("application", {}).get("action")
        != "preserve_static_native_target_region"
    }
    alternatives: dict[int, dict[str, Any]] = {}
    cache: dict[tuple[str, str], dict[str, Any]] = {}

    def output_type(recipe: dict[str, Any]) -> str | None:
        names = {
            p["type"] for p in recipe.get("ports", []) if p["direction"] == "output"
        }
        return next(iter(names)) if len(names) == 1 else None

    for index, recipe in active.items():
        op = recipe["node"]["op_type"]
        entry = operators.get(op, {})
        current = output_type(recipe)
        if (
            current is None
            or op not in SUPPORTED
            or recipe["operation"] != "retarget_integer_ports"
            or recipe.get("fixed_outputs")
            or not recipe.get("target_assessment", {}).get("preference_condition_met")
        ):
            continue
        choices = {current: recipe}
        for name in entry.get("preferred_types", []):
            name = name.lower()
            if name == current or name in {
                x.lower() for x in entry.get("excluded_types", {})
            }:
                continue
            key = (op, name)
            if key not in cache:
                # Vary this data binding on the current recipe: rebuilding
                # from the unprofiled plan would discard independent index
                # carriers and native port selections.
                candidate = prefer_native_integer_types(stage, {op: [name]})
                cache[key] = {r["id"]: r for r in candidate["recipes"]}
            proven = cache[key][recipe["id"]]
            if output_type(proven) != name:
                continue
            choice = copy.deepcopy(recipe)
            for field in (
                "ports",
                "boundary_casts",
                "constant_inputs",
                "native_type_proof",
            ):
                if field in proven:
                    choice[field] = copy.deepcopy(proven[field])
            choices[name] = choice
        if len(choices) > 1:
            alternatives[index] = choices
    if not alternatives:
        return

    def selected_ports(recipe: dict[str, Any], direction: str) -> dict[int, str]:
        return {
            p["port"]: p.get("native_type", p["type"])
            for p in recipe.get("ports", [])
            if p["direction"] == direction
        }

    def source_type(value: str) -> str | None:
        dtype = graph.types.get(value)
        if dtype not in INT_TYPES:
            return None
        from onnx import TensorProto

        return str(TensorProto.DataType.Name(dtype)).lower()

    inputs = {v.name for v in graph.model.graph.input}

    def cost(recipes: dict[int, Any]) -> int:
        native = {}
        schema_originals = set()
        for index, recipe in recipes.items():
            for port, dtype in selected_ports(recipe, "output").items():
                native[graph.nodes[index].output[port]] = dtype
            for fixed in recipe.get("fixed_outputs", []):
                value = graph.nodes[index].output[fixed["port"]]
                native[value] = fixed["adapter_output_type"]
                # The applier retains the original schema result as well as
                # its private native view (for example TopK indices).
                schema_originals.add(value)
        adapters: set[tuple[str, str, str]] = set()

        def edge(value: str, destination: str | None) -> None:
            if not value or destination is None:
                return
            original = source_type(value)
            if original is None or (value in graph.constants and value not in inputs):
                return
            if value in schema_originals and destination == original:
                return
            # Match convert(): an exact widen followed by conversion back
            # folds, and integer conversions commute through private views.
            # Neither a folded widen nor a cloned view is a fixed-width anchor.
            visited = set()
            while value not in native and source_type(value) != destination:
                if value in visited or value not in graph.producer:
                    break
                visited.add(value)
                parent = graph.nodes[graph.producer[value]]
                if parent.domain not in ("", "ai.onnx"):
                    break
                inner = graph.types.get(parent.input[0]) if parent.input else None
                outer = graph.types.get(value)
                if (
                    parent.op_type == "Cast"
                    and inner in INT_TYPES
                    and outer in INT_TYPES
                ):
                    lo, hi = INT_TYPES[inner]
                    wide_lo, wide_hi = INT_TYPES[outer]
                    if source_type(parent.input[0]) != destination or not (
                        wide_lo <= lo and hi <= wide_hi
                    ):
                        break
                elif parent.op_type not in VIEWS or inner not in INT_TYPES:
                    break
                value = parent.input[0]
            original = source_type(value)
            if original is None or (value in graph.constants and value not in inputs):
                return
            producer = native.get(value, original)
            if producer != destination:
                adapters.add((value, producer, destination))

        for index, node in enumerate(graph.nodes):
            ports = selected_ports(recipes[index], "input") if index in recipes else {}
            if index in recipes:
                ports.update(
                    {p["port"]: "int32" for p in recipes[index].get("fixed_inputs", [])}
                )
            for port, value in enumerate(node.input):
                edge(value, ports.get(port, source_type(value)))
            for value in captured_values(node):
                edge(value, source_type(value))
        for value in graph.model.graph.output:
            edge(value.name, source_type(value.name))
        return len(adapters)

    # Movable recipes are adjacent only across their own data/index ports.
    # A Gather payload and its independent index representation are not unified.
    owners = {}
    for index in alternatives:
        for port in selected_ports(active[index], "output"):
            owners[graph.nodes[index].output[port]] = index
    adjacency: dict[int, set[int]] = {i: set() for i in alternatives}
    for index in alternatives:
        for port in selected_ports(active[index], "input"):
            parent = owners.get(graph.nodes[index].input[port])
            if parent is not None and parent != index:
                # Only connect a port if it varies with the proposed output type.
                if (
                    len(
                        {
                            selected_ports(r, "input").get(port)
                            for r in alternatives[index].values()
                        }
                    )
                    > 1
                ):
                    adjacency[index].add(parent)
                    adjacency[parent].add(index)
    components = []
    unseen = set(alternatives)
    while unseen:
        todo = [min(unseen)]
        members = set()
        while todo:
            index = todo.pop()
            if index in members:
                continue
            members.add(index)
            todo.extend(adjacency[index] - members)
        unseen -= members
        components.append(sorted(members))

    initial_cost = cost(active)
    current_cost = initial_cost
    moves = []
    changed = True
    while changed:
        changed = False
        # Consensus can cross a chain where no single-node move improves cost.
        for component in components + [[i] for i in sorted(alternatives)]:
            common = set.intersection(*(set(alternatives[i]) for i in component))
            best = None
            best_cost = current_cost
            for name in sorted(
                common,
                key=lambda label: (
                    sum(list(alternatives[i]).index(label) for i in component),
                    label,
                ),
            ):
                trial = dict(active)
                trial.update({i: alternatives[i][name] for i in component})
                trial_cost = cost(trial)
                if trial_cost < best_cost:
                    best, best_cost = (name, trial), trial_cost
            if best is None:
                continue
            name, trial = best
            moved = [i for i in component if output_type(active[i]) != name]
            moves.append(
                {
                    "recipes": [active[i]["id"] for i in moved],
                    "to": name,
                    "adapter_cost_before": current_cost,
                    "adapter_cost_after": best_cost,
                }
            )
            active = trial
            current_cost = best_cost
            changed = True
    if not moves:
        return
    for position, recipe in enumerate(stage["recipes"]):
        index = recipe["node"]["index"]
        if index not in alternatives or active[index] is recipe:
            continue
        selected = copy.deepcopy(active[index])
        selected["target_assessment"]["selected_output_types"] = [
            p["type"] for p in selected["ports"] if p["direction"] == "output"
        ]
        selected["target_assessment"][
            "selection_reason"
        ] = "Profile-listed proof-safe integer-island selection reduces representation adapters."
        stage["recipes"][position] = selected
    stage["policy"]["integer_island_selection"] = {
        "algorithm": "strict-adapter-descent-with-component-consensus/v1",
        "adapter_cost_before": initial_cost,
        "adapter_cost_after": current_cost,
        "moves": moves,
        "global_optimum_claimed": False,
        "coverage_certified": False,
    }
