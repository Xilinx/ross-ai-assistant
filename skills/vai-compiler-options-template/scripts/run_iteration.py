#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Run one iteration of a run: compile a proposal, measure it, record it and
decide whether the run stops.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_iteration.py" \\
    --run-settings <work_dir>/run_settings.json \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    (--proposal <run_dir>/iteration_<i>/proposal.json | --confirm-best |
     --rewrite-outputs | --status (--index <i> | --confirm-best)) \\
    [--compile-depth capability|full] \\
    [--config <config>] [--user-config <config> | --no-user-config] \\
    [--findings <findings>.json] [--protected-flags <file>] \\
    [--catalog-html <page>]

Give it the inputs ``select_flags.py`` was given. Of a proposal it takes only
``index``, ``base_iteration``, ``changes`` and ``declined``, and checks
``run_dir`` when it is there. A change the user declines moves from
``changes`` to ``declined``: the record keeps it, and it counts as tried, so
no later proposal offers it again. A proposal whose every change was
declined compiles nothing; its record has the failure ``declined`` and
counts toward the stop rules like any iteration. A proposal with neither
changes nor declined changes is refused. It refuses what ``select_flags.py`` would never propose: a proposal
for another iteration, base or run; one that changes iteration 0, the
unchanged baseline; a change with other keys than a ``FlagChange``, of a flag
outside the catalog or one the relevance policy holds back
(``flag_catalog.held_back``: excluded, needing consent in an autonomous run,
or working against an objective), or with a value of another type than its
flag's or one no config can hold; a change of a protected flag, of an
analysis setting, of a user-set flag until the run unlocks them, or of any
other flag of iteration 0, all fixed for the run; more than ``FLAG_BUDGET``
changed flags; a flag whose lever the profile marks ``alone`` changed together
with another flag; and flags the run tried already. A change to the value the
base has changes nothing and is not refused.

