#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Consistency check for the advisory registry, detectors, guides and traceability.

Usage: validate_registry.py [--json] [--skip-selftest] [--id VRDA-XX ...]

Run after editing references/advisories.yaml, a guide in resolution/, a
scanner rule or a post-synthesis check. Exit 0 when every check passes, 1
otherwise. Standard-library Python only (PyYAML is used for the parser parity
check when it is installed).

Checks
  schema         required fields, enums, unique IDs, dedupe_with targets exist
                 and are mutual, public_refs non-empty
  parser         the built-in YAML subset parser matches PyYAML (if installed)
  detectors      rtl/hls rules exist in scan_rtl.RULES; synth rules exist as
                 vrda::<rule> procs in post_synth_checks.tcl
  guides         guide file exists, has the sections Root Cause, Detection,
                 Before, After, Validation, References, and the Validation
                 section has a tcl block that follows the conventions in
                 resolution/README.md
  selftest       for rtl/hls checks, the Before code triggers the advisory
                 and the After code does not (scanner run on each snippet)
  customer_safe  guides, fix text and public_refs hold no CR/TSR/Jira
                 identifiers or internal parameters
  traceability   references/source-traceability.md lists every advisory with
                 the same source_cr as the registry
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from vrda_common import (  # noqa: E402
    APPLICABILITY_KEYS, CATEGORIES, DETECT_MODES, REGISTRY_PATH, SEVERITIES, SKILL_DIR, load_registry,
)

REQUIRED = ["id", "category", "severity", "title", "applies_when", "detect_mode", "detect_rule",
            "look_for", "explanation", "fix", "guide", "public_refs"]
SECTIONS = ["Root Cause", "Detection", "Before", "After", "Validation", "References"]
SNIPPET_EXT = {"verilog": ".v", "systemverilog": ".sv", "vhdl": ".vhd", "cpp": ".cpp", "c++": ".cpp"}
# Checks whose Before/After code cannot be judged from one snippet (cross-file rules).
SELFTEST_SKIP = {"VRDA-S4"}
INTERNAL = re.compile(r"\b(?:CR|TSR)-\d{5,}\b|jira\.|\brt::\w+|constantPropRamData|dspInferAdder")
QUERY = re.compile(r"\bget_(cells|nets|pins|ports|files)\b([^\]\n]*)")


def section(text: str, heading: str) -> str | None:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else None


def code_block(body: str | None, langs: set[str] | None = None) -> tuple[str | None, str | None]:
    for m in re.finditer(r"```([\w+]*)\n(.*?)```", body or "", re.S):
        lang = m.group(1).lower()
        if langs is None or lang in langs:
            return lang, m.group(2)
    return None, None


class Report:
    def __init__(self) -> None:
        self.errors: dict[str, list[str]] = {}
        self.ran: list[str] = []

    def check(self, name: str) -> list[str]:
        self.ran.append(name)
        return self.errors.setdefault(name, [])


def check_schema(reg: dict, advs: list[dict], rep: Report) -> None:
    err = rep.check("schema")
    if reg.get("id_prefix") != "VRDA":
        err.append("id_prefix must be VRDA")
    ids = [a.get("id") for a in advs]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        err.append(f"duplicate id {dup}")
    known = set(ids)
    by_id = {a.get("id"): a for a in advs}
    for a in advs:
        aid = a.get("id", "?")
        for f in REQUIRED:
            if a.get(f) in (None, "", []):
                err.append(f"{aid}: missing {f}")
        if not re.fullmatch(r"VRDA-[A-Z]\d+", str(aid)):
            err.append(f"{aid}: id must look like VRDA-<letter><n>")
        if a.get("category") not in CATEGORIES:
            err.append(f"{aid}: category {a.get('category')!r} not in {CATEGORIES}")
        if a.get("severity") not in SEVERITIES:
            err.append(f"{aid}: severity {a.get('severity')!r} not in {SEVERITIES}")
        if a.get("detect_mode") not in DETECT_MODES:
            err.append(f"{aid}: detect_mode {a.get('detect_mode')!r} not in {DETECT_MODES}")
        for k in a.get("applies_when") or []:
            if k not in APPLICABILITY_KEYS:
                err.append(f"{aid}: applies_when {k!r} not in {APPLICABILITY_KEYS}")
        for other in a.get("dedupe_with") or []:
            if other not in known:
                err.append(f"{aid}: dedupe_with {other} is not an advisory")
            elif aid not in (by_id[other].get("dedupe_with") or []):
                err.append(f"{aid}: dedupe_with {other} is not mutual")


