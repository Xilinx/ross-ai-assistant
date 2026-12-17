# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""The commands one iteration of a run runs, each within its time limit.

``probe_compile`` runs the compile with ``compile_probe.py``, and
``run_board`` the board command of the run settings, which it then times.
A command past its limit, or one an interrupt stops, is killed with every
process it started. ``run_iteration.py`` runs them for each iteration and
re-exports these names.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from run_settings import BOARD_PLACEHOLDERS, BoardSettings

if TYPE_CHECKING:
    from product_profile import ProductProfile

__all__ = [
    "BOARD_LOG",
    "COMPILE_LOG",
    "PROBE_FILE",
    "BoardOutcome",
    "BoardRequest",
    "CommandResult",
    "CompileOutcome",
    "CompileRequest",
    "board_command",
    "board_program_problem",
    "compile_command",
    "probe_compile",
    "run_board",
    "run_with_timeout",
]

PROBE_FILE = "compile_probe.json"
COMPILE_LOG = "compile_probe.log"
BOARD_LOG = "board.log"

_HERE = Path(__file__).resolve().parent


# -- commands ------------------------------------------------------------------


@dataclass(frozen=True)
class CommandResult:
    """How a command ended: its exit code, ``None`` when it was killed at its
    time limit, how long it ran and where its output is."""

    returncode: int | None
    timed_out: bool
    duration_s: float
    log_path: Path


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Kill *process* and the processes it started that stayed with it: on
    POSIX the process group that ``start_new_session`` made its own, on
    Windows the tree that ``taskkill /T`` finds, then *process* itself. A
    process that left the group or the tree (a daemon, a ``setsid`` child, a
    docker container) survives."""
    if sys.platform == "win32":
        # A taskkill that cannot run must not keep the process alive.
        with contextlib.suppress(OSError):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                check=False,
                capture_output=True,
            )
        process.kill()
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


_PR_SET_PDEATHSIG = 1


def _pdeathsig_setter() -> Any:
    """``_die_with_parent`` on Linux, else ``None``. ``prctl`` is looked up
    here, in the parent, so that the forked child only calls it."""
    if sys.platform != "linux":
        return None
    import ctypes

    prctl = ctypes.CDLL(None, use_errno=True).prctl

    def _die_with_parent() -> None:
        # Have Linux SIGKILL the command when run_iteration.py dies, even of
        # a SIGKILL that no handler sees.
        prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)

    return _die_with_parent


_DIE_WITH_PARENT = _pdeathsig_setter()


def run_with_timeout(
    argv: Sequence[str], *, cwd: Path, timeout_s: float, log_path: Path
) -> CommandResult:
    """Run *argv* in *cwd*, its stdout and stderr in the file *log_path*.
    Past *timeout_s* seconds the command is killed as ``_kill_tree`` says,
    and waited for; nothing is retried. An exception while it runs, an
    interrupt included, kills it the same way before it propagates. On
    Linux the command also dies when this process dies. An ``OSError`` that keeps the command from starting is
    written to the log, then raised, with the program as its ``filename``
    when it names none."""
    started = time.monotonic()
    with log_path.open("wb") as log:
        try:
            process = subprocess.Popen(
                list(argv),
                cwd=cwd,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                # Safe with threads: the child makes one prctl call, no import.
                preexec_fn=_DIE_WITH_PARENT,  # noqa: PLW1509
            )
        except OSError as exc:
            # On Windows, Popen raises without a filename.
            if exc.filename is None:
                exc.filename = argv[0]
            log.write(f"cannot start {argv[0]}: {exc}\n".encode())
            raise
        try:
            returncode: int | None = process.wait(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            process.wait()
            returncode, timed_out = None, True
        except BaseException:
            _kill_tree(process)
            process.wait()
            raise
    return CommandResult(returncode, timed_out, time.monotonic() - started, log_path)


@dataclass(frozen=True)
class CompileRequest:
    """One compile: the model, the config written for it, the cache dir and
    the iteration dir it runs in, the depth (``capability`` or ``full``),
    the product profile and the time limit."""

    model: Path
    config: Path
    cache_dir: Path
    iteration_dir: Path
    depth: str
    product_profile_path: Path
    timeout_s: float


@dataclass(frozen=True)
class CompileOutcome:
    """The ``compile_probe.json`` a compile wrote, ``None`` without one, and
    how its command ended."""

    probe: dict[str, Any] | None
    result: CommandResult


def compile_command(request: CompileRequest) -> list[str]:
    """The ``compile_probe.py`` command of *request*, run in its iteration
    dir: the model and the profile by absolute path, and the config, the cache
    dir and the output (``PROBE_FILE``) by their names in that dir."""
    return [
        sys.executable,
        str(_HERE / "compile_probe.py"),
        str(request.model.absolute()),
        "--product-profile",
        str(request.product_profile_path.absolute()),
        "--config",
        request.config.name,
        "--mode",
        "compile" if request.depth == "full" else "capability",
        "--cache-dir",
        request.cache_dir.name,
        "-o",
        PROBE_FILE,
    ]


def _read_probe(path: Path) -> dict[str, Any] | None:
    """The JSON object in *path*, ``None`` when it holds none."""
    try:
        probe = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return probe if isinstance(probe, dict) else None


def probe_compile(request: CompileRequest) -> CompileOutcome:
    """Run ``compile_command(request)`` within the request's time limit,
    logging to ``COMPILE_LOG`` in its iteration dir, and read the
    ``PROBE_FILE`` it writes; one an earlier attempt left is removed
    first."""
    probe = request.iteration_dir / PROBE_FILE
    probe.unlink(missing_ok=True)
    result = run_with_timeout(
        compile_command(request),
        cwd=request.iteration_dir,
        timeout_s=request.timeout_s,
        log_path=request.iteration_dir / COMPILE_LOG,
    )
    return CompileOutcome(_read_probe(probe), result)


@dataclass(frozen=True)
class BoardRequest:
    """One board run: the run's board settings, the iteration dir it runs in,
    the paths its placeholders stand for, the time limit, and the directory
    of the settings file, against which a relative ``timing_dir``
    resolves, and the product profile the timing is read with."""

    board: BoardSettings
    iteration_dir: Path
    model: Path
    cache_dir: Path
    config: Path
    timeout_s: float
    settings_dir: Path
    product_profile: ProductProfile


@dataclass(frozen=True)
class BoardOutcome:
    """How the board command ended and, after exit code 0, what
    ``ai_analyzer_timing.measure`` read; ``None`` otherwise."""

    result: CommandResult
    timing: dict[str, Any] | None


# The exit code of a board command that could not be started.
_NOT_STARTED = 127


def _board_paths(request: BoardRequest) -> dict[str, str]:
    return {
        name: str(Path(getattr(request, name)).absolute())
        for name in sorted(BOARD_PLACEHOLDERS)
    }


def board_command(request: BoardRequest) -> list[str]:
    """The board command of *request*, filled in with ``str.format`` over the
    ``BOARD_PLACEHOLDERS``, each the absolute path of the request's field of
    that name.

    A program that is then a relative path with a path separator, such as
    ``./run_board.sh``, resolves against ``settings_dir``; a bare program
    name stays as written, for the lookup on PATH, and so do the arguments.
    """
    argv = [arg.format(**_board_paths(request)) for arg in request.board.command]
    separators = [sep for sep in (os.sep, os.altsep) if sep]
    if not Path(argv[0]).is_absolute() and any(sep in argv[0] for sep in separators):
        argv[0] = str(request.settings_dir / argv[0])
    return argv


def board_program_problem(request: BoardRequest) -> str | None:
    """Why the program of *request*'s board command cannot run, as it is
    neither an executable file nor a program on PATH, or ``None``."""
    program = board_command(request)[0]
    if Path(program).is_absolute():
        if os.path.isfile(program) and os.access(program, os.X_OK):
            return None
    elif shutil.which(program) is not None:
        return None
    return (
        f"board.command[0] {program!r} is neither an executable file nor a "
        "program on PATH"
    )


def run_board(request: BoardRequest) -> BoardOutcome:
    """Run the ``board_command`` of *request* in its iteration dir within its
    time limit, logging to ``BOARD_LOG`` there, and after exit code 0 time
    it in the board's ``timing_dir``.

    ``timing_dir`` is filled in as the command is, and when it is then
    relative it resolves against ``settings_dir``. A command that cannot be
    started ends with exit code 127 and the reason in the log. A timing read
    that raises gives the timing ``{"sdk_status": "<type>: <message>"}``, as
    ``measure`` reports an SDK error.
    """
    timing_dir = Path(request.board.timing_dir.format(**_board_paths(request)))
    if not timing_dir.is_absolute():
        timing_dir = request.settings_dir / timing_dir
    log_path = request.iteration_dir / BOARD_LOG
    started = time.monotonic()
    try:
        result = run_with_timeout(
            board_command(request),
            cwd=request.iteration_dir,
            timeout_s=request.timeout_s,
            log_path=log_path,
        )
    except OSError:
        elapsed = time.monotonic() - started
        return BoardOutcome(CommandResult(_NOT_STARTED, False, elapsed, log_path), None)
    if result.timed_out or result.returncode != 0:
        return BoardOutcome(result, None)
    try:
        # ai_analyzer_timing imports pandas, which only a board run needs.
        from ai_analyzer_timing import measure

        timing = dict(measure(timing_dir, profile=request.product_profile))
    except Exception as exc:  # noqa: BLE001
        timing = {"sdk_status": f"{type(exc).__name__}: {exc}"}
    return BoardOutcome(result, timing)
