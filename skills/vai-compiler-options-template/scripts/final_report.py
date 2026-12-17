#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Write a run's final report: ``<run_dir>/final_report.md``.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/final_report.py" \\
    --run-dir <run_dir> \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    [--notes <notes>.md]

``<run_dir>`` is the directory both CLIs printed as ``run_dir``: the work
dir for its first run, ``<work_dir>/run-NNN/`` for a later one. The report
covers that run and names the other runs of the work dir. It is built from
the run's ``optimization_summary.json``, ``optimization_ledger.json`` and
``run_settings.json`` alone, so it holds whatever the outputs hold when it
runs, and running it again writes the same file:

- a header with the model, device, the goal's label, run dir and status, and
  the user's words that asked for the goal, or that it is the default goal;
- *Iterations*: ``Ledger.summary_table(objectives)``;
- *Best config*: the summary's ``best`` and ``best_config``, its metrics and
  every flag, with the iteration, source path and rationale of each flag
  changed from iteration 0; a failed confirmation or an unconfirmed
  capability probe is said;
- *Best by offload, then NPU time (default goal)*, only when the run ranks on
  another goal and ran the board (the default goal without a board is
  ``["offload"]``): the summary's ``default_goal_best`` the same way, compared with
  the best when it is another iteration;
- *Goals*: one ``- `<objective>`: <VERDICT>: <metric>`` line per objective,
  the best iteration against iteration 0 (or the first iteration with a
  value), with the noise bands of the ranking. ``compile`` is ACHIEVED when
  a config compiled. ``offload`` is ACHIEVED when the best reaches
  ``targets.offload`` (without a target: 100% within its band), PARTIALLY
  when it beats iteration 0 by more than the band, else NOT ACHIEVED. A
  time is ACHIEVED when it beats iteration 0 by more than its band, else
  NOT ACHIEVED;
- *Why the run stopped*: the summary's ``final_stop_check``, its reasons and
  metrics; without a stop rule, that the user stopped the run;
- *The user's flags*: the summary's ``user_flags``;
- *Excluded flags*: who left each flag out and why: the run settings'
  ``excluded_flags``, the user during the run (the summary's
  ``excluded_during_run``) and the product profile's ``EXCLUDED_FLAGS``;
- *Analysis*: the Markdown of ``--notes`` as it is, the prose the agent
  writes (evidence, CPU gap, spills); left out without ``--notes``.

It prints ``{"final_report": "<path>"}`` and exits 0, or says on stderr what
it cannot read or write and exits 3, writing nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ledger import (
    DEFAULT_OPTIMIZATION_GOAL,
    LEDGER_FILE,
    RUN_SETTINGS_FILE,
    SUMMARY_FILE,
    LedgerError,
    is_default_goal,
    load_ledger,
    optimization_goal_label,
    write_atomic,
)
from metrics import board_objectives, get_metric
from product_profile import ProfileError, load_profile
from run_settings import _NUMBERED_RUN, IDENTITY_FILE, _numbered_runs

FINAL_REPORT_FILE = "final_report.md"

_TIMES = {
    "e2e_latency": ("board_inference_usec", "E2E time"),
    "npu_latency": ("npu_inference_usec", "NPU time for the full batch"),
}


class ReportError(RuntimeError):
    """An input of the report that cannot be read, or its file not written."""


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReportError(f"{path}: cannot read {what}: {exc}") from exc


def _code(value: Any) -> str:
    return f"`{json.dumps(value)}`"


def _cell(text: str) -> str:
    """*text* as one cell of a Markdown table row."""
    return text.replace("|", "\\|").replace("\n", " ")


def _offload(record: Mapping[str, Any]) -> tuple[float | None, bool]:
    """The offload of *record* and whether it is a capability probe's
    estimate."""
    if record.get("compile_depth") == "capability":
        return (record.get("extra_metrics") or {}).get("offload"), True
    return record.get("npu_offload_pct"), False


def _metrics_text(record: Mapping[str, Any]) -> str:
    offload, estimate = _offload(record)
    parts = []
    if offload is not None:
        parts.append(f"offload {offload:.1f}%" + (" (estimate)" if estimate else ""))
    for field, label in _TIMES.values():
        if record.get(field) is not None:
            parts.append(f"{label} {record[field]:.1f} us")
    return ", ".join(parts) if parts else "no metrics"


