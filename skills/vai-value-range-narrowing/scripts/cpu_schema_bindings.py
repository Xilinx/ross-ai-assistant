# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Opt-in, context-bound source schema carriers; feedback adds no range facts."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from onnx import TensorProto as T
from onnx import defs
from rewrite_plan import allowed, binding

POLICY = "cpu_schema_bindings"
VIEWS = {
    "Identity",
    "Unsqueeze",
    "Squeeze",
    "Reshape",
    "Flatten",
    "Transpose",
    "Tile",
    "Expand",
}
MAX_DEPTH = 64


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def file_ref(path: Any) -> dict[str, str]:
    path = Path(path).resolve()
    with path.open("rb") as stream:
        hasher = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
        checksum = hasher.hexdigest()
    return {"path": str(path), "sha256": checksum}


def read_ref(ref: Any) -> Any:
    if not isinstance(ref, dict) or set(ref) != {"path", "sha256"}:
        raise ValueError("Expected immutable JSON path/hash reference")
    path = Path(ref["path"])
    # Parse exactly the bytes whose hash was checked, not a second pathname read.
    with path.open("rb") as stream:
        payload = stream.read(16 * 1024 * 1024 + 1)
    if (
        len(payload) > 16 * 1024 * 1024
        or str(path.resolve()) != ref["path"]
        or hashlib.sha256(payload).hexdigest() != ref["sha256"]
    ):
        raise ValueError("CPU binding evidence changed or exceeds metadata limit")
    return json.loads(payload)


def _stage(plan: Any, graph: Any, path: Any, assume_defined: bool) -> tuple[Any, Any]:
    if (
        not isinstance(path, list)
        or len(path) > 16
        or any(p != "after_pre_rewrites" for p in path)
    ):
        raise ValueError("Unknown CPU binding effective stage")
    from observation_rewrites import apply_pre_rewrites
    from range_analysis import load_model

    for key in path:
        if not plan.get("pre_rewrites") or key not in plan:
            raise ValueError("CPU binding stage is absent")
        if plan["policy"]["assume_defined_integer_behavior"] and not assume_defined:
            raise ValueError("Stage requires the accepted defined-behavior contract")
        graph = load_model(
            apply_pre_rewrites(graph, plan["pre_rewrites"]),
            external_data_dir=graph.external_base,
        )
        plan = plan[key]
    if plan.get("pre_rewrites"):
        raise ValueError("CPU binding must select a terminal effective stage")
    if graph.source_sha256 != plan["source"]["sha256"] or graph.external_proofs != plan[
        "source"
    ].get("external_constants", []):
        raise ValueError("CPU binding source/external proof changed")
    return plan, graph


