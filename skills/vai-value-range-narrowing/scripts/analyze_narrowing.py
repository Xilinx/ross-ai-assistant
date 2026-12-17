#!/usr/bin/env python3
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Report integer facts, missing input contracts and local int32 ONNX recipes."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from onnx import TensorProto as T
from onnx import helper, numpy_helper
from range_analysis import INT_TYPES, RangeAnalysis, bounds, interval_json, load_model
from rewrite_plan import RewritePlanner


def analyze(
    source: Any,
    input_ranges: Any = None,
    input_types: Any = None,
    assume_defined: Any = False,
    external_data_dir: Any = None,
    enable_observations: Any = True,
    enable_structural: Any = True,
    enable_nested: Any = True,
    structural_stage_budget: int = 8,
) -> Any:
    """Analyze bounded structural stages; the budget is a Python API option."""
    if (
        not isinstance(structural_stage_budget, int)
        or isinstance(structural_stage_budget, bool)
        or not 0 <= structural_stage_budget <= 32
    ):
        raise ValueError("Structural stage budget must be an integer from 0 to 32")
    if input_ranges is not None and not isinstance(input_ranges, dict):
        raise ValueError("Input ranges must be a JSON object")
    if input_types is not None and not isinstance(input_types, dict):
        raise ValueError("Input types must be a JSON object")
    graph = load_model(source, external_data_dir=external_data_dir)
    ranges = dict(input_ranges or {})
    for name, dtype in (input_types or {}).items():
        if not isinstance(dtype, str):
            raise ValueError("Input type names must be strings")
        try:
            kind = T.DataType.Value(dtype.upper())
        except ValueError as exc:
            raise ValueError(f"Unknown integer input type {dtype}") from exc
        if kind not in INT_TYPES:
            raise ValueError(f"Not an integer/bool input type: {dtype}")
        if name not in graph.inputs:
            raise ValueError(f"Unknown model input {name}")
        iv = bounds(kind).meet(bounds(graph.types.get(name)))
        if name in ranges:
            from lattice import Interval

            iv = iv.meet(Interval(ranges[name]["min"], ranges[name]["max"]))
        if iv.is_bottom:
            raise ValueError(f"Incompatible input contract for {name}")
        ranges[name] = interval_json(iv)
    a = RangeAnalysis(graph, ranges, assume_defined)
    plan = RewritePlanner(a).plan()
    from complete_slot_scatter import preserved_schema_indices
    from shape_controls import exclusive_shape_controls

    native_schema_indices = preserved_schema_indices(graph)
    structural_controls = exclusive_shape_controls(graph)
    for recipe in plan["recipes"]:
        if recipe["node"]["index"] in structural_controls:
            recipe["application"] = {
                "action": "preserve_schema_shape_control",
                "reason": "Application-cost preservation of exclusively structural ONNX geometry; no new numerical proof, and narrowing would add schema adapters without native data computation",
            }
    for recipe in plan["recipes"]:
        if recipe["node"]["index"] in native_schema_indices:
            recipe["application"] = native_schema_indices[recipe["node"]["index"]]
    plan["input_contract_alternatives"] = nonnegative_alternatives(
        graph, a, ranges, plan, assume_defined
    )
    structural = []
    if enable_structural and structural_stage_budget:
        from structural_rewrites import (
            apply as apply_structure,
        )
        from structural_rewrites import (
            propose as propose_structure,
        )

        structural = propose_structure(graph, a)
        if structural:
            virtual = apply_structure(graph, structural)
            if (
                virtual.graph.SerializeToString()
                == graph.model.graph.SerializeToString()
            ):
                raise ValueError("Structural rewrite did not change the source graph")
            plan["pre_rewrites"] = structural
            plan["after_pre_rewrites"] = analyze(
                virtual,
                input_ranges=ranges,
                assume_defined=assume_defined,
                external_data_dir=graph.external_base,
                enable_observations=enable_observations,
                enable_structural=True,
                structural_stage_budget=structural_stage_budget - 1,
            )
    if enable_structural and structural_stage_budget == 0:
        plan["analysis_limits"] = {"further_structural_stages_not_checked": True}
    if enable_observations and not structural:
        from observation_rewrites import apply_pre_rewrites, propose
        from range_analysis import fits

        proposed = propose(graph, a)
        while proposed:
            virtual = apply_pre_rewrites(graph, proposed)
            vg = load_model(virtual, external_data_dir=graph.external_base)
            trial = RangeAnalysis(vg, ranges, assume_defined)
            retained = [
                r
                for r in proposed
                if not trial.inconsistent
                and all(
                    fits(trial.get(v))
                    for j in r["affected_nodes"]
                    for v in graph.nodes[j].output
                    if graph.types.get(v) in {T.INT64, T.UINT64}
                )
            ]
            if len(retained) == len(proposed):
                plan["pre_rewrites"] = proposed
                plan["after_pre_rewrites"] = analyze(
                    virtual,
                    input_ranges=ranges,
                    assume_defined=assume_defined,
                    external_data_dir=graph.external_base,
                    enable_observations=False,
                    enable_structural=False,
                    enable_nested=False,
                )
                break
            proposed = retained
    if enable_nested:
        plan["nested_subgraphs"] = nested_scope_plans(graph, a, assume_defined)
    return {
        "schema_version": "integer-narrowing-plan/v1",
        "scope": "top-level-local-alternatives",
        "source": {
            "sha256": graph.source_sha256,
            "opsets": graph.opsets,
            "external_constants": graph.external_proofs,
        },
        "policy": {
            "compute_type": "int32",
            "integer_abi": "preserve_by_casts",
            "assume_defined_integer_behavior": assume_defined,
            "kernel_coverage_assumed_not_verified": True,
        },
        "accepted_input_contracts": ranges,
        "facts": {
            k: {
                "dtype": T.DataType.Name(graph.types[k]).lower(),
                "range": interval_json(a.get(k)),
            }
            for k in sorted(graph.types)
            if graph.types[k] in INT_TYPES
        },
        **plan,
    }


