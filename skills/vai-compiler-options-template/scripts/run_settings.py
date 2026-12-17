#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Check the run settings an entry skill wrote, and choose the directory of a run.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_settings.py" check \\
    <work_dir>/run_settings.json \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    [--protected-flags <file>]
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_settings.py" new \\
    --work-dir <work_dir> --answers '<json>' \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    [--protected-flags <file>] [--replace <settings>]

``new`` writes the interview answers as a settings file in the work dir
(``settings_from_answers``, ``new_settings``): ``run_settings.json``, or,
when a run started from that file, ``run_settings-<n>.json`` with the lowest
free ``<n>`` from 2. When ``run_settings.json`` exists and no run started
from it, ``new`` exits 3 and says to fix it with ``--replace``. ``--replace``
writes that file while no run started from it. It checks the settings as
``check`` does before the file is written, and prints the settings file and
the findings file that goes with it, or exits 3 with every problem.

``run_settings.json`` carries every interview answer an entry skill collects,
so a run never has to ask. ``load_run_settings`` checks every answer and
raises ``RunSettingsError`` listing every problem; ``check`` prints the
resolved settings as JSON and exits 0, or prints the problems to stderr and
exits 3.

Schema version 2 is a JSON object with these keys, the last six optional:

  schema_version        2
  model                 the ONNX model file
  device                a device ID, or a shorthand the profile resolves
  objectives            distinct metric names, in priority order
  targets               {"offload": <percentage from 0 to 100>}, or {}
  stop                  {"max_no_improvement": <int >= 1>,
                         "max_iterations": <int >= 1, or null>}
  mode                  "autonomous" or "hitl"
  compile_depth         "capability" or "full"
  board                 null, or {"command": [<string>, ...],
                        "timing_dir": <non-empty string>, optionally
                        "user_runner": <bool>}, whose strings may hold the
                        placeholders {iteration_dir}, {model}, {cache_dir} and
                        {config}; the command runs in the
                        iteration's directory, its program, when a relative
                        path with a path separator such as ./run_board.sh,
                        resolves against the settings file's directory, a
                        bare program name is looked up on PATH, and its
                        other arguments stay as written; {{ and }} write a
                        literal brace. timing_dir must hold {iteration_dir}
                        or {cache_dir}: a dir every iteration shares would
                        still hold the previous iteration's timer files.
                        Unless user_runner says the user supplied the runner,
                        the command runs one of the profile's BOARD_RUNNERS,
                        directly or through a Python interpreter, and passes
                        the options board_runner_options gives for the
                        device, which the runner must offer
  work_dir              where the run writes; it need not exist
  auto_run_handoffs     hand-offs the profile allows that may run unasked
  handoff_inputs        the interview answers of each allowed hand-off
  protected_flags       as in a protected-flags file
  spill_workdir         null, or an existing compile output dir to read
                        spills from
  excluded_flags        {<canonical flag>: <non-empty reason>}: flags this
                        run never proposes, on top of the profile's
                        EXCLUDED_FLAGS
  objectives_request    the user's own words that ask for objectives other
                        than the default goal (["offload", "npu_latency"],
                        ["offload"] without a board, with "compile" added
                        anywhere or not); required for any other goal, and
                        for e2e_latency they must ask for the end-to-end
                        time (ledger.resolve_optimization_goal); settings
                        a run already started from, with the objectives of
                        that run's identity, are not checked again

``objectives`` may give ``latency``, the deprecated name of ``e2e_latency``
(``metrics.ALIASES``); it loads as ``e2e_latency``, and a run identity that
holds it matches the identity of the same run with ``e2e_latency``, so the
run resumes. A board-timed objective (``e2e_latency``, ``npu_latency``) needs a
board and ``compile_depth`` ``"full"``, a target must belong to one of the
objectives, and in autonomous mode every auto-run hand-off needs its
``handoff_inputs``. No object in the file may give a key more than once.
Relative paths resolve against the directory of
the settings file, except ``board.timing_dir``: it is kept as written, as a
template, which the loop formats and then, when the result is relative,
resolves against that directory.

A run's identity (``run_identity``) is its product (the ``NAME`` of the
profile), model (absolute path and SHA-256), device, objectives, protected
flags, fixed flags and user-set flags, and its excluded flags when it has
any. ``claim_run_dir`` resumes the run of the same identity in the work dir. A
new run starts in the work dir itself while that holds no run, that is none of
the top-level files a run writes other than its ``run_settings.json`` and no
``iteration_*``, else in the next ``<work_dir>/run-NNN``, from ``run-002``;
either way its directory gets a ``run_identity.json``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import string
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path
from typing import Any

from config_flags import frontend_name_problems
from ledger import (
    GAP_REPORT_FILE,
    LEDGER_FILE,
    RUN_SETTINGS_FILE,
    SUMMARY_FILE,
    GoalError,
    resolve_optimization_goal,
)
from metrics import REGISTRY, board_objectives, canonical_objectives
from model_ops import has_dynamic_inputs
from product_profile import ProductProfile, ProfileError, load_profile
from protected_flags import (
    ProtectedFlag,
    ProtectedFlagsError,
    load_protected_flags,
    merge_protected_flags,
    parse_protected_flags,
)

SCHEMA_VERSION = 2
MODES = ("autonomous", "hitl")
COMPILE_DEPTHS = ("capability", "full")
BOARD_PLACEHOLDERS = frozenset({"iteration_dir", "model", "cache_dir", "config"})
SUPPORTED_TARGETS = frozenset({"offload"})
IDENTITY_FILE = "run_identity.json"
RUN_DIR_PREFIX = "run-"
# The directory that holds the best iteration's config, under the profile's
# CONFIG_FILE name.
BEST_DIR = "best"
# The top-level files and directories a run writes into its directory, except
# its copy of the run settings: an entry skill may write those into a work dir
# that holds no run yet.
_RUN_FILES = (
    IDENTITY_FILE,
    LEDGER_FILE,
    SUMMARY_FILE,
    BEST_DIR,
    GAP_REPORT_FILE,
)