def _records(feedback: Any, context: Any, plan: Any, graph: Any) -> dict[int, Any]:
    from target_profile import validate_profile_identity

    if (
        feedback.get("schema_version") != "cpu-schema-feedback/v1"
        or context.get("schema_version") != "cpu-schema-application-context/v1"
    ):
        raise ValueError("Unknown CPU binding feedback/context schema")
    identity = plan.get("policy", {}).get("target_profile")
    validate_profile_identity(identity)
    measured_profile = feedback.get("profile_sha256")
    application_profile = feedback.get("application_profile_sha256", measured_profile)
    if (
        feedback.get("stage_source_sha256") != graph.source_sha256
        or not is_sha256(measured_profile)
        or not is_sha256(application_profile)
        or application_profile != identity["sha256"]
        or feedback.get("accepted_input_contracts_sha256")
        != digest(plan["accepted_input_contracts"])
        or context.get("caller") != feedback.get("caller")
        or set(context.get("caller", {})) != {"configuration_sha256", "context_sha256"}
        or not all(is_sha256(value) for value in context.get("caller", {}).values())
        or context.get("coverage_certified") is not False
    ):
        raise ValueError("CPU binding source/profile/contracts/caller differs")
    if not is_sha256(feedback.get("measured_candidate_sha256")):
        raise ValueError("CPU feedback must retain the measured candidate identity")
    measured, target = feedback.get("measured_target"), context.get("target")
    if (
        not isinstance(measured, dict)
        or not isinstance(target, dict)
        or any(
            set(x) != {"compiler_source", "core_sha256"}
            or not all(isinstance(v, str) and v for v in x.values())
            for x in [measured, target]
        )
    ):
        raise ValueError("CPU binding needs explicit measured/application identities")
    reuse = context.get("feedback_reuse", {})
    if reuse.get("mode") == "reviewed_target_change":
        review_expected = {
            "schema_version": "cpu-schema-target-change-review/v1",
            "root_source_sha256": feedback.get("root_source_sha256"),
            "stage_path": feedback.get("stage_path"),
            "stage_source_sha256": graph.source_sha256,
            "accepted_input_contracts_sha256": digest(plan["accepted_input_contracts"]),
            "caller": feedback["caller"],
            "measured_profile_sha256": measured_profile,
            "application_profile_sha256": application_profile,
            "measured_target": measured,
            "application_target": target,
            "coverage_certified": False,
        }
        review = read_ref(reuse.get("review"))
        if (
            not isinstance(review, dict)
            or any(review.get(k) != v for k, v in review_expected.items())
            or review.get("coverage_certified") is not False
            or any(
                not is_sha256(t["core_sha256"])
                or len(t["compiler_source"]) != 40
                or any(c not in "0123456789abcdef" for c in t["compiler_source"])
                for t in [measured, target]
            )
        ):
            raise ValueError(
                "Target-change review must echo exact application identities"
            )
    elif application_profile != measured_profile:
        raise ValueError(
            "Different profile needs an explicit bound target-change review"
        )
    elif target == measured:
        if reuse.get("mode") != "same_target":
            raise ValueError("Same-target feedback use must be explicit")
    elif reuse.get("mode") != "reviewed_cross_compiler" or not isinstance(
        read_ref(reuse.get("review")), dict
    ):
        raise ValueError("Different compiler needs an explicit bound reuse review")
    evidence = feedback.get("evidence")
    if not isinstance(evidence, list) or not evidence or len(evidence) > 64:
        raise ValueError("CPU feedback needs bounded observed evidence")
    for ref in evidence:
        read_ref(ref)
    rows = feedback.get("terminal_bindings")
    if not isinstance(rows, list) or not rows:
        raise ValueError("CPU feedback needs source schema binding requests")
    result = {}
    for row in rows:
        ident = row.get("node", {})
        index = ident.get("index")
        if (
            (not isinstance(index, int) or isinstance(index, bool))
            or not 0 <= index < len(graph.nodes)
            or graph.identity(index) != ident
            or index in result
        ):
            raise ValueError("CPU terminal identity differs or is ambiguous")
        observation = row.get("observation", {})
        if (
            observation.get("original_owner") != "CPU"
            or observation.get("candidate_owner") != "CPU"
            or observation.get("new_native_gain") is not False
            or not all(
                isinstance(observation.get(k), str) and observation[k]
                for k in ["original_reason", "candidate_reason"]
            )
        ):
            raise ValueError("CPU terminal lacks explicit observed ownership/reasons")
        node = graph.nodes[index]
        ports = row.get("preserve_source_ports")
        expected = {
            "GatherElements": [["input", 1]],
            "Gather": [["input", 0], ["output", 0]],
            "TopK": [["output", 1]],
        }.get(node.op_type)
        if (
            expected is None
            or node.domain not in ("", "ai.onnx")
            or ports != expected
            or row.get("kind")
            != (
                "fixed_schema_output_shadow"
                if node.op_type == "TopK"
                else "schema_type_variable"
            )
        ):
            raise ValueError("Unsupported CPU terminal schema binding")
        result[index] = row
    return result


def _ownership(
    graph: Any, feedback: Any, index: int, affected_outputs: set[int]
) -> None:
    name = graph.nodes[index].name
    if not name or sum(n.name == name for n in graph.nodes) != 1:
        raise ValueError("CPU ownership requires an unambiguous source node name")
    row = feedback.get("ownership_evidence", {}).get(name, {})
    if row.get("new_native_gain") is not False or row.get("all_uses_known") is not True:
        raise ValueError("Unknown or native-benefit source observer")
    # Source hash binds public and lexical captures. For separately selected
    # native observers, retain the independent transformation or hold this path.
    for port in sorted(affected_outputs):
        value = graph.nodes[index].output[port]
        for user, _ in graph.uses.get(value, []):
            observed = feedback.get("ownership_evidence", {}).get(
                graph.nodes[user].name, {}
            )
            if observed.get("new_native_gain") is not False:
                raise ValueError(
                    "Shared native/unknown observer requires a separate narrow path"
                )