def _setter(
    records: Sequence[Mapping[str, Any]], upto: int, flag: str, value: Any
) -> Mapping[str, Any] | None:
    """The change of the latest record up to iteration *upto* whose
    proposal set *flag* to *value*."""
    found = None
    for record in records:
        if record["index"] > upto:
            continue
        for change in record.get("proposal") or []:
            if change["flag"] == flag and change["value"] == value:
                found = {**change, "iteration": record["index"]}
    return found


def _flags_table(
    flags: Mapping[str, Any], index: int, records: Sequence[Mapping[str, Any]]
) -> list[str]:
    baseline = records[0]["flags"] if records else {}
    lines = ["| flag | value | vs iteration 0 |", "|---|---|---|"]
    for flag in sorted(set(flags) | set(baseline)):
        value = flags.get(flag)
        start = baseline.get(flag)
        if flag in flags and flag in baseline and value == start:
            how = "unchanged"
        else:
            was = "unset" if flag not in baseline else _code(start)
            change = _setter(records, index, flag, value)
            how = f"was {was}"
            if change is not None:
                how += (
                    f"; set in iteration {change['iteration']}: "
                    f"{change['rationale']} ({change['source_path']})"
                )
        shown = "unset" if flag not in flags else _code(value)
        lines.append(f"| `{flag}` | {_cell(shown)} | {_cell(how)} |")
    return lines


def _best_section(summary: Mapping[str, Any]) -> list[str]:
    lines = ["## Best config", ""]
    best = summary.get("best")
    records = summary.get("records") or []
    confirmation = summary.get("confirmation")
    if best is None:
        if summary.get("compiled_count"):
            lines.append("There is no best config: no full-batch timing was available.")
        else:
            lines.append(
                f"No configuration compiled (status `{summary.get('status')}`), "
                "so there is no best config."
            )
        return lines
    path = summary.get("best_config")
    if summary.get("status") == "confirm-failed" and confirmation is not None:
        lines.append(
            f"Iteration {best['index']} is a capability probe whose full compile, "
            f"iteration {confirmation['iteration']}, failed: "
            f"{confirmation.get('failure')}. `best/` holds no config; the probe's "
            f"config is `{confirmation.get('config')}`, which passed only the "
            "frontend check."
        )
    else:
        lines.append(f"Iteration {best['index']}, `{path}`: {_metrics_text(best)}.")
        if best.get("compile_depth") == "capability":
            lines.append("")
            lines.append("It is a capability probe that no full compile confirmed.")
    lines += ["", *_flags_table(best["flags"], best["index"], records)]
    return lines


def _optimization_goal(summary: Mapping[str, Any]) -> tuple[list[str], str, Any]:
    """The run's goal (the objectives it ranks on), its label and the user's
    words that asked for it; a summary that predates the recorded goal has
    its objectives alone."""
    goal = summary.get("optimization_goal") or {}
    objectives = list(
        summary.get("objectives") or goal.get("objectives") or DEFAULT_OPTIMIZATION_GOAL
    )
    label = goal.get("label")
    if not label or list(goal.get("objectives") or []) != objectives:
        label = optimization_goal_label(objectives)
    return objectives, label, goal.get("request")


def _goal_lines(summary: Mapping[str, Any], *, board: bool = True) -> list[str]:
    """Who chose the run's goal; *board* says whether the run had a board,
    which decides the default goal."""
    objectives, label, request = _optimization_goal(summary)
    if request:
        return [f"Goal requested by the user: “{request}”."]
    if is_default_goal(objectives, board=board):
        return [
            f"The run ranks on the default goal, {label}: the request asked for "
            "no other."
        ]
    return [f"The run ranks on {label}; the summary records no request for it."]


def _goal_best(summary: Mapping[str, Any]) -> Any:
    """The default goal's pick, under its legacy key ``best_npu`` in a
    summary written before the goal was recorded."""
    if "default_goal_best" in summary:
        return summary["default_goal_best"]
    return summary.get("best_npu")


