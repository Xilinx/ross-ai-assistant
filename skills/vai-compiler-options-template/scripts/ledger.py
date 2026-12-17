#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Record and compare optimization iterations; pick the best flag set.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/ledger.py" record \\
    --ledger <run_dir>/optimization_ledger.json --record record.json \\
    --product-profile <entry skill>/scripts/<product>_profile.py

An iteration is only reconstructible after the fact if all three of its parts
are stored together: **what was proposed and why** (``IterationRecord.proposal``),
**what was compiled** (``IterationRecord.flags``), and **what came out**
(the metrics plus the ``stop_check`` the termination decision was made on).
``write_iteration_result`` writes exactly that triple next to the iteration's
EP config file, and ``Ledger.evaluate_stop`` computes the termination
metrics here -- deterministically -- rather than leaving the agent to eyeball
"did this improve?" and narrate the answer into a log that is then thrown away.

The ledger file only grows. ``append_record`` (``ledger.py record`` on the
command line) adds one record and keeps every byte of the records before it,
refuses an index that is already recorded, and never writes to a file that is
not a JSON list of records. ``record`` also refuses a ledger path it cannot
read or write, and a record that lacks ``index``, ``flags`` or ``compiled``,
has a key that is not an ``IterationRecord`` field, gives a key more than
once, or gives a field a value of another type than the field's (the metric
fields and ``extra_metrics`` take finite numbers only, ``compile_depth`` only
``null``, ``"capability"`` or ``"full"``), or has a ``partial`` that is not
the shape ``compile_probe.partial_result`` writes or sits on a record that
compiled. It checks a ``proposal`` entry only for having
exactly the ``FlagChange`` keys, and checks no flag value at all. It prints
``{"appended": <index>, "ledger": "<path>"}`` and exits 0, or says on stderr
what it refused and exits 3.

A record names each flag by its canonical name, one key per flag: a key of
the config's flag section stays as it is, and a frontend flag is
``<first frontend key>:<name>``, where the first frontend key is the first
entry of the profile's ``CONFIG_LAYOUT["frontend_keys"]`` (for example
``fe_args:<name>``). ``record`` refuses every key ``config_flags.frontend_name_problems``
names: one that holds a whole frontend token string, a frontend flag named
after another frontend key, and a frontend flag name no token can hold
(empty, or with ``=``, whitespace or a leading quote or bracket).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import textwrap
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from config_flags import frontend_name_problems
from metrics import REGISTRY, canonical_objectives, get_metric
from product_profile import ConfigLayout, ProfileError, load_profile
from protected_flags import same_value

LEDGER_FILE = "optimization_ledger.json"
SUMMARY_FILE = "optimization_summary.json"
GAP_REPORT_FILE = "gap_report.json"
RUN_SETTINGS_FILE = "run_settings.json"
# An iteration's proposal, config and results, in its iteration_<i> dir.
RESULT_FILE = "result.json"
# A time objective's tie among records breaks on the other time, if measured.
_TIE_BREAKS = {"e2e_latency": "npu_latency", "npu_latency": "e2e_latency"}
# A run's optimization goal unless the user's own words ask for another one.
DEFAULT_OPTIMIZATION_GOAL: tuple[str, ...] = ("offload", "npu_latency")
# Without a board no time can be measured.
_NO_BOARD_GOAL: tuple[str, ...] = ("offload",)
# Words that ask for the board's end-to-end time; "inference time" alone does
# not, nor does naming pre- or post-processing without "including".
_E2E_WORDING = re.compile(
    r"end[- ]to[- ]end|\be2e\b|wall[- ]?clock"
    r"|\bincluding (?:the )?(?:host\b|post-? ?processing"
    r"|pre-? ?(?:processing|(?:and|or|/) ?post-? ?processing))",
    re.IGNORECASE,
)
_GOAL_WORDS = {
    "compile": "compile",
    "offload": "offload",
    "npu_latency": "NPU time",
    "e2e_latency": "E2E time",
}


def optimization_goal_label(goal: Sequence[str]) -> str:
    """How the summary and the final report name *goal*, e.g. ``best by
    offload, then NPU time`` for ``DEFAULT_OPTIMIZATION_GOAL``."""
    words = [_GOAL_WORDS.get(o, o) for o in canonical_objectives(goal)]
    return "best by " + ", then ".join(words)


def is_default_goal(goal: Sequence[str], *, board: bool = True) -> bool:
    """Whether *goal* is the default goal, ``DEFAULT_OPTIMIZATION_GOAL``, or
    ``["offload"]`` without a *board*, wherever it adds ``compile``: every
    ranking already puts a compile first, so ``compile`` changes no goal."""
    default = list(DEFAULT_OPTIMIZATION_GOAL if board else _NO_BOARD_GOAL)
    return [o for o in canonical_objectives(goal) if o != "compile"] == default


class GoalError(ValueError):
    """A goal the request did not ask for."""


