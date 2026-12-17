#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Keep a DesignSpec from losing requirements while a plan is written against it.

The plan checker compares a plan with the DesignSpec beside it, so a requirement the
plan cannot meet can be made to pass by deleting it from the spec; the spec's own audit
only checks the spec against its sources' wording and still reports it as sound. This
module records what the spec required when the assembler first saw it and reports every
requirement that has since gone or changed. Adding requirements is always allowed.

Called by draft_plan.py (the first scratch bind) and compile_assembly_plan.py (every
plan check); both record the baseline when there is none and the plan checker refuses a
spec that lost a requirement.

Reads:  design_spec.json
Writes: spec_baseline.json beside it, once (never overwritten by this module)

Command line:
  spec_baseline.py record --spec design_spec.json   record the baseline if there is none
  spec_baseline.py check  --spec design_spec.json   SPEC_BASELINE:OK | SPEC_BASELINE_FAIL
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

BASELINE_NAME = "spec_baseline.json"

# Wording about a requirement, not the requirement: editing it loses nothing.
DESCRIPTIVE = {"reason", "note", "notes", "purpose", "description", "comment", "rationale", "source", "sources"}


def _resolve(value: object, groups: dict) -> object:
    """value with every reference-group name replaced by that group's sorted members.

    A contract names its masters either directly or through a reference group, so renaming
    a group, or writing its members out, must not read as a lost requirement.
    """
    if isinstance(value, str) and value in groups:
        return sorted(str(member) for member in groups[value] or [])
    if isinstance(value, list):
        flat = []
        for item in value:
            resolved = _resolve(item, groups)
            flat += resolved if isinstance(item, str) and item in groups else [resolved]
        return flat
    if isinstance(value, dict):
        return {key: _resolve(item, groups) for key, item in value.items()}
    return value


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _label(item: dict) -> str:
    """A short name for one contract, from its own identifying fields, for the report."""
    parts = [f"{key}={item[key]}" for key in sorted(item)
             if key not in DESCRIPTIVE and key != "required" and isinstance(item[key], (str, int, float))]
    return " ".join(parts)[:160]


def requirements(spec: dict) -> dict[str, str]:
    """Every requirement the spec states, as {identity: readable label}.

    One entry per block, block interface, block parameter and constraint (with its value),
    clock domain, and required functional contract (with every field except its wording).
    Reference-group names inside contracts are replaced by their members. An identity is
    the same for two specs exactly when the requirement is the same, whatever the order of
    lists of contracts or of keys.
    """
    found: dict[str, str] = {}
    groups = (spec.get("global_constraints") or {}).get("reference_groups") or {}
    if not isinstance(groups, dict):
        groups = {}
    for key in ("target_device", "board_part"):
        if spec.get(key):
            found[f"{key}={spec[key]}"] = f"{key} {spec[key]}"
    for block in spec.get("blocks") or []:
        if not isinstance(block, dict) or not block.get("name"):
            continue
        name = str(block["name"])
        found[f"block:{name}"] = f"block {name}"
        for interface in block.get("interfaces") or []:
            if isinstance(interface, dict) and interface.get("name"):
                found[f"interface:{name}.{interface['name']}"] = f"interface {name}.{interface['name']}"
        for section in ("parameters", "constraints"):
            values = block.get(section)
            for key, value in (values.items() if isinstance(values, dict) else []):
                found[f"{section}:{name}.{key}={_canonical(value)}"] = f"{section[:-1]} {name}.{key} = {_canonical(value)}"
    for domain in spec.get("clock_domains") or []:
        if isinstance(domain, dict) and domain.get("name"):
            kept = {key: value for key, value in domain.items() if key not in DESCRIPTIVE}
            found[f"clock_domain:{_canonical(kept)}"] = f"clock domain {_label(domain)}"
    contracts = spec.get("functional_contracts") or {}
    for category, items in (contracts.items() if isinstance(contracts, dict) else []):
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or item.get("required") is False:
                continue
            kept = {key: _resolve(value, groups) for key, value in item.items()
                    if key not in DESCRIPTIVE and key != "required"}
            found[f"contract:{category}:{_canonical(kept)}"] = f"{category}: {_label(item)}"
    return found


def baseline_path(spec_path: Path) -> Path:
    return spec_path.resolve().parent / BASELINE_NAME


def record(spec_path: Path) -> bool:
    """Write the baseline beside spec_path when none exists. Returns True when it wrote one."""
    path = baseline_path(spec_path)
    if path.exists():
        return False
    source = spec_path.read_bytes()
    data = {"schema_version": 1, "design_spec_sha256": hashlib.sha256(source).hexdigest(),
            "note": "What the DesignSpec required when the assembler first read it. The plan checker refuses a "
                    "spec that has since lost one of these. Do not edit or delete: when the user changes the "
                    "requirements, the user removes this file.",
            "requirements": requirements(json.loads(source))}
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return True


def lost(spec: dict, baseline: dict) -> list[str]:
    """Labels of the baseline's requirements the spec no longer states, sorted."""
    now = requirements(spec)
    before = baseline.get("requirements") or {}
    return sorted(str(label) for identity, label in before.items() if identity not in now)


def check(spec_path: Path) -> list[str]:
    """Record the baseline if there is none, else return what the spec lost since (empty when nothing)."""
    try:
        if record(spec_path):
            return []
    except OSError:
        # A read-only plan folder cannot hold a baseline; there is then nothing to compare with.
        return []
    baseline = json.loads(baseline_path(spec_path).read_text(encoding="utf-8"))
    return lost(json.loads(spec_path.read_text(encoding="utf-8")), baseline)


def failure(missing: list[str]) -> str:
    """The plan checker's message for a spec that lost requirements."""
    shown = "; ".join(missing[:12]) + (f"; and {len(missing) - 12} more" if len(missing) > 12 else "")
    return (f"SPEC_BASELINE_FAIL:{len(missing)} requirement(s) of the DesignSpec this plan was started from are "
            f"gone or changed: {shown}. A plan is made to meet the spec, not the spec to fit the plan: restore "
            f"each one in design_spec.json (the recorded list is {BASELINE_NAME}) and make the plan meet it. "
            "Adding requirements is fine. Only the user changes what is required")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("record", "check"))
    parser.add_argument("--spec", type=Path, required=True)
    options = parser.parse_args(argv)
    try:
        if options.command == "record":
            wrote = record(options.spec)
            print(f"SPEC_BASELINE:{'RECORDED' if wrote else 'KEPT'} {baseline_path(options.spec)}")
            return 0
        missing = check(options.spec)
    except (OSError, ValueError) as error:
        print(f"SPEC_BASELINE_FAIL:{str(error).splitlines()[0][:300]}")
        return 1
    if missing:
        print(failure(missing))
        return 1
    print(f"SPEC_BASELINE:OK {baseline_path(options.spec)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