def _goal_best_section(summary: Mapping[str, Any], *, board: bool = True) -> list[str]:
    """The default goal's pick, for comparison, when the run ranks on another
    goal; nothing for a run on the default goal (with or without a *board*),
    whose best it is, nor for a run that never ran the board, which measured
    no NPU time to compare."""
    objectives, _, _ = _optimization_goal(summary)
    if is_default_goal(objectives, board=board) or not board_objectives(objectives):
        return []
    label = optimization_goal_label(DEFAULT_OPTIMIZATION_GOAL)
    lines = [f"## {label[:1].upper()}{label[1:]} (default goal)", ""]
    pick = _goal_best(summary)
    best = summary.get("best")
    if pick is None:
        lines.append("No full compile measured NPU time for the full batch.")
        return lines
    lines.append(
        f"Iteration {pick['index']}, `{pick.get('config')}`: {_metrics_text(pick)}. "
        "It is the full compile the default goal ranks first, for comparison "
        "with this run's goal."
    )
    if best is not None and best["index"] == pick["index"]:
        lines += ["", "It is the same iteration as `best/`."]
        return lines
    if best is not None:
        lines += [
            "",
            f"It is not the `best/` iteration ({best['index']}): "
            f"`best/` has {_metrics_text(best)}.",
        ]
    lines += [
        "",
        *_flags_table(pick["flags"], pick["index"], summary.get("records") or []),
    ]
    return lines


def _reference(
    records: Sequence[Mapping[str, Any]], value_of: Any
) -> tuple[Mapping[str, Any], float] | None:
    """Iteration 0, else the first record with a value, and its value."""
    for record in records:
        value = value_of(record)
        if value is not None:
            return record, value
    return None


def _goal_line(
    objective: str,
    summary: Mapping[str, Any],
    target: float | None,
) -> str:
    best = summary.get("best")
    records = [r for r in summary.get("records") or [] if r.get("compiled")]
    head = f"- `{objective}`:"
    if objective == "compile":
        compiled = best or next(iter(records), None)
        if compiled is None:
            return (
                f"{head} NOT ACHIEVED: none of {summary.get('iterations')} "
                "iterations compiled"
            )
        return f"{head} ACHIEVED: iteration {compiled['index']} compiled"
    if best is None:
        if summary.get("compiled_count"):
            return f"{head} NOT ACHIEVED: whole-batch NPU timing unavailable"
        return f"{head} NOT ACHIEVED: no configuration compiled"
    if objective == "offload":
        value, _ = _offload(best)
        ref = _reference(records, lambda r: _offload(r)[0])
        if value is None or ref is None:
            return f"{head} NOT ACHIEVED: the best iteration has no offload"
        band = get_metric("offload").band(value)
        goal = 100.0 - band if target is None else target
        if value >= goal:
            verdict = "ACHIEVED"
        elif value - ref[1] > band:
            verdict = "PARTIALLY"
        else:
            verdict = "NOT ACHIEVED"
        aim = "no target" if target is None else f"target {target:.1f}%"
        return (
            f"{head} {verdict}: {value:.1f}% at iteration {best['index']} vs "
            f"{ref[1]:.1f}% at iteration {ref[0]['index']}; {aim}"
        )
    field, label = _TIMES[objective]
    value = best.get(field)
    ref = _reference(records, lambda r: r.get(field))
    if value is None or ref is None:
        return f"{head} NOT ACHIEVED: the best iteration has no {label}"
    band = get_metric(objective).band(value)
    change = (value / ref[1] - 1) * 100 if ref[1] else 0.0
    verdict = "ACHIEVED" if ref[1] - value > band else "NOT ACHIEVED"
    line = (
        f"{head} {verdict}: {value:.1f} us at iteration {best['index']} vs "
        f"{ref[1]:.1f} us at iteration {ref[0]['index']} ({change:+.1f}%)"
    )
    if verdict == "NOT ACHIEVED" and value < ref[1]:
        line += ", within the noise band"
    if objective == "npu_latency" and best.get("board_inference_usec") is not None:
        line += f"; E2E time {best['board_inference_usec']:.1f} us, not ranked on"
    return line