def resolve_optimization_goal(
    objectives: Sequence[str] | None = None,
    request: str | None = None,
    *,
    board: bool = True,
) -> dict[str, Any]:
    """The run's optimization goal, resolved once from *objectives*:
    ``{"objectives", "label", "request"}``.

    Without *objectives* the goal is ``DEFAULT_OPTIMIZATION_GOAL``, or
    ``["offload"]`` without a *board*, with ``compile`` added anywhere or
    not (``is_default_goal``). Any other goal needs *request*, the user's own
    words that ask for it, and a goal with ``e2e_latency`` needs words that
    ask for the end-to-end time. A prompt hint such as "offload is in scope"
    is not a request. Raises ``GoalError``.
    """
    default = list(DEFAULT_OPTIMIZATION_GOAL if board else _NO_BOARD_GOAL)
    goal = canonical_objectives(objectives) if objectives else default
    words = request.strip() if isinstance(request, str) else ""
    if not is_default_goal(goal, board=board) and not words:
        raise GoalError(
            f"objectives {goal} are not the default goal {default}: give "
            "objectives_request, the user's own words that ask for them"
        )
    if "e2e_latency" in goal and not _E2E_WORDING.search(words):
        raise GoalError(
            f"objectives_request {words!r} does not ask for the end-to-end time: "
            "only words such as 'end-to-end', 'wall-clock' or 'including the "
            "host' ask for e2e_latency"
        )
    return {
        "objectives": goal,
        "label": optimization_goal_label(goal),
        "request": words or None,
    }


class LedgerError(RuntimeError):
    """A ledger file or an index that ``append_record`` refuses, or a ledger
    path or record that ``ledger.py record`` refuses."""


@dataclass
class FlagChange:
    """One proposed flag change, carrying the citation the skill requires.

    The SKILL.md Transparency rule says a proposal without a source path and a
    rationale is incomplete; keeping that structural (rather than prose in the
    agent's table) is what makes it survive into ``result.json``.
    """

    flag: str
    source_path: str  # FlagSpec.path -- the YAML / doc to cite
    default: Any  # the value being deviated from
    value: Any  # the value chosen
    rationale: str


@dataclass
class IterationRecord:
    index: int
    flags: dict[str, Any]
    compiled: bool
    npu_offload_pct: float | None = None
    # Device time covered by the SDK frame; it may cover only one dispatch.
    npu_time_usec: float | None = None
    board_inference_usec: float | None = None
    verdict: str = ""
    # The change proposal that produced ``flags``, and the termination metrics
    # computed once the results were in. Both default-empty so records written
    # by an earlier version of this skill still load.
    proposal: list[FlagChange] = field(default_factory=list)
    stop_check: dict[str, Any] | None = None
    # The depth that ran ("capability" or "full"), why the iteration failed,
    # and the metrics without a field of their own (a capability probe's
    # offload proxy, metrics registered later). Defaulted for the same reason.
    compile_depth: str | None = None
    failure: str | None = None
    extra_metrics: dict[str, float] = field(default_factory=dict)
    # Whether the run unlocked the user-set flags at this record instead of
    # stopping. Written only when true, so a ledger without an unlock reads
    # exactly as before.
    unlocks_user_flags: bool = False
    # What a compile that failed because partitions fell back to the CPU
    # still offloaded, compile_probe.partial_result's numbers. Kept apart
    # from the metric fields, so it never ranks or improves; written only
    # when set.
    partial: dict[str, Any] | None = None
    # The changes the user declined in this iteration's proposal; they count
    # as tried, so no later proposal offers them again. Written only when set.
    declined: list[FlagChange] = field(default_factory=list)
    npu_inference_usec: float | None = None


def _record_dict(record: IterationRecord) -> dict[str, Any]:
    """*record* as the ledger and the summary write it."""
    data = asdict(record)
    if not data["unlocks_user_flags"]:
        del data["unlocks_user_flags"]
    if data["partial"] is None:
        del data["partial"]
    if not data["declined"]:
        del data["declined"]
    if data["npu_inference_usec"] is None:
        del data["npu_inference_usec"]
    return data


def depth_class(record: IterationRecord) -> str:
    """``"capability"`` for a capability probe, else ``"full"``.

    A record without a depth, as older versions wrote them, counts as full.
    """
    return "capability" if record.compile_depth == "capability" else "full"


def flags_key(flags: dict[str, Any]) -> str:
    payload = json.dumps(flags, sort_keys=True).encode()
    return hashlib.sha1(payload).hexdigest()


def flag_delta_count(base: dict[str, Any], candidate: dict[str, Any]) -> int:
    """Number of flags added, changed, or removed relative to ``base``.

    Used to guardrail exploration: keep each proposal within a small budget of
    the current best config instead of changing many flags at once. Values
    compare with ``same_value``, so a bool never equals a number, and a flag
    mapped to ``None`` counts as unset.
    """
    keys = set(base) | set(candidate)
    return sum(1 for k in keys if not same_value(base.get(k), candidate.get(k)))


def primary_objective(objectives: list[str]) -> str:
    """The objective progress is measured against.

    ``compile`` is a precondition rather than something to maximize, so the
    first measurable objective wins; ``compile`` is the fallback.
    """
    for obj in canonical_objectives(objectives):
        if obj in REGISTRY and obj != "compile":
            return obj
    return "compile"


def _normalised_value(rec: IterationRecord, objective: str) -> float | None:
    """Score for ``objective``, sign-flipped so that larger is always better.

    ``None`` when the iteration produced no usable score (it did not compile,
    or the metric was never measured) -- which is treated as "no improvement",
    never as a regression to zero.
    """
    if objective == "compile":
        return 1.0 if rec.compiled else 0.0
    if not rec.compiled:
        return None
    if objective == "npu_latency" and rec.npu_inference_usec is None:
        return None
    metric = get_metric(objective)
    value = metric.value(rec)
    if value is None:
        return None
    return value if metric.higher_is_better else -value