_REQUIRED_KEYS = (
    "schema_version",
    "model",
    "device",
    "objectives",
    "targets",
    "stop",
    "mode",
    "compile_depth",
    "board",
    "work_dir",
)
_OPTIONAL_KEYS = (
    "objectives_request",
    "auto_run_handoffs",
    "handoff_inputs",
    "protected_flags",
    "spill_workdir",
    "excluded_flags",
)
_STOP_KEYS = ("max_no_improvement", "max_iterations")
_BOARD_KEYS = ("command", "timing_dir")
# What a problem in the settings' own protected_flags names as its origin.
_PROTECTED_ORIGIN = "run_settings.protected_flags"
_NUMBERED_RUN = re.compile(re.escape(RUN_DIR_PREFIX) + "([0-9]{3,})")


class RunSettingsError(ValueError):
    """Run settings a run cannot start from.

    ``problems`` lists every problem found; the message is the problems, one
    per line.
    """

    def __init__(self, *problems: str) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class BoardSettings:
    """How a run times a compiled model on the board: the command to run and
    the directory it leaves the timing in, both with placeholders, and
    whether the command is a runner the user supplied."""

    command: tuple[str, ...]
    timing_dir: str
    user_runner: bool = False


@dataclass(frozen=True)
class RunSettings:
    """The checked answers of a ``run_settings.json``: absolute paths, except
    ``board.timing_dir``, which stays the template it is written as, and the
    device ID a shorthand stands for; ``product`` is the ``NAME`` of the
    profile they were checked with."""

    path: Path
    model: Path
    device: str
    objectives: tuple[str, ...]
    targets: Mapping[str, float]
    max_no_improvement: int
    max_iterations: int | None
    mode: str
    compile_depth: str
    board: BoardSettings | None
    auto_run_handoffs: tuple[str, ...]
    handoff_inputs: Mapping[str, Any]
    work_dir: Path
    protected_flags: Mapping[str, ProtectedFlag]
    spill_workdir: Path | None
    product: str
    # The run's own exclusions, on top of the profile's.
    excluded_flags: Mapping[str, str] = field(default_factory=dict)
    # The user's words that asked for objectives other than the default goal.
    objectives_request: str | None = None

    @property
    def autonomous(self) -> bool:
        return self.mode == "autonomous"


# -- reading the answers -----------------------------------------------------
# Each reader returns the answer to one key of the settings object *data* and
# adds a problem to *problems* when the answer is invalid. A missing key, which
# _key_problems reports, or an invalid answer reads as a stand-in of the
# answer's type; load_run_settings raises before it uses one.


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return _is_int(value) or isinstance(value, float)


def _is_strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _key_problems(
    data: Mapping[str, Any],
    required: Sequence[str],
    optional: Sequence[str] = (),
    *,
    within: str = "",
) -> list[str]:
    """A problem for each key of *required* that *data* lacks, and for each key
    of *data* that neither *required* nor *optional* names; *within* is where
    *data* sits in the settings, written before its key names."""
    known = [*required, *optional]
    problems = [f"missing key {within + key!r}" for key in required if key not in data]
    problems += [
        f"unknown key {within + key!r}; the keys are {', '.join(known)}"
        for key in sorted(data)
        if key not in known
    ]
    return problems


def _path(
    data: Mapping[str, Any], key: str, base: Path, problems: list[str]
) -> Path | None:
    """The path *key* names, resolved against *base*."""
    if key not in data:
        return None
    value = data[key]
    if isinstance(value, str) and value and "\0" not in value:
        return base / value
    problems.append(f"{key} must be a non-empty path without NUL, got {value!r}")
    return None


def _choice(
    data: Mapping[str, Any], key: str, choices: Sequence[str], problems: list[str]
) -> str:
    if key not in data:
        return ""
    value = data[key]
    if isinstance(value, str) and value in choices:
        return value
    problems.append(
        f"{key} must be one of {', '.join(map(repr, choices))}, got {value!r}"
    )
    return ""


def _device(
    data: Mapping[str, Any], profile: ProductProfile, problems: list[str]
) -> str:
    if "device" not in data:
        return ""
    device = data["device"]
    if isinstance(device, str) and device.strip():
        return profile.resolve_device(device)
    problems.append(f"device must be a device ID or shorthand, got {device!r}")
    return ""


def _objectives(data: Mapping[str, Any], problems: list[str]) -> tuple[str, ...]:
    """The objectives: distinct names of ``metrics.REGISTRY``, as it is now,
    each deprecated alias (``metrics.ALIASES``) replaced by its metric."""
    if "objectives" not in data:
        return ()
    names = data["objectives"]
    if not _is_strings(names) or not names:
        problems.append(
            f"objectives must be a non-empty list of metric names, got {names!r}"
        )
        return ()
    known = ", ".join(sorted(REGISTRY))
    names = canonical_objectives(names)
    for name in sorted(set(names)):
        if name not in REGISTRY:
            problems.append(
                f"objectives: {name!r} is not a metric; the metrics are {known}"
            )
        if names.count(name) > 1:
            problems.append(f"objectives: {name!r} is listed more than once")
    return tuple(names)