def _goals_section(
    summary: Mapping[str, Any], settings: Mapping[str, Any]
) -> list[str]:
    targets = settings.get("targets") or {}
    target = targets.get("offload")
    lines = ["## Goals", ""]
    lines += [
        _goal_line(objective, summary, target)
        for objective in summary.get("objectives") or []
    ]
    lines += [
        "",
        "Each verdict compares the best iteration with iteration 0, or with the "
        "first iteration that has the value, within the noise bands the ranking "
        "uses (offload 0.05 percentage points, times 2%).",
    ]
    return lines


_STOP_METRICS = (
    ("no_improvement_streak", "no-improvement streak"),
    ("untried_candidates", "untried candidates"),
    ("best_offload_pct", "best offload %"),
    ("target_gap", "target gap"),
    ("pending_single_flags", "values to try alone"),
    ("pending_lever_values", "lever values to try"),
)


def _stop_section(summary: Mapping[str, Any]) -> list[str]:
    lines = ["## Why the run stopped", ""]
    stop = summary.get("final_stop_check")
    if stop is None:
        lines.append("No iteration was recorded.")
        return lines
    reasons = ", ".join(f"`{r}`" for r in stop.get("reasons") or [])
    metrics = stop.get("metrics") or {}
    if not stop.get("should_stop"):
        lines.append(
            "No stop rule fired after the last iteration (`should_stop` false): "
            "the user stopped the run."
        )
        if reasons:
            lines.append(f"Its stop check held {reasons}.")
        return lines
    count = metrics.get("iterations", summary.get("iterations"))
    lines.append(f"Stopped on {reasons} after {count} iterations.")
    shown = [
        f"{label} {metrics[key]}"
        for key, label in _STOP_METRICS
        if metrics.get(key) is not None
    ]
    if shown:
        lines += ["", f"From `final_stop_check.metrics`: {', '.join(shown)}."]
    return lines


def _user_flags_section(summary: Mapping[str, Any]) -> list[str]:
    lines = ["## The user's flags", ""]
    user = summary.get("user_flags") or {}
    replaced = user.get("replaced_at_start") or []
    changed = user.get("changed") or []
    kept = user.get("kept") or []
    if not (replaced or changed or kept):
        lines.append("The user's config set no flags.")
        return lines
    lines += [
        f"- `{e['flag']}`: replaced at the start, {_code(e['from'])} -> "
        f"{_code(e['to'])} (by {e['by']})"
        for e in replaced
    ]
    lines += [
        f"- `{e['flag']}`: changed by the best config, {_code(e['from'])} -> "
        f"{_code(e['to'])}, in iteration {e['iteration']}"
        for e in changed
    ]
    lines += [f"- `{e['flag']}`: kept at {_code(e['value'])}: {e['why']}" for e in kept]
    return lines


def _excluded_lines(title: str, excluded: Mapping[str, str]) -> list[str]:
    if not excluded:
        return [f"{title}: none."]
    return [f"{title}:", *(f"- `{f}`: {why}" for f, why in sorted(excluded.items()))]


def _excluded_section(
    summary: Mapping[str, Any],
    settings: Mapping[str, Any],
    profile_excluded: Mapping[str, str],
) -> list[str]:
    return [
        "## Excluded flags",
        "",
        *_excluded_lines(
            "By the run settings (`excluded_flags`, from the interview)",
            settings.get("excluded_flags") or {},
        ),
        "",
        *_excluded_lines(
            "By the user during the run (`select_flags.py --exclude`)",
            summary.get("excluded_during_run") or {},
        ),
        "",
        *_excluded_lines("By the product profile (`EXCLUDED_FLAGS`)", profile_excluded),
        "",
        "The catalog's relevance policy holds back further flags; "
        "`select_flags.py --report-only` lists each with its reason.",
    ]


def _other_runs(run_dir: Path) -> list[Path]:
    """The other run directories of the work dir *run_dir* belongs to."""
    work_dir = run_dir.parent if _NUMBERED_RUN.fullmatch(run_dir.name) else run_dir
    runs = [work_dir, *(path for _, path in _numbered_runs(work_dir))]
    return [
        path
        for path in runs
        if path.resolve() != run_dir.resolve() and (path / IDENTITY_FILE).is_file()
    ]


