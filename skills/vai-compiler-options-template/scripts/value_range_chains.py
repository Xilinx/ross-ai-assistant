# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Per-chain decisions and HSI helpers for a value-range hand-off.

The template offers the hand-off; the entry skill runs the skill's
``analyze_narrowing`` / ``apply_rewrite_plan`` scripts. These helpers turn the
skill's plan JSON into the per-chain actions the template SKILL.md describes
(proven / conditional / blocked), decide when an HSI trial is worth running,
write the HSI file into ``result_dir``, and choose whether rewrite and HSI
stay together.

Pure functions over plan / capability shapes: no compiler, no network, and no
product name.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# Hardware integer dtypes the demonstrator HSI path uses, with inclusive
# representable ranges. Used only for the lossless+sufficient check.
_HW_DTYPE_BOUNDS: dict[str, tuple[int, int]] = {
    "uint8": (0, 255),
    "int8": (-128, 127),
    "uint16": (0, 65535),
    "int16": (-32768, 32767),
    "uint32": (0, 2**32 - 1),
    "int32": (-(2**31), 2**31 - 1),
}


def final_stage_plan(plan: Mapping[str, Any]) -> Mapping[str, Any]:
    """The final ``after_pre_rewrites`` stage of *plan*, or *plan* itself.

    Staged plans nest outstanding requests on the final stage; earlier stages
    are not extra interview requirements.
    """
    current: Mapping[str, Any] = plan
    seen: set[int] = set()
    while True:
        marker = id(current)
        if marker in seen:
            return current
        seen.add(marker)
        nxt = current.get("after_pre_rewrites")
        if not isinstance(nxt, Mapping):
            return current
        current = nxt


def chain_decision(plan: Mapping[str, Any]) -> str:
    """``proven``, ``conditional``, or ``blocked`` for the final stage of *plan*.

    - **blocked**: the stage lists a non-empty ``blocked`` entry.
    - **conditional**: outstanding ``input_requirements`` / ``input_queries``,
      or every recipe still ``requires_input_contract`` / carries ``requires``.
    - **proven**: at least one recipe is ``proven`` (or has no outstanding
      contract) and nothing is blocked.
    """
    stage = final_stage_plan(plan)
    blocked = stage.get("blocked") or []
    if isinstance(blocked, Sequence) and not isinstance(blocked, (str, bytes)):
        if any(blocked):
            return "blocked"
    requirements = stage.get("input_requirements") or []
    queries = stage.get("input_queries") or []
    if _nonempty_list(requirements) or _nonempty_list(queries):
        return "conditional"
    recipes = stage.get("recipes") or []
    if not isinstance(recipes, list) or not recipes:
        return "blocked"
    statuses = [r.get("status") for r in recipes if isinstance(r, Mapping)]
    if any(status == "proven" for status in statuses) and not any(
        status in ("requires_input_contract", "blocked") for status in statuses
    ):
        return "proven"
    if any(
        status == "requires_input_contract"
        or (isinstance(r, Mapping) and r.get("requires"))
        for r, status in zip(recipes, statuses)
    ):
        return "conditional"
    if any(status == "proven" for status in statuses):
        return "proven"
    return "blocked"


def hsi_trial_worth_running(
    *,
    guarantee_min: int | float,
    guarantee_max: int | float,
    hw_dtype: str,
    proof_min: int | float | None = None,
    proof_max: int | float | None = None,
) -> bool:
    """Whether an HSI ``hw_dtype`` trial is worth running for a guarantee.

    True only when *hw_dtype* represents every legal value of the confirmed
    guarantee losslessly and, when a proof interval is given, that dtype's
    range is sufficient for the proof.
    """
    bounds = _HW_DTYPE_BOUNDS.get(hw_dtype.lower())
    if bounds is None:
        return False
    lo, hi = bounds
    if guarantee_min < lo or guarantee_max > hi:
        return False
    if proof_min is not None and proof_min < lo:
        return False
    if proof_max is not None and proof_max > hi:
        return False
    return True


