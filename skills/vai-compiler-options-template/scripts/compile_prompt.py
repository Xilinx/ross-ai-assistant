#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Print the prompt for the sub-agent that runs one ``run_iteration.py`` call.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_prompt.py" \\
    --run-settings <work_dir>/run_settings.json \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    (--proposal <run_dir>/iteration_<i>/proposal.json | --confirm-best) \\
    [--config <config>] [--user-config <config> | --no-user-config] \\
    [--findings <findings>.json] [--protected-flags <file>] \\
    [--catalog-html <page>] [--env-setup <command>]

Give it the inputs ``select_flags.py`` was given. The prompt holds values,
not placeholders, since a sub-agent gets only its prompt: this script's
directory for the template scripts, and every path absolute. It carries the
procedure of the template's *The loop*: one foreground call whose timeout
covers ``run_iteration.py``'s own limits, and a turn that never ends while
the compile runs. It also carries the ``run_iteration.py`` command, run after
``<command> &&`` when ``--env-setup`` gives the command that sets up the
product environment, and the ``run_iteration.py --status`` command the
sub-agent checks with. Send it unchanged.

Exit code 0 prints the prompt and writes nothing; 3 names an input it cannot
use.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

from config_flags import ConfigError
from flag_catalog import FlagCatalogError
from ledger import LedgerError
from metrics import board_objectives
from model_ops import ModelLoadError
from product_profile import ProfileError
from protected_flags import ProtectedFlagsError
from run_iteration import BOARD_TIMEOUT_S, COMPILE_TIMEOUT_S
from run_settings import RunSettingsError
from select_flags import FindingsError, base_state, load_inputs

SCRIPTS_DIR = Path(__file__).resolve().parent
# run_iteration.py records its own timeout before the Bash tool gives up.
_TIMEOUT_MARGIN_S = 10 * 60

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


class PromptError(RuntimeError):
    """An input the prompt cannot be written from."""


def _proposal_index(path: Path) -> int:
    """The ``index`` of the proposal in *path*. Raises ``PromptError`` naming
    *path* when it cannot be read or holds no index."""
    try:
        proposal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PromptError(f"{path}: cannot read the proposal: {exc}") from exc
    index = proposal.get("index") if isinstance(proposal, dict) else None
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise PromptError(f"{path}: the proposal has no iteration index")
    return index


def _inputs(args: argparse.Namespace) -> list[str]:
    """The options every call of the run gets, with absolute paths."""
    options = [
        "--run-settings",
        str(args.run_settings.resolve()),
        "--product-profile",
        str(args.product_profile.resolve()),
    ]
    for name in ("config", "user_config", "findings", "protected_flags"):
        value = getattr(args, name)
        if value is not None:
            options += [f"--{name.replace('_', '-')}", str(value.resolve())]
    if args.no_user_config:
        options.append("--no-user-config")
    if args.catalog_html is not None:
        options += ["--catalog-html", str(args.catalog_html.resolve())]
    return options


def _bash(env_setup: str | None, argv: list[str]) -> str:
    command = shlex.join(["python3", *argv])
    if env_setup:
        command = f"{env_setup} && {command}"
    return f"bash -c {shlex.quote(command)}"


def compile_prompt(args: argparse.Namespace) -> str:
    """The prompt for the ``run_iteration.py`` call of *args*. Raises
    ``PromptError`` or an input error of the run's inputs."""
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
    if args.confirm_best:
        index = base_state(inputs).index
        task = ["--confirm-best"]
        status = ["--status", "--confirm-best"]
        # run_iteration.py creates iteration_<index>. Redirecting into it
        # fails before the command starts, and --status then says not-started.
        output = inputs.run.path.resolve() / f"run_iteration_{index}.out"
    else:
        index = _proposal_index(args.proposal)
        task = ["--proposal", str(args.proposal.resolve())]
        status = ["--status", "--index", str(index)]
        # select_flags.py has already created iteration_<index> for the proposal.
        output = inputs.run.path.resolve() / f"iteration_{index}" / "run_iteration.out"
    script = str(SCRIPTS_DIR / "run_iteration.py")
    options = _inputs(args)
    board = bool(board_objectives(inputs.settings.objectives))
    limit_s = COMPILE_TIMEOUT_S + (BOARD_TIMEOUT_S if board else 0)
    hours = f"{limit_s / 3600:g} h"
    work = "the compile, then the board run," if board else "the compile"
    return "\n".join(
        [
            "Run this command as ONE foreground Bash call, with its output going to",
            f"{output},",
            "and the Bash tool's timeout set to "
            f"{(limit_s + _TIMEOUT_MARGIN_S) * 1000} ms ({hours} plus 10 minutes):",
            f"{work} can take {hours}.",
            "Never run it in the background, never stop it and never start it a second",
            "time. Do not end your turn and send no message while it runs: when your",
            "turn ends, the compile is killed and nothing is recorded. When it has",
            "exited, report the JSON in the output file and its exit code:",
            _bash(args.env_setup, [script, *options, *task]),
            "",
            "Only when the Bash tool's maximum timeout is shorter than that, start the",
            "command in the background instead, with the same output file, and wait in",
            "steps of at most 9 minutes, checking after each step whether it still",
            "runs, until it has exited; your turn still ends only after it has exited.",
            "To check whether it still runs, use the background job's state and",
            "run_iteration.py --status, which writes nothing: it prints",
            '"state": "running" while the iteration compiles, and "done" once it',
            "is recorded:",
            _bash(args.env_setup, [script, *options, *status]),
        ]
    )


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
    ap.add_argument("--config", type=Path, help="as given to select_flags.py")
    user = ap.add_mutually_exclusive_group()
    user.add_argument("--user-config", type=Path, help="as given to select_flags.py")
    user.add_argument(
        "--no-user-config", action="store_true", help="as given to select_flags.py"
    )
    ap.add_argument("--findings", type=Path, help="as given to select_flags.py")
    ap.add_argument("--protected-flags", type=Path, help="as given to select_flags.py")
    ap.add_argument("--catalog-html", type=Path, help="as given to select_flags.py")
    ap.add_argument(
        "--env-setup",
        help="the command that sets up the product environment, run before "
        "run_iteration.py (default: none)",
    )
    task = ap.add_mutually_exclusive_group(required=True)
    task.add_argument("--proposal", type=Path, help="the proposal the call compiles")
    task.add_argument(
        "--confirm-best",
        action="store_true",
        help="the call compiles the best capability probe at full depth",
    )
    args = ap.parse_args(argv)
    try:
        prompt = compile_prompt(args)
    except (PromptError, *_INPUT_ERRORS) as exc:
        problems = getattr(exc, "problems", None) or (str(exc),)
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 3
    print(prompt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
