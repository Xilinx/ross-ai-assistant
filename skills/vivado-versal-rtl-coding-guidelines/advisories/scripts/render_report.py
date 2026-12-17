#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Turn reviewed advisory candidates into findings.json, REPORT.md and a chat summary.

Inputs
  --rtl     candidates_rtl.json from scan_rtl.py
  --synth   candidates_synth.json from post_synth_checks.tcl (optional)
  --review  review.json written by the agent: a decision for every candidate,
            manual findings, context-check evidence and design facts

The renderer refuses to run when a candidate has no decision, when a
confirmed snippet is no longer at its file:line, or when the part is not a
Versal device (unless --allow-non-versal). It never edits sources.

Exit codes: 0 rendered, 2 review incomplete or inconsistent, 3 bad input,
4 non-Versal part.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrda_common import (  # noqa: E402
    CATEGORY_LABELS, SCHEMA_PATH, SEVERITIES, SKILL_DIR, STATUSES,
    advisories_by_id, is_versal_part, load_registry, read_json, write_json,
)

DEFAULT_OUT = "vivado_agentic_ai_reports/versal-rtl-design-advisories"
SEV_RANK = {s: k for k, s in enumerate(SEVERITIES)}
FENCE_LANG = {".v": "verilog", ".vh": "verilog", ".sv": "systemverilog", ".svh": "systemverilog",
              ".vhd": "vhdl", ".vhdl": "vhdl", ".c": "cpp", ".cc": "cpp", ".cpp": "cpp", ".h": "cpp",
              ".hpp": "cpp", ".tcl": "tcl", ".xdc": "tcl"}
SKIP_REASON = {
    "dsp": "no multipliers or DSP primitives in the design",
    "dspcplx": "no complex multiplies or DSPCPLX in the design",
    "memory": "no inferred or instantiated memories in the design",
    "uram": "no UltraRAM in the design",
    "hls": "no HLS C/C++ sources in the design",
    "vhdl": "no VHDL sources in the design",
    "fsm": "no state machines in the design",
    "migration": "the design is not an UltraScale+ migration",
}


class ReviewError(Exception):
    pass


# ------------------------------------------------------------------ helpers
def loc_str(file, line, location=None) -> str | None:
    if file and line:
        return f"{file}:{line}"
    return file or location


def fence_lang(path: str | None) -> str:
    if not path:
        return "text"
    return FENCE_LANG.get(Path(path).suffix.lower(), "text")


def guide_after_block(guide_rel: str) -> str | None:
    """First fenced code block under the guide's '## After' heading."""
    path = SKILL_DIR / guide_rel
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^##\s+After\b.*?^```[\w+-]*\n(.*?)^```", text, re.M | re.S)
    if not m:
        return None
    lines = m.group(1).rstrip("\n").split("\n")
    return "\n".join(lines[:24])


def guide_after_lang(guide_rel: str) -> str | None:
    """Fence language of the guide's '## After' code block, if it names one."""
    path = SKILL_DIR / guide_rel
    if not path.is_file():
        return None
    m = re.search(r"^##\s+After\b.*?^```([\w+-]+)\n", path.read_text(encoding="utf-8"), re.M | re.S)
    return m.group(1) if m else None


def read_source_line(root: Path, rel: str, line: int) -> str | None:
    path = Path(rel) if Path(rel).is_absolute() else root / rel
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return None
    if 1 <= line <= len(lines):
        return lines[line - 1]
    return None


def source_context(root: Path, rel: str, line: int, before: int = 2, after: int = 4) -> str | None:
    path = Path(rel) if Path(rel).is_absolute() else root / rel
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return None
    lo, hi = max(1, line - before), min(len(lines), line + after)
    return "\n".join(lines[k - 1].rstrip() for k in range(lo, hi + 1))


def snippet_matches(actual: str | None, snippet: str) -> bool:
    if actual is None:
        return False
    a = re.sub(r"\s+", " ", actual.strip())
    s = re.sub(r"\s+", " ", snippet.strip())
    return bool(s) and (s in a or a in s and len(a) >= 8)