def _objectives_request(
    data: Mapping[str, Any],
    objectives: Sequence[str],
    problems: list[str],
    *,
    run_started: bool,
) -> str | None:
    """The user's words that asked for *objectives*, checked by
    ``ledger.resolve_optimization_goal``: a goal other than the default needs
    them, and ``e2e_latency`` needs words that ask for the end-to-end time.
    Settings a run already started from, with the objectives of that run's
    identity (*run_started*), are not checked again: the identity fixes the
    goal, and settings written before ``objectives_request`` existed resume
    without it. Kept settings edited to another goal are checked."""
    request = data.get("objectives_request")
    if request is not None and not isinstance(request, str):
        problems.append(f"objectives_request must be a string, got {request!r}")
        return None
    if not objectives:
        return request
    try:
        goal = resolve_optimization_goal(
            objectives, request, board=data.get("board") is not None
        )
    except GoalError as exc:
        if not run_started:
            problems.append(str(exc))
        return (request.strip() or None) if isinstance(request, str) else None
    request = goal["request"]
    return request if isinstance(request, str) else None


def _targets(
    data: Mapping[str, Any], objectives: Sequence[str], problems: list[str]
) -> dict[str, float]:
    """The targets: a percentage for each objective in ``SUPPORTED_TARGETS``
    that is one of *objectives*, which are not checked against when empty."""
    if "targets" not in data:
        return {}
    targets = data["targets"]
    if not isinstance(targets, dict):
        problems.append(
            "targets must be an object that maps an objective to its target, "
            f"got {targets!r}"
        )
        return {}
    supported = ", ".join(sorted(SUPPORTED_TARGETS))
    valid: dict[str, float] = {}
    for name in sorted(targets):
        value = targets[name]
        if name not in SUPPORTED_TARGETS:
            problems.append(
                f"targets: {name!r} cannot have a target; only {supported} can"
            )
        elif _is_number(value) and 0 <= value <= 100:
            valid[name] = float(value)
        else:
            problems.append(
                f"targets.{name} must be a percentage from 0 to 100, got {value!r}"
            )
        if objectives and name not in objectives:
            problems.append(
                f"targets: {name!r} is not an objective of this run (objectives: "
                f"{', '.join(objectives)}); a target must belong to one of the "
                "run's objectives"
            )
    return valid


def _stop(data: Mapping[str, Any], problems: list[str]) -> tuple[int, int | None]:
    """``max_no_improvement`` and ``max_iterations``."""
    if "stop" not in data:
        return 0, None
    stop = data["stop"]
    if not isinstance(stop, dict):
        problems.append(
            f"stop must be an object with the keys {', '.join(_STOP_KEYS)}, "
            f"got {stop!r}"
        )
        return 0, None
    found = _key_problems(stop, _STOP_KEYS, within="stop.")
    limit: Any = stop.get("max_no_improvement")
    iterations: Any = stop.get("max_iterations")
    if "max_no_improvement" in stop and not (_is_int(limit) and limit >= 1):
        found.append(f"stop.max_no_improvement must be an int >= 1, got {limit!r}")
    if iterations is not None and not (_is_int(iterations) and iterations >= 1):
        found.append(
            f"stop.max_iterations must be null or an int >= 1, got {iterations!r}"
        )
    problems += found
    return (0, None) if found else (limit, iterations)


def _board_string_problems(where: str, text: str) -> list[str]:
    """Why the board string *text*, found at *where*, cannot become a command
    argument or a path: a NUL, or a replacement field that is not a bare
    placeholder such as ``{model}``."""
    if "\0" in text:
        return [f"{where} {text!r} holds a NUL"]
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as exc:
        return [f"{where} {text!r} is not a valid template: {exc}"]
    known = ", ".join(f"{{{name}}}" for name in sorted(BOARD_PLACEHOLDERS))
    problems: list[str] = []
    for _, name, spec, conversion in parsed:
        if name is None:
            continue
        if name not in BOARD_PLACEHOLDERS:
            problems.append(
                f"{where} {text!r}: {{{name}}} is not a placeholder; the "
                f"placeholders are {known}, and {{{{ and }}}} write a literal "
                "brace"
            )
        elif spec or conversion:
            problems.append(
                f"{where} {text!r}: write the placeholder {{{name}}} without a "
                "conversion or format spec"
            )
    return problems


# The placeholders that make a timing dir the iteration's own.
_PER_ITERATION = frozenset({"iteration_dir", "cache_dir"})


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


_PYTHON = re.compile(r"python[0-9.]*(\.exe)?", re.IGNORECASE)


def _runner_problems(
    board: BoardSettings, device: str, profile: ProductProfile, base: Path
) -> list[str]:
    """Why *board* may not time this run on *device*. Unless the user supplied
    the runner (``user_runner``), the command runs one of the profile's
    runners, directly or through a Python interpreter, passes every option
    the device needs, and the runner offers them."""
    if board.user_runner:
        return []
    command = board.command
    program = command[0]
    if _PYTHON.fullmatch(Path(program).name) and len(command) > 1:
        program = command[1]
    path = Path(program)
    if not path.is_absolute():
        path = base / path
    runners = {os.path.realpath(runner): runner for runner in profile.board_runners}
    runner = runners.get(os.path.realpath(path))
    if runner is None:
        allowed = ", ".join(str(r) for r in profile.board_runners)
        return [
            f"board.command runs {program!r}, not the entry skill's board runner "
            f"({allowed}); set board.user_runner to true only for a runner the "
            "user supplied, never one written for this run"
        ]
    needed = profile.board_runner_options(device)
    problems = [
        f"board.command must pass {option} for the device {device}"
        for option in needed
        if option not in command
    ]
    try:
        text = runner.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [
            *problems,
            f"the board runner {runner} is missing: {profile.board_runner_hint}",
        ]
    problems += [
        f"the board runner {runner} has no {option}: {profile.board_runner_hint}"
        for option in needed
        if option not in text
    ]
    return problems


