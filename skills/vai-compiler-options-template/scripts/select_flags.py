#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Propose the flags of a run's next iteration, or report every candidate.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/select_flags.py" \\
    --run-settings <work_dir>/run_settings.json \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    [--config <config>] [--user-config <config> | --no-user-config] \\
    [--findings <findings>.json] [--protected-flags <file>] \\
    [--catalog-html <page>] [--report-only] [--exclude FLAG=REASON ...] [-o OUT]

``--exclude`` leaves a flag out of the started run from this proposal on,
recorded in ``<run_dir>/excluded_flags.json`` (``exclude_during_run``),
without making it another run.

Iteration 0 is the baseline, built once and in this order: the flags of the
starting config (``--config``, else the profile's
``baseline_config`` for the run's device), whose device must be the run's;
each user-set flag the starting config lacks, at the user's value; the
profile's ``ANALYSIS_SETTINGS``, which replace what these set; and the
``required`` findings and the protected values, which replace what all of
these set (a flag protected as unset is removed). A required value that
clashes with a protected one, or either one for another device than the
run's, stops the run. The baseline changes nothing.

The user-set flags are those of the user's own config (``--user-config``,
else the starting config) but its device, less the flags a required or
protected value sets and those an analysis setting replaces; with
``--no-user-config`` there are none. A report lists each user-set value
that a required or protected value or an analysis setting replaced.
Every flag of iteration 0 is fixed for the run, except that the user-set
flags are unlocked once a record of the run unlocks them
(``unlocks_user_flags``): their ``user_flag_alternatives`` are then
candidates of the first tier, ``USER_FLAG_TIER``, ahead of every other.