def traceability() -> dict[str, str]:
    """advisory id -> CR/TSR text from references/source-traceability.md (internal only)."""
    path = SKILL_DIR / "references" / "source-traceability.md"
    out = {}
    if path.is_file():
        for m in re.finditer(r"^\|\s*(VRDA-[A-Z]\d+)\s*\|\s*([^|]+?)\s*\|", path.read_text(encoding="utf-8"), re.M):
            out[m.group(1)] = m.group(2)
    return out


# --------------------------------------------------------------- core logic
def build(rtl: dict | None, synth: dict | None, review: dict, registry: dict, audience: str,
          part_override: str | None, allow_non_versal: bool) -> dict:
    by_id = advisories_by_id(registry)
    order = {a["id"]: k for k, a in enumerate(registry["advisories"])}
    design_in = review.get("design") or {}
    part = part_override or design_in.get("part") or (synth or {}).get("metrics", {}).get("part")
    versal = is_versal_part(part)
    if versal is False and not allow_non_versal:
        raise SystemExit(_non_versal(part))

    root = Path((rtl or {}).get("root") or review.get("root") or ".")
    candidates = list((rtl or {}).get("candidates") or []) + list((synth or {}).get("candidates") or [])
    decisions = {}
    for d in review.get("decisions") or []:
        if "key" not in d or d.get("decision") not in ("confirm", "reject"):
            raise ReviewError(f"bad decision entry {d!r}: needs key and decision confirm|reject")
        decisions[d["key"]] = d
    missing = [c["key"] for c in candidates if c["key"] not in decisions]
    if missing:
        raise ReviewError(f"{len(missing)} candidate(s) have no decision in review.json: {', '.join(missing[:20])}")
    unknown = sorted(set(decisions) - {c["key"] for c in candidates})
    if unknown:
        raise ReviewError(f"review.json decides unknown candidate keys: {', '.join(unknown[:20])}")
    for key, d in decisions.items():
        if d["decision"] == "reject" and not str(d.get("reason", "")).strip():
            raise ReviewError(f"rejected candidate {key} needs a reason")

    flags = dict(((rtl or {}).get("applicability") or {}).get("flags") or {"always": True})
    for k, v in ((synth or {}).get("applicability") or {}).items():
        flags[k] = bool(flags.get(k)) or bool(v)
    migration = bool(design_in.get("migration_from_usplus")) or bool(flags.get("migration"))
    flags["migration"] = migration
    flags["always"] = True
    for k, v in (design_in.get("applicability_overrides") or {}).items():
        flags[k] = bool(v)

    raw_findings = []
    rejected = []
    for cand in candidates:
        d = decisions[cand["key"]]
        if d["decision"] == "reject":
            rejected.append({"key": cand["key"], "id": cand["id"],
                             "location": loc_str(cand.get("file"), cand.get("line"), cand.get("location")),
                             "reason": d["reason"].strip()})
            continue
        source = "rtl-scanner" if cand["key"].startswith("RTL-") else "synth-check"
        raw_findings.append(_finding_from(cand, by_id, source, root, d.get("reason")))
    manual = review.get("manual_findings") or []
    for k, mf in enumerate(manual, 1):
        if mf.get("id") not in by_id:
            raise ReviewError(f"manual finding {k} has unknown id {mf.get('id')!r}")
        if not (mf.get("snippet") and (mf.get("file") or mf.get("location"))):
            raise ReviewError(f"manual finding {k} ({mf['id']}) needs a snippet and a file:line or location")
        cand = dict(mf, key=f"MAN-{k:03d}", rule=None, message=mf.get("reason", ""))
        raw_findings.append(_finding_from(cand, by_id, "manual", root, mf.get("reason")))
    ctx = {c["id"]: c for c in review.get("context_checks") or []}
    for cid, cc in ctx.items():
        if cid not in by_id:
            raise ReviewError(f"context check for unknown id {cid!r}")
        if cc.get("status") == "FINDING":
            if not (cc.get("snippet") and (cc.get("file") or cc.get("location"))):
                raise ReviewError(f"context check {cid} is FINDING but has no snippet/location evidence")
            cand = dict(cc, key=f"CTX-{cid}", rule=None, message=cc.get("evidence", ""))
            raw_findings.append(_finding_from(cand, by_id, "manual", root, cc.get("evidence")))

    for f in raw_findings:
        if f["file"] and f["line"]:
            actual = read_source_line(root, f["file"], f["line"])
            if not snippet_matches(actual, f["snippet"]):
                raise ReviewError(f"{f['id']} snippet is not at {f['file']}:{f['line']} "
                                  f"(found {actual!r}); re-run the scanner or fix the review entry")

    findings, reported_as = _dedupe(raw_findings, by_id, order)
    findings.sort(key=lambda f: (SEV_RANK[f["severity"]], order[f["id"]], f["file"] or "", f["line"] or 0))

    if audience == "internal":
        trace = traceability()
        for f in findings:
            cr = by_id[f["id"]].get("source_cr") or trace.get(f["id"])
            if cr:
                f["citation"]["source_cr"] = str(cr)

    rtl_rules = set((rtl or {}).get("rules_run") or [])
    synth_checks = (synth or {}).get("checks") or {}
    synthesis_available = bool(synth)
    impl_available = bool(design_in.get("implementation_available"))
    checks = []
    for adv in registry["advisories"]:
        aid = adv["id"]
        mode = adv["detect_mode"]
        mine = [f for f in findings if f["id"] == aid]
        applicable = any(flags.get(k) for k in adv["applies_when"])
        entry = {"id": aid, "category": adv["category"], "severity": adv["severity"], "title": adv["title"],
                 "detect_mode": mode, "finding_count": len(mine), "reported_as": reported_as.get(aid)}
        if mine:
            entry.update(status="FINDING", note=f"{len(mine)} finding(s)")
        elif aid in reported_as:
            entry.update(status="FINDING", note=f"same location reported under {reported_as[aid]}")
        elif not applicable:
            why = "; ".join(SKIP_REASON.get(k, k) for k in adv["applies_when"] if k != "always")
            entry.update(status="SKIPPED", note=f"not applicable: {why}")
        elif mode == "context" or (mode == "impl" and aid in ctx):
            cc = ctx.get(aid)
            if cc and cc.get("status") in ("PASS", "NOT_VERIFIED"):
                entry.update(status=cc["status"], note=cc.get("evidence") or "agent review")
            else:
                entry.update(status="NOT_VERIFIED", note="needs designer intent; no evidence recorded")
        elif mode == "impl":
            entry.update(status="NOT_VERIFIED",
                         note="needs a placed design" if not impl_available else "no implementation evidence recorded")
        elif mode in ("synth", "rtl+synth"):
            sc = synth_checks.get(adv["detect_rule"])
            if not synthesis_available:
                entry.update(status="NOT_VERIFIED", note="needs a synthesized design (run synthesis and post_synth_checks.tcl)")
            elif not sc or not sc.get("evaluated"):
                entry.update(status="NOT_VERIFIED", note=(sc or {}).get("note") or "check did not run on the synthesized design")
            elif mode == "rtl+synth" and adv["detect_rule"] not in rtl_rules:
                entry.update(status="NOT_VERIFIED", note="RTL part of the check did not run")
            else:
                entry.update(status="PASS", note=sc.get("note") or "checked on the synthesized design")
        else:
            if adv["detect_rule"] in rtl_rules:
                entry.update(status="PASS", note="checked in RTL; no matching code")
            else:
                entry.update(status="NOT_VERIFIED", note="RTL rule did not run")
        checks.append(entry)

    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}
    status_counts = {s: sum(1 for c in checks if c["status"] == s) for s in STATUSES}
    sources = [f["path"] for f in (rtl or {}).get("files") or []]
    return {
        "schema_version": 1,
        "skill": "vivado-versal-rtl-design-advisories",
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "audience": audience,
        "design": {
            "project": design_in.get("project"),
            "top": design_in.get("top") or (synth or {}).get("metrics", {}).get("top"),
            "part": part,
            "versal": versal,
            "sources": sources,
            "synthesis_available": synthesis_available,
            "implementation_available": impl_available,
            "migration_from_usplus": migration,
        },
        "applicability": {k: bool(v) for k, v in flags.items()},
        "counts": counts,
        "status_counts": status_counts,
        "gate_pass": counts["HIGH"] == 0 and counts["MEDIUM"] == 0,
        "review": {"candidates": len(candidates), "confirmed": len(candidates) - len(rejected),
                   "rejected": len(rejected), "manual": len(manual), "rejected_items": rejected},
        "checks": checks,
        "findings": findings,
    }