def _board(data: Mapping[str, Any], problems: list[str]) -> BoardSettings | None:
    board = data.get("board")
    if board is None:
        return None
    if not isinstance(board, dict):
        problems.append(
            "board must be null or an object with the keys "
            f"{', '.join(_BOARD_KEYS)}, got {board!r}"
        )
        return None
    found = _key_problems(board, _BOARD_KEYS, ("user_runner",), within="board.")
    user_runner: Any = board.get("user_runner", False)
    if not isinstance(user_runner, bool):
        found.append(f"board.user_runner must be true or false, got {user_runner!r}")
    command: Any = board.get("command")
    timing_dir: Any = board.get("timing_dir")
    if "command" in board:
        if _is_strings(command) and command:
            for index, arg in enumerate(command):
                found += _board_string_problems(f"board.command[{index}]", arg)
        else:
            found.append(
                f"board.command must be a non-empty list of strings, got {command!r}"
            )
    if "timing_dir" in board:
        if isinstance(timing_dir, str) and timing_dir:
            found += _board_string_problems("board.timing_dir", timing_dir)
            if not found and not _PER_ITERATION & _placeholders(timing_dir):
                found.append(
                    f"board.timing_dir {timing_dir!r} is the same dir for every "
                    "iteration, so it still holds the previous iteration's timer "
                    "files, which the next timing read would take as its own; "
                    "put the timing under {iteration_dir} or {cache_dir}"
                )
        else:
            found.append(
                f"board.timing_dir must be a non-empty string, got {timing_dir!r}"
            )
    problems += found
    return None if found else BoardSettings(tuple(command), timing_dir, user_runner)


def _handoff_names(profile: ProductProfile) -> frozenset[str]:
    """Orchestrator-allowed and template-offered hand-off names."""
    return frozenset(profile.allowed_handoffs) | frozenset(profile.template_handoffs)


def _not_allowed(key: str, name: str, profile: ProductProfile) -> str:
    allowed = ", ".join(sorted(_handoff_names(profile))) or "none"
    return (
        f"{key}: {name!r} is not a hand-off {profile.name} allows "
        f"(allowed: {allowed})"
    )


def _auto_run_handoffs(
    data: Mapping[str, Any], profile: ProductProfile, problems: list[str]
) -> tuple[str, ...]:
    names = data.get("auto_run_handoffs", [])
    if not _is_strings(names):
        problems.append(
            f"auto_run_handoffs must be a list of hand-off names, got {names!r}"
        )
        return ()
    known = _handoff_names(profile)
    problems += [
        _not_allowed("auto_run_handoffs", name, profile)
        for name in names
        if name not in known
    ]
    return tuple(names)


def _input_guarantee(value: Any) -> str | None:
    """None when *value* is a valid input guarantee; else a problem string."""
    if isinstance(value, str) and value in {
        "int8",
        "int16",
        "int32",
        "uint8",
        "uint16",
        "uint32",
    }:
        return None
    if (
        isinstance(value, dict)
        and set(value) == {"min", "max"}
        and isinstance(value["min"], int)
        and isinstance(value["max"], int)
        and not isinstance(value["min"], bool)
        and not isinstance(value["max"], bool)
        and value["min"] <= value["max"]
    ):
        return None
    return (
        "must be an integer type name or {min, max} integers with min <= max, "
        f"got {value!r}"
    )


def _checked_template_answers(
    name: str, answers: Any, problems: list[str]
) -> dict[str, Any] | None:
    """Validate answers for a template hand-off; append problems and return
    None when malformed. A settings file without these keys loads as today."""
    if not isinstance(answers, dict):
        problems.append(
            f"handoff_inputs[{name!r}] must be an object of answers, got {answers!r}"
        )
        return None
    allowed_keys = {
        "input_guarantees",
        "input_data",
        "assume_defined_integer_behavior",
        "assume_no_nan_topk",
        "target_profile",
    }
    unknown = sorted(set(answers) - allowed_keys)
    if unknown:
        problems.append(
            f"handoff_inputs[{name!r}] has unknown key(s) {unknown}; "
            f"known: {sorted(allowed_keys)}"
        )
    cleaned: dict[str, Any] = {}
    guarantees = answers.get("input_guarantees", {})
    if "input_guarantees" in answers:
        if not isinstance(guarantees, dict) or not all(
            isinstance(key, str) and key for key in guarantees
        ):
            problems.append(
                f"handoff_inputs[{name!r}].input_guarantees must map input "
                f"names to guarantees, got {guarantees!r}"
            )
        else:
            for input_name, bound in sorted(guarantees.items()):
                problem = _input_guarantee(bound)
                if problem:
                    problems.append(
                        f"handoff_inputs[{name!r}].input_guarantees[{input_name!r}] "
                        f"{problem}"
                    )
            cleaned["input_guarantees"] = dict(guarantees)
    input_data = answers.get("input_data", {})
    if "input_data" in answers:
        if not isinstance(input_data, dict) or not all(
            isinstance(key, str) and key for key in input_data
        ):
            problems.append(
                f"handoff_inputs[{name!r}].input_data must map input names to "
                f"paths, got {input_data!r}"
            )
        else:
            for input_name, path in sorted(input_data.items()):
                if not isinstance(path, str) or not path:
                    problems.append(
                        f"handoff_inputs[{name!r}].input_data[{input_name!r}] "
                        f"must be a non-empty path, got {path!r}"
                    )
                    continue
                resolved = Path(path)
                if not resolved.is_absolute() or not resolved.is_file():
                    problems.append(
                        f"handoff_inputs[{name!r}].input_data[{input_name!r}] "
                        f"must be an absolute existing file, got {path!r}"
                    )
            cleaned["input_data"] = dict(input_data)
    for key in ("assume_defined_integer_behavior", "assume_no_nan_topk"):
        if key not in answers:
            continue
        value = answers[key]
        if not isinstance(value, bool):
            problems.append(
                f"handoff_inputs[{name!r}].{key} must be a boolean, got {value!r}"
            )
        else:
            cleaned[key] = value
    if "target_profile" in answers:
        profile_path = answers["target_profile"]
        if not isinstance(profile_path, str) or not profile_path:
            problems.append(
                f"handoff_inputs[{name!r}].target_profile must be a non-empty "
                f"path, got {profile_path!r}"
            )
        else:
            cleaned["target_profile"] = profile_path
    return cleaned