Every later iteration changes up to ``FLAG_BUDGET`` flags of its base: the
best iteration so far when it compiled, else iteration 0. The candidates are
the catalog flags proposable for the objectives in this mode that are neither
fixed nor protected, with a value of the flag's type that a config can hold,
that the base does not have and that no iteration has tried, best first:

 -1  an alternative value of an unlocked user-set flag, by flag in sorted
     order, then in the order of the flag's alternatives
  0  a seed (a ``candidates`` entry of the findings), with its own value, in
     the order of the findings, which states their priority
  1  a flag that names an op type the base iteration left on the CPU, in an
     offload run (read from the iteration's ``*.chained_kernel.tosa.mlir``)
  2  a flag that names an op type of the model
  3  a lever value of the profile for one of the objectives, in lever order
  4  a flag that names such op types only by generic keywords

Flags name op types as ``model_ops.keyword_hits`` finds them, and this
evidence only switches on a bool flag that is off by default. Within a tier,
a flag with more nodes behind it comes first. The proposal takes the first
candidate of each flag, except for a flag whose lever the profile marks
``alone`` (``Lever.alone``): an iteration that changes it changes no other flag
of its base. When it is the best candidate left, the proposal is that flag
alone; when better candidates rank ahead of it, they make a proposal without
it, and it is the proposal of a later iteration. A value an iteration changed
together with other flags is tried again alone, unless the best config holds
it or an iteration already changed it alone. Such a value is only ever
proposed alone: while
any is left, the proposal is the first of them alone, unless an unlocked
user-set flag has a fresh alternative, which still comes first; and the
no-improvement limit waits for them (``pending_single_flags``). It also
waits for the untried values of a lever the profile marks ``exhaust``
(``pending_lever_values``).

A stop check that decides whether to unlock the
user-set flags instead of stopping counts the candidates of tier
``USER_FLAG_TIER`` of ``rank_candidates(..., records=records,
unlocked=True)``: those are their alternatives still untried. Once unlocked,
they rank first, so the next proposal tries up to ``FLAG_BUDGET`` of them
before any other candidate.

Findings are a JSON object ``{"schema_version": 1, "required": [entry],
"candidates": [entry]}``, where an entry is exactly ``{"flag", "value",
"source", "rationale"}``, a flag is listed once in the whole file, and a
required value is never null.

A proposal is written to ``<run_dir>/iteration_<i>/proposal.json``, and the
command prints ``{"status", "index", "proposal", "changes", "run_dir"}`` and
exits 0; when a new run starts in a ``run-NNN`` because the work dir holds
another run, stderr says so. A run's directory keeps a copy of the settings
file the run starts from, as ``run_settings.json``: a new run writes it, and
is refused when another file with other bytes is there already; a resumed
run writes it only when it is missing. With nothing left to propose, the
command prints the proposal, with the status ``exhausted``, writes nothing
and exits 4; a run that stopped (after a ``--confirm-best``, or while the stop
rules of the current settings still fire) prints it with the status
``stopped`` and its ``stop_reasons``, writes nothing and exits 4 too. Every
output says whether the run resumed (``resumed``). ``--report-only`` prints the proposal with the status
``report`` and adds every candidate, the flags the policy holds back, each
seed it dropped and why, the model's custom ops, the user-set flags
(``user_flags``: whether they are locked, their values, the replacements,
their alternatives and the flags kept as they are), and ``not_considered``:
every other catalog flag, with why it is not worth a compile. A flag with
a ranked value is a candidate, not fixed. A flag that stays fixed is not
also excluded. A candidate that needs consent also appears in ``excluded``
with the reason consent is needed. The command writes that JSON to
``<run_dir>/selection_report.json`` and does not claim the run.
``-o OUT`` writes the same JSON to OUT as well. A flag the run's exclusion
list names is reported as ``not considered: <flag> because explicitly
excluded in config``; that line records the exclusion and is not a selection
reason. An input
that cannot be used, an OUT that cannot be written included, stops the
command before it writes anything: every problem goes to stderr, and the
exit code is 3. A proposal that cannot be written, once the run is claimed,
also exits 3, naming its path.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from config_flags import ConfigError, apply_flags, canonical_name, type_problem
from flag_catalog import (
    NEEDS_CONSENT,
    FlagCatalogError,
    FlagSpec,
    excluded_flags,
    held_back,
    proposable,
)
from ledger import IterationRecord, Ledger, LedgerError, StopCriteria
from loop_inputs import (
    FINDINGS_SCHEMA_VERSION,
    BaseState,
    Findings,
    FindingsError,
    LoopInputs,
    Seed,
    base_state,
    claim_run,
    exclude_during_run,
    load_findings,
    load_inputs,
)
from model_ops import ModelLoadError, detect_custom_ops, keyword_hits, op_type_counts
from offload_gap import (
    GENERIC_KEYWORDS,
    GENERIC_MATCH_NOTE,
    find_chained_kernel_mlir,
    offload_gap,
)
from product_profile import ConfigLayout, ProfileError
from protected_flags import ProtectedFlagsError, same_value
from run_settings import RunSettingsError

__all__ = [
    "FINDINGS_SCHEMA_VERSION",
    "FLAG_BUDGET",
    "PROPOSAL_FILE",
    "PROPOSAL_SCHEMA_VERSION",
    "USER_FLAG_TIER",
    "BaseState",
    "Candidate",
    "Findings",
    "FindingsError",
    "LoopInputs",
    "Seed",
    "base_state",
    "claim_run",
    "load_findings",
    "load_inputs",
    "EXPLICIT_EXCLUSION_REASON",
    "NOT_CONSIDERED_REPORT",
    "SELECTION_REPORT_FILE",
    "main",
    "not_considered_report",
    "propose",
    "rank_candidates",
    "reasoning_lines",
    "stop_criteria",
    "stopped_reasons",
    "user_flag_alternatives",
]

FLAG_BUDGET = 3
PROPOSAL_FILE = "proposal.json"
PROPOSAL_SCHEMA_VERSION = 1
# A run exclusion is honored, not chosen. The reason is this exact phrase so a
# check for selection reasoning can leave the line out.
EXPLICIT_EXCLUSION_REASON = "explicitly excluded in config"
SELECTION_REPORT_FILE = "selection_report.json"
NOT_CONSIDERED_REPORT = "report.txt"
_NOT_CONSIDERED_LINE = re.compile(r"^not considered: (\S+) because (\S.*)$")
_NO_VALUE = (
    "no value to try: it is not a bool the model evidence turns on "
    "and not a lever for this run's objectives"
)
_NO_EVIDENCE = "the model and the CPU gap name no op this flag mentions"
_RANKED_NOT_SELECTED = "ranked as a candidate and no iteration selected it"
# The tier of the alternative values of the user-set flags, ahead of every other.
USER_FLAG_TIER = -1

# The catalog types whose user-set flags draw alternatives from the levers,
# the catalog default and the seeds.
_VALUE_TYPES = ("int", "int64_t", "str")
_LOCKED = "user-set flag, locked until the run stalls"
_NO_ALTERNATIVE = "no alternative value known"
_ANALYSIS_KEPT = "an analysis setting, which every iteration keeps"


@dataclass(frozen=True)
class Candidate:
    """A value to try for a flag: its tier, the nodes behind its evidence
    (``covered``), why, its catalog entry, whether it needs consent, and the
    iteration that changed it together with other flags when it is still to
    be tried alone (``alone_after``)."""

    flag: str
    value: Any
    tier: int
    covered: int
    reason: str
    spec: FlagSpec
    needs_consent: bool
    alone_after: int | None = None


# -- ranking -----------------------------------------------------------------


@dataclass(frozen=True)
class _Evidence:
    """What flags are matched against: the op types the base iteration left
    on the CPU, read from ``gap_mlir``, and the op types of the model, each
    with its nodes."""

    gap_mlir: Path | None
    gap: dict[str, int]
    model: dict[str, int]


def _evidence(inputs: LoopInputs, state: BaseState) -> _Evidence:
    gap_mlir = None
    if "offload" in inputs.settings.objectives and state.base_iteration is not None:
        iteration_dir = inputs.run.path / f"iteration_{state.base_iteration}"
        gap_mlir = find_chained_kernel_mlir(iteration_dir)
    gap = {} if gap_mlir is None else {e.op: e.count for e in offload_gap(gap_mlir)}
    model = dict(sorted(op_type_counts(inputs.settings.model).items()))
    return _Evidence(gap_mlir, gap, model)


def _catalog_view(inputs: LoopInputs) -> tuple[dict[str, FlagSpec], frozenset[str]]:
    """The catalog by canonical name, and the names of the flags the policy
    lets the run propose."""
    layout = inputs.product_profile.config_layout
    settings = inputs.settings
    open_specs = proposable(
        inputs.catalog, objectives=settings.objectives, autonomous=settings.autonomous
    )
    return (
        {canonical_name(spec, layout): spec for spec in inputs.catalog},
        frozenset(canonical_name(spec, layout) for spec in open_specs),
    )


def _unwritable(
    config: Mapping[str, Any],
    flags: Mapping[str, Any],
    flag: str,
    value: Any,
    layout: ConfigLayout,
) -> str | None:
    """Why *config*, with *flags*, cannot hold *flag* = *value*, ``None`` when
    it can."""
    try:
        apply_flags(config, {**flags, flag: value}, layout)
    except ConfigError as exc:
        return str(exc)
    return None


@dataclass(frozen=True)
class _Pool:
    """Where candidates come from: the catalog by canonical name, the flags
    proposable in the run, the base the next iteration changes, the records
    whose values count as tried, and whether the run unlocked the user-set
    flags."""

    inputs: LoopInputs
    state: BaseState
    records: Sequence[IterationRecord]
    specs: Mapping[str, FlagSpec]
    open_flags: frozenset[str]
    unlocked: bool

    def why_not(self, flag: str, value: Any) -> str | None:
        """Why *flag* = *value* is no candidate, ``None`` when it is one."""
        inputs, state = self.inputs, self.state
        spec = self.specs.get(flag)
        if spec is None:
            return f"{flag} is not a flag of the {inputs.product_profile.name} catalog"
        if flag not in self.open_flags:
            settings = inputs.settings
            return held_back(
                spec, objectives=settings.objectives, autonomous=settings.autonomous
            )
        user_set = flag in inputs.user_flags
        if user_set and not self.unlocked:
            return _LOCKED
        if flag in inputs.fixed_flags and not user_set:
            return f"fixed for this run at {inputs.fixed_flags[flag]!r}"
        protected = inputs.settings.protected_flags.get(flag)
        if protected is not None:
            kept = "unset" if protected.value is None else repr(protected.value)
            return f"protected as {kept} ({protected.source})"
        problem = type_problem(flag, value, inputs.types) or _unwritable(
            state.base_config,
            state.base_flags,
            flag,
            value,
            inputs.product_profile.config_layout,
        )
        if problem is not None:
            return problem
        if flag in state.base_flags and same_value(state.base_flags[flag], value):
            return f"the base config already sets {value!r}"
        if (
            any(
                flag in record.flags and same_value(record.flags[flag], value)
                for record in self.records
            )
            and _bundled_only(self.records, flag, value) is None
        ):
            return f"{flag}={value!r} was already tried in this run"
        for record in self.records:
            if any(
                change.flag == flag and same_value(change.value, value)
                for change in record.declined
            ):
                return f"{flag}={value!r} was declined in iteration {record.index}"
        return None

    def candidate(
        self, flag: str, value: Any, tier: int, covered: int, reason: str
    ) -> Candidate:
        spec = self.specs[flag]
        consent = spec.relevance == NEEDS_CONSENT
        return Candidate(flag, value, tier, covered, reason, spec, consent)


def _bundled_only(
    records: Sequence[IterationRecord], flag: str, value: Any
) -> int | None:
    """The first record that changed *flag* to *value* together with other
    flags, when no record has changed it alone; ``None`` otherwise. A value
    the best config holds is never a candidate, so this only matters for a
    bundle that did not become the best."""

    def changes(record: IterationRecord) -> bool:
        return any(
            change.flag == flag and same_value(change.value, value)
            for change in record.proposal
        )

    if any(len(record.proposal) == 1 and changes(record) for record in records):
        return None
    bundles = (r.index for r in records if len(r.proposal) > 1 and changes(r))
    return next(bundles, None)


def _keyword_candidates(pool: _Pool, evidence: _Evidence) -> list[Candidate]:
    """True for each proposable bool flag that is off by default and names op
    types: at tier 1 for those the base left on the CPU, 2 for those of the
    model, and 4 for either when it names them by generic keywords only."""
    left = f"iteration {pool.state.base_iteration} left {{}} on the CPU"
    sources = ((1, evidence.gap, left), (2, evidence.model, "the model has {}"))
    found: list[Candidate] = []
    for flag in sorted(pool.open_flags - set(pool.inputs.user_flags)):
        spec = pool.specs[flag]
        off = spec.default is None or same_value(spec.default, False)
        if spec.type != "bool" or not off or pool.why_not(flag, True) is not None:
            continue
        for tier, counts, what in sources:
            hits = keyword_hits(spec, counts)
            ops = sorted(
                {op for named in hits.values() for op in named},
                key=lambda op: (-counts[op], op),
            )
            if not ops:
                continue
            specific = bool(set(hits) - GENERIC_KEYWORDS)
            listed = ", ".join(f"{op} x{counts[op]}" for op in ops)
            keywords = ", ".join(repr(keyword) for keyword in sorted(hits))
            reason = f"{what.format(listed)}; {spec.name} mentions {keywords}"
            found.append(
                pool.candidate(
                    flag,
                    True,
                    tier if specific else 4,
                    sum(counts[op] for op in ops),
                    reason if specific else reason + GENERIC_MATCH_NOTE,
                )
            )
    return found


def _lever_candidates(pool: _Pool) -> list[tuple[int, Candidate]]:
    """Each lever value for one of the objectives on the run's device, with
    its place among the lever's values."""
    objectives = pool.inputs.settings.objectives
    device = pool.inputs.settings.device
    found: list[tuple[int, Candidate]] = []
    for flag, lever in pool.inputs.product_profile.levers.items():
        served = [
            objective for objective in lever.objectives if objective in objectives
        ]
        if not served or flag in pool.inputs.user_flags:
            continue
        reason = f"{', '.join(served)} lever: {lever.reason}"
        found += [
            (position, pool.candidate(flag, value, 3, 0, reason))
            for position, value in enumerate(lever.values_for(device))
            if pool.why_not(flag, value) is None
        ]
    return found


def _started_with(inputs: LoopInputs, flag: str) -> Any:
    """The value the user-set *flag* has in iteration 0, ``None`` when
    iteration 0 leaves it unset, as it does a JSON-null user value the
    starting config lacks."""
    return inputs.fixed_flags.get(flag)


def _alternative_sources(
    inputs: LoopInputs, name: str, spec: FlagSpec, current: Any
) -> list[tuple[Any, str]]:
    """The values to try instead of *current* for the user-set flag *name*,
    in order and each with where it comes from, before any check."""
    if spec.type == "bool":
        return (
            [(not current, "the opposite value")] if isinstance(current, bool) else []
        )
    if spec.type not in _VALUE_TYPES:
        return []
    lever = inputs.product_profile.levers.get(name)
    sources: list[tuple[Any, str]] = []
    if lever is not None:
        sources += [
            (value, f"a lever value: {lever.reason}")
            for value in lever.values_for(inputs.settings.device)
        ]
    sources.append((spec.default, "the catalog default"))
    sources += [
        (seed.value, f"a seed from {seed.source}: {seed.rationale}")
        for seed in inputs.findings.seeds
        if seed.flag == name
    ]
    return sources


def _user_flag_options(inputs: LoopInputs) -> dict[str, list[tuple[Any, str]]]:
    """The ``user_flag_alternatives``, each with where it comes from."""
    specs, open_flags = _catalog_view(inputs)
    layout = inputs.product_profile.config_layout
    options: dict[str, list[tuple[Any, str]]] = {}
    for name in sorted(inputs.user_flags):
        kept: list[tuple[Any, str]] = []
        options[name] = kept
        spec = specs.get(name)
        if spec is None or name not in open_flags:
            continue
        if name in inputs.product_profile.analysis_settings:
            continue
        current = _started_with(inputs, name)
        for value, why in _alternative_sources(inputs, name, spec, current):
            if (
                type_problem(name, value, inputs.types) is None
                and not same_value(value, current)
                and not any(same_value(value, other) for other, _ in kept)
                and _unwritable(
                    inputs.zero_config, inputs.fixed_flags, name, value, layout
                )
                is None
            ):
                kept.append((value, why))
    return options


def user_flag_alternatives(inputs: LoopInputs) -> dict[str, list[Any]]:
    """The values an unlocked user-set flag may take instead of the one it
    started with, by flag in sorted order; an empty list keeps the flag.

    A bool flag has the opposite value; an ``int``, ``int64_t`` or ``str``
    flag has the profile's lever values for it, then the catalog default,
    then the seeds of the findings for it. Each value has the flag's type,
    comes once (``same_value``), is not the value the flag started with, and
    is one a config can hold. A flag the policy holds back, an analysis
    setting and a flag outside the catalog have none. Values already tried
    are not taken out here: ranking does that.
    """
    return {
        name: [value for value, _ in options]
        for name, options in _user_flag_options(inputs).items()
    }


def _kept_because(inputs: LoopInputs, flag: str) -> str:
    """Why the user-set *flag* has no alternative value."""
    specs, _ = _catalog_view(inputs)
    spec = specs.get(flag)
    settings = inputs.settings
    reason = None
    if spec is not None:
        reason = held_back(
            spec, objectives=settings.objectives, autonomous=settings.autonomous
        )
    if reason is not None:
        return reason
    if flag in inputs.product_profile.analysis_settings:
        return _ANALYSIS_KEPT
    return _NO_ALTERNATIVE


def _user_flag_candidates(
    pool: _Pool, options: Mapping[str, Sequence[tuple[Any, str]]]
) -> list[tuple[int, Candidate]]:
    """Each alternative of an unlocked user-set flag, at the first tier, with
    its place among the flag's alternatives."""
    found: list[tuple[int, Candidate]] = []
    for flag, alternatives in options.items():
        for position, (value, why) in enumerate(alternatives):
            if pool.why_not(flag, value) is None:
                reason = f"user-set flag, unlocked after the run stalled: {why}"
                candidate = pool.candidate(flag, value, USER_FLAG_TIER, 0, reason)
                found.append((position, candidate))
    return found


@dataclass(frozen=True)
class _Ranking:
    candidates: list[Candidate]
    dropped_seeds: list[dict[str, str]]


def _rank(
    inputs: LoopInputs,
    state: BaseState,
    records: Sequence[IterationRecord],
    evidence: _Evidence,
    unlocked: bool,
) -> _Ranking:
    """The candidates, best first and each (flag, value) once, and the seeds
    that are none, each with why. The seed of an unlocked user-set flag is
    one of its alternatives, at their tier, or dropped."""
    specs, open_flags = _catalog_view(inputs)
    pool = _Pool(inputs, state, records, specs, open_flags, unlocked)
    options = _user_flag_options(inputs) if unlocked else {}
    found: list[tuple[int, Candidate]] = []
    # Seeds rank in the order of the findings, which states their priority;
    # every other candidate ranks as the first seed would.
    seed_rank: dict[int, int] = {}
    dropped: list[dict[str, str]] = []
    for rank, seed in enumerate(inputs.findings.seeds):
        why = pool.why_not(seed.flag, seed.value)
        if why is None and seed.flag in options:
            alternatives = [value for value, _ in options[seed.flag]]
            if any(same_value(seed.value, value) for value in alternatives):
                continue
            why = (
                "the value this user-set flag started with"
                if alternatives
                else _kept_because(inputs, seed.flag)
            )
        if why is None:
            reason = f"{seed.source}: {seed.rationale}"
            candidate = pool.candidate(seed.flag, seed.value, 0, 0, reason)
            seed_rank[id(candidate)] = rank
            found.append((0, candidate))
        else:
            dropped.append({"flag": seed.flag, "reason": why})
    found += [(0, candidate) for candidate in _keyword_candidates(pool, evidence)]
    found += _lever_candidates(pool)
    found += _user_flag_candidates(pool, options)
    found.sort(
        key=lambda item: (
            item[1].tier,
            -item[1].covered,
            seed_rank.get(id(item[1]), 0),
            item[1].flag,
            item[0],
        )
    )
    ranked: list[Candidate] = []
    for _, candidate in found:
        if not any(
            kept.flag == candidate.flag and same_value(kept.value, candidate.value)
            for kept in ranked
        ):
            bundle = _bundled_only(records, candidate.flag, candidate.value)
            ranked.append(dataclasses.replace(candidate, alone_after=bundle))
    return _Ranking(ranked, dropped)


def _unlocks(records: Sequence[IterationRecord]) -> bool:
    """Whether one of *records* unlocked the user-set flags."""
    return any(record.unlocks_user_flags for record in records)


def rank_candidates(
    inputs: LoopInputs,
    state: BaseState,
    *,
    records: Sequence[IterationRecord] | None = None,
    unlocked: bool | None = None,
) -> list[Candidate]:
    """Every candidate for the iteration after *state*, best first; a value
    that a record of *records*, the ledger's by default, holds is tried. The
    user-set flags are unlocked as *unlocked* says, by default when one of
    *records* unlocked them."""
    tried = inputs.ledger.records if records is None else records
    if unlocked is None:
        unlocked = _unlocks(tried)
    evidence = _evidence(inputs, state)
    return _rank(inputs, state, tried, evidence, unlocked).candidates


def stop_criteria(
    inputs: LoopInputs,
    state: BaseState,
    *,
    records: Sequence[IterationRecord] | None = None,
    latency_unmeasurable: bool = False,
) -> StopCriteria:
    """The stop rules of the run's settings for the iteration after *state*,
    counting the candidates left after *records*, the ledger's by default."""
    settings = inputs.settings
    ranked = rank_candidates(inputs, state, records=records)
    tried = Ledger(
        inputs.ledger.path, list(inputs.ledger.records if records is None else records)
    )
    return StopCriteria(
        target_offload_pct=settings.targets.get("offload"),
        max_no_improvement=settings.max_no_improvement,
        max_iterations=settings.max_iterations,
        untried_candidates=len(ranked),
        latency_unmeasurable=latency_unmeasurable,
        pending_single_flags=sum(c.alone_after is not None for c in ranked),
        pending_lever_values=sum(
            _exhausted_lever_value(inputs, tried, c) for c in ranked
        ),
    )


def _exhausted_lever_value(
    inputs: LoopInputs, tried: Ledger, candidate: Candidate
) -> bool:
    """Whether *candidate* is a value of an ``exhaust`` lever for one of the
    run's objectives on its device, short of the lever's ``exhaust_misses``
    in *tried*."""
    lever = inputs.product_profile.levers.get(candidate.flag)
    settings = inputs.settings
    return (
        lever is not None
        and lever.exhaust
        and (
            lever.exhaust_misses is None
            or tried.misses(list(settings.objectives), candidate.flag)
            < lever.exhaust_misses
        )
        and any(objective in settings.objectives for objective in lever.objectives)
        and any(
            same_value(candidate.value, value)
            for value in lever.values_for(settings.device)
        )
    )


def stopped_reasons(inputs: LoopInputs, state: BaseState) -> list[str]:
    """Why the run of *inputs* stays stopped, empty while it may go on.

    A run stays stopped after a ``--confirm-best`` record that stopped it,
    and after any other record that stopped it while the stop rules of the
    current settings still fire, so that raising a limit lets it go on.
    """
    records = inputs.ledger.records
    last = (records[-1].stop_check if records else None) or {}
    if last.get("should_stop") is not True:
        return []
    reasons = [str(reason) for reason in last.get("reasons", [])]
    found = inputs.ledger.confirmation()
    if found is not None and found[0] is records[-1]:
        return [*reasons, "confirmed-best"]
    criteria = stop_criteria(
        inputs, state, latency_unmeasurable="latency-not-measurable" in reasons
    )
    check = inputs.ledger.evaluate_stop(list(inputs.settings.objectives), criteria)
    return list(check.reasons) if check.should_stop else []


# -- proposals ---------------------------------------------------------------


def _change(candidate: Candidate) -> dict[str, Any]:
    """*candidate* as a change, with the keys of a ``FlagChange``."""
    rationale = candidate.reason
    if candidate.alone_after is not None:
        rationale += (
            f"; alone: iteration {candidate.alone_after} changed it with others "
            "and did not become the best"
        )
    if candidate.needs_consent:
        rationale += f"; needs consent: {candidate.spec.exclusion_reason}"
    return {
        "flag": candidate.flag,
        "source_path": candidate.spec.path,
        "default": candidate.spec.default,
        "value": candidate.value,
        "rationale": rationale,
    }


def _alone_levers(inputs: LoopInputs) -> frozenset[str]:
    """The flags whose lever the profile marks ``alone``: an iteration that
    changes one changes no other flag of its base."""
    return frozenset(
        flag for flag, lever in inputs.product_profile.levers.items() if lever.alone
    )


def _first_of_each_flag(
    candidates: Sequence[Candidate], alone_levers: frozenset[str] = frozenset()
) -> list[Candidate]:
    """The first candidate of each flag, up to ``FLAG_BUDGET``, best first.

    A flag of *alone_levers* is a barrier: when it is the best candidate left
    it is the whole proposal, and when better candidates come first they are
    proposed without it and it waits for the next iteration, where it is the
    best one. The ranking order is kept either way."""
    alone = [c for c in candidates if c.alone_after is not None]
    fresh = [c for c in candidates if c.alone_after is None]
    if alone and not (fresh and fresh[0].tier == USER_FLAG_TIER):
        return alone[:1]
    chosen: list[Candidate] = []
    for candidate in fresh:
        if len(chosen) == FLAG_BUDGET:
            break
        if candidate.flag in alone_levers:
            return chosen or [candidate]
        if all(other.flag != candidate.flag for other in chosen):
            chosen.append(candidate)
    return chosen


def not_considered_line(flag: str, reason: str) -> str:
    """One ``report.txt`` line: why *flag* was not changed."""
    return f"not considered: {flag} because {reason}"


def reasoning_lines(text: str) -> list[str]:
    """``not considered`` lines that state a selection reason.

    A line whose reason is exactly ``explicitly excluded in config`` records
    that the run followed its exclusion list. That is not a reason the
    selection chose, so a check for selection reasoning leaves it out.
    """
    kept: list[str] = []
    for line in text.splitlines():
        match = _NOT_CONSIDERED_LINE.fullmatch(line)
        if match is not None and match.group(2) != EXPLICIT_EXCLUSION_REASON:
            kept.append(line)
    return kept


def _why_not_considered(pool: _Pool, flag: str, spec: FlagSpec) -> str:
    """Why *flag* is not a candidate: the run excluded it, the policy holds
    it back, or the model and the objectives give it no value to try."""
    inputs = pool.inputs
    if flag in inputs.settings.excluded_flags:
        return EXPLICIT_EXCLUSION_REASON
    held = held_back(
        spec,
        objectives=inputs.settings.objectives,
        autonomous=inputs.settings.autonomous,
    )
    if held is not None:
        return held
    lever = inputs.product_profile.levers.get(flag)
    objectives = list(inputs.settings.objectives)
    if lever is not None:
        served = [item for item in lever.objectives if item in objectives]
        if not served:
            return (
                f"not a lever for {', '.join(objectives)}; "
                f"it serves {', '.join(lever.objectives)}"
            )
        for value in lever.values:
            why = pool.why_not(flag, value)
            if why is not None:
                return why
        return f"no untried lever value ({lever.reason})"
    off = spec.default is None or same_value(spec.default, False)
    if spec.type == "bool" and off:
        why = pool.why_not(flag, True)
        if why is not None:
            return why
        return _NO_EVIDENCE
    if spec.default is not None:
        why = pool.why_not(flag, spec.default)
        if why is not None:
            return why
    return _NO_VALUE


def _selection_pool(inputs: LoopInputs) -> tuple[_Pool, _Ranking]:
    """The pool and the ranking a report accounts against."""
    state = base_state(inputs)
    evidence = _evidence(inputs, state)
    unlocked = _unlocks(inputs.ledger.records)
    ranking = _rank(inputs, state, inputs.ledger.records, evidence, unlocked)
    specs, open_flags = _catalog_view(inputs)
    pool = _Pool(inputs, state, inputs.ledger.records, specs, open_flags, unlocked)
    return pool, ranking


def _not_considered_entries(pool: _Pool, taken: set[str]) -> list[dict[str, str]]:
    """Catalog flags in none of fixed, candidates or excluded, each with why."""
    return [
        {"flag": name, "reason": _why_not_considered(pool, name, spec)}
        for name, spec in sorted(pool.specs.items())
        if name not in taken
    ]


def _baseline_flags(inputs: LoopInputs) -> set[str]:
    """The flags of iteration 0: the first record, or the flags it will have."""
    records = inputs.ledger.records
    if records:
        return set(records[0].flags)
    return set(inputs.fixed_flags)


def _changed_flags(inputs: LoopInputs) -> set[str]:
    """Flags a record's proposal changed."""
    return {
        change.flag for record in inputs.ledger.records for change in record.proposal
    }


def not_considered_report(inputs: LoopInputs) -> str:
    """One ``not considered: <flag> because <reason>`` line per catalog flag
    that iteration 0 did not set and that no proposal changed.

    A flag on the run's exclusion list says ``explicitly excluded in config``.
    """
    pool, ranking = _selection_pool(inputs)
    skip = _baseline_flags(inputs) | _changed_flags(inputs)
    candidates = {candidate.flag for candidate in ranking.candidates}
    lines = []
    for name, spec in sorted(pool.specs.items()):
        if name in skip:
            continue
        reason = (
            _RANKED_NOT_SELECTED
            if name in candidates
            else _why_not_considered(pool, name, spec)
        )
        lines.append(not_considered_line(name, reason))
    return "\n".join(lines) + ("\n" if lines else "")


def propose(inputs: LoopInputs, *, report_only: bool = False) -> dict[str, Any]:
    """The proposal for the next iteration of the run, as ``PROPOSAL_FILE``
    holds it, or with *report_only* the report; nothing is written.

    Iteration 0 changes nothing (status ``baseline``); a later iteration
    takes the first candidate of each flag, up to ``FLAG_BUDGET`` and with an
    ``alone`` lever's flag by itself (status ``proposed``), ``exhausted`` when
    none is left, or ``stopped`` while
    ``stopped_reasons`` gives the run reasons to stay stopped, listed as
    ``stop_reasons``. A report has the status ``report`` whatever is left.
    ``resumed`` says whether the run directory already held this run.
    """
    state = base_state(inputs)
    evidence = _evidence(inputs, state)
    unlocked = _unlocks(inputs.ledger.records)
    ranking = _rank(inputs, state, inputs.ledger.records, evidence, unlocked)
    stopped = stopped_reasons(inputs, state)
    chosen = (
        _first_of_each_flag(ranking.candidates, _alone_levers(inputs))
        if state.index > 0 and not stopped
        else []
    )
    if chosen:
        flags = {**state.base_flags, **{c.flag: c.value for c in chosen}}
        assert not inputs.ledger.has_tried(flags), flags
    if report_only:
        status = "report"
    elif state.index == 0:
        status = "baseline"
    elif stopped:
        status = "stopped"
    else:
        status = "proposed" if chosen else "exhausted"
    settings = inputs.settings
    findings = inputs.findings.path
    payload: dict[str, Any] = {
        "schema_version": PROPOSAL_SCHEMA_VERSION,
        "status": status,
        "index": state.index,
        "base_iteration": state.base_iteration,
        "objectives": list(settings.objectives),
        "mode": settings.mode,
        "run_dir": str(inputs.run.path),
        "resumed": inputs.run.resumed,
        "stop_reasons": stopped,
        "changes": [_change(candidate) for candidate in chosen],
        "consent_required": [
            {"flag": candidate.flag, "reason": candidate.spec.exclusion_reason}
            for candidate in chosen
            if candidate.needs_consent
        ],
        "fixed_flags": dict(sorted(inputs.fixed_flags.items())),
        "excluded_during_run": dict(sorted(inputs.excluded_during_run.items())),
        "untried_candidates": len(ranking.candidates) - len(chosen),
        "evidence": {
            "gap_mlir": None if evidence.gap_mlir is None else str(evidence.gap_mlir),
            "findings": None if findings is None else str(findings),
            "op_type_counts": evidence.model,
        },
    }
    if report_only:
        layout = inputs.product_profile.config_layout
        candidate_names = {candidate.flag for candidate in ranking.candidates}
        fixed = {
            flag: value
            for flag, value in payload["fixed_flags"].items()
            if flag not in candidate_names
        }
        payload["fixed_flags"] = fixed
        payload["candidates"] = [
            {
                "flag": candidate.flag,
                "value": candidate.value,
                "tier": candidate.tier,
                "reason": candidate.reason,
                "path": candidate.spec.path,
                "needs_consent": candidate.needs_consent,
            }
            for candidate in ranking.candidates
        ]
        payload["excluded"] = [
            {
                "flag": name,
                "relevance": spec.relevance,
                "reason": spec.exclusion_reason,
            }
            for spec in excluded_flags(inputs.catalog)
            if (name := canonical_name(spec, layout)) not in fixed
        ]
        payload["clusters"] = flag_clusters(
            evidence.model, {c.flag: c.spec for c in ranking.candidates}
        )
        payload["dropped_seeds"] = ranking.dropped_seeds
        payload["custom_ops"] = [asdict(op) for op in detect_custom_ops(settings.model)]
        payload["user_flags"] = _user_flags_report(inputs, unlocked)
        specs, open_flags = _catalog_view(inputs)
        pool = _Pool(inputs, state, inputs.ledger.records, specs, open_flags, unlocked)
        taken = (
            set(fixed)
            | candidate_names
            | {entry["flag"] for entry in payload["excluded"]}
        )
        payload["not_considered"] = _not_considered_entries(pool, taken)
    return payload


def flag_clusters(
    op_counts: Mapping[str, int], specs: Mapping[str, FlagSpec]
) -> dict[str, dict[str, Any]]:
    """The flags of *specs*, by canonical name, grouped by the op keyword of
    the model that each names (``keyword_hits``): per keyword, the model's op
    types it stands for with their node counts, and the sorted flags. A flag
    that names several keywords is in each of their clusters, and each of
    them lists it under ``also_in`` with the other clusters' keywords."""
    clusters: dict[str, dict[str, Any]] = {}
    keywords: dict[str, set[str]] = {}
    for name, spec in specs.items():
        for keyword, ops in keyword_hits(spec, op_counts).items():
            cluster = clusters.setdefault(keyword, {"ops": {}, "flags": set()})
            cluster["ops"].update({op: op_counts[op] for op in ops})
            cluster["flags"].add(name)
            keywords.setdefault(name, set()).add(keyword)
    return {
        keyword: {
            "ops": dict(sorted(c["ops"].items())),
            "flags": sorted(c["flags"]),
            "also_in": {
                name: sorted(keywords[name] - {keyword})
                for name in sorted(c["flags"])
                if len(keywords[name]) > 1
            },
        }
        for keyword, c in sorted(clusters.items())
    }


def _user_flags_report(inputs: LoopInputs, unlocked: bool) -> dict[str, Any]:
    """What a report says about the user-set flags. ``kept`` also lists each
    flag of the user's config that a required or protected value pins at the
    user's own value."""
    alternatives = user_flag_alternatives(inputs)
    protected = inputs.settings.protected_flags
    kept = [
        {
            "flag": name,
            "value": _started_with(inputs, name),
            "why": _kept_because(inputs, name),
        }
        for name, values in alternatives.items()
        if not values
    ]
    kept += [
        {
            "flag": name,
            "value": inputs.fixed_flags.get(name),
            "why": (
                "required by the findings, at the user's own value"
                if by == "required"
                else f"protected at the user's own value ({protected[name].source})"
            ),
        }
        for name, by in inputs.user_flags_pinned.items()
    ]
    return {
        "locked": not unlocked,
        "flags": dict(sorted(inputs.user_flags.items())),
        "replaced_at_start": list(inputs.user_flags_replaced),
        "alternatives": {
            name: values for name, values in alternatives.items() if values
        },
        "kept": sorted(kept, key=lambda entry: str(entry["flag"])),
    }


# -- the command line --------------------------------------------------------

_INPUT_ERRORS = (
    ConfigError,
    FindingsError,
    FlagCatalogError,
    LedgerError,
    ModelLoadError,
    ProfileError,
    ProtectedFlagsError,
    RunSettingsError,
)


def _output_problem(output: Path | None) -> str | None:
    """Why the JSON cannot be written to *output*, ``None`` when it can or
    there is no *output*: it is a directory or a file this command cannot
    write to, or its directory is missing or not writable."""
    if output is None:
        return None
    if output.is_dir():
        return f"{output}: is a directory"
    if output.exists() and not os.access(output, os.W_OK):
        return f"{output}: is a file this command cannot write to"
    directory = output.absolute().parent
    if not directory.is_dir() or not os.access(directory, os.W_OK):
        return f"{output}: {directory} is not a directory this command can write to"
    return None


def _refused(problems: Sequence[str]) -> int:
    """Say each of *problems* on stderr; return the exit code 3."""
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    return 3


def _save_selection_report(
    inputs: LoopInputs, payload: Mapping[str, Any]
) -> str | None:
    """Write the report JSON into the run directory. The run is not claimed.
    Returns the problem, or ``None``."""
    path = inputs.run.path / SELECTION_REPORT_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return f"{path}: cannot write the selection report: {exc}"
    return None


def _emit(payload: Mapping[str, Any], output: Path | None, code: int) -> int:
    """Print *payload* as JSON, or write it to *output*; return *code*, or 3
    when *output* cannot be written."""
    text = json.dumps(payload, indent=2)
    if output is None:
        print(text)
        return code
    try:
        output.write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        return _refused([f"{output}: cannot write the JSON: {exc}"])
    return code


def _parse_excludes(values: Sequence[str]) -> tuple[dict[str, str], list[str]]:
    """The ``--exclude FLAG=REASON`` values as flag names with their reasons,
    and a problem for each value without a flag or a reason."""
    excluded: dict[str, str] = {}
    problems: list[str] = []
    for value in values:
        flag, sep, why = value.partition("=")
        if not sep or not flag.strip():
            problems.append(f"--exclude {value!r}: expected FLAG=REASON")
        elif not why.strip():
            problems.append(f"--exclude {value!r}: {flag} needs a reason")
        else:
            excluded[flag.strip()] = why.strip()
    return excluded, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--run-settings", type=Path, required=True, help="the run's run_settings.json"
    )
    ap.add_argument(
        "--product-profile",
        type=Path,
        required=True,
        help="product profile of the calling entry skill (e.g. its scripts/*_profile.py)",
    )
    ap.add_argument(
        "--config",
        type=Path,
        help="the config iteration 0 starts from (default: the profile's "
        "baseline config for the run's device)",
    )
    user = ap.add_mutually_exclusive_group()
    user.add_argument(
        "--user-config",
        type=Path,
        help="the user's own config, whose flags are the user-set ones "
        "(default: --config)",
    )
    user.add_argument(
        "--no-user-config",
        action="store_true",
        help="the run has no user config, so no flag is user-set",
    )
    ap.add_argument(
        "--findings",
        type=Path,
        help="findings.json: the flags the run requires and the seeds",
    )
    ap.add_argument(
        "--protected-flags",
        type=Path,
        help="a protected-flags file to merge with the settings' protected_flags",
    )
    ap.add_argument(
        "--catalog-html",
        type=Path,
        help="the flag catalog page (default: the one the profile finds)",
    )
    ap.add_argument(
        "--report-only",
        action="store_true",
        help="print the proposal with every candidate and save it as "
        "selection_report.json in the run directory; the run is not claimed",
    )
    ap.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="FLAG=REASON",
        help="leave FLAG out of this and every later proposal of the started run, "
        "for REASON; may repeat",
    )
    ap.add_argument(
        "-o", "--output", type=Path, help="write the JSON to OUTPUT, not stdout"
    )
    args = ap.parse_args(argv)
    problem = _output_problem(args.output)
    if problem is not None:
        return _refused([problem])
    excluded, problems = _parse_excludes(args.exclude)
    if excluded and args.report_only:
        problems.append(
            "--exclude records the run's exclusions; --report-only writes nothing"
        )
    if problems:
        return _refused(problems)

    def load() -> LoopInputs:
        return load_inputs(
            run_settings=args.run_settings,
            profile=args.product_profile,
            config=args.config,
            findings=args.findings,
            protected_flags=args.protected_flags,
            catalog_html=args.catalog_html,
            user_config=args.user_config,
            no_user_config=args.no_user_config,
        )

    try:
        inputs = load()
        if excluded:
            exclude_during_run(inputs, excluded)
            inputs = load()
        payload = propose(inputs, report_only=args.report_only)
        if args.report_only:
            saved = _save_selection_report(inputs, payload)
            if saved is not None:
                return _refused([saved])
        if payload["status"] in ("report", "exhausted", "stopped"):
            code = 0 if payload["status"] == "report" else 4
            return _emit(payload, args.output, code)
        run = claim_run(inputs)
    except _INPUT_ERRORS as exc:
        return _refused(
            exc.problems
            if isinstance(exc, (RunSettingsError, ProtectedFlagsError))
            else (str(exc),)
        )
    work_dir = inputs.settings.work_dir
    if not run.resumed and run.path != work_dir:
        print(
            f"{work_dir} holds a different run; this run uses {run.path}",
            file=sys.stderr,
        )
    path = run.path / f"iteration_{payload['index']}" / PROPOSAL_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return _refused([f"{path}: cannot write the proposal: {exc}"])
    summary = {
        "status": payload["status"],
        "index": payload["index"],
        "proposal": str(path),
        "changes": len(payload["changes"]),
        "run_dir": str(run.path),
        "resumed": run.resumed,
    }
    return _emit(summary, args.output, 0)


if __name__ == "__main__":
    raise SystemExit(main())