def compact_plan(value: Any) -> Any:
    """Strip diagnostics at every staged level; preserve proof obligations."""
    if isinstance(value, list):
        return [compact_plan(v) for v in value]
    if isinstance(value, dict):
        diagnostic = {"facts", "observation_demands", "observation_groups"}
        return {k: compact_plan(v) for k, v in value.items() if k not in diagnostic}
    return value


def nested_scope_plans(graph: Any, parent: Any, assume_defined: Any) -> Any:
    """Analyze typed loop/branch bodies without pretending they were lowered."""
    import onnx
    from apply_rewrite_plan import captured_values

    reports = []
    for index, node in enumerate(graph.nodes):
        for attr in node.attribute:
            children = (
                [attr.g]
                if attr.type == onnx.AttributeProto.GRAPH
                else list(attr.graphs)
                if attr.type == onnx.AttributeProto.GRAPHS
                else []
            )
            for body in children:
                scoped = copy.deepcopy(body)
                holder = helper.make_node("Scope", [], [])
                holder.attribute.append(helper.make_attribute("body", body))
                captures = captured_values(holder)
                derived = {}
                for name in sorted(captures):
                    if name in graph.constants:
                        scoped.initializer.append(
                            numpy_helper.from_array(graph.constants[name], name)
                        )
                        continue
                    dtype = graph.types.get(name)
                    if not dtype:
                        continue
                    scoped.input.append(
                        helper.make_tensor_value_info(
                            name, dtype, graph.shapes.get(name)
                        )
                    )
                    iv = parent.get(name)
                    if dtype in INT_TYPES and not iv.is_bottom:
                        derived[name] = interval_json(iv)
                m = helper.make_model(
                    scoped, opset_imports=list(graph.model.opset_import)
                )
                m.ir_version = graph.model.ir_version
                report = analyze(
                    m,
                    input_ranges=derived,
                    assume_defined=assume_defined,
                    external_data_dir=graph.external_base,
                    enable_nested=False,
                )
                reports.append(
                    {
                        "owner": graph.identity(index),
                        "attribute": attr.name,
                        "captures": sorted(captures),
                        "derived_capture_ranges": derived,
                        "analysis": report,
                        "execution": "analysis only; compiler control-flow lowering remains required",
                    }
                )
    return reports