def _finding_from(cand: dict, by_id: dict, source: str, root: Path, reason: str | None) -> dict:
    adv = by_id[cand["id"]]
    file, line = cand.get("file"), cand.get("line")
    context = cand.get("context")
    if file and line and not context:
        context = source_context(root, file, int(line))
    f = {
        "id": adv["id"], "category": adv["category"], "severity": adv["severity"], "title": adv["title"],
        "file": file, "line": int(line) if line else None,
        "location": cand.get("location") or loc_str(file, line),
        "snippet": (cand.get("snippet") or "").strip(),
        "context": context,
        "message": cand.get("message") or "",
        "review_note": (reason or "").strip() or None,
        "fix": adv["fix"], "fix_snippet": guide_after_block(adv["guide"]),
        "explanation": adv["explanation"],
        "evidence": {"source": source, "key": cand["key"], "rule": cand.get("rule")},
        "guide": adv["guide"], "also_matches": [],
        "citation": {"advisory": adv["id"], "public_refs": list(adv.get("public_refs") or [])},
    }
    if not f["snippet"]:
        raise ReviewError(f"{cand['key']} ({adv['id']}) has an empty snippet")
    return f


def _dedupe(findings: list[dict], by_id: dict, order: dict):
    reported_as: dict[str, str] = {}
    keep = []
    for f in findings:
        twin = next((k for k in keep if k["location"] == f["location"] and k["location"]
                     and (f["id"] in by_id[k["id"]].get("dedupe_with", []) or k["id"] in by_id[f["id"]].get("dedupe_with", []))),
                    None)
        if twin is None:
            keep.append(f)
            continue
        win, lose = (twin, f) if (SEV_RANK[twin["severity"]], order[twin["id"]]) <= (SEV_RANK[f["severity"]], order[f["id"]]) else (f, twin)
        if win is f:
            keep[keep.index(twin)] = f
        win["also_matches"] = sorted(set(win["also_matches"] + [lose["id"]] + lose["also_matches"]))
        reported_as[lose["id"]] = win["id"]
    for aid in list(reported_as):
        if any(k["id"] == aid for k in keep):
            del reported_as[aid]
    return keep, reported_as