def _band(objective: str, best: float) -> float:
    """How far a normalised value may lie below *best* and still rank as
    equal to it for *objective*."""
    return 0.0 if objective == "compile" else get_metric(objective).band(best)


def _improves(objective: str, value: float, best: float) -> bool:
    """Whether the normalised *value* beats *best* by more than the band."""
    return value - best > _band(objective, best)


def _beats(rec: IterationRecord, best: IterationRecord, objectives: list[str]) -> bool:
    """Whether *rec* ranks above *best* for *objectives* as ``_rank`` ranks
    them, leaving out the tie-break: the first objective on which the two
    differ by more than its band decides, and a record with a value beats
    one without. Equal within every band is no gain."""
    for objective in objectives:
        value = _normalised_value(rec, objective)
        held = _normalised_value(best, objective)
        if value is None or held is None:
            if value is None and held is None:
                continue
            return held is None
        if _improves(objective, value, held):
            return True
        if _improves(objective, held, value):
            return False
    return False


def _rank(
    records: list[IterationRecord], objectives: list[str]
) -> IterationRecord | None:
    """The best of *records* for *objectives*, ``None`` when there are none.

    A compile ranks above a failure and a full compile above a capability
    probe. Then each objective, in priority order, keeps the records within
    its band of the best value among them, so that a difference smaller
    than the noise leaves the decision to the next objective; a record
    without a value drops out when another one has one. A tie left after the
    last objective breaks on the other time (``e2e_latency`` for
    ``npu_latency``, and the other way round) when it is measured, then on
    the earlier record. Each band is anchored at the best value, so the
    result does not depend on the order the records are compared in.

    ``npu_latency`` is the one objective that overrides an objective ranked
    before it. When it is requested, a record without a whole-batch NPU time
    cannot win, even with the highest offload, because the record cannot be
    compared on a time it lacks. A run that asks for ``["offload",
    "npu_latency"]`` therefore does not rank on offload first among all
    records, but among those with a whole-batch time.
    """
    objectives = canonical_objectives(objectives)
    if "npu_latency" in objectives:
        records = [
            r for r in records if _normalised_value(r, "npu_latency") is not None
        ]
    if not records:
        return None
    top = max((r.compiled, depth_class(r) == "full") for r in records)
    pool = [r for r in records if (r.compiled, depth_class(r) == "full") == top]
    for objective in objectives:
        if objective == "compile":
            continue
        scored = [(r, _normalised_value(r, objective)) for r in pool]
        values = [value for _, value in scored if value is not None]
        if not values:
            continue
        best = max(values)
        floor = best - _band(objective, best)
        pool = [r for r, value in scored if value is not None and value >= floor]
    tie_breaks = [
        _TIE_BREAKS[obj]
        for obj in objectives
        if obj in _TIE_BREAKS and _TIE_BREAKS[obj] not in objectives
    ]
    if not tie_breaks:
        return pool[0]

    def tie_key(rec: IterationRecord) -> float:
        value = _normalised_value(rec, tie_breaks[0])
        return float("-inf") if value is None else value

    # max keeps the first of equal keys: the earlier record.
    return max(pool, key=tie_key)


@dataclass
class StopCriteria:
    """The stop metrics agreed with the user in the Startup Interview.

    ``None`` disables a criterion. ``untried_candidates`` is the number of
    proposable, not-yet-tried flags left for the current goal -- the caller
    computes it from the catalog, the ledger tells it what that implies.
    ``latency_unmeasurable`` is the caller's too: the board run a latency
    objective needs has failed, so the run cannot measure what it optimizes.
    ``pending_single_flags`` counts the values a bundle changed that are still
    to be tried alone, and ``pending_lever_values`` the untried values of the
    levers the profile marks ``exhaust``; while there are any of either, the
    no-improvement limit waits.
    """

    target_offload_pct: float | None = None
    max_no_improvement: int | None = 2
    max_iterations: int | None = None
    untried_candidates: int | None = None
    latency_unmeasurable: bool = False
    pending_single_flags: int | None = None
    pending_lever_values: int | None = None


@dataclass
class StopCheck:
    """Outcome of the termination decision, plus the numbers behind it."""

    should_stop: bool
    reasons: list[str]
    metrics: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _record_from_dict(data: dict[str, Any]) -> IterationRecord:
    payload = dict(data)
    proposal = payload.pop("proposal", None) or []
    declined = payload.pop("declined", None) or []
    payload["extra_metrics"] = payload.get("extra_metrics") or {}
    record = IterationRecord(**payload)
    record.proposal = [
        change if isinstance(change, FlagChange) else FlagChange(**change)
        for change in proposal
    ]
    record.declined = [
        change if isinstance(change, FlagChange) else FlagChange(**change)
        for change in declined
    ]
    return record


def _plain_proposal(proposal: list[FlagChange]) -> list[dict[str, Any]]:
    # `load` rehydrates saved proposals into FlagChange, so this only ever sees
    # dataclasses.
    return [asdict(change) for change in proposal]