def nonnegative_alternatives(
    graph: Any, analysis: Any, ranges: Any, plan: Any, assume_defined: Any
) -> Any:
    """Trial contracts are suggestions only; retain the original solved facts."""
    if not assume_defined or analysis.inconsistent:
        return []
    candidates = [
        name
        for name in sorted(graph.inputs)
        if graph.types.get(name) in {T.INT64, T.INT32}
        and analysis.get(name).lo < 0
        and analysis.get(name).hi > 2**31 - 1
    ]
    if not candidates:
        return []
    # Bound trial work independently of models with many unrelated inputs.
    groups = [[name] for name in candidates] if len(candidates) <= 8 else []
    if len(candidates) > 1:
        groups.append(candidates)
    proven = {r["id"] for r in plan["recipes"] if r["status"] == "proven"}
    alternatives = []
    singles: set[str] = set()
    for names in groups:
        proposed = {name: {"min": 0, "max": analysis.get(name).hi} for name in names}
        trial = RangeAnalysis(graph, {**ranges, **proposed}, assume_defined)
        if trial.inconsistent:
            continue
        trial_plan = RewritePlanner(trial).plan()
        newly = {
            r["id"] for r in trial_plan["recipes"] if r["status"] == "proven"
        } - proven
        if len(names) > 1 and not newly - singles:
            continue
        if newly:
            alternatives.append(
                {
                    "accepted": False,
                    "contracts": proposed,
                    "newly_proven_recipes": sorted(newly),
                    "reason": "sufficient trial contract; not a discovered input fact or a necessary bound",
                }
            )
            if len(names) == 1:
                singles.update(newly)
    return alternatives


def json_argument(value: Any) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return json.loads(Path(value).read_text())


def main() -> Any:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument(
        "--input-ranges",
        type=json_argument,
        default={},
        help="JSON object or file: tensor -> {min,max}",
    )
    parser.add_argument(
        "--input-types",
        type=json_argument,
        default={},
        help="Assert legal stored-value limits: tensor -> integer dtype",
    )
    parser.add_argument(
        "--assume-defined-integer-behavior",
        action="store_true",
        help="Opt into the contract that models do not depend on unspecified integer behavior; enables legal index-use constraints and no-overflow reasoning",
    )
    parser.add_argument(
        "--output", type=Path, help="New JSON report; does not modify the model"
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Omit diagnostic facts and observation demands; keep rewrite recipes, contracts and unresolved nodes",
    )
    parser.add_argument("--external-data-dir", type=Path)
    parser.add_argument(
        "--native-integer-types",
        type=json_argument,
        default={},
        help="Optional JSON object/file: operator -> preferred native integer types; selected only when existing proofs and the ONNX schema permit them",
    )
    parser.add_argument(
        "--target-profile",
        type=json_argument,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--assume-no-nan-topk",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()
    try:
        result = analyze(
            args.model,
            args.input_ranges,
            args.input_types,
            args.assume_defined_integer_behavior,
            args.external_data_dir,
        )
        if args.target_profile and args.native_integer_types:
            raise ValueError("Choose --target-profile or --native-integer-types")
        if args.target_profile:
            from target_profile import apply_target_profile

            result = apply_target_profile(
                result,
                args.target_profile,
                args.model,
                args.external_data_dir,
                args.assume_no_nan_topk,
            )
        if args.native_integer_types:
            from native_integer_types import prefer_native_integer_types

            result = prefer_native_integer_types(result, args.native_integer_types)
        if args.plan_only:
            result = compact_plan(result)
        text = json.dumps(result, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, f"analysis failed: {exc}\n")


if __name__ == "__main__":
    main()
