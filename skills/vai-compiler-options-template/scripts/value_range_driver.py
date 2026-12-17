# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Automate the per-chain value-range hand-off after consent.

The entry skill asks for consent and guarantees; this driver then runs the
sibling skill's ``analyze`` / ``apply_plan`` API: apply proven recipes first,
run an HSI trial only when a lossless dtype is eligible, rerun analyze with
confirmed intervals when HSI leaves a chain uncovered, attribute coverage,
and choose rewrite / HSI / keep-both for the next run.

Capability probes are injected (``probe_capability``) so unit tests stay
offline; a live entry skill passes a probe that compiles with the accepted
frontend flags. Analyze and apply stay in the sibling skill — this module
never copies that tree.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from value_range_chains import (
    attribute_coverage_gain,
    final_stage_plan,
    hsi_trial_worth_running,
    keep_rewrite_and_hsi,
    protected_hsi_flag,
    record_handoff_outcome,
    write_hsi_file,
)

CapabilityProbe = Callable[..., Mapping[str, Any]]


def skill_scripts_dir(skill_name: str) -> Path:
    """``scripts/`` of the sibling skill named *skill_name*, next to this template."""
    skills_root = Path(__file__).resolve().parents[1].parent
    return skills_root / skill_name / "scripts"


def load_skill_api(skill_name: str) -> tuple[ModuleType, ModuleType]:
    """Import ``analyze_narrowing`` and ``apply_rewrite_plan`` from *skill_name*.

    Leaves the skill ``scripts/`` directory on ``sys.path`` so the skill's
    sibling imports keep resolving for the rest of the hand-off.
    """
    scripts = skill_scripts_dir(skill_name)
    if not scripts.is_dir():
        raise FileNotFoundError(f"skill scripts not installed: {scripts}")
    scripts_s = str(scripts)
    if scripts_s not in sys.path:
        sys.path.insert(0, scripts_s)
    analyze_mod = _load_module(scripts / "analyze_narrowing.py", "analyze_narrowing")
    apply_mod = _load_module(scripts / "apply_rewrite_plan.py", "apply_rewrite_plan")
    return analyze_mod, apply_mod