def _source_ports(
    graph: Any, stage: Any, index: int, ports: Any, fixed: bool = False
) -> None:
    node = graph.nodes[index]
    schema = defs.get_schema(node.op_type, stage["source"]["opsets"].get("", 1), "")
    variables = set()
    for direction, port in ports:
        values = node.output if direction == "output" else node.input
        if (
            direction not in {"input", "output"}
            or (not isinstance(port, int) or isinstance(port, bool))
            or not 0 <= port < len(values)
        ):
            raise ValueError("Invalid CPU source port")
        variable = binding(schema, port, direction == "output")
        if graph.types.get(values[port]) != T.INT64 or "tensor(int64)" not in allowed(
            schema, variable
        ):
            raise ValueError("CPU preservation is not a legal original I64 binding")
        variables.add(variable)
    if not fixed and len(variables) != 1:
        raise ValueError("CPU action crosses independent schema type variables")


def _choice(
    graph: Any, stage: Any, index: int, terminal: bool = False
) -> tuple[list[Any], list[int]]:
    node = graph.nodes[index]
    if node.domain not in ("", "ai.onnx"):
        raise ValueError("CPU binding cannot cross a custom domain")
    if node.op_type == "TopK":
        ports, fixed = [], [1]
    elif node.op_type in VIEWS or node.op_type == "Gather":
        ports, fixed = [["input", 0], ["output", 0]], []
    elif terminal and node.op_type == "GatherElements":
        ports, fixed = [["input", 1]], []
    else:
        raise ValueError("CPU binding stops before arithmetic or unknown dataflow")
    _source_ports(graph, stage, index, ports or [["output", 1]], bool(fixed))
    return ports, fixed


def _change(recipe: Any, ports: Any, fixed: Any) -> Any:
    result = copy.deepcopy(recipe)
    chosen = {tuple(p) for p in ports}
    if (
        recipe.get("status") != "proven"
        or recipe.get("requires")
        or recipe.get("logical_representation")
    ):
        raise ValueError("CPU action needs an unconditional nonlogical recipe")
    if (
        recipe.get("operation") != "retarget_integer_ports"
        or recipe.get("application")
        or recipe.get("fixed_inputs")
    ):
        raise ValueError("CPU action cannot override an independent application policy")
    if not chosen <= {(p["direction"], p["port"]) for p in recipe["ports"]}:
        raise ValueError("CPU action port lacks an original proof")
    if any(
        ("input", literal["port"]) in chosen
        for literal in recipe.get("constant_inputs", [])
    ):
        raise ValueError("CPU action cannot change a coupled rematerialized constant")
    for p in result["ports"]:
        if (p["direction"], p["port"]) in chosen:
            p["type"] = "int64"
            p.pop("native_type", None)
            p.pop("requires_backend_index_adapter_folding", None)
    for edge in result["boundary_casts"]:
        at = edge["at"]
        if ("input", at.get("input")) in chosen:
            edge["to"] = "int64"
        if ("output", at.get("output")) in chosen:
            edge["from"] = "int64"
    if not set(fixed) <= {p["port"] for p in result.get("fixed_outputs", [])}:
        raise ValueError("CPU fixed-output shadow is absent")
    result["fixed_outputs"] = [
        p for p in result["fixed_outputs"] if p["port"] not in fixed
    ]
    result.setdefault("target_assessment", {})["selected_output_types"] = [
        p["type"] for p in result["ports"] if p["direction"] == "output"
    ]
    return result