def _run_line(path: Path) -> str:
    try:
        summary = json.loads((path / SUMMARY_FILE).read_text(encoding="utf-8"))
        return (
            f"`{path}` (status `{summary.get('status')}`, "
            f"{summary.get('iterations')} iterations)"
        )
    except (OSError, ValueError, AttributeError):
        return f"`{path}` (no readable summary)"


def build_report(
    run_dir: Path,
    profile_excluded: Mapping[str, str],
    notes: str | None = None,
) -> str:
    """The Markdown of ``final_report.md`` for the run in *run_dir*. Raises
    ``ReportError`` naming a file that cannot be read."""
    summary = _read_json(run_dir / SUMMARY_FILE, "the run summary")
    if not isinstance(summary, dict):
        raise ReportError(f"{run_dir / SUMMARY_FILE}: the run summary is not an object")
    settings_path = run_dir / RUN_SETTINGS_FILE
    settings = (
        _read_json(settings_path, "the run settings") if settings_path.exists() else {}
    )
    try:
        ledger = load_ledger(run_dir / LEDGER_FILE)
    except LedgerError as exc:
        raise ReportError(str(exc)) from exc
    objectives = list(summary.get("objectives") or [])
    # A saved summary can predate whole-batch timing. Its dispatch-only pick
    # is not an NPU latency result, even if the old run wrote a best config.
    goal_key = "default_goal_best" if "default_goal_best" in summary else "best_npu"
    npu_picks = [goal_key, "best"] if "npu_latency" in objectives else [goal_key]
    for key in npu_picks:
        pick = summary.get(key)
        if pick is not None and pick.get("npu_inference_usec") is None:
            summary[key] = None
    model = Path(str(settings.get("model", "?"))).name
    board = settings.get("board") is not None or bool(board_objectives(objectives))
    goal_best = _goal_best_section(summary, board=board)
    lines = [
        f"# Flag-configuration run: {model} ({settings.get('device', '?')}), "
        f"goal: {_optimization_goal(summary)[1]}",
        "",
        f"Run directory: `{run_dir}`. Status `{summary.get('status')}`: "
        f"{summary.get('iterations')} iterations, "
        f"{summary.get('compiled_count')} compiled.",
        "",
        *_goal_lines(summary, board=board),
    ]
    others = _other_runs(run_dir)
    if others:
        lines += [
            "",
            "This report covers this run only. Other runs in the same work dir: "
            + "; ".join(_run_line(path) for path in others)
            + ".",
        ]
    lines += [
        "",
        "## Iterations",
        "",
        "```text",
        ledger.summary_table(objectives),
        "```",
        "",
        "`delta` is the primary objective's gain over the best before the "
        "iteration. `npu_us` is NPU time for the full batch; `npu_delta` "
        "compares it with the first whole-batch measurement. Offload "
        "marked `*` is a capability probe's estimate.",
        "",
        *_best_section(summary),
        "",
        *goal_best,
        *([""] if goal_best else []),
        *_goals_section(summary, settings),
        "",
        *_stop_section(summary),
        "",
        *_user_flags_section(summary),
        "",
        *_excluded_section(summary, settings, profile_excluded),
    ]
    if notes is not None:
        lines += ["", "## Analysis", "", notes.strip()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--run-dir", type=Path, required=True, help="the run_dir the CLIs printed"
    )
    ap.add_argument(
        "--product-profile",
        type=Path,
        required=True,
        help="product profile of the calling entry skill (e.g. its scripts/*_profile.py)",
    )
    ap.add_argument(
        "--notes", type=Path, help="Markdown for the report's Analysis section"
    )
    args = ap.parse_args(argv)
    path = args.run_dir / FINAL_REPORT_FILE
    try:
        profile = load_profile(args.product_profile)
        notes = None
        if args.notes is not None:
            try:
                notes = args.notes.read_text(encoding="utf-8")
            except OSError as exc:
                raise ReportError(
                    f"{args.notes}: cannot read the notes: {exc}"
                ) from exc
        text = build_report(args.run_dir, profile.excluded_flags, notes)
        try:
            write_atomic(path, text)
        except OSError as exc:
            raise ReportError(f"{path}: cannot write the report: {exc}") from exc
    except (ProfileError, ReportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    print(json.dumps({"final_report": str(path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