def check_parser(rep: Report) -> None:
    err = rep.check("parser")
    try:
        import yaml  # type: ignore
    except ImportError:
        return
    builtin = load_registry(force_builtin=True)
    ref = yaml.safe_load(REGISTRY_PATH.read_text())
    if builtin != ref:
        b = {a["id"]: a for a in builtin.get("advisories", [])}
        r = {a["id"]: a for a in ref.get("advisories", [])}
        diff = sorted(i for i in set(b) | set(r) if b.get(i) != r.get(i))
        err.append(f"built-in parser and PyYAML disagree on: {', '.join(diff) or 'top-level keys'}")


def check_detectors(advs: list[dict], rep: Report) -> None:
    err = rep.check("detectors")
    from scan_rtl import RULES
    tcl = (SKILL_DIR / "scripts" / "post_synth_checks.tcl").read_text()
    procs = set(re.findall(r"^proc vrda::(\w+)", tcl, re.M))
    called = set(re.findall(r"vrda::(\w+)", tcl.split("proc vrda::run", 1)[-1]))
    for a in advs:
        rule, mode = a.get("detect_rule"), a.get("detect_mode")
        if mode in ("rtl", "hls") and rule not in RULES:
            err.append(f"{a['id']}: scanner rule {rule} not in scan_rtl.RULES")
        if mode in ("synth", "rtl+synth"):
            if rule not in procs:
                err.append(f"{a['id']}: Tcl proc vrda::{rule} not in post_synth_checks.tcl")
            elif rule not in called:
                err.append(f"{a['id']}: vrda::{rule} is never called from vrda::run")


def check_validation_block(aid: str, tcl: str, err: list[str]) -> None:
    for m in QUERY.finditer(tcl):
        if "-quiet" not in m.group(2):
            err.append(f"{aid}: Validation get_{m.group(1)} without -quiet: {m.group(0).strip()[:70]}")
    if re.search(r"^\s*synth_design\b.*-top\s", tcl, re.M):
        err.append(f"{aid}: Validation synthesizes a module by name")
    if re.search(r"^set target\b", tcl, re.M) and "${target}" not in tcl and "$target" not in tcl:
        err.append(f"{aid}: Validation sets target but never uses it")
    guards: list[tuple[str, int]] = []
    depth = 0
    for line in tcl.splitlines():
        code = line.split(";#", 1)[0]
        guarded = {v for v, _ in guards} | set(re.findall(r"\[llength \$(\w+)\]", code))
        m = re.search(r"\b(report_\w+)\s+(?:-\w+\s+)*?(-cells|-from|-to|-through)\s+\$(\w+)", code)
        if m and m.group(3) not in guarded:
            err.append(f"{aid}: {m.group(1)} {m.group(2)} ${m.group(3)} is not guarded by "
                       f"if {{[llength ${m.group(3)}]}}")
        m = re.search(r"\b(report_\w+)\s+(?:-\w+\s+)*?(-cells|-from|-to|-through)\s+\[get_", code)
        if m:
            err.append(f"{aid}: {m.group(1)} {m.group(2)} takes an inline get_* query; "
                       "store it in a variable and guard with if {[llength $var]}")
        g = re.match(r"\s*if\s*\{\s*\[llength \$(\w+)\]\s*\}\s*\{\s*$", code)
        if g:
            guards.append((g.group(1), depth))
        depth += code.count("{") - code.count("}")
        while guards and depth <= guards[-1][1]:
            guards.pop()


def check_guides(advs: list[dict], rep: Report) -> None:
    err = rep.check("guides")
    for a in advs:
        aid = a["id"]
        g = SKILL_DIR / a.get("guide", "")
        if not g.is_file():
            err.append(f"{aid}: guide {a.get('guide')} not found")
            continue
        text = g.read_text()
        for s in SECTIONS:
            if section(text, s) is None:
                err.append(f"{aid}: {g.name} has no '## {s}' section")
        lang, tcl = code_block(section(text, "Validation"), {"tcl"})
        if tcl is None:
            err.append(f"{aid}: {g.name} Validation has no tcl block")
        else:
            check_validation_block(aid, tcl, err)