The iteration writes its config as ``<run_dir>/iteration_<i>/<CONFIG_FILE>``
(the profile's file name) and the
proposal it runs as ``proposal.json``, then compiles with ``compile_probe.py``
in that directory, at ``--compile-depth``, else the settings'
``compile_depth``: its cache dir is ``iteration_<i>/<model stem>/``, its
output ``compile_probe.json`` and its log ``compile_probe.log``. A compile
that runs longer than ``COMPILE_TIMEOUT_S`` (8 h) is killed with its process
group. A full compile of a run with a board-timed objective (``e2e_latency``,
``npu_latency``) then runs the settings' board command in the iteration dir, its placeholders
filled in with absolute paths (log ``board.log``, limit ``BOARD_TIMEOUT_S``,
8 h), and times it in ``board.timing_dir``, which resolves against the
settings file's directory when it is relative (``sdk_timing.json``). A
program given as a relative path with a path separator, such as
``./run_board.sh``, resolves against that directory too, and a bare program
name is looked up on PATH; when it is neither an executable file nor on
PATH, the iteration stops before the compile, with exit code 3. A board
run that fails, times out or leaves no timing for its objectives
(``board_e2e_usec`` for ``e2e_latency``, ``npu_inference_ms`` for
``npu_latency``) stops the run with
``latency-not-measurable``: a board command that cannot start fails with
exit code 127 and the reason in ``board.log``, and a timing read that raises
leaves no timing.

The record is appended to the ledger, and ``iteration_<i>/result.json``,
``optimization_summary.json``, ``best/<CONFIG_FILE>`` (the best compiled
config, whose path the summary's ``best_config`` gives, ``null`` if there is
no eligible winner) and ``gap_report.json`` are written again. The summary's
``optimization_goal`` is the run's goal, its objectives with the user's
words that asked for them (``objectives_request``), and ``default_goal_best``
names the full compile ``Ledger.best_for_goal`` picks for the default goal,
offload first, then whole-batch NPU time, with the path of its config,
``null`` while no full compile qualifies. The summary's ``user_flags`` accounts for each flag of the
user's own config but its device once, judged by the
best compiled config: ``replaced_at_start`` by a required or protected value
or an analysis setting; ``changed`` by the best config, from the value the
run started with, with the iteration that set the best's value; or ``kept``,
with why: a required or protected value pins it at the user's own value, no
alternative value is known, the run never unlocked the user-set flags, the
alternatives it tried did not beat the best, or it stopped before it tried
one.

A failed compile never stops the run by itself; the stop rules do. One whose
probe has a ``partial``, some partitions fallen back to the CPU, keeps it on
its record, and its verdict says what reached the NPU; it still never ranks
as the best or as an improvement. A run
that would stop on ``no-improvement-limit`` or ``no-untried-flags`` alone
(``all-failed`` may come with them) unlocks the user-set flags instead, once,
when one of them has an untried alternative value: the record gets
``unlocks_user_flags``, and its ``stop_check`` keeps the reasons, with
``should_stop`` false.

``--confirm-best`` compiles the config of the best iteration, a capability
probe that compiled, at full depth, once. It follows a stop: a run whose
last record did not stop it is refused with exit code 3, unless a
``select_flags.py --exclude`` after that record left nothing to propose;
the stop rules then decide once more, with ``no-untried-flags``. Its record
repeats the stop decision of the record before it, or that one, so the
command prints the same ``should_stop`` and ``reasons``, and the summary's
``final_stop_check`` keeps the reasons the run stopped for. When that stop
was ``target-reached`` and the full compile misses the target, the stop rules
decide again instead, without the probe's estimate; when they do not stop
the run, it goes on from the confirmed iteration, and every later iteration
compiles at full depth. The summary's ``confirmation`` names
the confirming iteration, the probe it confirms, whether it compiled, its
failure and the probe's config. When the full compile fails, the summary's
status is ``confirm-failed``, ``best_config`` is null and ``best/`` holds no
config: the probe passed only the frontend check.

The command prints ``{"index", "compiled", "failure", "should_stop",
"reasons", "result", "run_dir", "report"}``, where ``report`` is what the
user sees after the iteration: the flags it changed, each from the value of
the iteration it changed, or what its confirmation found; the best iteration
so far, none after a failed confirm; and the table of every iteration
(``iteration_report``), also written to ``iteration_<i>/report.txt``, plus ``"unlocks_user_flags": true`` when
the iteration unlocked the user-set flags, and exits 0, whether the compile
succeeded or not; when a new run starts in a ``run-NNN`` because the work dir
holds another run, stderr says so. A proposal it refuses and an input it cannot
use stop it before anything is compiled, and a record it cannot append to
the ledger stops it too: every problem goes to stderr, and the exit code is
3. So do a file of the iteration it cannot write before the compile and a
compile it cannot start, in one line that names the path or the compile, and
an output it cannot write after the record was appended, in one line that
names the file and says the record is in the ledger.

Interrupted with Ctrl-C (also when it started with SIGINT ignored, as a
background job of a shell without job control), or on POSIX with SIGTERM or
SIGHUP (a closed terminal or SSH session), it kills the compile or board
command it is running with that command's process group, appends no record
of the unfinished iteration, and exits 130, 143 or 129. ``--rewrite-outputs`` compiles nothing: it writes the run's summary, best
config and gap report again from the ledger, for example after an output
could not be written, prints ``{"rewritten": <run_dir>, "iterations": n}``
and exits 0, or 3 when the run has no recorded iteration or an output
cannot be written. A signal that
arrives once the record is being appended waits until the iteration's
outputs are written: the command then prints the iteration, says on stderr
that it was recorded, and exits with that code. A SIGKILL cannot be
handled; on Linux the compile then dies with it, elsewhere give the command
more time than its compile and board limits. A process the command started
that left its process group (a daemon, a docker container) survives.

``--status --index <i>``, or ``--status --confirm-best``, with the same
inputs, prints ``{"state", "result"}`` and writes nothing: ``running`` while
a call holds ``.iteration_<i>.lock``, ``done`` when ``result.json`` or the
ledger has the iteration (for ``--confirm-best``, when the ledger has a
confirmation), else ``not-started``; ``result`` is the done iteration's
``result.json``, ``null`` while there is none (``iteration_status``).
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import math
import signal
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from compile_probe import final_summary_text
from config_flags import (
    ConfigError,
    apply_flags,
    canonical_name,
    frontend_prefix,
    read_flags,
    type_problem,
)
from flag_catalog import FlagCatalogError, FlagSpec, held_back
from gap_report import write_gap_report
from iteration_commands import (
    BOARD_LOG,
    COMPILE_LOG,
    PROBE_FILE,
    BoardOutcome,
    BoardRequest,
    CommandResult,
    CompileOutcome,
    CompileRequest,
    board_command,
    board_program_problem,
    compile_command,
    probe_compile,
    run_board,
    run_with_timeout,
)
from ledger import (
    GAP_REPORT_FILE,
    LEDGER_FILE,
    RESULT_FILE,
    SUMMARY_FILE,
    FlagChange,
    IterationRecord,
    Ledger,
    LedgerError,
    StopCheck,
    append_record,
    depth_class,
    flag_delta_count,
    flags_key,
    load_ledger,
    write_atomic,
    write_iteration_result,
)
from metrics import REGISTRY, IterationArtifacts, board_objectives
from model_ops import ModelLoadError, has_dynamic_inputs, op_type_counts
from product_profile import ProductProfile, ProfileError
from protected_flags import ProtectedFlagsError, protected_violations, same_value
from run_settings import (
    BEST_DIR,
    COMPILE_DEPTHS,
    RunDir,
    RunSettingsError,
    read_strict_json,
)
from select_flags import (
    FLAG_BUDGET,
    PROPOSAL_FILE,
    USER_FLAG_TIER,
    BaseState,
    FindingsError,
    LoopInputs,
    _started_with,
    base_state,
    claim_run,
    load_inputs,
    not_considered_report,
    propose,
    rank_candidates,
    stop_criteria,
    stopped_reasons,
)

__all__ = [
    "BOARD_LOG",
    "BOARD_TIMEOUT_S",
    "COMPILE_LOG",
    "COMPILE_TIMEOUT_S",
    "PROBE_FILE",
    "REPORT_FILE",
    "TIMING_FILE",
    "BoardOutcome",
    "BoardRequest",
    "CommandResult",
    "CompileOutcome",
    "CompileRequest",
    "IterationOutcome",
    "ProposalRefused",
    "board_command",
    "board_program_problem",
    "compile_command",
    "main",
    "probe_compile",
    "run_board",
    "run_one",
    "run_with_timeout",
]

COMPILE_TIMEOUT_S = BOARD_TIMEOUT_S = 8 * 60 * 60
TIMING_FILE = "sdk_timing.json"
REPORT_FILE = "report.txt"

# The stop reasons of a run that stalled short of its goal.
_STALLS = frozenset({"no-improvement-limit", "no-untried-flags", "all-failed"})


class _Terminated(BaseException):
    """A SIGTERM or SIGHUP, raised where it arrives, so that a command it
    interrupts is killed on the way out, as a ``KeyboardInterrupt`` is."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _terminate(signum: int, frame: object) -> None:
    raise _Terminated(signum)


@contextlib.contextmanager
def _signals_raise() -> Iterator[None]:
    """While the block runs, on POSIX in the main thread: make a SIGTERM or a
    SIGHUP (a closed terminal or SSH session) raise ``_Terminated``, and a
    SIGINT raise ``KeyboardInterrupt`` even when the process started with it
    ignored, as ``cmd &`` without job control starts it. Each signal gets its
    handler from before back after the block."""
    if (
        sys.platform == "win32"
        or threading.current_thread() is not threading.main_thread()
    ):
        yield
        return
    previous: dict[signal.Signals, Any] = {
        signal.SIGTERM: signal.signal(signal.SIGTERM, _terminate),
        signal.SIGHUP: signal.signal(signal.SIGHUP, _terminate),
    }
    if signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
        previous[signal.SIGINT] = signal.signal(
            signal.SIGINT, signal.default_int_handler
        )
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, signal.SIG_DFL if handler is None else handler)


@contextlib.contextmanager
def _signals_deferred() -> Iterator[list[int]]:
    """Hold back SIGINT, SIGTERM and SIGHUP while the block runs, on POSIX in
    the main thread, and list the ones that arrived: from the append of a
    record until its outputs are written, an interrupt would leave the
    ledger and the outputs at different iterations."""
    pending: list[int] = []
    if (
        sys.platform == "win32"
        or threading.current_thread() is not threading.main_thread()
    ):
        yield pending
        return

    def hold(signum: int, frame: object) -> None:
        pending.append(signum)

    held = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    previous = {signum: signal.signal(signum, hold) for signum in held}
    try:
        yield pending
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, signal.SIG_DFL if handler is None else handler)


@contextlib.contextmanager
def _iteration_lock(run_dir: Path, index: int) -> Iterator[None]:
    """Hold ``<run_dir>/.iteration_<index>.lock`` while iteration *index*
    compiles and is recorded. Raises ``CompileStartError`` when another
    ``run_iteration.py`` holds it, before anything is written: a second call
    would compile the same iteration into the same cache dir."""
    path = run_dir / f".iteration_{index}.lock"
    try:
        lock = path.open("a+b")
    except OSError as exc:
        raise CompileStartError(
            f"{path}: {exc.strerror or exc}; iteration {index} was not compiled, "
            "and nothing was recorded"
        ) from exc
    with lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CompileStartError(
                f"iteration {index} is being compiled by another run_iteration.py "
                f"({path} is locked); wait for it, then call select_flags.py again"
            ) from exc
        try:
            yield
        finally:
            if sys.platform == "win32":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _lock_held(path: Path) -> bool:
    """Whether another ``run_iteration.py`` holds the iteration lock *path*;
    nothing is created or written."""
    try:
        lock = path.open("r+b")
    except OSError:
        return False
    with lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def iteration_status(inputs: LoopInputs, index: int | None) -> dict[str, Any]:
    """Where iteration *index* of the run of *inputs* stands, or with
    ``None`` the run's ``--confirm-best``; nothing is written.

    ``running`` while a call holds its ``.iteration_<i>.lock``; ``done`` when
    its ``result.json`` or the ledger has it (for ``--confirm-best``, when the
    ledger has a confirmation); else ``not-started``. ``result`` is the path
    of a done iteration's ``result.json``, ``None`` while there is none."""
    records = inputs.ledger.records
    if index is None:
        found = inputs.ledger.confirmation()
        index = len(records) if found is None else found[0].index
    iteration_dir = inputs.run.path / f"iteration_{index}"
    result = iteration_dir / RESULT_FILE
    if _lock_held(inputs.run.path / f".iteration_{index}.lock"):
        state = "running"
    elif result.is_file() or any(record.index == index for record in records):
        state = "done"
    else:
        state = "not-started"
    shown = str(result) if state == "done" and result.is_file() else None
    return {"state": state, "result": shown}


class CompileStartError(RuntimeError):
    """An iteration whose files cannot be written, or whose compile cannot
    start: nothing was compiled, and nothing was recorded."""


class OutputError(RuntimeError):
    """An output of an iteration that cannot be written after its record was
    appended to the ledger; *outcome* is that iteration."""

    def __init__(self, message: str, outcome: IterationOutcome | None = None) -> None:
        super().__init__(message)
        self.outcome = outcome


class ProposalRefused(RuntimeError):
    """A proposal, or a request to confirm the best iteration, that an
    iteration may not compile. ``problems`` lists why; the message is the
    problems, one per line."""

    def __init__(self, *problems: str) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


# -- the proposal ----------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    """What an iteration compiles: its flags, the changes that make them, the
    bytes of its config, the depth, and the proposal as it runs; and the
    changes the user declined. With declined changes only, it compiles
    nothing."""

    flags: dict[str, Any]
    changes: list[dict[str, Any]]
    config: bytes
    depth: str
    executed: dict[str, Any]
    declined: list[dict[str, Any]] = field(default_factory=list)

    @property
    def compiles(self) -> bool:
        return bool(self.changes) or not self.declined


def _unlocked(inputs: LoopInputs) -> bool:
    """Whether a record of the run unlocked the user-set flags."""
    return any(record.unlocks_user_flags for record in inputs.ledger.records)


def _stop_it_confirms(inputs: LoopInputs, state: BaseState) -> StopCheck:
    """The stop decision a ``--confirm-best`` iteration repeats: the run's
    last record's, or, when that record did not stop the run but nothing is
    left to propose now, the stop rules' decision now. Only a
    ``select_flags.py --exclude`` after that record leaves nothing to
    propose, and the decision then names ``no-untried-flags``. Raises
    ``ProposalRefused`` when neither stops the run."""
    records = inputs.ledger.records
    check = (records[-1].stop_check if records else None) or {}
    if check.get("should_stop") is True:
        return StopCheck(
            True, list(check.get("reasons", [])), dict(check.get("metrics", {}))
        )
    if records:
        criteria = stop_criteria(
            inputs,
            state,
            latency_unmeasurable="latency-not-measurable" in check.get("reasons", []),
        )
        if criteria.untried_candidates == 0:
            now = inputs.ledger.evaluate_stop(
                list(inputs.settings.objectives), criteria
            )
            if now.should_stop:
                return now
    raise ProposalRefused(
        "--confirm-best follows a stop; the last iteration of this run did not "
        "stop it, and flags are left to propose"
    )


def _confirmation(inputs: LoopInputs, state: BaseState) -> _Plan:
    """The full compile of the best iteration, a compiled capability probe
    that no full compile of the run has tried yet, in a run that its last
    record stopped."""
    best = inputs.ledger.best(list(inputs.settings.objectives))
    if best is None or not best.compiled:
        raise ProposalRefused(
            "--confirm-best confirms a capability probe that compiled; this run "
            "has none"
        )
    if depth_class(best) != "capability":
        raise ProposalRefused(
            f"the best iteration, {best.index}, is a full compile; --confirm-best "
            "confirms a capability probe"
        )
    if best.index == 0 and "target-reached" in (best.stop_check or {}).get(
        "reasons", []
    ):
        raise ProposalRefused(
            "the baseline already reaches the target on its capability estimate; "
            "--confirm-best would compile the same flags at full depth, so nothing "
            "is run"
        )
    key = flags_key(best.flags)
    for record in inputs.ledger.records:
        if depth_class(record) == "full" and flags_key(record.flags) == key:
            raise ProposalRefused(
                f"iteration {record.index} already compiled the flags of iteration "
                f"{best.index} at full depth; nothing is retried"
            )
    _stop_it_confirms(inputs, state)
    config = (
        inputs.run.path / f"iteration_{best.index}" / inputs.product_profile.config_file
    )
    executed = {
        "status": "confirm-best",
        "index": state.index,
        "base_iteration": best.index,
        "changes": [],
    }
    return _Plan(dict(best.flags), [], config.read_bytes(), "full", executed)


def _check_target(
    inputs: LoopInputs, state: BaseState, proposal: Mapping[str, Any]
) -> None:
    """Raise ``ProposalRefused`` unless *proposal* is for the next iteration
    of this run, on its base."""
    missing = [k for k in ("index", "base_iteration", "changes") if k not in proposal]
    if missing:
        raise ProposalRefused(f"the proposal lacks {', '.join(missing)}")
    run_dir = proposal.get("run_dir")
    if "run_dir" in proposal and (
        not isinstance(run_dir, str) or Path(run_dir) != inputs.run.path
    ):
        raise ProposalRefused(
            f"the proposal was written for the run in {run_dir}, but these inputs "
            f"are the run in {inputs.run.path}"
        )
    index, base = proposal["index"], proposal["base_iteration"]
    if not (same_value(index, state.index) and same_value(base, state.base_iteration)):
        raise ProposalRefused(
            f"stale proposal: it is for iteration {index!r} on base_iteration "
            f"{base!r}, but the next iteration is {state.index} on base_iteration "
            f"{state.base_iteration!r}"
        )


def _change_problem(
    inputs: LoopInputs, specs: Mapping[str, FlagSpec], position: int, change: Any
) -> str | None:
    """Why *change*, the *position*-th, is no change this run may make,
    ``None`` when it is one."""
    keys = [f.name for f in fields(FlagChange)]
    if not isinstance(change, dict) or set(change) != set(keys):
        return (
            f"change {position}: a change has exactly the keys {', '.join(keys)}, "
            f"got {change!r}"
        )
    flag, value = change["flag"], change["value"]
    spec = specs.get(flag) if isinstance(flag, str) else None
    if spec is None:
        return f"{flag} is not a flag of the {inputs.product_profile.name} catalog"
    settings = inputs.settings
    policy = held_back(
        spec, objectives=settings.objectives, autonomous=settings.autonomous
    )
    if policy is not None:
        return f"{flag}: {policy}"
    if value is None:
        return f"{flag}: a change needs a value"
    return type_problem(flag, value, inputs.types)


def _changes_problems(inputs: LoopInputs, changes: Sequence[Any]) -> list[str]:
    """Why *changes* are no changes this run may make: each change on its
    own, then each flag changed more than once."""
    layout = inputs.product_profile.config_layout
    specs = {canonical_name(spec, layout): spec for spec in inputs.catalog}
    problems = [
        problem
        for position, change in enumerate(changes)
        if (problem := _change_problem(inputs, specs, position, change)) is not None
    ]
    named = [
        change["flag"]
        for change in changes
        if isinstance(change, dict) and isinstance(change.get("flag"), str)
    ]
    problems += [
        f"{flag} is changed more than once"
        for flag in sorted(set(named))
        if named.count(flag) > 1
    ]
    return problems


def _fixed_problem(
    inputs: LoopInputs, state: BaseState, name: str, value: Any
) -> str | None:
    """Why the run may not change flag *name* of its base to *value*,
    ``None`` when it may: an analysis setting, which every iteration keeps;
    a user-set flag while the run has them locked; and any other flag of
    iteration 0, which is fixed for the run. A protected flag is left to
    ``protected_violations``."""
    if name in inputs.settings.protected_flags:
        return None
    sets = f"the proposal sets {value!r}"
    if name in inputs.product_profile.analysis_settings:
        kept = state.base_flags.get(name)
        return (
            f"{name}: an analysis setting, which every iteration keeps at "
            f"{kept!r}; {sets}"
        )
    if name in inputs.user_flags:
        if _unlocked(inputs):
            return None
        return f"{name} is a user-set flag, locked until the run stalls; {sets}"
    if name in inputs.fixed_flags:
        return f"{name}: fixed for this run at {inputs.fixed_flags[name]!r}; {sets}"
    return None


def _candidate_problems(
    inputs: LoopInputs, state: BaseState, flags: Mapping[str, Any]
) -> list[str]:
    """Why the run may not compile *flags*: a changed flag that is protected,
    an analysis setting, user-set while the run has them locked, or another
    flag of iteration 0; more than ``FLAG_BUDGET`` changed flags; a flag whose
    lever the profile marks ``alone`` changed together with another flag; or
    flags the run tried already. A change to the value the base has is none."""
    base = state.base_flags
    problems = protected_violations(inputs.settings.protected_flags, flags)
    problems += [
        problem
        for name in sorted(set(flags) | set(base))
        if not same_value(flags.get(name), base.get(name))
        and (problem := _fixed_problem(inputs, state, name, flags.get(name)))
        is not None
    ]
    changed = flag_delta_count(state.base_flags, dict(flags))
    if changed > FLAG_BUDGET:
        problems.append(
            f"the proposal changes {changed} flags; an iteration changes at most "
            f"{FLAG_BUDGET}"
        )
    changed_names = sorted(
        name
        for name in set(flags) | set(base)
        if not same_value(flags.get(name), base.get(name))
    )
    for name in changed_names:
        lever = inputs.product_profile.levers.get(name)
        if lever is not None and lever.alone and len(changed_names) > 1:
            others = ", ".join(other for other in changed_names if other != name)
            problems.append(
                f"the proposal changes {name} together with {others}; the "
                f"{name} lever is only proposed alone, so that no other flag "
                f"changes in that iteration"
            )
    if state.index > 0 and inputs.ledger.has_tried(dict(flags)):
        problems.append(
            "the run already tried these flags; only --confirm-best compiles tried "
            "flags again"
        )
    return problems


def _checked(
    inputs: LoopInputs, state: BaseState, proposal: Mapping[str, Any], depth: str
) -> _Plan:
    """The iteration *proposal* asks for, at *depth*. Raises
    ``ProposalRefused`` with every problem when the run may not compile it."""
    _check_target(inputs, state, proposal)
    changes = proposal["changes"]
    if not isinstance(changes, list):
        raise ProposalRefused(f"changes must be a list of changes, got {changes!r}")
    if state.index == 0 and changes:
        raise ProposalRefused(
            "iteration 0 is the unchanged baseline; the proposal changes "
            f"{len(changes)} flag(s)"
        )
    declined = proposal.get("declined", [])
    change_keys = {f.name for f in fields(FlagChange)}
    if not isinstance(declined, list) or not all(
        isinstance(change, dict)
        and set(change) == change_keys
        and isinstance(change["flag"], str)
        for change in declined
    ):
        raise ProposalRefused(
            "declined must be a list of the changes the user declined, each with "
            f"exactly the keys {sorted(change_keys)}"
        )
    if state.index > 0 and not changes and not declined:
        raise ProposalRefused(
            "the proposal changes nothing; a change the user declines belongs in "
            "declined, so that no later proposal offers it again"
        )
    problems = _changes_problems(inputs, changes)
    if problems:
        raise ProposalRefused(*problems)
    flags = {**state.base_flags, **{c["flag"]: c["value"] for c in changes}}
    if declined and not changes:
        executed = {**proposal, "changes": [], "declined": list(declined)}
        return _Plan(flags, [], b"", depth, executed, list(declined))
    problems = _candidate_problems(inputs, state, flags)
    try:
        config = apply_flags(
            state.base_config, flags, inputs.product_profile.config_layout
        )
    except ConfigError as exc:
        problems.append(str(exc))
    if problems:
        raise ProposalRefused(*problems)
    text = json.dumps(config, indent=2)
    return _Plan(
        flags,
        list(changes),
        text.encode("utf-8"),
        depth,
        dict(proposal),
        list(declined),
    )


def _plan(
    inputs: LoopInputs,
    state: BaseState,
    proposal: Mapping[str, Any] | None,
    *,
    confirm_best: bool,
    compile_depth: str | None,
) -> _Plan:
    """What the iteration compiles. Raises ``ProposalRefused`` when it may not
    compile what it is asked to."""
    if confirm_best == (proposal is not None):
        raise ProposalRefused(
            "an iteration compiles a proposal or confirms the best iteration, "
            "exactly one"
        )
    dynamic = has_dynamic_inputs(inputs.settings.model)
    if compile_depth == "capability":
        if dynamic:
            raise ProposalRefused(
                "the model has a dynamic input, which the fast capability probe "
                "rejects as a non-static shape, so --compile-depth capability "
                "cannot serve it; compile at full depth"
            )
        if confirm_best:
            raise ProposalRefused(
                "--confirm-best compiles at full depth; --compile-depth capability "
                "contradicts it"
            )
        for name in board_objectives(inputs.settings.objectives):
            raise ProposalRefused(
                f"the {name} objective needs full compiles: the board cannot time a "
                "capability probe, so --compile-depth capability cannot serve it"
            )
    if proposal is None:
        return _confirmation(inputs, state)
    stopped = stopped_reasons(inputs, state)
    if stopped:
        raise ProposalRefused(
            f"the run stopped ({', '.join(stopped)}); select_flags.py proposes "
            "nothing more, and a new run needs a new work dir"
        )
    depth = compile_depth or inputs.settings.compile_depth
    if dynamic:
        # Settings written by hand, or before this check, may still say
        # capability.
        depth = "full"
    if inputs.ledger.confirmation() is not None:
        if compile_depth == "capability":
            raise ProposalRefused(
                "the run confirmed its best probe and went on; it compiles at full "
                "depth now, so --compile-depth capability cannot serve it"
            )
        depth = "full"
    return _checked(inputs, state, proposal, depth)


# -- one iteration -----------------------------------------------------------------


@dataclass(frozen=True)
class IterationOutcome:
    """The recorded iteration, the run's stop check after it, its
    ``result.json`` and the run's directory."""

    record: IterationRecord
    stop: StopCheck
    result_path: Path
    run_dir: Path
    # A signal that arrived after the append, held until the outputs were
    # written.
    interrupted: int | None = None
    # The flags of the iteration this one changed, and the ledger with this
    # record, for the report.
    base_flags: dict[str, Any] = field(default_factory=dict)
    ledger: Ledger | None = None
    # Template-offered hand-off beside an unchanged stop; None when no guard
    # passes (output stays byte-identical to today).
    handoff_due: dict[str, Any] | None = None
    # Optional early HITL notice while the flag loop still runs (dtype gap
    # seen before should_stop). Never consumes the later handoff_due offer.
    handoff_warn: dict[str, Any] | None = None


def _finite(value: object) -> float | None:
    """*value* as a float when it is a finite number, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _compile_failure(outcome: CompileOutcome) -> str | None:
    if outcome.result.timed_out:
        return "compile-timeout"
    if outcome.probe is None:
        return "compile-crashed"
    if outcome.probe.get("status") != "ok":
        return "compile-failed"
    return None


# The sdk_timing.json key each board-timed objective is read from.
_TIMING_KEYS = {"e2e_latency": "board_e2e_usec", "npu_latency": "npu_inference_ms"}


def _missing_timing(timing: Mapping[str, Any], objectives: Sequence[str]) -> list[str]:
    """The timing keys the board-timed objectives among *objectives* need that
    *timing* lacks or gives no finite number for."""
    return [
        _TIMING_KEYS[name]
        for name in board_objectives(objectives)
        if _finite(timing.get(_TIMING_KEYS[name])) is None
    ]


def _board_failure(outcome: BoardOutcome, objectives: Sequence[str]) -> str | None:
    if outcome.result.timed_out:
        return "board-timeout"
    if outcome.result.returncode != 0:
        return "board-failed"
    timing = outcome.timing or {}
    if timing.get("sdk_status") != "OK" or _missing_timing(timing, objectives):
        return "timing-unavailable"
    return None


def _measure(record: IterationRecord, artifacts: IterationArtifacts) -> None:
    """Store in *record* the finite value *artifacts* give for each registered
    metric but ``compile``: in the metric's field after a full compile, else,
    and for a metric without a field, in ``extra_metrics``. Keep the NPU time
    reported by the SDK frame as a separate diagnostic."""
    for name, metric in sorted(REGISTRY.items()):
        if name == "compile":
            continue
        value = _finite(metric.extract(artifacts))
        if value is None:
            continue
        if artifacts.compile_depth == "full" and metric.field is not None:
            setattr(record, metric.field, value)
        else:
            record.extra_metrics[name] = value
    npu_ms = _finite((artifacts.sdk_timing or {}).get("npu_device_total_ms"))
    if npu_ms is not None:
        record.npu_time_usec = round(npu_ms * 1000, 3)


def _compile_verdict(
    record: IterationRecord, outcome: CompileOutcome, timeout_s: float
) -> str:
    if record.compiled:
        if record.compile_depth == "capability":
            proxy = record.extra_metrics.get("offload")
            if proxy is None:
                return "ok: capability probe"
            estimate = (outcome.probe or {}).get("offload_estimate") or {}
            if estimate.get("gops_pct") is not None:
                return f"ok: capability probe, an estimated {proxy}% of GOPs supported"
            return f"ok: capability probe, {proxy}% of the model's nodes supported"
        if record.npu_offload_pct is None:
            verdict = "ok: the final pass summary gives no GOPs offloaded"
        else:
            verdict = f"ok: {record.npu_offload_pct}% GOPs offloaded"
        fallback = (outcome.probe or {}).get("fallback")
        if fallback:
            verdict += (
                f"; the capability probe fell back to a full compile ({fallback}), "
                "so this iteration ranks above every capability probe"
            )
        return verdict
    result = outcome.result
    if result.timed_out:
        return f"compile timed out after {timeout_s / 3600:g} h"
    if outcome.probe is None:
        return (
            f"compile_probe.py exited {result.returncode} without writing "
            f"{PROBE_FILE}; see {result.log_path}"
        )
    report = outcome.probe.get("failure_report")
    message = report.get("user_message") if isinstance(report, dict) else None
    if not isinstance(message, str) or not message:
        message = f"compile_probe.py reported status {outcome.probe.get('status')!r}"
    return message[:300]


def _partial_verdict(partial: Mapping[str, Any]) -> str:
    """What a failed compile's *partial* says it offloaded, and which
    partitions fell back to the CPU."""
    return (
        f"partial: {partial.get('ops_offloaded')} of {partial.get('ops_total')} "
        f"operators ({partial.get('ops_offload_pct')}%) and "
        f"{partial.get('gops_offload_pct')}% of GOPs on the NPU, "
        f"{', '.join(partial.get('failed_partitions') or ())} fell back to the CPU"
    )


def _board_verdict(
    outcome: BoardOutcome, timeout_s: float, objectives: Sequence[str]
) -> str:
    result, timing = outcome.result, outcome.timing or {}
    if result.timed_out:
        return f"board run timed out after {timeout_s / 3600:g} h"
    if result.returncode != 0:
        return f"board command exited {result.returncode}; see {result.log_path}"
    if timing.get("sdk_status") != "OK":
        return f"no board timing: sdk_status {timing.get('sdk_status')!r}"
    return f"no board timing: no {', no '.join(_missing_timing(timing, objectives))}"


def _unlocks_instead(stop: StopCheck, inputs: LoopInputs, state: BaseState) -> bool:
    """Whether the run of *inputs*, whose ledger holds the new record,
    unlocks its user-set flags instead of stopping as *stop* says: it
    stalled, no record unlocked them before, and one of them has an untried
    alternative value for the iteration after *state*."""
    if not stop.should_stop or not set(stop.reasons) <= _STALLS or _unlocked(inputs):
        return False
    records = inputs.ledger.records
    ranked = rank_candidates(inputs, state, records=records, unlocked=True)
    return any(candidate.tier == USER_FLAG_TIER for candidate in ranked)


def _tried(records: Sequence[IterationRecord], flag: str, start: Any) -> str:
    """The values other than *start* that *records* tried for *flag*, each
    with its iteration."""
    return ", ".join(
        f"{change.value!r} in iteration {record.index}"
        for record in records
        for change in record.proposal
        if change.flag == flag and not same_value(change.value, start)
    )


def _kept_why(
    inputs: LoopInputs, flag: str, start: Any, no_alternative: Mapping[str, str]
) -> str:
    """Why the best config, or the run without one, keeps the user-set
    *flag* at *start*."""
    if flag in no_alternative:
        return no_alternative[flag]
    if not _unlocked(inputs):
        return "locked: the run never stalled, so it never unlocked the user-set flags"
    tried = _tried(inputs.ledger.records, flag, start)
    if not tried:
        return "unlocked, but the run stopped before it tried an alternative"
    best = inputs.ledger.best(list(inputs.settings.objectives))
    if best is None or not best.compiled:
        return f"unlocked, but the alternatives the run tried did not compile: {tried}"
    return (
        f"unlocked, but the alternatives the run tried did not beat the best: {tried}"
    )


def _user_flags(inputs: LoopInputs, objectives: list[str]) -> dict[str, Any]:
    """The summary's ``user_flags``, which accounts for each flag of the
    user's own config but its device once, judged by the best compiled
    config: ``replaced_at_start``, the flags a required or protected value
    or an analysis setting replaced; ``changed``, each user-set flag the
    best sets to another value than the run started with, as ``{flag, from,
    to, iteration}``, the iteration being the latest one up to the best
    whose proposal set that value; and ``kept``, every other user-set flag
    and each flag a required or protected value pins at the user's own
    value, as ``{flag, value, why}``. The reason of a pinned flag, and of a
    flag with no alternative value, is the one ``select_flags.py`` reports;
    any other says whether the run never unlocked the flags, tried
    alternatives that did not beat the best (or compile), or stopped before
    it tried one."""
    report = propose(inputs, report_only=True)["user_flags"]
    no_alternative = {entry["flag"]: entry["why"] for entry in report["kept"]}
    best = inputs.ledger.best(objectives)
    if best is not None and not best.compiled:
        best = None
    changed: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    for flag in sorted(inputs.user_flags):
        start = _started_with(inputs, flag)
        if best is None or same_value(best.flags.get(flag), start):
            why = _kept_why(inputs, flag, start, no_alternative)
            kept.append({"flag": flag, "value": start, "why": why})
            continue
        value = best.flags.get(flag)
        setters = [
            record.index
            for record in inputs.ledger.records
            if record.index <= best.index
            and any(
                change.flag == flag and same_value(change.value, value)
                for change in record.proposal
            )
        ]
        changed.append(
            {
                "flag": flag,
                "from": start,
                "to": value,
                "iteration": max(setters, default=None),
            }
        )
    kept += [
        entry for entry in report["kept"] if entry["flag"] in inputs.user_flags_pinned
    ]
    return {
        "replaced_at_start": report["replaced_at_start"],
        "changed": changed,
        "kept": sorted(kept, key=lambda entry: str(entry["flag"])),
    }


def best_config_path(inputs: LoopInputs) -> Path:
    """Where the run of *inputs* keeps its best compiled config."""
    return inputs.run.path / BEST_DIR / inputs.product_profile.config_file


def _offloaded_gops_pct(cache_dir: Path, profile: ProductProfile) -> float | None:
    """The GOPs-offloaded percentage of the final pass summary in *cache_dir*,
    read with the profile's pattern; ``None`` without one."""
    text = final_summary_text(cache_dir, profile)
    match = (
        None
        if text is None
        else profile.summary_patterns["offloaded_gops_pct"].search(text)
    )
    return float(match.group(1)) if match else None


def _hands_over_best(inputs: LoopInputs, objectives: list[str]) -> bool:
    """Whether the run has a best config to hand over: one compiled, and not
    a probe whose full compile, the run's confirmation, failed."""
    best = inputs.ledger.best(objectives)
    return best is not None and best.compiled and not inputs.ledger.confirm_failed()


def _read_summary_handoff(run_dir: Path) -> dict[str, Any] | None:
    """The existing summary ``handoff`` entry in *run_dir*, if any."""
    path = run_dir / SUMMARY_FILE
    if not path.is_file():
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(summary, dict):
        return None
    handoff = summary.get("handoff")
    return dict(handoff) if isinstance(handoff, dict) else None


def _write_summary(
    path: Path,
    inputs: LoopInputs,
    objectives: list[str],
    *,
    handoff: Mapping[str, Any] | None = None,
) -> None:
    """Write the ledger's summary with the ``user_flags`` of *inputs* and the
    path of the best compiled config, ``None`` while no iteration compiled,
    and the config path of ``default_goal_best``. Optional *handoff* is
    recorded when the template offered a hand-off or when a prior entry must
    be kept."""
    summary = inputs.ledger.summary(
        objectives, request=inputs.settings.objectives_request
    )
    summary["user_flags"] = _user_flags(inputs, objectives)
    summary["excluded_during_run"] = dict(sorted(inputs.excluded_during_run.items()))
    if summary["confirmation"] is not None:
        probe = inputs.run.path / f"iteration_{summary['confirmation']['confirms']}"
        summary["confirmation"]["config"] = str(
            probe / inputs.product_profile.config_file
        )
    goal_best = summary["default_goal_best"]
    if goal_best is not None:
        iteration = inputs.run.path / f"iteration_{goal_best['index']}"
        goal_best["config"] = str(iteration / inputs.product_profile.config_file)
    summary["best_config"] = (
        str(best_config_path(inputs)) if _hands_over_best(inputs, objectives) else None
    )
    if handoff is not None:
        summary["handoff"] = dict(handoff)
    write_atomic(path, json.dumps(summary, indent=2))


def _template_skill_installed(name: str) -> bool:
    """Whether the skill for hand-off *name* is installed next to this template.

    The installed directory name matches the hand-off name from the product
    profile's TEMPLATE_HANDOFFS.
    """
    skills_root = Path(__file__).resolve().parents[1].parent
    return (skills_root / name / "SKILL.md").is_file()


def _model_sha256(inputs: LoopInputs) -> str:
    model = inputs.identity.get("model")
    if isinstance(model, Mapping):
        sha = model.get("sha256")
        if isinstance(sha, str):
            return sha
    return ""


# Outcomes that mean the hand-off was answered or finished. A summary entry
# that is still only ``offered`` does not block a re-offer: if the printed
# handoff_due was missed, the next stop may print it again. ``offered.json``
# is written when a terminal outcome is recorded, not at first print.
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


def _already_handed_off(run_dir: Path, name: str, model_sha: str) -> bool:
    """Whether this work dir already finished *name* for *model_sha*.

    Blocks only on a terminal summary outcome or on ``offered.json`` written
    when that outcome was recorded. A bare ``outcome: offered`` does not
    block, so a missed print can be re-offered.
    """
    if not model_sha:
        return False
    summary_path = run_dir / SUMMARY_FILE
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            summary = None
        if isinstance(summary, dict):
            handoff = summary.get("handoff")
            if (
                isinstance(handoff, dict)
                and handoff.get("name") == name
                and handoff.get("model_sha256") == model_sha
                and handoff.get("outcome") in _TERMINAL_HANDOFF_OUTCOMES
            ):
                return True
    marker = run_dir / "handoffs" / name / "offered.json"
    if not marker.is_file():
        return False
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and data.get("model_sha256") == model_sha


def _frontend_flags(inputs: LoopInputs, config_path: Path) -> dict[str, Any]:
    """Frontend flags of *config_path*, named as ``read_flags`` names them."""
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    if not isinstance(config, dict):
        return {}
    layout = inputs.product_profile.config_layout
    flags = read_flags(config, layout, types=inputs.types)
    prefix = frontend_prefix(layout)
    return {name: value for name, value in flags.items() if name.startswith(prefix)}


def _dtype_gap_entries(run_dir: Path) -> dict[str, Any] | None:
    """Non-empty ``dtype_gap`` object from the run's gap report, else None."""
    gap_path = run_dir / GAP_REPORT_FILE
    try:
        gap_report = json.loads(gap_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(gap_report, dict):
        return None
    dtype_gap = gap_report.get("dtype_gap")
    if not isinstance(dtype_gap, dict) or not dtype_gap.get("entries"):
        return None
    return dtype_gap


def _first_template_handoff_name(inputs: LoopInputs, run_dir: Path) -> str | None:
    """First profile TEMPLATE_HANDOFFS name that is installed and not finished."""
    model_sha = _model_sha256(inputs)
    return next(
        (
            candidate
            for candidate in inputs.product_profile.template_handoffs
            if _template_skill_installed(candidate)
            and not _already_handed_off(run_dir, candidate, model_sha)
        ),
        None,
    )


def _value_range_handoff_warn(
    inputs: LoopInputs, run_dir: Path, stop: StopCheck
) -> dict[str, Any] | None:
    """Early HITL notice when a dtype gap appears before the loop stops.

    Ordinary flag trials continue; this never sets ``handoff_due``, never
    writes ``offered.json``, and never records a summary ``handoff`` offer.
    """
    if stop.should_stop:
        return None
    dtype_gap = _dtype_gap_entries(run_dir)
    if dtype_gap is None:
        return None
    name = _first_template_handoff_name(inputs, run_dir)
    if name is None:
        return None
    return {
        "name": name,
        "costly": True,
        "dtype_gap": dtype_gap,
        "model_sha256": _model_sha256(inputs),
        "note": (
            "Integer-width dtype gap seen before the flag loop stops; "
            "ordinary flag trials continue. A handoff_due offer is printed "
            "only when the loop stops with this gap still present."
        ),
    }


def _value_range_handoff_due(
    inputs: LoopInputs, run_dir: Path, stop: StopCheck, objectives: list[str]
) -> dict[str, Any] | None:
    """Guarded offer for the first TEMPLATE_HANDOFFS name that may run, or None.

    Never changes *stop*. All of: loop stopped, the profile lists a hand-off
    in TEMPLATE_HANDOFFS whose skill is installed next to the template,
    non-empty dtype_gap, and this model SHA was not offered that hand-off
    before. The product profile supplies the skill directory name.
    """
    if not stop.should_stop:
        return None
    dtype_gap = _dtype_gap_entries(run_dir)
    if dtype_gap is None:
        return None
    model_sha = _model_sha256(inputs)
    name = _first_template_handoff_name(inputs, run_dir)
    if name is None:
        return None
    best = inputs.ledger.best(objectives)
    best_config = (
        str(best_config_path(inputs)) if _hands_over_best(inputs, objectives) else None
    )
    fe_flags: dict[str, Any] = {}
    if best is not None and best.compiled:
        config_path = (
            run_dir / f"iteration_{best.index}" / inputs.product_profile.config_file
        )
        if config_path.is_file():
            fe_flags = _frontend_flags(inputs, config_path)
    consent = "given" if name in inputs.settings.auto_run_handoffs else "required"
    result_dir = run_dir / "handoffs" / name
    return {
        "name": name,
        "consent": consent,
        "costly": True,
        "model": str(inputs.settings.model),
        "model_sha256": model_sha,
        "best_config": best_config,
        "fe_flags": fe_flags,
        "dtype_gap": dtype_gap,
        "questions": {
            "input_guarantees": (
                "Per-input min/max or integer type, confirmed as a guarantee "
                "for ALL valid inputs of the application"
            ),
            "input_data": (
                "Optional absolute paths to representative tensors; used only "
                "to propose a bound for the user to confirm"
            ),
            "assume_defined_integer_behavior": (
                "Opt-in: no unspecified ONNX integer behavior"
            ),
            "assume_no_nan_topk": "Opt-in when TopK windowing applies",
            "target_profile": "Optional versioned native target profile JSON",
        },
        "answers": dict(inputs.settings.handoff_inputs.get(name, {})),
        "result_dir": str(result_dir),
    }


def _write_timing(path: Path, timing: Mapping[str, Any]) -> None:
    write_atomic(path, json.dumps(timing, indent=2))


def _declined_iteration(
    inputs: LoopInputs, state: BaseState, plan: _Plan, iteration_dir: Path
) -> tuple[IterationRecord, None]:
    """The record of an iteration whose every change the user declined: it
    compiles nothing, and its declined changes count as tried."""
    path = iteration_dir / PROPOSAL_FILE
    try:
        iteration_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(plan.executed, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise CompileStartError(
            f"{path}: {exc.strerror or exc}; iteration {state.index} was not "
            "recorded"
        ) from exc
    declined = [FlagChange(**change) for change in plan.declined]
    names = ", ".join(f"{c.flag}={c.value!r}" for c in declined)
    record = IterationRecord(
        index=state.index,
        flags=plan.flags,
        compiled=False,
        verdict=f"every change was declined ({names}); nothing was compiled",
        failure="declined",
        declined=declined,
    )
    return record, None


def _compile_iteration(
    inputs: LoopInputs,
    state: BaseState,
    plan: _Plan,
    *,
    iteration_dir: Path,
    config: Path,
    timing_file: Path,
    cache_dir: Path,
    board_request: BoardRequest | None,
    compile_fn: Callable[[CompileRequest], CompileOutcome],
    board_fn: Callable[[BoardRequest], BoardOutcome],
    compile_timeout_s: float,
    board_timeout_s: float,
) -> tuple[IterationRecord, str | None, float, float | None]:
    """Compile *plan* in *iteration_dir*, run the board after a full compile
    of a run with a board-timed objective, and return the record, the board
    failure, and how long the compile and the board command ran."""
    settings = inputs.settings
    # The path being written, None while the compile starts.
    writing: Path | None = iteration_dir
    try:
        iteration_dir.mkdir(parents=True, exist_ok=True)
        writing = config
        config.write_bytes(plan.config)
        writing = iteration_dir / PROPOSAL_FILE
        writing.write_text(json.dumps(plan.executed, indent=2) + "\n", encoding="utf-8")
        writing = timing_file
        timing_file.unlink(missing_ok=True)
        writing = None
        compiled_by = compile_fn(
            CompileRequest(
                settings.model,
                config,
                cache_dir,
                iteration_dir,
                plan.depth,
                inputs.product_profile_path,
                compile_timeout_s,
            )
        )
    except OSError as exc:
        what = (
            f"cannot start the compile: {exc}"
            if writing is None
            else f"{writing}: {exc.strerror or exc}"
        )
        raise CompileStartError(
            f"{what}; iteration {state.index} was not compiled, and nothing was "
            "recorded"
        ) from exc
    probe = compiled_by.probe
    compile_failure = _compile_failure(compiled_by)
    ran = (
        "full" if plan.depth == "full" or "fallback" in (probe or {}) else "capability"
    )
    board: BoardOutcome | None = None
    board_failure: str | None = None
    timing_unwritten: str | None = None
    if compile_failure is None and ran == "full" and board_request is not None:
        board = board_fn(board_request)
        if board.timing is not None:
            try:
                _write_timing(timing_file, board.timing)
            except OSError as exc:
                # The timing is in the record; losing it would lose the
                # compile and the board run before it.
                timing_unwritten = f"{exc.strerror or exc}"
        board_failure = _board_failure(board, settings.objectives)
    record = IterationRecord(
        index=state.index,
        flags=plan.flags,
        compiled=compile_failure is None,
        proposal=[FlagChange(**change) for change in plan.changes],
        compile_depth=ran,
        failure=compile_failure or board_failure,
    )
    partial = (probe or {}).get("partial")
    if compile_failure == "compile-failed" and isinstance(partial, dict):
        record.partial = dict(partial)
    if record.compiled:
        _measure(
            record,
            IterationArtifacts(
                ran,
                probe,
                _offloaded_gops_pct(cache_dir, inputs.product_profile),
                None if board is None else board.timing,
                sum(op_type_counts(settings.model).values()),
            ),
        )
    record.verdict = _compile_verdict(record, compiled_by, compile_timeout_s)
    if record.partial is not None:
        record.verdict += "; " + _partial_verdict(record.partial)
    if board is not None and board_failure is not None:
        record.verdict += "; " + _board_verdict(
            board, board_timeout_s, settings.objectives
        )
    if timing_unwritten is not None:
        record.verdict += (
            f"; {TIMING_FILE} could not be written ({timing_unwritten}); the "
            "record keeps the timing"
        )
    record.declined = [FlagChange(**change) for change in plan.declined]
    board_duration = None if board is None else board.result.duration_s
    return record, board_failure, compiled_by.result.duration_s, board_duration


def run_one(
    inputs: LoopInputs,
    *,
    proposal: Mapping[str, Any] | None,
    confirm_best: bool = False,
    compile_depth: str | None = None,
    compile_fn: Callable[[CompileRequest], CompileOutcome] = probe_compile,
    board_fn: Callable[[BoardRequest], BoardOutcome] = run_board,
    compile_timeout_s: float = COMPILE_TIMEOUT_S,
    board_timeout_s: float = BOARD_TIMEOUT_S,
) -> IterationOutcome:
    """Run the next iteration of the run of *inputs*: the *proposal*, or with
    *confirm_best* the best capability probe at full depth.

    Raises ``ProposalRefused`` before anything is written when the iteration
    may not compile what it is asked to, ``RunSettingsError`` when the
    program of the board command it will run cannot run, as
    ``board_program_problem`` says for ``run_board``, or when the run's
    directory cannot be claimed, ``CompileStartError`` naming the path or the
    compile when a file of the iteration cannot be written or the compile
    cannot start, ``LedgerError`` naming the ledger when the record cannot be
    appended to it, and ``OutputError`` naming the file when an output cannot
    be written after that.
    """
    settings = inputs.settings
    objectives = list(settings.objectives)
    state = base_state(inputs)
    plan = _plan(
        inputs, state, proposal, confirm_best=confirm_best, compile_depth=compile_depth
    )
    iteration_dir = inputs.run.path / f"iteration_{state.index}"
    config = iteration_dir / inputs.product_profile.config_file
    timing_file = iteration_dir / TIMING_FILE
    cache_dir = iteration_dir / settings.model.stem
    board_request: BoardRequest | None = None
    if board_objectives(objectives):
        # load_run_settings gives every run with a board-timed objective a board.
        assert settings.board is not None
        board_request = BoardRequest(
            settings.board,
            iteration_dir,
            settings.model,
            cache_dir,
            config,
            board_timeout_s,
            settings.path.parent,
            inputs.product_profile,
        )
        problem = (
            board_program_problem(board_request) if board_fn is run_board else None
        )
        if problem is not None:
            raise RunSettingsError(f"{problem}; nothing was compiled")
    run = claim_run(inputs)
    with _iteration_lock(run.path, state.index):
        if plan.compiles:
            record, board_failure, compile_s, board_s = _compile_iteration(
                inputs,
                state,
                plan,
                iteration_dir=iteration_dir,
                config=config,
                timing_file=timing_file,
                cache_dir=cache_dir,
                board_request=board_request,
                compile_fn=compile_fn,
                board_fn=board_fn,
                compile_timeout_s=compile_timeout_s,
                board_timeout_s=board_timeout_s,
            )
        else:
            record, board_failure = _declined_iteration(
                inputs, state, plan, iteration_dir
            )
            compile_s, board_s = None, None

        records = [*inputs.ledger.records, record]
        ledger = Ledger(run.path / LEDGER_FILE, records)
        after = dataclasses.replace(inputs, ledger=ledger)
        next_state = base_state(after)
        criteria = stop_criteria(
            after,
            next_state,
            records=records,
            latency_unmeasurable=board_failure is not None,
        )
        stop = ledger.evaluate_stop(objectives, criteria)
        if confirm_best:
            confirmed = _stop_it_confirms(inputs, state)
            # A target only the probe's estimate reached, which its full
            # compile misses, leaves the stop to the rules again.
            if "target-reached" not in confirmed.reasons or stop.metrics.get(
                "target_reached"
            ):
                stop = confirmed
        elif _unlocks_instead(stop, after, next_state):
            record.unlocks_user_flags = True
            stop = StopCheck(False, stop.reasons, stop.metrics)
        # Template may offer a TEMPLATE_HANDOFFS skill beside this stop
        # (_write_run_outputs); never change should_stop/reasons/metrics here.
        record.stop_check = stop.as_dict()

        with _signals_deferred() as pending:
            outcome = _record_and_write(
                inputs,
                after,
                run,
                record,
                stop,
                ledger,
                iteration_dir,
                objectives,
                state.base_flags,
                compile_duration_s=compile_s,
                board_duration_s=board_s,
            )
        if pending:
            return dataclasses.replace(outcome, interrupted=pending[0])
        return outcome


def _record_and_write(
    inputs: LoopInputs,
    after: LoopInputs,
    run: RunDir,
    record: IterationRecord,
    stop: StopCheck,
    ledger: Ledger,
    iteration_dir: Path,
    objectives: list[str],
    base_flags: dict[str, Any],
    *,
    compile_duration_s: float | None = None,
    board_duration_s: float | None = None,
) -> IterationOutcome:
    """Append *record*, then write the iteration's and the run's outputs."""
    try:
        append_record(ledger.path, record)
    except OSError as exc:
        raise LedgerError(
            f"{ledger.path}: cannot append to this ledger: {exc}"
        ) from exc
    output = result_path = iteration_dir / RESULT_FILE
    try:
        write_iteration_result(
            iteration_dir,
            record,
            objectives,
            compile_duration_s=compile_duration_s,
            board_duration_s=board_duration_s,
        )
        # Both reports share REPORT_FILE: the iteration's report, then the
        # lines of the flags it did not consider.
        output = iteration_dir / REPORT_FILE
        report = iteration_report(record, ledger, objectives, base_flags)
        considered = not_considered_report(after)
        text = report + "\n" + considered if considered else report
        write_atomic(output, text if text.endswith("\n") else text + "\n")
        handoff_due, handoff_warn = _write_run_outputs(
            after, run.path, objectives, stop=stop
        )
    except Exception as exc:  # noqa: BLE001
        # Any failure here comes after the append: report it as an output
        # error with the recorded iteration, never as a traceback.
        if isinstance(exc, _Unwritable):
            output, exc = exc.path, exc.cause
        raise OutputError(
            f"{output}: cannot write it ({_why(exc)}); the record of iteration "
            f"{record.index} was appended to {ledger.path}",
            IterationOutcome(
                record,
                stop,
                result_path,
                run.path,
                base_flags=base_flags,
                ledger=ledger,
            ),
        ) from exc
    return IterationOutcome(
        record,
        stop,
        result_path,
        run.path,
        base_flags=base_flags,
        ledger=ledger,
        handoff_due=handoff_due,
        handoff_warn=handoff_warn,
    )


class _Unwritable(Exception):
    """A run output *path* that *cause* kept from being written."""

    def __init__(self, path: Path, cause: Exception) -> None:
        super().__init__(path, cause)
        self.path, self.cause = path, cause


def _why(exc: BaseException) -> object:
    return exc.strerror if isinstance(exc, OSError) and exc.strerror else exc


def _write_run_outputs(
    inputs: LoopInputs,
    run_dir: Path,
    objectives: list[str],
    *,
    stop: StopCheck,
    offer_template_handoff: bool = True,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Write the run's outputs from the ledger of *inputs*: the summary, the
    best config (or remove it when there is none to hand over) and the gap
    report. Returns ``(handoff_due, handoff_warn)`` (never changes *stop*).
    Raises ``_Unwritable`` naming the output that failed.

    *offer_template_handoff* is False for ``--rewrite-outputs``: that path
    rebuilds files and must not consume a fresh offer without printing it.
    """
    settings, ledger = inputs.settings, inputs.ledger
    output = run_dir / SUMMARY_FILE
    handoff_due: dict[str, Any] | None = None
    handoff_warn: dict[str, Any] | None = None
    try:
        # Gap report first so the hand-off offer can read dtype_gap; summary
        # is rewritten below when a hand-off is offered.
        output = run_dir / GAP_REPORT_FILE
        write_gap_report(
            run_dir=run_dir,
            ledger=ledger,
            objectives=objectives,
            model=settings.model,
            spill_workdir=settings.spill_workdir,
            config_file=inputs.product_profile.config_file,
        )
        if offer_template_handoff:
            handoff_due = _value_range_handoff_due(inputs, run_dir, stop, objectives)
            # Early warn only while the loop still runs; never together with
            # handoff_due, and never recorded as an offer on the summary.
            if handoff_due is None:
                handoff_warn = _value_range_handoff_warn(inputs, run_dir, stop)
        output = run_dir / SUMMARY_FILE
        # Keep a prior handoff entry across rebuilds (confirm-best, rewrite
        # outputs, later iterations) so declined/failed/applied survive.
        summary_handoff = _read_summary_handoff(run_dir)
        if handoff_due is not None:
            # Record the offer on the summary only. Do not write offered.json
            # yet: that marker is for a finished outcome so a missed print can
            # be re-offered. The entry skill writes it via record_handoff_outcome.
            summary_handoff = {
                "name": handoff_due["name"],
                "model_sha256": handoff_due["model_sha256"],
                "consent": handoff_due["consent"],
                "outcome": "offered",
            }
            Path(handoff_due["result_dir"]).mkdir(parents=True, exist_ok=True)
        _write_summary(output, inputs, objectives, handoff=summary_handoff)
        best = ledger.best(objectives)
        output = best_config_path(inputs)
        if best is None or not _hands_over_best(inputs, objectives):
            output.unlink(missing_ok=True)
        else:
            source = (
                run_dir / f"iteration_{best.index}" / inputs.product_profile.config_file
            )
            write_atomic(output, source.read_bytes())
    except Exception as exc:  # noqa: BLE001
        raise _Unwritable(output, exc) from exc
    return handoff_due, handoff_warn


# -- the command line ----------------------------------------------------------------

_INPUT_ERRORS = (
    ConfigError,
    FindingsError,
    FlagCatalogError,
    LedgerError,
    ModelLoadError,
    ProfileError,
    ProposalRefused,
    ProtectedFlagsError,
    RunSettingsError,
)


def _read_proposal(path: Path) -> dict[str, Any]:
    """The proposal in the file *path*. Raises ``ProposalRefused`` naming
    *path* for a file that cannot be read, holds no JSON object, or gives a
    key more than once."""
    try:
        proposal, repeated = read_strict_json(path)
    except (OSError, ValueError) as exc:
        raise ProposalRefused(f"{path}: cannot read the proposal: {exc}") from exc
    if repeated:
        raise ProposalRefused(*(f"{path}: {problem}" for problem in repeated))
    if not isinstance(proposal, dict):
        raise ProposalRefused(f"{path}: a proposal is a JSON object, got {proposal!r}")
    return proposal


def _rewrite_outputs(inputs: LoopInputs) -> int:
    """``--rewrite-outputs``: the run's outputs again from its ledger."""
    if not inputs.run.resumed or not inputs.ledger.records:
        print(
            f"error: no iteration of this run is recorded in "
            f"{inputs.settings.work_dir}; there is nothing to rewrite",
            file=sys.stderr,
        )
        return 3
    last = inputs.ledger.records[-1]
    stop = (
        StopCheck(**last.stop_check)
        if last.stop_check is not None
        else StopCheck(False, [], {})
    )
    try:
        _write_run_outputs(
            inputs,
            inputs.run.path,
            list(inputs.settings.objectives),
            stop=stop,
            offer_template_handoff=False,
        )
    except _Unwritable as exc:
        print(
            f"error: {exc.path}: cannot write it ({_why(exc.cause)})", file=sys.stderr
        )
        return 3
    rewritten = {
        "rewritten": str(inputs.run.path),
        "iterations": len(inputs.ledger.records),
    }
    print(json.dumps(rewritten, indent=2))
    return 0


def iteration_report(
    record: IterationRecord,
    ledger: Ledger,
    objectives: list[str],
    base_flags: Mapping[str, Any],
) -> str:
    """What the user sees after the iteration *record*: the flags it changed
    from *base_flags*, the flags of the iteration it changed, or what its
    confirmation found; the best iteration so far; and the table of every
    iteration of *ledger*, so that a run going the wrong way shows early."""
    found = ledger.confirmation()
    confirms = found[1] if found is not None and found[0] is record else None
    if record.proposal:
        changed = ", ".join(
            f"{c.flag} {base_flags.get(c.flag, c.default)} -> {c.value}"
            for c in record.proposal
        )
    elif confirms is not None and record.compiled:
        changed = f"confirmed iteration {confirms.index} at full depth"
    elif confirms is not None:
        changed = (
            f"the full compile of iteration {confirms.index} failed: {record.failure}"
        )
    else:
        changed = "the baseline" if record.index == 0 else "no flag changed"
    best = ledger.best(objectives)
    if ledger.confirm_failed():
        best_line = "best so far: none confirmed"
    elif best is not None and best.compiled:
        best_line = f"best so far: iteration {best.index}"
    else:
        best_line = "best so far: none compiled"
    return "\n".join(
        [
            f"iteration {record.index}: {changed}",
            best_line,
            ledger.summary_table(objectives),
        ]
    )


def _print_outcome(outcome: IterationOutcome, objectives: list[str]) -> None:
    """Print the recorded iteration, as the command's output, with its
    ``report``."""
    record, stop = outcome.record, outcome.stop
    ledger = (
        outcome.ledger
        if outcome.ledger is not None
        else load_ledger(outcome.run_dir / LEDGER_FILE)
    )
    printed: dict[str, Any] = {
        "index": record.index,
        "compiled": record.compiled,
        "failure": record.failure,
        "should_stop": stop.should_stop,
        "reasons": stop.reasons,
        "result": str(outcome.result_path),
        "run_dir": str(outcome.run_dir),
        "report": iteration_report(record, ledger, objectives, outcome.base_flags),
    }
    if record.unlocks_user_flags:
        printed["unlocks_user_flags"] = True
    if outcome.handoff_due is not None:
        printed["handoff_due"] = outcome.handoff_due
    if outcome.handoff_warn is not None:
        printed["handoff_warn"] = outcome.handoff_warn
    print(json.dumps(printed, indent=2))


def _iteration_index(text: str) -> int:
    try:
        index = int(text)
    except ValueError:
        index = -1
    if index < 0:
        raise argparse.ArgumentTypeError(f"not an iteration index: {text!r}")
    return index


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
        help="the config iteration 0 starts from, as given to select_flags.py",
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
    task = ap.add_mutually_exclusive_group(required=True)
    task.add_argument(
        "--proposal", type=Path, help="the proposal to compile, from select_flags.py"
    )
    task.add_argument(
        "--confirm-best",
        action="store_true",
        help="compile the best iteration, a capability probe, at full depth",
    )
    task.add_argument(
        "--rewrite-outputs",
        action="store_true",
        help="write the run's summary, best config and gap report again from "
        "its ledger, compiling nothing",
    )
    task.add_argument(
        "--index",
        type=_iteration_index,
        help="with --status: the iteration to report on",
    )
    ap.add_argument(
        "--status",
        action="store_true",
        help="print whether the iteration of --index, or the --confirm-best, is "
        "done, running or not started, writing nothing",
    )
    ap.add_argument(
        "--compile-depth",
        choices=COMPILE_DEPTHS,
        help="the depth to compile at (default: the settings' compile_depth)",
    )
    args = ap.parse_args(argv)
    if (args.index is not None) != (args.status and not args.confirm_best):
        ap.error(
            "--status takes --index <i> or --confirm-best, and --index needs --status"
        )
    with _signals_raise():
        try:
            inputs = load_inputs(
                run_settings=args.run_settings,
                profile=args.product_profile,
                config=args.config,
                findings=args.findings,
                protected_flags=args.protected_flags,
                catalog_html=args.catalog_html,
                user_config=args.user_config,
                no_user_config=args.no_user_config,
            )
            if args.status:
                print(json.dumps(iteration_status(inputs, args.index), indent=2))
                return 0
            if args.rewrite_outputs:
                return _rewrite_outputs(inputs)
            proposal = None if args.proposal is None else _read_proposal(args.proposal)
            outcome = run_one(
                inputs,
                proposal=proposal,
                confirm_best=args.confirm_best,
                compile_depth=args.compile_depth,
            )
        except _INPUT_ERRORS as exc:
            problems = (
                exc.problems
                if isinstance(
                    exc, (ProposalRefused, ProtectedFlagsError, RunSettingsError)
                )
                else (str(exc),)
            )
            for problem in problems:
                print(f"error: {problem}", file=sys.stderr)
            return 3
        except OutputError as exc:
            print(f"error: {exc}", file=sys.stderr)
            if exc.outcome is not None:
                _print_outcome(exc.outcome, list(inputs.settings.objectives))
            return 3
        except CompileStartError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 3
        except (KeyboardInterrupt, _Terminated) as exc:
            print(
                "error: interrupted; a compile or board command it was running was "
                "killed with its process group; nothing was recorded",
                file=sys.stderr,
            )
            return 130 if isinstance(exc, KeyboardInterrupt) else 128 + exc.signum
    work_dir = inputs.settings.work_dir
    if not inputs.run.resumed and outcome.run_dir != work_dir:
        print(
            f"{work_dir} holds a different run; this run uses {outcome.run_dir}",
            file=sys.stderr,
        )
    _print_outcome(outcome, list(inputs.settings.objectives))
    if outcome.interrupted is not None:
        print(
            f"error: interrupted after iteration {outcome.record.index} was "
            "recorded; its outputs are written",
            file=sys.stderr,
        )
        return 128 + outcome.interrupted
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