def _non_versal(part) -> str:
    return (f"STOP: target part {part!r} is not a Versal device (xcvc/xcve/xcvm/xcvp...). "
            "These advisories cover Versal DSP58/DSPCPLX, URAM288E5 and LOOKAHEAD8 behaviour and do not apply. "
            "Re-run with the Versal part, or use vivado-rtl-lint / vivado-timing-methodology-checks for this device.")


# ---------------------------------------------------------------- rendering
def render_markdown(data: dict, registry: dict) -> str:
    d = data["design"]
    c = data["counts"]
    sc = data["status_counts"]
    gate = "PASS" if data["gate_pass"] else "FAIL"
    out = ["# Versal RTL Design Advisories Report", ""]
    out.append(f"**Design:** {d.get('top') or 'n/a'}" + (f" (project {d['project']})" if d.get("project") else ""))
    out.append(f"**Part:** {d.get('part') or 'not specified'}" +
               ("" if d.get("versal") else (" -- NOT a Versal device" if d.get("versal") is False else " -- Versal status unknown")))
    out.append(f"**Generated:** {data['generated']}  ")
    out.append(f"**Inputs:** {len(d['sources'])} source file(s); synthesized design: "
               f"{'yes' if d['synthesis_available'] else 'no'}; placed design: {'yes' if d['implementation_available'] else 'no'}")
    out.append("")
    out.append(f"## Gate: {gate}")
    out.append("")
    out.append(f"{c['HIGH']} HIGH, {c['MEDIUM']} MEDIUM, {c['LOW']} LOW findings. "
               "The gate passes only with zero HIGH and zero MEDIUM findings.")
    out.append("")
    out.append("| Status | Checks |")
    out.append("|---|---:|")
    for s in STATUSES:
        out.append(f"| {s} | {sc[s]} |")
    out.append("")
    if sc["NOT_VERIFIED"]:
        out.append(f"{sc['NOT_VERIFIED']} check(s) could not be verified with the inputs provided; "
                   "they are listed under *Not verified* with what each one needs. NOT_VERIFIED is not a pass.")
        out.append("")

    out.append("## Findings")
    out.append("")
    if not data["findings"]:
        out.append("No findings. Every applicable check either passed or is listed as not verified.")
        out.append("")
    for k, f in enumerate(data["findings"], 1):
        out.append(f"### {k}. [{f['severity']}] {f['id']}: {f['title']}")
        out.append("")
        out.append(f"- **Location:** `{f['location']}`")
        out.append(f"- **Category:** {CATEGORY_LABELS.get(f['category'], f['category'])}")
        if f.get("message"):
            out.append(f"- **What was found:** {f['message']}")
        if f["also_matches"]:
            out.append(f"- **Also matches:** {', '.join(f['also_matches'])} (same location, reported once)")
        out.append("")
        out.append("**Current code:**")
        out.append("")
        out.append(f"```{fence_lang(f['file'])}")
        out.append(f.get("context") or f["snippet"])
        out.append("```")
        out.append("")
        out.append(f"**Why it matters:** {f['explanation']}")
        out.append("")
        out.append(f"**Fix:** {f['fix']}")
        out.append("")
        if f.get("fix_snippet"):
            out.append("**Recommended pattern:**")
            out.append("")
            out.append(f"```{guide_after_lang(f['guide']) or fence_lang(f['file'])}")
            out.append(f["fix_snippet"])
            out.append("```")
            out.append("")
        out.append(f"**Resolution guide:** `{f['guide']}` (root cause, before/after code, validation Tcl)")
        out.append("")
        refs = "; ".join(f["citation"]["public_refs"])
        out.append(f"**Reference:** {f['citation']['advisory']}" + (f"; {refs}" if refs else ""))
        if data["audience"] == "internal" and f["citation"].get("source_cr"):
            out.append(f"**Source (internal):** {f['citation']['source_cr']}")
        out.append("")

    out.append("## Check status")
    out.append("")
    out.append("| ID | Category | Severity | Status | Note |")
    out.append("|---|---|---|---|---|")
    for chk in data["checks"]:
        note = chk["note"].replace("|", "/")
        out.append(f"| {chk['id']} | {CATEGORY_LABELS.get(chk['category'], chk['category'])} | {chk['severity']} | "
                   f"{chk['status']} | {note} |")
    out.append("")

    nv = [chk for chk in data["checks"] if chk["status"] == "NOT_VERIFIED"]
    if nv:
        out.append("## Not verified")
        out.append("")
        for chk in nv:
            out.append(f"- **{chk['id']}** {chk['title']}: {chk['note']}.")
        out.append("")

    rej = data["review"]["rejected_items"]
    out.append("## Candidate review")
    out.append("")
    rv = data["review"]
    out.append(f"{rv['candidates']} automated candidate(s) reviewed: {rv['confirmed']} confirmed, "
               f"{rv['rejected']} rejected; {rv['manual']} finding(s) added by manual review.")
    out.append("")
    if rej:
        out.append("| Candidate | Check | Location | Reason rejected |")
        out.append("|---|---|---|---|")
        for r in rej:
            out.append(f"| {r['key']} | {r['id']} | `{r['location'] or 'n/a'}` | {r['reason'].replace('|', '/')} |")
        out.append("")
    out.append("---")
    out.append("Generated by the vivado-versal-rtl-design-advisories skill. Advisory IDs (VRDA-xx) are stable; "
               "see each resolution guide for the full fix procedure.")
    out.append("")
    return "\n".join(out)