def _validate_path(
    action: Any, stage: Any, graph: Any, feedback: Any, terminals: Any
) -> None:
    path = action.get("path")
    if (
        not isinstance(path, list)
        or not 1 <= len(path) <= MAX_DEPTH + 1
        or any((not isinstance(i, int) or isinstance(i, bool)) for i in path)
        or len(set(path)) != len(path)
        or path[0] not in terminals
    ):
        raise ValueError("Invalid bounded CPU binding path")
    for position, index in enumerate(path):
        if not 0 <= index < len(graph.nodes):
            raise ValueError("CPU path node is absent")
        node = graph.nodes[index]
        ports, fixed = _choice(graph, stage, index, terminal=position == 0)
        affected_outputs = set(fixed) | {
            port for direction, port in ports if direction == "output"
        }
        _ownership(graph, feedback, index, affected_outputs)
        if node.op_type in {"Gather", "TopK"} and index not in terminals:
            raise ValueError(
                "Selected Gather/TopK needs its own observed terminal binding"
            )
        if position:
            consumer = graph.nodes[path[position - 1]]
            port = 1 if position == 1 and consumer.op_type == "GatherElements" else 0
            if graph.producer.get(consumer.input[port]) != index:
                raise ValueError("CPU preservation path is not source DATA dataflow")
            if node.op_type == "TopK" and consumer.input[port] != node.output[1]:
                raise ValueError("TopK values are not a fixed index shadow")
        if node.op_type == "TopK" and position != len(path) - 1:
            raise ValueError("Cannot traverse TopK beyond its fixed output")
    ident = action.get("node")
    if ident != graph.identity(path[-1]):
        raise ValueError("CPU action source identity differs")
    ports, fixed = _choice(graph, stage, path[-1], terminal=len(path) == 1)
    if (
        action.get("preserved_ports") != ports
        or action.get("preserved_fixed_outputs") != fixed
    ):
        raise ValueError("CPU action is not its independently checked schema group")


def _useful(stage: Any, graph: Any) -> bool:
    from apply_rewrite_plan import select_applicable_recipes

    for r in select_applicable_recipes(stage, graph)["selected"].values():
        if r.get("operation") != "retarget_integer_ports" or r.get("fixed_outputs"):
            return True
        n = graph.nodes[r["node"]["index"]]
        for p in r["ports"]:
            values = n.output if p["direction"] == "output" else n.input
            if graph.types.get(values[p["port"]]) != T.DataType.Value(
                p["type"].upper()
            ):
                return True
    return False


def validate_cpu_schema_bindings(
    plan: Any, graph: Any, application_context: Any = None, assume_defined: bool = False
) -> Any:
    """Check explicit actions independently; never replay the selection heuristic."""
    policy = plan.get("policy", {}).get(POLICY)
    if policy is None:
        return None
    if (
        not isinstance(policy, dict)
        or set(policy)
        != {
            "schema_version",
            "baseline_plan",
            "feedback",
            "application_context",
            "actions",
        }
        or policy["schema_version"] != "cpu-schema-bindings/v1"
    ):
        raise ValueError("Unknown CPU schema binding policy")
    baseline = read_ref(policy["baseline_plan"])
    feedback = read_ref(policy["feedback"])
    context = read_ref(policy["application_context"])
    if (
        application_context is None
        or context != application_context
        or context.get("feedback") != policy["feedback"]
    ):
        raise ValueError("CPU binding requires the exact explicit application context")
    if feedback.get("root_source_sha256") != graph.source_sha256 or baseline.get(
        "source"
    ) != plan.get("source"):
        raise ValueError("CPU binding root source differs")
    original, effective = _stage(
        baseline, graph, feedback.get("stage_path"), assume_defined
    )
    selected, _ = _stage(plan, graph, feedback.get("stage_path"), assume_defined)
    terminals = _records(feedback, context, original, effective)
    old = {r["id"]: r for r in original["recipes"]}
    new = {r["id"]: r for r in selected["recipes"]}
    if (
        len(old) != len(original["recipes"])
        or len(new) != len(selected["recipes"])
        or old.keys() != new.keys()
    ):
        raise ValueError("CPU actions cannot drop or duplicate original proofs")
    actions = policy["actions"]
    if not isinstance(actions, list) or not actions:
        raise ValueError("CPU policy has no explicit useful actions")
    reconstructed = copy.deepcopy(plan)
    restored, _ = _stage(reconstructed, graph, feedback["stage_path"], assume_defined)
    restored_rows = {r["id"]: r for r in restored["recipes"]}
    seen = set()
    for action in actions:
        if (
            set(action)
            != {"recipe", "node", "path", "preserved_ports", "preserved_fixed_outputs"}
            or action["recipe"] in seen
            or action["recipe"] not in old
        ):
            raise ValueError("Ambiguous CPU preservation action")
        seen.add(action["recipe"])
        _validate_path(action, original, effective, feedback, terminals)
        if (
            old[action["recipe"]]["node"] != action["node"]
            or _change(
                old[action["recipe"]],
                action["preserved_ports"],
                action["preserved_fixed_outputs"],
            )
            != new[action["recipe"]]
        ):
            raise ValueError("CPU action changed proof, controls or independent ports")
        restored_rows[action["recipe"]].clear()
        restored_rows[action["recipe"]].update(copy.deepcopy(old[action["recipe"]]))
    del reconstructed["policy"][POLICY]
    if reconstructed != baseline:
        raise ValueError("CPU selection altered facts, proofs or unrelated plan fields")
    if not _useful(selected, effective):
        raise ValueError(
            "NO_USEFUL_SELECTION: CPU policy would restore the whole model"
        )
    return {
        "stage_path": feedback["stage_path"],
        "actions": copy.deepcopy(actions),
        "feedback": policy["feedback"],
        "application_context": policy["application_context"],
        "coverage_certified": False,
    }