def _handoff_inputs(
    data: Mapping[str, Any], profile: ProductProfile, problems: list[str]
) -> dict[str, Any]:
    """The interview answers of each allowed or template hand-off, as the
    hand-off takes them.

    Listing a template hand-off in ``auto_run_handoffs`` is the user's
    explicit consent in advance; it is the only way an unattended run may
    run it (default: off). Template answers validate ``input_guarantees`` as
    application guarantees for all valid inputs, ``input_data`` as absolute
    existing paths used only to suggest a bound, and the two opt-in
    booleans.
    """
    inputs = data.get("handoff_inputs", {})
    if not isinstance(inputs, dict):
        problems.append(
            "handoff_inputs must be an object that maps a hand-off to its "
            f"answers, got {inputs!r}"
        )
        return {}
    known = _handoff_names(profile)
    template = frozenset(profile.template_handoffs)
    problems += [
        _not_allowed("handoff_inputs", name, profile)
        for name in sorted(inputs)
        if name not in known
    ]
    cleaned: dict[str, Any] = {}
    for name, answers in inputs.items():
        if name not in known:
            continue
        if name in template:
            checked = _checked_template_answers(name, answers, problems)
            if checked is not None:
                cleaned[name] = checked
        else:
            cleaned[name] = answers
    return cleaned


def _protected_flags(
    data: Mapping[str, Any],
    profile: ProductProfile,
    protected_flags_path: str | Path | None,
    problems: list[str],
) -> dict[str, ProtectedFlag]:
    """The settings' protected flags merged with those of the protected-flags
    file *protected_flags_path*, each named canonically."""
    sources: list[tuple[str, dict[str, ProtectedFlag]]] = []
    try:
        flags = parse_protected_flags(
            data.get("protected_flags", {}), origin=_PROTECTED_ORIGIN
        )
        sources.append((_PROTECTED_ORIGIN, flags))
    except ProtectedFlagsError as exc:
        problems += exc.problems
    if protected_flags_path is not None:
        try:
            flags = load_protected_flags(protected_flags_path)
            sources.append((str(protected_flags_path), flags))
        except ProtectedFlagsError as exc:
            problems += exc.problems
    device = profile.config_layout.device_field
    for origin, flags in sources:
        problems += [
            f"{origin}: {problem}"
            for problem in frontend_name_problems(flags, profile.config_layout)
        ]
        pinned = flags.get(device)
        if pinned is not None and isinstance(pinned.value, str):
            # A shorthand stands for its device ID, as in the settings' device.
            value = profile.resolve_device(pinned.value)
            flags[device] = replace(pinned, value=value)
    try:
        return merge_protected_flags(*(flags for _, flags in sources))
    except ProtectedFlagsError as exc:
        problems += exc.problems
        return {}


class _JsonObject(dict[str, Any]):
    """A JSON object as ``read_strict_json`` reads it: the last value of each
    key, as ``json`` keeps it, and in ``repeated`` the keys given more than
    once."""

    repeated: tuple[str, ...] = ()


def _json_object(pairs: list[tuple[str, Any]]) -> _JsonObject:
    obj = _JsonObject(pairs)
    counts = Counter(key for key, _ in pairs)
    obj.repeated = tuple(sorted(key for key, count in counts.items() if count > 1))
    return obj


def _repeated_keys(value: Any, where: str = "") -> list[str]:
    """A problem for each key that an object read by ``read_strict_json`` gives
    more than once, anywhere in *value*; *where* is the path of *value* in the
    file's value, which names the key."""
    if isinstance(value, list):
        return [
            problem
            for index, item in enumerate(value)
            for problem in _repeated_keys(item, f"{where}[{index}]")
        ]
    if not isinstance(value, _JsonObject):
        return []
    paths = {key: f"{where}.{key}" if where else key for key in value}
    problems = [f"key {paths[key]!r} is given more than once" for key in value.repeated]
    for key, item in value.items():
        problems += _repeated_keys(item, paths[key])
    return problems


def read_strict_json(path: Path) -> tuple[Any, list[str]]:
    """The JSON value of the UTF-8 file *path*, and a problem for each key that
    an object in it gives more than once, named by where it sits in the value.

    An object keeps the last value of a repeated key, as ``json`` does. Raises
    ``OSError`` for a file that cannot be read and ``ValueError`` for one that
    holds no JSON.
    """
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
    return value, _repeated_keys(value)


def _read_settings(path: Path) -> tuple[dict[str, Any], list[str]]:
    """The settings object of the file *path*, and a problem for each key an
    object in the file gives more than once. Raises ``RunSettingsError`` for a
    file that cannot be read or holds no JSON object, with those problems."""
    try:
        data, repeated = read_strict_json(path)
    except (OSError, ValueError) as exc:
        raise RunSettingsError(f"{path}: cannot read run settings: {exc}") from exc
    if not isinstance(data, dict):
        raise RunSettingsError(
            *repeated, f"{path}: must be a JSON object of run settings"
        )
    return data, repeated


