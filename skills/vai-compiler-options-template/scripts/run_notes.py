#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""The run's notes: the entry skill's rules and the agent's own log of the run.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" init <run_dir> \\
    --rules-from <entry skill>/SKILL.md
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" add <run_dir> \\
    "<entry>" [--kind <kind>] [--iteration <i>] [--by user|agent]

A run lasts hours and many turns, longer than an agent keeps its context, so
``<run_dir>/run_notes.md`` holds what the agent must not lose: a ``## Rules``
section, the entry skill's own ``## Rules`` section copied verbatim, and a
``## Run log`` section of the agent's settings, proposals, failures,
exclusions and decisions, one entry each.

``init`` writes the notes with the rules and an empty log. On notes that
exist, as when a run resumes, it keeps the log as it is and replaces the
rules only when the entry skill's differ. ``add`` appends one entry to the
log, ``- <UTC time> [<kind>] <entry>``, and keeps every entry before it; an
``exclusion`` names who excluded the flag with ``--by``. Both print
``{"notes", "entries", ...}`` and exit 0, or say on stderr what they refused
and exit 3: a run dir that does not exist, a SKILL.md without a ``## Rules``
section, notes without both sections, and ``add`` before ``init``. Neither
writes to notes it refuses.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

NOTES_FILE = "run_notes.md"
RULES_HEADING = "## Rules"
LOG_HEADING = "## Run log"
KINDS = (
    "note",
    "settings",
    "proposal",
    "result",
    "failure",
    "exclusion",
    "decision",
    "deviation",
)
WHO = ("user", "agent")

_INTRO = """\
# Run notes

Read this file, the Rules first, before each proposal, and again after a
context compaction or when the run resumes. The Rules are copied from
`{source}`; append to the Run log with `run_notes.py add`.
"""


class RunNotesError(ValueError):
    """A run dir, rules source or notes file that ``run_notes.py`` refuses."""


@dataclass(frozen=True)
class Notes:
    rules: str
    log: str


def _read(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RunNotesError(f"cannot read {what} {path}: {exc}") from exc


def _section(lines: list[str], heading: str) -> list[str] | None:
    """The lines under the level-2 *heading*, up to the next level-2 heading."""
    if heading not in lines:
        return None
    start = lines.index(heading) + 1
    end = next(
        (i for i in range(start, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return lines[start:end]


def rules_section(skill: str | Path) -> str:
    """The body of *skill*'s ``## Rules`` section, without its blank edges."""
    path = Path(skill)
    body = _section(_read(path, "rules source").splitlines(), RULES_HEADING)
    if body is None:
        raise RunNotesError(f"{path} has no '{RULES_HEADING}' section")
    rules = "\n".join(body).strip("\n")
    if not rules.strip():
        raise RunNotesError(f"the '{RULES_HEADING}' section of {path} is empty")
    return rules


def read_notes(path: str | Path) -> Notes:
    """The rules and the log of the notes at *path*."""
    path = Path(path)
    lines = _read(path, "run notes").splitlines(keepends=True)
    stripped = [line.rstrip("\n") for line in lines]
    for heading in (RULES_HEADING, LOG_HEADING):
        if stripped.count(heading) != 1:
            raise RunNotesError(
                f"{path} needs exactly one '{heading}' line; it is not notes "
                "that run_notes.py wrote, so it is left as it is"
            )
    rules_at = stripped.index(RULES_HEADING)
    log_at = stripped.index(LOG_HEADING)
    if log_at < rules_at:
        raise RunNotesError(f"{path} has '{LOG_HEADING}' before '{RULES_HEADING}'")
    rules = "".join(lines[rules_at + 1 : log_at]).strip("\n")
    return Notes(rules=rules, log="".join(lines[log_at + 1 :]))


def _entries(log: str) -> int:
    return sum(1 for line in log.splitlines() if line.startswith("- "))


def _render(source: Path, rules: str, log: str) -> str:
    intro = _INTRO.format(source=source)
    return f"{intro}\n{RULES_HEADING}\n\n{rules}\n\n{LOG_HEADING}\n{log}"


def _write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _notes_path(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise RunNotesError(f"run dir {run_dir} does not exist")
    return run_dir / NOTES_FILE


def init(run_dir: str | Path, rules_from: str | Path) -> dict[str, Any]:
    """Write ``<run_dir>/run_notes.md``, or bring its rules up to date."""
    path = _notes_path(run_dir)
    source = Path(rules_from).resolve()
    rules = rules_section(source)
    if not path.exists():
        _write_atomic(path, _render(source, rules, "\n"))
        return {
            "notes": str(path),
            "created": True,
            "rules_updated": False,
            "entries": 0,
        }
    notes = read_notes(path)
    updated = notes.rules != rules
    if updated:
        _write_atomic(path, _render(source, rules, notes.log))
    return {
        "notes": str(path),
        "created": False,
        "rules_updated": updated,
        "entries": _entries(notes.log),
    }


def add(
    run_dir: str | Path,
    entry: str,
    kind: str = "note",
    iteration: int | None = None,
    by: str | None = None,
) -> dict[str, Any]:
    """Append one entry to the run log of ``<run_dir>/run_notes.md``."""
    path = _notes_path(run_dir)
    if kind not in KINDS:
        raise RunNotesError(f"--kind {kind!r} is not one of {', '.join(KINDS)}")
    if by is not None and by not in WHO:
        raise RunNotesError(f"--by {by!r} is not one of {', '.join(WHO)}")
    if kind == "exclusion" and by is None:
        raise RunNotesError(
            "an exclusion needs --by user or --by agent: who left the flag out"
        )
    if not entry.strip():
        raise RunNotesError("the entry is empty")
    if not path.exists():
        raise RunNotesError(f"{path} does not exist; run 'run_notes.py init' first")
    notes = read_notes(path)
    label = kind if iteration is None else f"iteration {iteration} {kind}"
    if by is not None:
        label += f" by {by}"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    first, *rest = entry.strip().splitlines()
    text = f"- {stamp} [{label}] {first}\n" + "".join(f"  {line}\n" for line in rest)
    separator = "" if notes.log.endswith("\n") else "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(separator + text)
    return {"notes": str(path), "entries": _entries(notes.log) + 1}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = ap.add_subparsers(dest="command", required=True)
    init_cmd = commands.add_parser(
        "init",
        help="write the notes with the rules, or bring their rules up to date",
    )
    init_cmd.add_argument("run_dir", type=Path, help="the run_dir the CLIs print")
    init_cmd.add_argument(
        "--rules-from",
        type=Path,
        required=True,
        help="the entry skill's SKILL.md, whose '## Rules' section is copied",
    )
    add_cmd = commands.add_parser("add", help="append one entry to the run log")
    add_cmd.add_argument("run_dir", type=Path, help="the run_dir the CLIs print")
    add_cmd.add_argument("entry", help="what to record, in plain language")
    add_cmd.add_argument("--kind", choices=KINDS, default="note")
    add_cmd.add_argument("--iteration", type=int, help="the iteration it is about")
    add_cmd.add_argument(
        "--by", choices=WHO, help="who decided; required for an exclusion"
    )
    args = ap.parse_args(argv)
    try:
        if args.command == "init":
            result = init(args.run_dir, args.rules_from)
        else:
            result = add(args.run_dir, args.entry, args.kind, args.iteration, args.by)
    except RunNotesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