def select_cpu_schema_bindings(
    source: Any,
    plan: Any,
    baseline_ref: Any,
    feedback_ref: Any,
    context_ref: Any,
    external_data_dir: Any = None,
    assume_defined: bool = False,
) -> Any:
    """Select only reviewed copy-DATA bindings; retain every original proof."""
    from range_analysis import load_model

    if plan.get("policy", {}).get(POLICY) or read_ref(baseline_ref) != plan:
        raise ValueError("CPU selection needs the unchanged immutable predecessor")
    graph = load_model(source, external_data_dir=external_data_dir)
    feedback, context = read_ref(feedback_ref), read_ref(context_ref)
    if (
        context.get("feedback") != feedback_ref
        or feedback.get("root_source_sha256") != graph.source_sha256
    ):
        raise ValueError("CPU feedback/context root differs")
    stage, effective = _stage(plan, graph, feedback.get("stage_path"), assume_defined)
    terminals = _records(feedback, context, stage, effective)
    result = copy.deepcopy(plan)
    selected, _ = _stage(result, graph, feedback["stage_path"], assume_defined)
    recipes = {r["node"]["index"]: r for r in selected["recipes"]}
    actions: dict[int, Any] = {}
    for terminal in terminals:
        if effective.nodes[terminal].op_type != "GatherElements":
            continue
        path = [terminal]
        while True:
            index = path[-1]
            if index not in recipes:
                raise ValueError("CPU path lacks an existing unconditional recipe")
            ports, fixed = _choice(effective, stage, index, terminal=len(path) == 1)
            action = {
                "recipe": recipes[index]["id"],
                "node": effective.identity(index),
                "path": list(path),
                "preserved_ports": ports,
                "preserved_fixed_outputs": fixed,
            }
            _validate_path(action, stage, effective, feedback, terminals)
            actions.setdefault(index, action)
            node = effective.nodes[index]
            if node.op_type == "TopK":
                break
            port = 1 if len(path) == 1 else 0
            producer = effective.producer.get(node.input[port])
            if producer is None or effective.nodes[producer].op_type not in VIEWS | {
                "Gather",
                "TopK",
            }:
                break
            if len(path) > MAX_DEPTH:
                raise ValueError("CPU copy path exceeds the bound")
            path.append(producer)
    for index, action in actions.items():
        row = recipes[index]
        replacement = _change(
            row, action["preserved_ports"], action["preserved_fixed_outputs"]
        )
        row.clear()
        row.update(replacement)
    result.setdefault("policy", {})[POLICY] = {
        "schema_version": "cpu-schema-bindings/v1",
        "baseline_plan": baseline_ref,
        "feedback": feedback_ref,
        "application_context": context_ref,
        "actions": [actions[i] for i in sorted(actions)],
    }
    validate_cpu_schema_bindings(result, graph, context, assume_defined)
    return result
