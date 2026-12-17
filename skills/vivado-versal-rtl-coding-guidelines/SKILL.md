---
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
name: vivado-versal-rtl-coding-guidelines
license: MIT
description: >-
  For Versal targets only: write or rewrite RTL, or explicitly audit existing
  RTL/HLS for 43 Versal architecture design advisories. Covers DSP58/DSPCPLX,
  RAM inference, reset/CDC coding and migration to Versal. Do not invoke for a
  non-Versal target, generic RTL lint, HLS pragma tuning or routed timing closure.
compatibility: Python 3.9+ for source auditing; Vivado 2024.1+ and Vivado MCP for authoring verification, 2025.1+ for advisory netlist checks. Targets Versal devices. Routing tests also install vivado-rtl-lint and vivado-timing-methodology-checks; the embedded audit needs neither sibling.
metadata:
  stage: beta
  version: "2.0.3"
---

# Versal RTL Coding Guidelines and Review

One entry point for writing sound Versal RTL and reviewing existing RTL against
43 architecture-specific advisories. Load only the workflow needed for the request.

## Select the mode before acting

| Request | Workflow | Changes and tool use |
|---|---|---|
| Explain how to code a construct | Read the relevant `rules/` topic; use [the segment playbook](references/segment-playbook.md) for application requests | Explain with examples; no source files, audit or synthesis unless requested |
| Write or rewrite RTL | [Authoring workflow](workflows/authoring.md), followed by the embedded advisory gate | Create/edit the requested RTL; verify with available Vivado MCP tools; fix confirmed issues within scope |
| Review existing RTL/HLS or check Versal migration | [Read-only audit workflow](advisories/AUDIT.md) | Never change RTL, XDC or project settings; use an existing synthesized design if available; do not start synthesis unasked |
| Fix findings | Authoring workflow plus the embedded audit | Apply requested fixes, preserve interface/behavior unless a change was requested, and repeat applicable verification |
| Propose a new advisory | The adding-an-advisory procedure in `advisories/resolution/README.md` | Create the requested proposal in the workspace and validate a scratch merge; never edit the installed skill |

For a review request, do not load or apply authoring's automatic synthesis/fix loop.
For explanation-only requests, do not require generated files or REPORT.md.
HLS review covers only the four applicable advisory checks, not HLS code generation
or general pragma optimization. General lint, elaboration failures, methodology
reports and implementation closure remain owned by their respective skills.

## Target and evidence

Confirm the target from the project, source context or request. This package is
Versal-specific, including `xcvc`, `xcve`, `xcvm`, `xcvp`, `xcvh`, `xcvn` and `xqv*`.
Do not apply Versal-only advice to another family. For a migration review, use the
destination Versal part. If the target is unknown and matters, ask before the audit.

Every advisory finding needs source file/line or netlist evidence and candidate
confirmation against the registry. A scanner candidate alone is not a finding.
Use the registry's full `look_for` conditions and linked resolution guide rather
than treating the short title as a complete scope definition. Before rejecting
a candidate as an expected optimization or an out-of-scope pattern, check the
guide's detection and exception text against the actual source and netlist.
Do not change clocks or exceptions to manufacture a clean result.
Use the project's active preprocessor defines when reviewing HDL. A primitive
mentioned only in a comment or an inactive conditional branch is not an elaborated
instance and must not be added as a manual finding.

The embedded audit engine lives under `advisories/`. In its command examples,
`SKILL` means that directory, not this package root. It works without the separate
`vivado-versal-rtl-design-advisories` skill installed. Preserve advisory IDs,
severity rules, deduplication and the findings.json schema.

Resolve supporting paths relative to the location of this `SKILL.md`. Installed
skill directories can be symlinks: resolve the link with `Path.resolve()` or
`readlink -f` before listing subdirectories; an empty `find` listing of a symlink
does not mean the library is missing. Read `advisories/AUDIT.md` and its linked
files directly. If they are unavailable, report the missing path rather than
searching the filesystem root, home directories or unrelated repositories.

For a new advisory proposal, the requested `rule.py` is a function fragment to
insert into the existing scanner module, not a replacement scanner. Keep imports
local to the function when needed; do not include a module-level `from __future__`
statement or a second CLI. Validate the exact submitted fragment in a scratch
copy of `advisories/`, including Python compilation, the registry validator and
positive/negative fixtures. Do not rearrange its imports during that check and
then submit a different, unmergeable fragment.

## Results

- Authoring/fix summary: `vivado_agentic_ai_reports/versal-rtl-coding-guidelines/REPORT.md`.
- Audit evidence: `vivado_agentic_ai_reports/versal-rtl-design-advisories/REPORT.md`
  and `findings.json`. These established paths remain stable during integration.
- Link the audit from the authoring report; do not write two versions of the same findings.
- `gate_pass` means no confirmed HIGH/MEDIUM findings. Report NOT_VERIFIED checks
  separately: an RTL-only pass does not prove synthesis, implementation or functionality.
  Name Python-only results as source advisory scans. Reserve Vivado DRC, lint,
  synthesis and simulation claims for those specific tool flows actually run.
- Keep customer output on public AMD references; internal references require an
  explicit internal-audience request. Omit internal CR/TSR identifiers from all
  customer-facing prose and JSON, including quotations or parenthetical notes
  saying that an identifier is internal. Public advisory IDs such as VRDA-B1 remain.
- The final audit reply states the gate result and HIGH/MEDIUM/LOW counts, names
  HIGH findings with advisory IDs and file:line evidence, and links the report.
  If a prerequisite is missing, state what is missing and what to provide or run
  next; do not claim an audit pass.
- Finish outstanding background waits or cancel obsolete polling before the final
  reply. A late completion or cleanup notification must not replace the requested
  deliverable with a status-only answer: keep the complete result and any required
  output contract in the final response.
- While Vivado runs, poll `vivado_status` in the same turn as the audit workflow
  specifies. Do not launch background sleep commands, cron jobs or scheduled
  wakeups to poll it. If asynchronous notifications do arrive, the final reply
  still contains the requested result rather than referring to a summary above.

## Transition

The standalone advisory skill remains available with its existing interface and
tests. It has not been removed or deprecated; removal needs separate consensus.
Use the embedded workflow by default. If the caller explicitly requests the
standalone advisory skill, honor that compatibility path without running both
engines. Existing explicit advisory invocations still work.

The standalone advisory package is the canonical source during this transition.
Maintainers regenerate this package's embedded resources and integration suites
with `python tools/sync_versal_advisories.py`; `--check` detects drift.