def recipe_groups(plan: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Split the final stage into proven / conditional / blocked recipe lists.

    Proven recipes (no outstanding ``requires``) stay proven even when other
    recipes on the same plan are conditional, so a mixed model can apply the
    proven chain while the conditional chain waits for a guarantee.
    """
    stage = final_stage_plan(plan)
    proven: list[dict[str, Any]] = []
    conditional: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    recipes = stage.get("recipes") or []
    if not isinstance(recipes, list):
        return {"proven": [], "conditional": [], "blocked": []}
    for recipe in recipes:
        if not isinstance(recipe, Mapping):
            continue
        entry = dict(recipe)
        status = entry.get("status")
        requires = entry.get("requires") or []
        if status == "blocked":
            blocked.append(entry)
        elif status == "proven" and not requires:
            proven.append(entry)
        elif status == "requires_input_contract" or bool(requires):
            conditional.append(entry)
        elif status == "proven":
            proven.append(entry)
        else:
            blocked.append(entry)
    # Plan-level outstanding requests with no per-recipe contract yet: treat
    # every non-proven recipe as conditional.
    if not conditional and (
        stage.get("input_requirements") or stage.get("input_queries")
    ):
        leftover = [
            dict(recipe)
            for recipe in recipes
            if isinstance(recipe, Mapping)
            and recipe.get("status") != "proven"
            and not (recipe.get("requires") or [])
        ]
        conditional.extend(leftover)
    return {"proven": proven, "conditional": conditional, "blocked": blocked}


def _recipe_names(recipes: Sequence[Mapping[str, Any]]) -> list[str]:
    names: list[str] = []
    for recipe in recipes:
        node = recipe.get("node")
        if isinstance(node, Mapping) and isinstance(node.get("name"), str):
            names.append(node["name"])
    return names


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _unsupported(cap: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(cap, Mapping):
        return []
    ops = cap.get("aie_unsupported_original_ops")
    if isinstance(ops, list):
        return [str(x) for x in ops]
    return []


def _breaks(cap: Mapping[str, Any] | None) -> list[Any]:
    if not isinstance(cap, Mapping):
        return []
    pairs = cap.get("aie_partition_break_pairs")
    return list(pairs) if isinstance(pairs, list) else []


def run_value_range_hand_off(
    *,
    model: Path | str,
    result_dir: Path | str,
    skill_name: str,
    model_sha256: str = "",
    input_guarantees: Mapping[str, Mapping[str, Any]] | None = None,
    fe_flags: Sequence[str] = (),
    hsi_document: Mapping[str, Any] | None = None,
    probe_capability: CapabilityProbe | None = None,
    baseline_capability: Mapping[str, Any] | None = None,
    assume_defined: bool = False,
    assume_no_nan_topk: bool = False,
    summary_path: Path | str | None = None,
    hw_dtype_candidates: Sequence[str] = (
        "uint16",
        "int16",
        "uint8",
        "int8",
        "uint32",
        "int32",
    ),
    prefer_hsi: bool = False,
    allow_rewrite: bool = False,
) -> dict[str, Any]:
    """Run analyze → per-chain decide → HSI/rewrite → keep decision.

    *input_guarantees* are already confirmed by the entry skill (or
    ``auto_run_handoffs`` answers). *probe_capability(model, fe_flags,
    hsi_path)* returns a capability mapping with
    ``aie_unsupported_original_ops`` (and optional break pairs). When the
    probe is omitted, HSI coverage is not claimed and rewrite coverage uses
    *baseline_capability* only when provided.

    *prefer_hsi* keeps ``use-hsi-json-file`` when HSI and rewrite cover the
    same addressed chains (host keeps the wide public dtype). Default keeps
    rewrite-only on that tie.

    *allow_rewrite* must be true before any ``apply_rewrite_plan`` call.
    Hand-off consent and input guarantees alone are not enough: the entry
    skill asks whether rewriting the ONNX model is acceptable (HITL), or the
    unattended prompt states that rewrite is allowed. HSI trials still run
    without rewrite consent.

    Returns a result dict (also written to ``result_dir/hand_off_result.json``)
    and records a terminal summary outcome when *summary_path* is set.
    """
    model_path = Path(model)
    out = Path(result_dir)
    out.mkdir(parents=True, exist_ok=True)
    guarantees = {
        name: dict(bounds)
        for name, bounds in (input_guarantees or {}).items()
        if isinstance(bounds, Mapping)
    }
    flags = list(fe_flags)
    result: dict[str, Any] = {
        "model": str(model_path),
        "skill": skill_name,
        "fe_flags": flags,
        "input_guarantees": guarantees,
        "allow_rewrite": bool(allow_rewrite),
        "chains": {"proven": [], "conditional": [], "blocked": [], "waiting": []},
        "kept": "none",
        "rewritten_model": None,
        "hsi_path": None,
        "protected_flag": None,
        "attribution": None,
        "outcome": "no-change",
    }

    try:
        analyze_mod, apply_mod = load_skill_api(skill_name)
    except FileNotFoundError as exc:
        result["outcome"] = "not-installed"
        result["error"] = str(exc)
        return _finish(result, out, summary_path, skill_name, model_sha256)

    analyze = analyze_mod.analyze
    apply_plan = apply_mod.apply_plan

    try:
        initial = analyze(
            model_path,
            assume_defined=assume_defined,
        )
    except Exception as exc:  # noqa: BLE001 — surface as failed hand-off
        result["outcome"] = "failed"
        result["error"] = f"analyze failed: {exc}"
        return _finish(result, out, summary_path, skill_name, model_sha256)

    _write_json(out / "initial-plan.json", initial)
    groups = recipe_groups(initial)
    result["chains"]["proven"] = _recipe_names(groups["proven"])
    result["chains"]["conditional"] = _recipe_names(groups["conditional"])
    result["chains"]["blocked"] = _recipe_names(groups["blocked"])

    baseline = baseline_capability
    if baseline is None and probe_capability is not None:
        try:
            baseline = dict(probe_capability(model_path, flags, None))
        except Exception as exc:  # noqa: BLE001
            result["outcome"] = "failed"
            result["error"] = f"baseline probe failed: {exc}"
            return _finish(result, out, summary_path, skill_name, model_sha256)
    if baseline is not None:
        _write_json(out / "baseline-capability.json", baseline)

    rewrite_covers: list[str] = []
    hsi_covers: list[str] = []
    baseline_unsupported = set(_unsupported(baseline))
    recipe_names = list(
        dict.fromkeys(result["chains"]["proven"] + result["chains"]["conditional"])
    )
    # Attribute and keep-both against the unsupported nodes the hand-off aims
    # to recover, not every helper Cast the analyzer also proves.
    addressed = (
        [name for name in recipe_names if name in baseline_unsupported]
        if baseline_unsupported
        else recipe_names
    )
    rewritten_path: Path | None = None
    hsi_path: Path | None = None
    rewrite_regressed = False
    hsi_regressed = False

    # Proven recipes apply only after explicit rewrite consent.
    if groups["proven"]:
        proven_intended = [
            name
            for name in result["chains"]["proven"]
            if not baseline_unsupported or name in baseline_unsupported
        ] or list(result["chains"]["proven"])
        if not allow_rewrite:
            _write_json(
                out / "rewrite-proven-skipped.json",
                {
                    "reason": "rewrite not consented",
                    "intended": proven_intended,
                },
            )
            result["chains"]["waiting"] = list(
                dict.fromkeys(result["chains"]["waiting"] + proven_intended)
            )
        else:
            (
                rewritten_path,
                rewrite_covers,
                rewrite_regressed,
                attr,
            ) = _apply_and_attribute(
                apply_plan=apply_plan,
                analyze=None,
                model_path=model_path,
                plan=initial,
                node_names=set(result["chains"]["proven"]),
                out=out,
                label="proven",
                flags=flags,
                probe_capability=probe_capability,
                baseline=baseline,
                intended=proven_intended,
                assume_defined=assume_defined,
                assume_no_nan_topk=assume_no_nan_topk,
            )
            if attr is not None:
                result["attribution"] = attr
            if rewritten_path is not None:
                result["rewritten_model"] = str(rewritten_path)

    waiting = list(result["chains"]["conditional"])
    waiting_intended = [
        name
        for name in waiting
        if not baseline_unsupported or name in baseline_unsupported
    ] or list(waiting)
    if groups["conditional"] and not guarantees:
        result["chains"]["waiting"] = list(
            dict.fromkeys(result["chains"]["waiting"] + waiting)
        )
    elif groups["conditional"] and guarantees:
        # HSI trial only when a lossless dtype covers the confirmed guarantee.
        hsi_path, hsi_covers, hsi_regressed = _maybe_hsi_trial(
            guarantees=guarantees,
            hsi_document=hsi_document,
            hw_dtype_candidates=hw_dtype_candidates,
            out=out,
            model_path=model_path,
            flags=flags,
            probe_capability=probe_capability,
            baseline=baseline,
            intended=waiting_intended,
        )
        if hsi_path is not None:
            result["hsi_path"] = str(hsi_path)
            result["protected_flag"] = protected_hsi_flag(hsi_path)

        still_open = [name for name in waiting if name not in hsi_covers]
        if still_open or not hsi_covers:
            # Rerun analyze with confirmed intervals; apply newly proven recipes
            # only when the user accepted model rewriting.
            try:
                confirmed = analyze(
                    model_path,
                    input_ranges=guarantees,
                    assume_defined=assume_defined,
                )
            except Exception as exc:  # noqa: BLE001
                result["outcome"] = "failed"
                result["error"] = f"confirmed analyze failed: {exc}"
                return _finish(result, out, summary_path, skill_name, model_sha256)
            _write_json(out / "confirmed-plan.json", confirmed)
            confirmed_groups = recipe_groups(confirmed)
            newly_proven = _recipe_names(confirmed_groups["proven"])
            result["chains"]["proven"] = list(
                dict.fromkeys(result["chains"]["proven"] + newly_proven)
            )
            if newly_proven and not allow_rewrite:
                _write_json(
                    out / "rewrite-confirmed-skipped.json",
                    {
                        "reason": "rewrite not consented",
                        "intended": newly_proven,
                    },
                )
                result["chains"]["waiting"] = list(
                    dict.fromkeys(
                        result["chains"]["waiting"]
                        + [name for name in waiting if name not in hsi_covers]
                    )
                )
            elif newly_proven:
                source_for_apply = model_path
                # Apply all proven recipes from the confirmed plan onto the
                # original model (one rewritten graph for the hand-off).
                (
                    rewritten_path,
                    rewrite_covers,
                    rewrite_regressed,
                    attr,
                ) = _apply_and_attribute(
                    apply_plan=apply_plan,
                    analyze=None,
                    model_path=source_for_apply,
                    plan=confirmed,
                    node_names=set(newly_proven),
                    out=out,
                    label="confirmed",
                    flags=flags,
                    probe_capability=probe_capability,
                    baseline=baseline,
                    intended=newly_proven,
                    assume_defined=assume_defined,
                    assume_no_nan_topk=assume_no_nan_topk,
                )
                if attr is not None:
                    result["attribution"] = attr
                if rewritten_path is not None:
                    result["rewritten_model"] = str(rewritten_path)
                result["chains"]["waiting"] = [
                    name
                    for name in waiting
                    if name not in rewrite_covers and name not in hsi_covers
                ]
            else:
                result["chains"]["waiting"] = [
                    name
                    for name in waiting
                    if name not in rewrite_covers and name not in hsi_covers
                ]
        else:
            result["chains"]["waiting"] = [
                name for name in result["chains"]["waiting"] if name not in hsi_covers
            ]

    # Combined keep decision when both sides contributed.
    if addressed:
        result["kept"] = keep_rewrite_and_hsi(
            addressed=addressed,
            rewrite_covers=rewrite_covers,
            hsi_covers=hsi_covers,
            rewrite_regressed=rewrite_regressed,
            hsi_regressed=hsi_regressed,
            prefer_hsi=prefer_hsi,
        )
    if result["kept"] == "rewrite-only":
        # Keep hsi_path as an audit of the trial file; do not protect it.
        result["protected_flag"] = None
    elif result["kept"] == "hsi-only":
        result["rewritten_model"] = None
    elif result["kept"] == "none" and result["rewritten_model"] is None:
        result["protected_flag"] = None

    if probe_capability is None and result["rewritten_model"] is not None:
        validation = _check_rewrite_cpu_load(
            model_path, Path(result["rewritten_model"])
        )
        result["runtime_validation"] = validation
        if validation["status"] == "RUNTIME_REGRESSION":
            result["kept"] = "none"
            result["rewritten_model"] = None
            result["outcome"] = "failed"
            result[
                "error"
            ] = f"ONNX Runtime CPU load failed: {validation['rewrite_error']}"
            return _finish(result, out, summary_path, skill_name, model_sha256)

    if result["kept"] in ("rewrite-only", "hsi-only", "keep-both"):
        result["outcome"] = "applied"
    elif result["chains"]["waiting"] and not result["rewritten_model"]:
        result["outcome"] = "no-change"
    elif result["chains"]["blocked"] and not result["rewritten_model"]:
        result["outcome"] = "no-change"

    return _finish(result, out, summary_path, skill_name, model_sha256)


def _check_rewrite_cpu_load(source: Path, rewritten: Path) -> dict[str, str]:
    try:
        import onnxruntime as ort
    except (ImportError, OSError) as exc:
        return {"status": "UNVERIFIED_ORT_MISSING", "error": str(exc)}

    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1

    try:
        ort.InferenceSession(
            str(rewritten), sess_options=options, providers=["CPUExecutionProvider"]
        )
    except Exception as rewrite_error:  # noqa: BLE001 — compare provider load errors
        try:
            ort.InferenceSession(
                str(source), sess_options=options, providers=["CPUExecutionProvider"]
            )
        except Exception as source_error:  # noqa: BLE001 — source needs another runtime
            return {
                "status": "UNVERIFIED_SOURCE",
                "source_error": str(source_error),
                "rewrite_error": str(rewrite_error),
            }
        return {"status": "RUNTIME_REGRESSION", "rewrite_error": str(rewrite_error)}
    return {"status": "PASS"}


def _maybe_hsi_trial(
    *,
    guarantees: Mapping[str, Mapping[str, Any]],
    hsi_document: Mapping[str, Any] | None,
    hw_dtype_candidates: Sequence[str],
    out: Path,
    model_path: Path,
    flags: Sequence[str],
    probe_capability: CapabilityProbe | None,
    baseline: Mapping[str, Any] | None,
    intended: Sequence[str],
) -> tuple[Path | None, list[str], bool]:
    """Write an HSI file when eligible; probe coverage when a probe is given."""
    if hsi_document is None:
        # Build a minimal document from the first guarantee + first eligible dtype.
        built = _hsi_from_guarantees(guarantees, hw_dtype_candidates)
        if built is None:
            return None, [], False
        hsi_document = built
    # Confirm every input with a guarantee is lossless for its hw_dtype.
    inputs = hsi_document.get("inputs") if isinstance(hsi_document, Mapping) else None
    if not isinstance(inputs, list) or not inputs:
        return None, [], False
    for entry in inputs:
        if not isinstance(entry, Mapping):
            return None, [], False
        name = entry.get("tensor_name")
        hw = entry.get("hw_dtype")
        if not isinstance(name, str) or not isinstance(hw, str):
            return None, [], False
        bounds = guarantees.get(name)
        if not isinstance(bounds, Mapping):
            continue
        try:
            lo = bounds["min"]
            hi = bounds["max"]
        except KeyError:
            return None, [], False
        if not hsi_trial_worth_running(guarantee_min=lo, guarantee_max=hi, hw_dtype=hw):
            return None, [], False

    hsi_path = write_hsi_file(out, hsi_document)
    if probe_capability is None:
        # Eligibility only — coverage unknown without a probe.
        return hsi_path, [], False
    try:
        trial = dict(probe_capability(model_path, list(flags), hsi_path))
    except Exception:  # noqa: BLE001
        return hsi_path, [], True
    _write_json(out / "hsi-capability.json", trial)
    before_ops = _unsupported(baseline)
    after_ops = _unsupported(trial)
    attr = attribute_coverage_gain(
        before_unsupported=before_ops,
        after_unsupported=after_ops,
        intended=intended,
        before_breaks=_breaks(baseline),
        after_breaks=_breaks(trial),
    )
    _write_json(out / "hsi-attribution.json", attr)
    if attr["ok"]:
        return hsi_path, list(intended), False
    # HSI ran but left chains uncovered (or regressed) — keep the file for
    # a possible keep-both later only if it covers something useful.
    covered = [
        name for name in intended if name in before_ops and name not in after_ops
    ]
    regressed = bool(attr["newly_unsupported"]) or attr["breaks_grew"]
    return hsi_path, covered, regressed


def _hsi_from_guarantees(
    guarantees: Mapping[str, Mapping[str, Any]],
    hw_dtype_candidates: Sequence[str],
) -> dict[str, Any] | None:
    if not guarantees:
        return None
    inputs: list[dict[str, Any]] = []
    for name, bounds in guarantees.items():
        try:
            lo = bounds["min"]
            hi = bounds["max"]
        except KeyError:
            return None
        dtype = next(
            (
                candidate
                for candidate in hw_dtype_candidates
                if hsi_trial_worth_running(
                    guarantee_min=lo, guarantee_max=hi, hw_dtype=candidate
                )
            ),
            None,
        )
        if dtype is None:
            return None
        inputs.append(
            {
                "tensor_name": name,
                "cpu_dtype": "int64",
                "hw_dtype": dtype,
                "cpu_shape": [],
                "hw_shape": [],
                "cpu_format": "AB",
                "hw_format": "AB",
                "scale_factor": 1,
            }
        )
    return {"inputs": inputs, "outputs": []}


def _apply_node_names(
    plan: Mapping[str, Any], node_names: set[str] | None
) -> set[str] | None:
    """Drop a node-name subset when *plan* has composite ``pre_rewrites``.

    ``apply_rewrite_plan`` rejects a partial apply whenever ``pre_rewrites``
    is non-empty (``Composite observations require the whole plan``). Pass
    ``None`` so the whole plan applies, including float32-copy observations
    used by PointPillars-style coordinate graphs.
    """
    if node_names is None:
        return None
    pre = plan.get("pre_rewrites")
    if isinstance(pre, list) and pre:
        return None
    return node_names


def _apply_and_attribute(
    *,
    apply_plan: Callable[..., Any],
    analyze: Any,
    model_path: Path,
    plan: Mapping[str, Any],
    node_names: set[str],
    out: Path,
    label: str,
    flags: Sequence[str],
    probe_capability: CapabilityProbe | None,
    baseline: Mapping[str, Any] | None,
    intended: Sequence[str],
    assume_defined: bool,
    assume_no_nan_topk: bool,
) -> tuple[Path | None, list[str], bool, dict[str, Any] | None]:
    del analyze  # reserved for future staged re-analyze before apply
    rewritten = out / f"rewritten-{label}.onnx"
    if rewritten.exists():
        rewritten.unlink()
    apply_names = _apply_node_names(plan, node_names)
    try:
        receipt = apply_plan(
            model_path,
            plan,
            rewritten,
            node_names=apply_names,
            assume_defined=assume_defined,
            assume_no_nan_topk=assume_no_nan_topk,
        )
    except Exception as exc:  # noqa: BLE001
        _write_json(out / f"apply-{label}-error.json", {"error": str(exc)})
        return None, [], True, None
    _write_json(out / f"rewrite-receipt-{label}.json", receipt)
    if probe_capability is None:
        # Without a probe, treat applied recipes as covering their node names.
        return rewritten, list(intended), False, None
    try:
        after = dict(probe_capability(rewritten, list(flags), None))
    except Exception as exc:  # noqa: BLE001
        _write_json(out / f"rewrite-probe-{label}-error.json", {"error": str(exc)})
        return rewritten, [], True, None
    _write_json(out / f"rewrite-capability-{label}.json", after)
    attr = attribute_coverage_gain(
        before_unsupported=_unsupported(baseline),
        after_unsupported=_unsupported(after),
        intended=intended,
        before_breaks=_breaks(baseline),
        after_breaks=_breaks(after),
    )
    _write_json(out / f"rewrite-attribution-{label}.json", attr)
    if attr["ok"]:
        return rewritten, list(intended), False, attr
    covered = [
        name
        for name in intended
        if name in _unsupported(baseline) and name not in _unsupported(after)
    ]
    regressed = bool(attr["newly_unsupported"]) or attr["breaks_grew"]
    return rewritten, covered, regressed, attr


def _finish(
    result: dict[str, Any],
    out: Path,
    summary_path: Path | str | None,
    skill_name: str,
    model_sha256: str,
) -> dict[str, Any]:
    _write_json(out / "hand_off_result.json", result)
    if summary_path is not None and model_sha256:
        extra = {
            "kept": result.get("kept"),
            "rewritten_model": result.get("rewritten_model"),
            "hsi": result.get("hsi_path"),
            "protected_flag": result.get("protected_flag"),
            "chains": result.get("chains"),
            "attribution": result.get("attribution"),
        }
        if result.get("error"):
            extra["error"] = result["error"]
        record_handoff_outcome(
            summary_path,
            name=skill_name,
            model_sha256=model_sha256,
            outcome=str(result.get("outcome") or "no-change"),
            result_dir=out,
            **{k: v for k, v in extra.items() if v is not None},
        )
    return result


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(argv: Sequence[str] | None = None) -> int:
    """CLI for entry skills: run the hand-off after consent."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--result-dir", type=Path, required=True)
    parser.add_argument(
        "--skill-name",
        required=True,
        help="Installed sibling skill directory name (from TEMPLATE_HANDOFFS)",
    )
    parser.add_argument("--model-sha256", default="")
    parser.add_argument("--summary", type=Path, default=None)
    parser.add_argument(
        "--guarantees",
        type=Path,
        default=None,
        help="JSON object of confirmed input guarantees",
    )
    parser.add_argument(
        "--hsi-document",
        type=Path,
        default=None,
        help="Optional full HSI JSON to write when eligible",
    )
    parser.add_argument("--fe-flag", action="append", default=[], dest="fe_flags")
    parser.add_argument("--assume-defined", action="store_true")
    parser.add_argument("--assume-no-nan-topk", action="store_true")
    parser.add_argument(
        "--prefer-hsi",
        action="store_true",
        help="On a coverage tie, keep use-hsi-json-file instead of rewrite-only",
    )
    parser.add_argument(
        "--allow-rewrite",
        action="store_true",
        help="User confirmed ONNX model rewriting is acceptable before apply",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    guarantees = None
    if args.guarantees is not None:
        guarantees = json.loads(args.guarantees.read_text(encoding="utf-8"))
    hsi_document = None
    if args.hsi_document is not None:
        hsi_document = json.loads(args.hsi_document.read_text(encoding="utf-8"))
    result = run_value_range_hand_off(
        model=args.model,
        result_dir=args.result_dir,
        skill_name=args.skill_name,
        model_sha256=args.model_sha256,
        input_guarantees=guarantees,
        fe_flags=args.fe_flags,
        hsi_document=hsi_document,
        assume_defined=args.assume_defined,
        assume_no_nan_topk=args.assume_no_nan_topk,
        summary_path=args.summary,
        prefer_hsi=args.prefer_hsi,
        allow_rewrite=args.allow_rewrite,
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("outcome") in {"applied", "no-change"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