def load_run_settings(
    path: str | Path,
    *,
    profile: ProductProfile,
    protected_flags_path: str | Path | None = None,
) -> RunSettings:
    """The checked settings of the ``run_settings.json`` at *path*.

    Relative paths resolve against the directory of *path*, made absolute
    first, except ``board.timing_dir``, which is kept as written, and the
    device with ``profile.resolve_device``, also where a protected flag pins
    it. The protected flags
    of the settings and of the protected-flags file *protected_flags_path* are
    merged, the settings' entry first. Raises ``RunSettingsError`` with every
    problem found, each key the file gives more than once first.
    """
    path = Path(path).absolute()
    data, problems = _read_settings(path)
    base = path.parent
    problems += _key_problems(data, _REQUIRED_KEYS, _OPTIONAL_KEYS)
    version = data.get("schema_version", SCHEMA_VERSION)
    if not (_is_int(version) and version == SCHEMA_VERSION):
        problems.append(f"schema_version must be {SCHEMA_VERSION}, got {version!r}")
    model = _path(data, "model", base, problems)
    if model is not None and not os.path.isfile(model):
        problems.append(f"model {model} is not a file")
    device = _device(data, profile, problems)
    objectives = _objectives(data, problems)
    targets = _targets(data, objectives, problems)
    max_no_improvement, max_iterations = _stop(data, problems)
    mode = _choice(data, "mode", MODES, problems)
    compile_depth = _choice(data, "compile_depth", COMPILE_DEPTHS, problems)
    board = _board(data, problems)
    if board is not None and device:
        problems += _runner_problems(board, device, profile, base)
    for name in board_objectives(objectives):
        if "board" in data and data["board"] is None:
            problems.append(f"the {name} objective needs board details; board is null")
        if compile_depth and compile_depth != "full":
            problems.append(
                f"the {name} objective needs compile_depth 'full', "
                f"got {compile_depth!r}"
            )
    work_dir = _path(data, "work_dir", base, problems)
    if (
        work_dir is not None
        and os.path.exists(work_dir)
        and not os.path.isdir(work_dir)
    ):
        problems.append(f"work_dir {work_dir} is not a directory")
    started = None if work_dir is None else _started_from(path, work_dir)
    request = _objectives_request(
        data,
        objectives,
        problems,
        run_started=started is not None
        and _identity_objectives(started) == list(objectives),
    )
    auto_run = _auto_run_handoffs(data, profile, problems)
    handoff_inputs = _handoff_inputs(data, profile, problems)
    if mode == "autonomous":
        known = _handoff_names(profile)
        problems += [
            f"handoff_inputs: the auto-run hand-off {name!r} needs its "
            "answers in autonomous mode"
            for name in auto_run
            if name in known and name not in handoff_inputs
        ]
    protected = _protected_flags(data, profile, protected_flags_path, problems)
    excluded = _run_exclusions(data, profile, problems)
    spill_workdir: Path | None = None
    if data.get("spill_workdir") is not None:
        spill_workdir = _path(data, "spill_workdir", base, problems)
    if spill_workdir is not None and not os.path.isdir(spill_workdir):
        problems.append(f"spill_workdir {spill_workdir} is not a directory")
    if problems:
        raise RunSettingsError(*problems)
    assert model is not None and work_dir is not None
    return RunSettings(
        path=path,
        model=model,
        device=device,
        objectives=objectives,
        targets=targets,
        max_no_improvement=max_no_improvement,
        max_iterations=max_iterations,
        mode=mode,
        compile_depth=compile_depth,
        board=board,
        auto_run_handoffs=auto_run,
        handoff_inputs=handoff_inputs,
        work_dir=work_dir,
        protected_flags=protected,
        spill_workdir=spill_workdir,
        product=profile.name,
        excluded_flags=excluded,
        objectives_request=request,
    )


def _run_exclusions(
    data: Mapping[str, Any], profile: ProductProfile, problems: list[str]
) -> dict[str, str]:
    """The run's ``excluded_flags``, adding a problem for each malformed
    entry: a reason that is not a non-empty string and a name that is not
    canonical."""
    excluded: dict[str, str] = {}
    raw = data.get("excluded_flags", {})
    if not isinstance(raw, dict):
        problems.append(
            "excluded_flags must map flag names to the reason, got " f"{raw!r}"
        )
    else:
        for name, reason in raw.items():
            if isinstance(reason, str) and reason.strip():
                excluded[name] = reason
            else:
                problems.append(
                    f"excluded_flags: {name} needs a non-empty reason, got {reason!r}"
                )
        problems += [
            f"excluded_flags: {problem}"
            for problem in frontend_name_problems(raw, profile.config_layout)
        ]
    return excluded


def _plain(value: Any) -> Any:
    """*value* in JSON values: a dataclass or a mapping as an object, a tuple
    as a list, and a path as a string."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def run_identity(
    settings: RunSettings,
    *,
    fixed_flags: Mapping[str, Any],
    user_flags: Mapping[str, Any] = {},
) -> dict[str, Any]:
    """What makes a run the same run, in JSON values: the product, so that
    two products' runs on the same inputs stay apart, the model's real path
    (symlinks and ``..`` resolved, so every spelling of it is one run) and the
    SHA-256 of its bytes, the device, the objectives, the protected flags,
    *fixed_flags*, the flags of iteration 0, and, when there are any,
    *user_flags*, the user-set flags with their original values, and the
    run's excluded flags."""
    digest = hashlib.sha256()
    with settings.model.open("rb") as model:
        for chunk in iter(lambda: model.read(1 << 20), b""):
            digest.update(chunk)
    identity = {
        "product": settings.product,
        "model": {
            "path": os.path.realpath(settings.model),
            "sha256": digest.hexdigest(),
        },
        "device": settings.device,
        "objectives": list(settings.objectives),
        "protected_flags": _plain(settings.protected_flags),
        "fixed_flags": _plain(fixed_flags),
        # Only when set, so the identity of a run without them is unchanged.
        **(
            {"excluded_flags": dict(settings.excluded_flags)}
            if settings.excluded_flags
            else {}
        ),
    }
    if user_flags:
        identity["user_flags"] = _plain(user_flags)
    return identity