def write_atomic(path: str | Path, data: str | bytes) -> None:
    """Write *data* (text as UTF-8) to *path* through a temp file next to it
    and ``os.replace``, so that a failed write leaves the previous file whole
    and a reader never sees a truncated one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_iteration_result(
    iteration_dir: str | Path,
    record: IterationRecord,
    objectives: list[str],
    *,
    compile_duration_s: float | None = None,
    board_duration_s: float | None = None,
) -> Path:
    """Write ``<iteration_dir>/result.json``: proposal + config + results.

    Keeps the iteration directory self-describing, so a run can be re-evaluated
    later from its artifacts alone rather than by replaying the agent log.
    ``compile_duration_s`` and ``board_duration_s`` are how long those commands
    ran, when this iteration ran them; a declined iteration has neither.
    """
    path = Path(iteration_dir) / RESULT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    durations = {}
    if compile_duration_s is not None or board_duration_s is not None:
        durations = {
            "compile_duration_s": compile_duration_s,
            "board_duration_s": board_duration_s,
        }
    payload = {
        "index": record.index,
        "objectives": canonical_objectives(objectives),
        "proposal": _plain_proposal(record.proposal),
        **({"declined": _plain_proposal(record.declined)} if record.declined else {}),
        "config": dict(record.flags),
        "results": {
            "compiled": record.compiled,
            "npu_offload_pct": record.npu_offload_pct,
            "npu_time_usec": record.npu_time_usec,
            **(
                {}
                if record.npu_inference_usec is None
                else {"npu_inference_usec": record.npu_inference_usec}
            ),
            "board_inference_usec": record.board_inference_usec,
            "verdict": record.verdict,
            "compile_depth": record.compile_depth,
            "failure": record.failure,
            "extra_metrics": dict(record.extra_metrics),
            **({} if record.partial is None else {"partial": dict(record.partial)}),
            **durations,
        },
        "stop_check": record.stop_check,
    }
    write_atomic(path, json.dumps(payload, indent=2))
    return path


@dataclass
class Ledger:
    path: Path
    records: list[IterationRecord] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self._keys: set[str] = {flags_key(r.flags) for r in self.records}

    def has_tried(self, flags: dict[str, Any]) -> bool:
        return flags_key(flags) in self._keys

    def add(self, record: IterationRecord) -> None:
        self.records.append(record)
        self._keys.add(flags_key(record.flags))

    def best(self, objectives: list[str]) -> IterationRecord | None:
        """The best record for *objectives*, ranked as ``_rank`` says."""
        return _rank(self.records, objectives)

    def best_for_goal(
        self, goal: Sequence[str] = DEFAULT_OPTIMIZATION_GOAL
    ) -> IterationRecord | None:
        """The full compile ``best(goal)`` picks, ``None`` when none qualifies.
        With the default goal that is the most offload, then the lowest
        whole-batch NPU time, among the full compiles that have one.

        ``best`` ranks on the run's objectives instead, an ``e2e_latency``
        run on the board E2E time, so the two can differ.
        """
        full = [r for r in self.records if depth_class(r) == "full"]
        return _rank(full, list(goal))

    def all_failed(self) -> bool:
        """True if iterations were tried but none compiled (bail-out signal)."""
        return bool(self.records) and not any(r.compiled for r in self.records)

    def confirmation(self) -> tuple[IterationRecord, IterationRecord] | None:
        """The latest ``--confirm-best`` record and the capability probe it
        compiled at full depth, ``None`` when the run has none: a full compile
        without a proposal of the flags of an earlier probe that compiled."""
        for index, record in reversed(list(enumerate(self.records))):
            if depth_class(record) != "full" or record.proposal:
                continue
            key = flags_key(record.flags)
            for probe in self.records[:index]:
                if (
                    depth_class(probe) == "capability"
                    and probe.compiled
                    and flags_key(probe.flags) == key
                ):
                    return record, probe
        return None

    def confirm_failed(self) -> bool:
        """Whether the run's latest confirmation failed to compile its probe."""
        found = self.confirmation()
        return found is not None and not found[0].compiled

    def status(self) -> str:
        if not self.records:
            return "empty"
        if self.confirm_failed():
            return "confirm-failed"
        return "ok" if any(r.compiled for r in self.records) else "compile-failed"

    # -- termination metrics -------------------------------------------------

    def _latest_depth(self) -> str | None:
        # A capability proxy and a full compile's score do not compare, so
        # progress is measured among the records of the latest record's depth.
        return depth_class(self.records[-1]) if self.records else None

    def _running_best(
        self, objectives: list[str]
    ) -> list[tuple[IterationRecord | None, bool]]:
        """Per record, the best of the records before it and whether the
        record became the new best, among the records of the latest depth
        (``None, False`` for the others).

        The first record with a value for the primary objective is the
        baseline. A later one becomes the new best only when it ranks above
        the best before it on every objective in priority order, each with
        its band (``_beats``), so a run of gains within the noise never adds
        up unseen, and a gain on a later objective counts as much as one on
        the primary.
        """
        objectives = canonical_objectives(objectives)
        primary = primary_objective(objectives)
        depth = self._latest_depth()
        walk: list[tuple[IterationRecord | None, bool]] = []
        best: IterationRecord | None = None
        for rec in self.records:
            if depth_class(rec) != depth or (
                "npu_latency" in objectives
                and _normalised_value(rec, "npu_latency") is None
            ):
                walk.append((None, False))
                continue
            if best is None:
                new = _normalised_value(rec, primary) is not None
            else:
                new = _beats(rec, best, objectives)
            walk.append((best, new))
            if new:
                best = rec
        return walk

    def improvement_series(self, objectives: list[str]) -> list[float | None]:
        """Per-iteration gain on the primary objective over the best of the
        *earlier* iterations, as ``_running_best`` picks it.

        A gain on a later objective makes a new best with a gain of about 0
        here. ``None`` for the first scored iteration (it is the baseline),
        for any iteration with no usable score, and for any iteration of
        another depth than the latest one. Shared by ``summary_table`` and
        ``evaluate_stop`` so the table and the stop decision can never
        disagree.
        """
        primary = primary_objective(objectives)
        series: list[float | None] = []
        for rec, (best, _) in zip(self.records, self._running_best(objectives)):
            value = _normalised_value(rec, primary)
            if value is None or best is None:
                series.append(None)
                continue
            held = _normalised_value(best, primary)
            series.append(None if held is None else value - held)
        return series

    def no_improvement_streak(self, objectives: list[str]) -> int:
        """Trailing iterations that did not become a new best, as
        ``_running_best`` decides it.

        Iterations of another depth than the latest one are skipped, and only
        the iterations after the last one that unlocked the user-set flags
        count; they still have to beat the best before that one.
        """
        depth = self._latest_depth()
        streak = 0
        for rec, (_, new) in zip(self.records, self._running_best(objectives)):
            if depth_class(rec) == depth:
                streak = 0 if new else streak + 1
            if rec.unlocks_user_flags:
                streak = 0
        return streak

    def misses(self, objectives: list[str], flag: str) -> int:
        """Trailing iterations that changed *flag* and did not become a new
        best, counted as ``no_improvement_streak`` counts, skipping the
        iterations that did not change *flag*."""
        depth = self._latest_depth()
        misses = 0
        for rec, (_, new) in zip(self.records, self._running_best(objectives)):
            changed = any(change.flag == flag for change in rec.proposal)
            if depth_class(rec) == depth and changed:
                misses = 0 if new else misses + 1
            if rec.unlocks_user_flags:
                misses = 0
        return misses

    def best_offload_pct(self) -> float | None:
        values = [
            r.npu_offload_pct
            for r in self.records
            if r.compiled and r.npu_offload_pct is not None
        ]
        return max(values) if values else None

    def best_offload_estimate_pct(self) -> float | None:
        """The best offload a capability probe that compiled estimated,
        leaving out a probe whose flags a full compile compiled: that
        compile's offload replaces the estimate."""
        confirmed = {
            flags_key(r.flags)
            for r in self.records
            if r.compiled and depth_class(r) == "full"
        }
        values = [
            r.extra_metrics["offload"]
            for r in self.records
            if r.compiled
            and depth_class(r) == "capability"
            and "offload" in r.extra_metrics
            and flags_key(r.flags) not in confirmed
        ]
        return max(values) if values else None

    def evaluate_stop(self, objectives: list[str], criteria: StopCriteria) -> StopCheck:
        """Apply the stop metrics and report the numbers they were applied to.

        Deterministic on purpose: the loop's termination decision, and the
        evidence the final report has to cite for it, are computed here instead
        of being re-derived by eye each iteration.
        """
        objectives = canonical_objectives(objectives)
        objective = primary_objective(objectives)
        metric = get_metric(objective)
        latest = self.records[-1] if self.records else None
        best_offload = self.best_offload_pct()
        best_estimate = self.best_offload_estimate_pct()
        streak = self.no_improvement_streak(objectives)
        series = self.improvement_series(objectives)

        # A probe's estimate reaches the target too: --confirm-best, which
        # follows the stop, compiles that probe at full depth.
        target = criteria.target_offload_pct
        known = [v for v in (best_offload, best_estimate) if v is not None]
        target_gap = None if target is None or not known else target - max(known)
        target_reached = target_gap is not None and target_gap <= 0

        metrics: dict[str, Any] = {
            "iterations": len(self.records),
            "compiled_count": sum(1 for r in self.records if r.compiled),
            "objectives": list(objectives),
            "primary_objective": objective,
            "primary_metric": metric.field or metric.name,
            "latest_value": (
                None
                if latest is None or objective == "compile"
                else metric.value(latest)
            ),
            "best_offload_pct": best_offload,
            "best_offload_estimate_pct": best_estimate,
            "improvement": series[-1] if series else None,
            "no_improvement_streak": streak,
            "target_offload_pct": target,
            "target_gap": target_gap,
            "target_reached": target_reached,
            "untried_candidates": criteria.untried_candidates,
            "latency_unmeasurable": criteria.latency_unmeasurable,
            "pending_single_flags": criteria.pending_single_flags,
            "pending_lever_values": criteria.pending_lever_values,
        }

        # Pending values hold off the no-improvement limit only while a
        # compiled record has a value to improve on; without one (every
        # compile failed, or no probe gave an estimate) the run never stops.
        measured = any(
            r.compiled and _normalised_value(r, objective) is not None
            for r in self.records
        )
        pending = bool(criteria.pending_single_flags or criteria.pending_lever_values)
        reasons: list[str] = []
        if target_reached:
            reasons.append("target-reached")
        if (
            criteria.max_no_improvement is not None
            and criteria.max_no_improvement > 0
            and streak >= criteria.max_no_improvement
            and not (pending and measured)
        ):
            reasons.append("no-improvement-limit")
        if (
            criteria.max_iterations is not None
            and len(self.records) >= criteria.max_iterations
        ):
            reasons.append("max-iterations")
        if criteria.untried_candidates is not None and criteria.untried_candidates <= 0:
            reasons.append("no-untried-flags")
        if criteria.latency_unmeasurable:
            reasons.append("latency-not-measurable")
        # "all-failed" never stops a run by itself: a run in which nothing
        # compiled goes on until another rule fires, which it then qualifies.
        if reasons and self.all_failed():
            reasons.insert(0, "all-failed")

        return StopCheck(should_stop=bool(reasons), reasons=reasons, metrics=metrics)

    def summary(
        self, objectives: list[str], request: str | None = None
    ) -> dict[str, Any]:
        """Machine-readable run summary. Produced even when nothing compiled.

        ``best`` is only populated when a config actually compiled; on a
        ``compile-failed`` run it is ``None`` but every attempt is still listed
        in ``records`` (with its verdict), so a failed run yields useful output.
        ``confirmation`` is the latest ``--confirm-best`` (``None`` without
        one); when it did not compile, the status is ``confirm-failed``: the
        best is a probe that a full compile just failed.
        ``optimization_goal`` is the run's goal, *objectives*: their
        ``objectives``, ``label`` and *request*, the user's words that asked
        for them (``None`` for the default goal). ``default_goal_best`` is
        ``best_for_goal``'s record for ``DEFAULT_OPTIMIZATION_GOAL``, which a
        run on another goal is compared with, ``None`` without one.
        """
        objectives = canonical_objectives(objectives)
        best = self.best(objectives)
        goal_best = self.best_for_goal()
        compiled_best = best if best is not None and best.compiled else None
        found = self.confirmation()
        confirmation = (
            None
            if found is None
            else {
                "iteration": found[0].index,
                "confirms": found[1].index,
                "compiled": found[0].compiled,
                "failure": found[0].failure,
            }
        )
        return {
            "status": self.status(),
            "confirmation": confirmation,
            "iterations": len(self.records),
            "compiled_count": sum(1 for r in self.records if r.compiled),
            "objectives": list(objectives),
            "best": None if compiled_best is None else _record_dict(compiled_best),
            "optimization_goal": {
                "objectives": list(objectives),
                "label": optimization_goal_label(objectives),
                "request": request,
            },
            "default_goal_best": (
                None
                if goal_best is None
                else {
                    "index": goal_best.index,
                    "flags": dict(goal_best.flags),
                    "npu_time_usec": goal_best.npu_time_usec,
                    "npu_inference_usec": goal_best.npu_inference_usec,
                    "board_inference_usec": goal_best.board_inference_usec,
                    "npu_offload_pct": goal_best.npu_offload_pct,
                }
            ),
            # The termination metrics of the last iteration: why the loop
            # stopped, in the same file as what it stopped on.
            "final_stop_check": self.records[-1].stop_check if self.records else None,
            "records": [_record_dict(r) for r in self.records],
        }

    def write_summary(self, path: str | Path, objectives: list[str]) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, json.dumps(self.summary(objectives), indent=2))
        return path

    def _default_objectives(self) -> list[str]:
        if any(r.npu_offload_pct is not None for r in self.records):
            return ["offload"]
        if any(r.board_inference_usec is not None for r in self.records):
            return ["e2e_latency"]
        return ["compile"]

    def summary_table(self, objectives: list[str] | None = None) -> str:
        """Per-iteration table, including the gain each iteration produced.

        The ``delta`` column is ``improvement_series``, the primary
        objective's gain over the best before each iteration, which
        ``evaluate_stop`` reports too, so the final report's "by how much" is
        read off the table rather than recomputed. Whether an iteration
        improved is decided on every objective: one that became the new best
        on a later objective shows a ``delta`` near 0, and its gain in the
        ``npu_delta`` or ``board_us`` column. A capability probe's offload is
        its offload estimate, marked ``*``. The ``npu_delta`` column is each
        whole-batch NPU time's change against the first nonzero whole-batch
        measurement, in percent, whatever the objective.
        """
        deltas = self.improvement_series(objectives or self._default_objectives())
        npu_base = next(
            (r.npu_inference_usec for r in self.records if r.npu_inference_usec), None
        )
        header = (
            f"{'iter':>4} | {'compiled':>8} | {'offload%':>8} | "
            f"{'npu_us':>10} | {'npu_delta':>9} | {'board_us':>10} | "
            f"{'delta':>8} | verdict"
        )
        lines = [header, "-" * len(header)]
        for r, delta in zip(self.records, deltas):
            if depth_class(r) == "capability":
                proxy = r.extra_metrics.get("offload")
                offload = "" if proxy is None else f"{proxy:.1f}*"
            else:
                offload = (
                    "" if r.npu_offload_pct is None else f"{r.npu_offload_pct:.1f}"
                )
            full_npu = r.npu_inference_usec
            npu = (
                ("n/a" if r.npu_time_usec is not None else "")
                if full_npu is None
                else f"{full_npu:.1f}"
            )
            npu_delta = (
                ""
                if full_npu is None or npu_base is None
                else f"{(full_npu / npu_base - 1) * 100:+.1f}%"
            )
            board = (
                ""
                if r.board_inference_usec is None
                else f"{r.board_inference_usec:.1f}"
            )
            gain = "" if delta is None else f"{delta:+.1f}"
            lines.append(
                f"{r.index:>4} | {str(r.compiled):>8} | {offload:>8} | "
                f"{npu:>10} | {npu_delta:>9} | {board:>10} | {gain:>8} | {r.verdict}"
            )
        return "\n".join(lines)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([_record_dict(r) for r in self.records], indent=2),
            encoding="utf-8",
        )

    def load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.records = [_record_from_dict(d) for d in data]
        self._keys = {flags_key(r.flags) for r in self.records}