def write_hsi_file(result_dir: Path | str, hsi: Mapping[str, Any]) -> Path:
    """Write *hsi* as ``flexmlrt-hsi.json`` under *result_dir*; return the path.

    The hand-off owns the file (no experimental HSI override skill). The next
    run protects ``use-hsi-json-file=<absolute path>``.
    """
    out = Path(result_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "flexmlrt-hsi.json"
    path.write_text(json.dumps(dict(hsi), indent=2) + "\n", encoding="utf-8")
    return path.resolve()


def protected_hsi_flag(hsi_path: Path | str) -> str:
    """Frontend flag that pins the next run to the hand-off's HSI file."""
    return f"use-hsi-json-file={Path(hsi_path).resolve()}"


def attribute_coverage_gain(
    *,
    before_unsupported: Sequence[str],
    after_unsupported: Sequence[str],
    intended: Sequence[str],
    before_breaks: Sequence[Any] | None = None,
    after_breaks: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Whether a rewrite/HSI trial gained exactly the intended unsupported nodes.

    Pass when every *intended* name leaves the unsupported set, no new
    unsupported name appears, and partition-break pairs do not grow. Equal
    unsupported counts alone are not success.
    """
    before = set(before_unsupported)
    after = set(after_unsupported)
    need = set(intended)
    gained = before - after
    newly = after - before
    before_break_set = {
        json.dumps(pair, sort_keys=True) for pair in (before_breaks or [])
    }
    after_break_set = {
        json.dumps(pair, sort_keys=True) for pair in (after_breaks or [])
    }
    breaks_grew = not after_break_set <= before_break_set
    missing = sorted(need - gained)
    ok = not missing and not newly and not breaks_grew and bool(need)
    return {
        "ok": ok,
        "intended": sorted(need),
        "gained": sorted(gained),
        "missing": missing,
        "newly_unsupported": sorted(newly),
        "breaks_grew": breaks_grew,
    }


def keep_rewrite_and_hsi(
    *,
    addressed: Sequence[str],
    rewrite_covers: Sequence[str],
    hsi_covers: Sequence[str],
    rewrite_regressed: bool = False,
    hsi_regressed: bool = False,
    prefer_hsi: bool = False,
) -> str:
    """How to keep rewrite and HSI after a combined trial.

    Returns ``keep-both``, ``rewrite-only``, ``hsi-only``, or ``none``.
    Keep both only when every addressed chain is covered by at least one of
    the two, neither side regressed, and each side covers at least one
    addressed chain the other does not (otherwise the weaker side is dropped).

    When both sides cover the same addressed set, keep rewrite by default so
    the public ONNX carries the narrower dtype. Pass ``prefer_hsi=True`` when
    the host must keep the wide public dtype at the DDR boundary (for example
    PointPillars ``coors_batch`` with ``use-hsi-json-file``).
    """
    if rewrite_regressed and hsi_regressed:
        return "none"
    need = set(addressed)
    rewrite = set(rewrite_covers) & need
    hsi = set(hsi_covers) & need
    if rewrite_regressed:
        rewrite = set()
    if hsi_regressed:
        hsi = set()
    if not need:
        return "none"
    covered = rewrite | hsi
    if covered != need:
        # Keep a side alone only when it covers every addressed chain.
        if rewrite == need:
            return "rewrite-only"
        if hsi == need:
            return "hsi-only"
        return "none"
    only_rewrite = rewrite - hsi
    only_hsi = hsi - rewrite
    if only_rewrite and only_hsi:
        return "keep-both"
    if only_hsi:
        return "hsi-only"
    if only_rewrite:
        return "rewrite-only"
    # Both sides cover the same addressed set.
    if prefer_hsi and hsi == need:
        return "hsi-only"
    return "rewrite-only"


# Terminal outcomes that consume the offer for this model SHA. Matching the
# set in run_iteration._TERMINAL_HANDOFF_OUTCOMES: offered.json is written
# only for these, not for a bare ``offered`` print.
_TERMINAL_HANDOFF_OUTCOMES = frozenset(
    {
        "declined",
        "failed",
        "applied",
        "skipped",
        "not-installed",
        "no-change",
    }
)


def record_handoff_outcome(
    summary_path: Path | str,
    *,
    name: str,
    model_sha256: str,
    outcome: str,
    result_dir: Path | str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Update (or create) the summary's ``handoff`` entry with *outcome*.

    Used when the entry skill declines, skips, fails, or finishes the
    hand-off after the template recorded ``outcome: offered``. Missing summary
    files start from an empty object. For a terminal *outcome*, also writes
    ``offered.json`` under *result_dir* (default ``<run>/handoffs/<name>/``)
    so the same model is not offered again. Returns the handoff entry written.
    """
    path = Path(summary_path)
    try:
        summary = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError, json.JSONDecodeError):
        summary = {}
    if not isinstance(summary, dict):
        summary = {}
    previous = summary.get("handoff")
    entry: dict[str, Any] = {}
    if isinstance(previous, dict):
        entry.update(previous)
    entry.update({"name": name, "model_sha256": model_sha256, "outcome": outcome})
    entry.update(extra)
    summary["handoff"] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if outcome in _TERMINAL_HANDOFF_OUTCOMES:
        dest = (
            Path(result_dir)
            if result_dir is not None
            else path.parent / "handoffs" / name
        )
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "offered.json").write_text(
            json.dumps(
                {
                    "name": name,
                    "model_sha256": model_sha256,
                    "outcome": outcome,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return entry


def _nonempty_list(value: Any) -> bool:
    return isinstance(value, list) and len(value) > 0