def chat_summary(data: dict, report_path: Path, findings_path: Path) -> str:
    c, sc = data["counts"], data["status_counts"]
    lines = [f"Versal RTL design advisories: gate {'PASS' if data['gate_pass'] else 'FAIL'} -- "
             f"{c['HIGH']} HIGH, {c['MEDIUM']} MEDIUM, {c['LOW']} LOW finding(s); "
             f"{len(data['checks'])} checks: {sc['FINDING']} FINDING, {sc['PASS']} PASS, "
             f"{sc['SKIPPED']} SKIPPED, {sc['NOT_VERIFIED']} NOT_VERIFIED."]
    for f in data["findings"][:5]:
        lines.append(f"  {f['severity']:<6} {f['id']:<9} {f['location']}  {f['title']}")
    if len(data["findings"]) > 5:
        lines.append(f"  ... {len(data['findings']) - 5} more in the report")
    if sc["NOT_VERIFIED"]:
        lines.append("  Not verified: " + ", ".join(ch["id"] for ch in data["checks"] if ch["status"] == "NOT_VERIFIED"))
    lines.append(f"Report: {report_path}")
    lines.append(f"Findings JSON: {findings_path}")
    return "\n".join(lines)


def validate_schema(data: dict) -> list[str]:
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return []
    schema = read_json(SCHEMA_PATH)
    validator = jsonschema.Draft7Validator(schema)
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validator.iter_errors(data)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rtl", help="candidates_rtl.json from scan_rtl.py")
    ap.add_argument("--synth", help="candidates_synth.json from post_synth_checks.tcl")
    ap.add_argument("--review", required=True, help="review.json written by the agent")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--audience", choices=["customer", "internal"], default=None,
                    help="customer (default): no internal CR IDs; internal: add CR links")
    ap.add_argument("--part", help="override the target part from review.json")
    ap.add_argument("--allow-non-versal", action="store_true")
    args = ap.parse_args(argv)

    try:
        rtl = read_json(args.rtl) if args.rtl else None
        synth = read_json(args.synth) if args.synth else None
        review = read_json(args.review)
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read inputs: {exc}", file=sys.stderr)
        return 3
    if rtl is None and synth is None:
        print("ERROR: give --rtl and/or --synth", file=sys.stderr)
        return 3
    registry = load_registry()
    audience = args.audience or review.get("audience") or "customer"
    try:
        data = build(rtl, synth, review, registry, audience, args.part, args.allow_non_versal)
    except ReviewError as exc:
        print(f"ERROR: review incomplete: {exc}", file=sys.stderr)
        return 2
    except SystemExit as stop:
        print(str(stop), file=sys.stderr)
        return 4

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "REPORT.md"
    findings_path = out_dir / "findings.json"
    data["report_path"] = str(report_path)
    errors = validate_schema(data)
    if errors:
        print("ERROR: findings.json does not match the schema:\n  " + "\n  ".join(errors[:20]), file=sys.stderr)
        return 3
    write_json(findings_path, data)
    report_path.write_text(render_markdown(data, registry), encoding="utf-8")
    print(chat_summary(data, report_path, findings_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