# -- append-only writes ------------------------------------------------------


def _read_ledger(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """The text of the ledger at *path* and its records; ``[]`` when missing."""
    if not path.exists():
        return "[]", []
    try:
        text = path.read_bytes().decode("utf-8")
        records = json.loads(text)
    except ValueError as exc:
        raise LedgerError(f"{path}: not a JSON list of records ({exc})") from exc
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise LedgerError(f"{path}: not a JSON list of records")
    return text, records


def load_ledger(path: str | Path) -> Ledger:
    """The ledger at *path*, with no records when the file does not exist.

    Unlike ``Ledger.load``, raises ``LedgerError`` naming *path* for a file
    that cannot be read or is not a JSON list of objects, and naming the
    entry as well for an object that is no record or gives a field a value
    of another type than the field's. A record is checked as ``ledger.py
    record`` checks one, except for the names of its flags, after a null
    ``proposal`` or ``extra_metrics`` reads as empty, as ``Ledger.load``
    reads it.
    """
    path = Path(path)
    try:
        _, data = _read_ledger(path)
    except OSError as exc:
        raise LedgerError(f"{path}: cannot read this ledger: {exc}") from exc
    records: list[IterationRecord] = []
    for position, entry in enumerate(data):
        try:
            record = _record_from_dict(entry)
        except TypeError as exc:
            raise LedgerError(f"{path}: entry {position} is no record ({exc})") from exc
        problems = _record_problems(asdict(record), None)
        if problems:
            raise LedgerError(f"{path}: entry {position}: {'; '.join(problems)}")
        records.append(record)
    return Ledger(path, records)


def _line_ending(text: str) -> str:
    """The line ending *text* uses; without one, the one ``Ledger.save()``
    writes on this platform."""
    if "\r\n" in text:
        return "\r\n"
    return "\n" if "\n" in text else os.linesep


@contextmanager
def _exclusive(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on the lock file next to *path*, so that two
    writers never both read the same ledger and each replace it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(f".{path.name}.lock"), "a+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            lock.seek(0)
            deadline = time.monotonic() + 60
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for ledger lock: {path}"
                        ) from exc
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def append_record(path: str | Path, record: IterationRecord) -> None:
    """Append *record* to the ledger at *path*, keeping the bytes before it.

    A missing ledger gets the bytes ``Ledger.save()`` writes for this one
    record. Otherwise the record replaces the closing bracket of the file's
    JSON list, in the file's own line ending, and the file is swapped in
    atomically, so a reader never sees a partial ledger. Writers take turns
    through the lock file ``.<ledger name>.lock`` next to the ledger, which
    stays, so concurrent appends all land.
    Raises
    ``LedgerError``, and leaves the file as it was, when it is not a JSON list
    of records or already holds ``record.index``.
    """
    path = Path(path)
    if path.is_dir():
        raise IsADirectoryError(f"{path} is a directory, not a ledger file")
    with _exclusive(path):
        text, records = _read_ledger(path)
        if any(r.get("index") == record.index for r in records):
            raise LedgerError(f"{path}: index {record.index} is already recorded")
        entry = textwrap.indent(json.dumps(_record_dict(record), indent=2), "  ")
        tail = (",\n" if records else "\n") + entry + "\n]"
        new_text = text.rstrip()[:-1].rstrip() + tail.replace("\n", _line_ending(text))
        assert json.loads(new_text)[:-1] == records
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_bytes(new_text.encode("utf-8"))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


# -- `ledger.py record` ------------------------------------------------------

_REQUIRED_KEYS = ("index", "flags", "compiled")
_NUMBER_OR_NULL_KEYS = (
    "npu_offload_pct",
    "npu_time_usec",
    "board_inference_usec",
    "npu_inference_usec",
)
_STRING_OR_NULL_KEYS = ("failure",)
# Any depth but "capability" ranks as a full compile, so only these are taken.
_COMPILE_DEPTHS = (None, "capability", "full")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    # json reads NaN, Infinity and -Infinity as floats.
    return _is_int(value) or (isinstance(value, float) and math.isfinite(value))


def _is_stop_check(value: Any) -> bool:
    """Whether *value* has the shape ``StopCheck.as_dict()`` writes."""
    return (
        isinstance(value, dict)
        and set(value) == {f.name for f in fields(StopCheck)}
        and isinstance(value["should_stop"], bool)
        and isinstance(value["reasons"], list)
        and all(isinstance(reason, str) for reason in value["reasons"])
        and isinstance(value["metrics"], dict)
    )


_PARTIAL_COUNTS = ("ops_total", "ops_offloaded", "npu_partitions", "cpu_partitions")
_PARTIAL_PCTS = ("ops_offload_pct", "gops_offload_pct")


def _partial_problems(data: dict[str, Any]) -> list[str]:
    """Why the ``partial`` of the record *data* is not one that
    ``compile_probe.partial_result`` writes for a compile that failed."""
    partial = data.get("partial")
    if partial is None:
        return []
    shape = (
        "partial must be null or an object with failed_partitions, a non-empty "
        f"list of names, and {', '.join(_PARTIAL_COUNTS + _PARTIAL_PCTS)} as "
        "finite numbers or null"
    )
    if not isinstance(partial, dict):
        return [f"{shape}, got {partial!r}"]
    failed = partial.get("failed_partitions")
    if (
        not isinstance(failed, list)
        or not failed
        or not all(isinstance(name, str) for name in failed)
        or any(
            partial.get(key) is not None and not _is_finite_number(partial[key])
            for key in _PARTIAL_COUNTS + _PARTIAL_PCTS
        )
    ):
        return [f"{shape}, got {partial!r}"]
    if data.get("compiled") is True:
        return ["partial: only a record that did not compile has one"]
    return []


def _record_problems(data: Any, layout: ConfigLayout | None) -> list[str]:
    """Why *data* is not one record that ``ledger.py record`` appends; the
    names of its flags are checked against *layout* only when it is given."""
    if not isinstance(data, dict):
        return ["the file must hold one record, a JSON object"]
    known = [f.name for f in fields(IterationRecord)]
    problems: list[str] = []
    unknown = sorted(set(data) - set(known))
    if unknown:
        problems.append(f"unknown keys {unknown}: a record has only the keys {known}")
    problems += [f"missing key {key!r}" for key in _REQUIRED_KEYS if key not in data]
    if "index" in data and not (_is_int(data["index"]) and data["index"] >= 0):
        problems.append(f"index must be an int >= 0, got {data['index']!r}")
    flags = data.get("flags", {})
    if not isinstance(flags, dict):
        problems.append(f"flags must be an object, got {flags!r}")
    elif layout is not None:
        problems += frontend_name_problems(flags, layout)
    if not isinstance(data.get("compiled", False), bool):
        problems.append(f"compiled must be true or false, got {data['compiled']!r}")
    if not isinstance(data.get("unlocks_user_flags", False), bool):
        problems.append(
            "unlocks_user_flags must be true or false, "
            f"got {data['unlocks_user_flags']!r}"
        )
    for key in _NUMBER_OR_NULL_KEYS:
        if data.get(key) is not None and not _is_finite_number(data[key]):
            problems.append(f"{key} must be a finite number or null, got {data[key]!r}")
    if not isinstance(data.get("verdict", ""), str):
        problems.append(f"verdict must be a string, got {data['verdict']!r}")
    change_keys = [f.name for f in fields(FlagChange)]
    for key in ("proposal", "declined"):
        changes = data.get(key, [])
        if not isinstance(changes, list) or not all(
            isinstance(change, dict) and set(change) == set(change_keys)
            for change in changes
        ):
            problems.append(
                f"{key} must be a list of changes with exactly the keys {change_keys}"
            )
    if data.get("stop_check") is not None and not _is_stop_check(data["stop_check"]):
        stop_keys = [f.name for f in fields(StopCheck)]
        problems.append(
            f"stop_check must be null or an object with exactly the keys {stop_keys},"
            " where should_stop is true or false, reasons a list of strings and"
            " metrics an object"
        )
    if data.get("compile_depth") not in _COMPILE_DEPTHS:
        problems.append(
            "compile_depth must be null, 'capability' or 'full', "
            f"got {data['compile_depth']!r}"
        )
    for key in _STRING_OR_NULL_KEYS:
        if data.get(key) is not None and not isinstance(data[key], str):
            problems.append(f"{key} must be a string or null, got {data[key]!r}")
    problems += _partial_problems(data)
    extra = data.get("extra_metrics", {})
    if not isinstance(extra, dict) or not all(
        isinstance(name, str) and _is_finite_number(value)
        for name, value in extra.items()
    ):
        problems.append("extra_metrics must map metric names to finite numbers")
    return problems


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object, refusing a key it gives more than once: ``json`` would
    keep only the last, and the ledger cannot take a record back."""
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"the key {key!r} is given more than once")
        obj[key] = value
    return obj


def _read_record(path: Path, layout: ConfigLayout) -> IterationRecord:
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys
        )
    except (OSError, ValueError) as exc:
        raise LedgerError(f"{path}: cannot read a record: {exc}") from exc
    problems = _record_problems(data, layout)
    if problems:
        raise LedgerError(f"{path}: {'; '.join(problems)}")
    return _record_from_dict(data)


def _append(path: Path, record: IterationRecord) -> None:
    """``append_record``, raising ``LedgerError`` for an ``OSError`` on the
    ledger *path*: a directory, a path under a regular file, or a file that
    cannot be read or written."""
    try:
        append_record(path, record)
    except OSError as exc:
        raise LedgerError(f"{path}: cannot append to this ledger: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="command", required=True)
    record_cmd = commands.add_parser(
        "record",
        help="append one record to a ledger",
        description="Append the record in --record to --ledger without "
        "rewriting the records before it.",
    )
    record_cmd.add_argument(
        "--ledger",
        type=Path,
        required=True,
        help="the ledger, e.g. <run_dir>/optimization_ledger.json",
    )
    record_cmd.add_argument(
        "--record", type=Path, required=True, help="JSON file holding the record"
    )
    record_cmd.add_argument(
        "--product-profile",
        type=Path,
        required=True,
        help="product profile of the calling entry skill (e.g. its scripts/*_profile.py)",
    )
    args = ap.parse_args(argv)
    try:
        profile = load_profile(args.product_profile)
        record = _read_record(args.record, profile.config_layout)
        _append(args.ledger, record)
    except (ProfileError, LedgerError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    print(json.dumps({"appended": record.index, "ledger": str(args.ledger)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