# -- run directories ---------------------------------------------------------


@dataclass(frozen=True)
class RunDir:
    """The directory a run writes to, and whether it already holds that run."""

    path: Path
    resumed: bool


def _numbered_runs(work_dir: Path) -> list[tuple[int, Path]]:
    """Every ``run-NNN`` entry of *work_dir*, three or more digits, in numeric
    order."""
    try:
        names = [entry.name for entry in work_dir.iterdir()]
    except OSError:
        return []
    return sorted(
        (int(match.group(1)), work_dir / name)
        for name in names
        if (match := _NUMBERED_RUN.fullmatch(name))
    )


def _identity_text(run_dir: Path) -> str | None:
    """The identity in *run_dir*, written as ``find_run_dir`` compares it;
    ``None`` when *run_dir* holds none that can be read."""
    try:
        identity = json.loads((run_dir / IDENTITY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(identity, dict) and _is_strings(identity.get("objectives")):
        # A run started before an objective was renamed resumes.
        identity["objectives"] = canonical_objectives(identity["objectives"])
    return json.dumps(identity, sort_keys=True)


def _identity_objectives(run_dir: Path) -> list[str] | None:
    """The objectives of the identity in *run_dir*, each deprecated name
    replaced by its metric; ``None`` when it holds none that can be read."""
    try:
        identity = json.loads((run_dir / IDENTITY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(identity, dict) or not _is_strings(identity.get("objectives")):
        return None
    return canonical_objectives(identity["objectives"])


def _holds_a_run(work_dir: Path) -> bool:
    if any((work_dir / name).exists() for name in _RUN_FILES):
        return True
    return any(work_dir.glob("iteration_*"))


def find_run_dir(work_dir: Path, identity: Mapping[str, Any]) -> RunDir:
    """Where the run *identity* writes in *work_dir*; nothing is written.

    That is the first of *work_dir* and its ``run-NNN`` directories, in
    numeric order, whose ``IDENTITY_FILE`` holds *identity* (``resumed``); an
    identity file that cannot be read is another run's. A new run gets
    *work_dir* itself while that holds no run (none of ``IDENTITY_FILE``,
    ``LEDGER_FILE``, ``SUMMARY_FILE``, ``BEST_DIR`` and
    ``GAP_REPORT_FILE``, and no ``iteration_*``), else the ``run-NNN`` after
    the highest number there, ``run-002`` at the least.
    """
    wanted = json.dumps(identity, sort_keys=True)
    numbered = _numbered_runs(work_dir)
    for candidate in [work_dir, *(path for _, path in numbered)]:
        if _identity_text(candidate) == wanted:
            return RunDir(candidate, resumed=True)
    if not _holds_a_run(work_dir):
        return RunDir(work_dir, resumed=False)
    highest = max((number for number, _ in numbered), default=1)
    number = max(1, highest) + 1
    return RunDir(work_dir / f"{RUN_DIR_PREFIX}{number:03d}", resumed=False)


def claim_run_dir(work_dir: Path, identity: Mapping[str, Any]) -> RunDir:
    """``find_run_dir``; for a new run, its directory is created and
    ``IDENTITY_FILE`` written into it."""
    run = find_run_dir(work_dir, identity)
    if not run.resumed:
        text = json.dumps(identity, indent=2, sort_keys=True) + "\n"
        run.path.mkdir(parents=True, exist_ok=run.path == work_dir)
        with (run.path / IDENTITY_FILE).open("x", encoding="utf-8") as out:
            out.write(text)
    return run


def _settings_name(number: int) -> str:
    return RUN_SETTINGS_FILE if number == 1 else f"run_settings-{number}.json"


def _findings_name(settings: Path) -> str:
    """The findings file name that goes with the settings file *settings*."""
    match = re.fullmatch(r"run_settings-([0-9]+)\.json", settings.name)
    return "findings.json" if match is None else f"findings-{match.group(1)}.json"


def _free_settings_path(work_dir: Path) -> Path:
    """``RUN_SETTINGS_FILE`` in *work_dir*, else ``run_settings-<n>.json``
    with the lowest free *n* from 2."""
    number = 1
    while (work_dir / _settings_name(number)).exists():
        number += 1
    return work_dir / _settings_name(number)


def _started_from(settings: Path, work_dir: Path) -> Path | None:
    """The run directory of *work_dir* whose run started from the settings
    file *settings*, ``None`` when no run did: one that holds an
    ``IDENTITY_FILE`` and, as its ``RUN_SETTINGS_FILE``, *settings* itself or
    a copy of its bytes."""
    try:
        text = settings.read_bytes()
    except OSError:
        return None
    for run_dir in [work_dir, *(path for _, path in _numbered_runs(work_dir))]:
        kept = run_dir / RUN_SETTINGS_FILE
        if not (run_dir / IDENTITY_FILE).exists() or not kept.is_file():
            continue
        if kept.absolute() == settings.absolute() or kept.read_bytes() == text:
            return run_dir
    return None


def settings_from_answers(
    answers: Mapping[str, Any], work_dir: Path, profile: ProductProfile
) -> dict[str, Any]:
    """The run settings of the interview *answers* for a run in *work_dir*:
    schema version 2, ``work_dir`` and the paths absolute, the device
    resolved through *profile*, ``targets`` only with an ``offload``
    objective, ``compile_depth`` ``full`` with an objective the board
    measures (``e2e_latency`` or ``npu_latency``) or a model with a dynamic
    input, which the fast probe cannot estimate, and each deprecated
    objective name replaced by its metric. Everything else is taken as
    answered: ``board`` stays as given without a board-timed objective, so
    the settings still say a board was available and the default goal
    (``ledger.resolve_optimization_goal``) is the one with NPU time."""
    settings: dict[str, Any] = {"schema_version": SCHEMA_VERSION, **answers}
    settings["work_dir"] = str(work_dir.absolute())
    for key in ("model", "spill_workdir"):
        if isinstance(settings.get(key), str):
            settings[key] = str(Path(settings[key]).absolute())
    if isinstance(settings.get("device"), str):
        settings["device"] = profile.resolve_device(settings["device"])
    objectives = settings.get("objectives")
    objectives = objectives if isinstance(objectives, list) else []
    if _is_strings(objectives):
        objectives = canonical_objectives(objectives)
        settings["objectives"] = objectives
    if "offload" not in objectives and "targets" in settings:
        settings["targets"] = {}
    if board_objectives(objectives):
        settings["compile_depth"] = "full"
    model = settings.get("model")
    if (
        settings.get("compile_depth") == "capability"
        and isinstance(model, str)
        and has_dynamic_inputs(model)
    ):
        settings["compile_depth"] = "full"
    return settings


def new_settings(
    work_dir: Path,
    answers: Any,
    *,
    profile: ProductProfile,
    protected_flags_path: Path | None = None,
    replace: Path | None = None,
) -> Path:
    """Write the run settings of the interview *answers* into *work_dir*, as
    ``settings_from_answers`` gives them, and return their file: *replace*
    when given, else ``run_settings.json``, else ``_free_settings_path`` once
    a run started from ``run_settings.json``. When that file exists and no
    run started from it, ``RunSettingsError`` says to fix it with
    ``--replace`` and nothing is written. The settings are checked as
    ``load_run_settings`` checks them before the file is written, so nothing
    is written when ``RunSettingsError`` lists their problems; it also names
    a *replace* that a run started from."""
    problems: list[str] = []
    if not isinstance(answers, dict):
        raise RunSettingsError("--answers must be a JSON object of interview answers")
    for key in ("schema_version", "work_dir"):
        if key in answers:
            problems.append(f"answers: {key} is not an answer; new writes it itself")
    work_dir = work_dir.absolute()
    if replace is not None:
        target = replace.absolute()
        started = _started_from(target, work_dir)
        if started is not None:
            problems.append(
                f"{target}: the run in {started} started from it, and may resume "
                "from it; write a new settings file instead"
            )
    else:
        existing = work_dir / RUN_SETTINGS_FILE
        if existing.is_file() and _started_from(existing, work_dir) is None:
            problems.append(
                f"{existing}: no run started from it; fix it with --replace"
            )
            target = existing
        else:
            target = _free_settings_path(work_dir)
    settings = settings_from_answers(answers, work_dir, profile)
    created = not target.parent.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        try:
            load_run_settings(
                tmp, profile=profile, protected_flags_path=protected_flags_path
            )
        except RunSettingsError as exc:
            problems += [p.replace(str(tmp), str(target)) for p in exc.problems]
        if problems:
            raise RunSettingsError(*problems)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
        if created and not target.exists():
            try:
                target.parent.rmdir()
            except OSError:
                pass
    return target


def _answers(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_json_object)
    except ValueError as exc:
        raise RunSettingsError(f"--answers is not JSON: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = ap.add_subparsers(dest="command", required=True)
    new = commands.add_parser(
        "new",
        help="write the run settings of the interview answers into the work dir",
        description="Write the interview ANSWERS as the run settings of a run "
        "in WORK_DIR, check them as check does, and print the paths of the "
        "settings file and of the findings file that goes with it; exit 3 with "
        "every problem, writing nothing.",
    )
    new.add_argument("--work-dir", type=Path, required=True, help="the run's work dir")
    new.add_argument(
        "--answers",
        required=True,
        help="the interview answers, a JSON object with the settings' keys "
        "but schema_version and work_dir",
    )
    new.add_argument(
        "--replace",
        type=Path,
        help="fix this settings file in place instead, while no run started from it",
    )
    check = commands.add_parser(
        "check",
        help="check a run_settings.json and print it resolved",
        description="Check every answer of SETTINGS. Print the resolved "
        "settings as JSON and exit 0, or print every problem and exit 3.",
    )
    check.add_argument("settings", type=Path, help="the run_settings.json to check")
    for command in (check, new):
        command.add_argument(
            "--product-profile",
            type=Path,
            required=True,
            help="product profile of the calling entry skill "
            "(e.g. its scripts/*_profile.py)",
        )
        command.add_argument(
            "--protected-flags",
            type=Path,
            help="a protected-flags file to merge with the settings' protected_flags",
        )
    args = ap.parse_args(argv)
    try:
        profile = load_profile(args.product_profile)
        if args.command == "new":
            path = new_settings(
                args.work_dir,
                _answers(args.answers),
                profile=profile,
                protected_flags_path=args.protected_flags,
                replace=args.replace,
            )
            print(
                json.dumps(
                    {
                        "settings": str(path),
                        "findings": str(path.parent / _findings_name(path)),
                    },
                    indent=2,
                )
            )
            return 0
        settings = load_run_settings(
            args.settings, profile=profile, protected_flags_path=args.protected_flags
        )
    except (ProfileError, RunSettingsError) as exc:
        problems = exc.problems if isinstance(exc, RunSettingsError) else (str(exc),)
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 3
    if settings.compile_depth == "capability" and has_dynamic_inputs(settings.model):
        print(
            "warning: the model has a dynamic input, which the fast probe cannot "
            "estimate, so run_iteration.py compiles every iteration at full depth "
            "although compile_depth is 'capability'; set it to 'full' to say so",
            file=sys.stderr,
        )
    print(json.dumps(_plain(settings), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