def snippet_hits(lang: str, code: str, aid: str) -> int:
    from scan_rtl import run_scan
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / ("design" + SNIPPET_EXT[lang])).write_text(code)
        result = run_scan(Path(d), [])
    return sum(1 for c in result["candidates"] if c["id"] == aid)


def check_selftest(advs: list[dict], rep: Report) -> None:
    err = rep.check("selftest")
    for a in advs:
        aid = a["id"]
        if a.get("detect_mode") not in ("rtl", "hls") or aid in SELFTEST_SKIP:
            continue
        g = SKILL_DIR / a.get("guide", "")
        if not g.is_file():
            continue
        text = g.read_text()
        for heading, want in (("Before", True), ("After", False)):
            lang, code = code_block(section(text, heading), set(SNIPPET_EXT))
            if code is None:
                err.append(f"{aid}: {g.name} '## {heading}' has no verilog/systemverilog/vhdl/cpp block")
                continue
            n = snippet_hits(lang, code, aid)
            if want and n == 0:
                err.append(f"{aid}: {g.name} Before code does not trigger the scanner rule")
            if not want and n:
                err.append(f"{aid}: {g.name} After code still triggers the scanner rule ({n} hit(s))")


def check_customer_safe(advs: list[dict], rep: Report) -> None:
    err = rep.check("customer_safe")
    for a in advs:
        for field in ("title", "look_for", "explanation", "fix"):
            if INTERNAL.search(str(a.get(field, ""))):
                err.append(f"{a['id']}: internal identifier in {field}")
        for ref in a.get("public_refs") or []:
            if INTERNAL.search(ref):
                err.append(f"{a['id']}: internal identifier in public_refs: {ref}")
    for g in sorted((SKILL_DIR / "resolution").glob("*.md")):
        for n, line in enumerate(g.read_text().splitlines(), 1):
            m = INTERNAL.search(line)
            if m:
                err.append(f"resolution/{g.name}:{n}: internal identifier {m.group(0)!r}")


def check_traceability(advs: list[dict], rep: Report) -> None:
    err = rep.check("traceability")
    path = SKILL_DIR / "references" / "source-traceability.md"
    if not path.is_file():
        return
    rows = {}
    for m in re.finditer(r"^\|[ \t]*(VRDA-\w+)[ \t]*\|[ \t]*([^|\r\n]+?)[ \t]*\|[ \t]*$", path.read_text(), re.M):
        rows[m.group(1)] = m.group(2)
    for a in advs:
        aid, src = a["id"], str(a.get("source_cr", ""))
        if aid not in rows:
            err.append(f"{aid}: missing from source-traceability.md")
            continue
        if rows[aid] != src:
            err.append(f"{aid}: traceability says {rows[aid]}, registry says {src}")
    for extra in sorted(set(rows) - {a["id"] for a in advs}):
        err.append(f"{extra}: in source-traceability.md but not in the registry")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="print a JSON summary")
    ap.add_argument("--skip-selftest", action="store_true", help="skip the Before/After scanner self-test")
    ap.add_argument("--id", nargs="*", default=[], help="limit per-advisory checks to these IDs")
    args = ap.parse_args()

    reg = load_registry()
    all_advs = reg.get("advisories", [])
    advs = [a for a in all_advs if not args.id or a.get("id") in args.id]
    rep = Report()
    check_schema(reg, all_advs, rep)
    check_parser(rep)
    check_detectors(advs, rep)
    check_guides(advs, rep)
    if not args.skip_selftest:
        check_selftest(advs, rep)
    check_customer_safe(advs, rep)
    check_traceability(all_advs, rep)

    failed = {k: v for k, v in rep.errors.items() if v}
    if args.json:
        print(json.dumps({"ok": not failed, "advisories": len(all_advs), "checks": rep.ran,
                          "errors": failed}, indent=2))
    else:
        for name in rep.ran:
            errs = rep.errors.get(name, [])
            print(f"{'PASS' if not errs else 'FAIL'}  {name}" + (f" ({len(errs)})" if errs else ""))
            for e in errs:
                print(f"      {e}")
        print(f"{len(all_advs)} advisories; {'all checks passed' if not failed else 'FAILED'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
