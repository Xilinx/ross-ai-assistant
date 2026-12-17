---
name: pdm-what-if-analysis
description: >-
  Turns a Vivado Report Power .xpe or .pdmx export of a routed design, or a saved PDM model, into
  an interactive power what-if analysis in PDM. It imports the export, ranks the contributors,
  sweeps junction temperature, VCCINT, process corner, clock and activity without re-running
  implementation, and publishes a dashboard where every value is a PDM recompute. Use when the
  user asks "what does this routed design draw", "what should we cut", "power what-if", "which
  setting saves the most power", "report_power", or supplies an .xpe, a .pdmx or a saved power
  model. Requires the PDM MCP server. Not for a new estimate from a part number or from resources
  and clocks the user describes, and not for a request with no export or saved model - use
  pdm-estimate-power.
license: MIT
compatibility: "Requires the PDM MCP server and a PDM installation. No Vivado is needed: the input is an export that already exists."
metadata:
  version: "1.0.3"
  stage: beta
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PDM What-If Analysis

Get the design into PDM, measure what it exposes, publish a dashboard whose every reachable
value was calculated rather than interpolated.

**Start only on a clear request.** This flow starts a PDM engine and can run long measurement jobs. Begin when the user has asked for it or has supplied the input it needs. If power is only mentioned in passing, ask whether they want this flow before starting an engine.

**Speak plainly.** Talk to the user about their design and the PDM release in ordinary
engineering terms: say what the engine does and which releases it applies to. Do not describe
this skill's own structure, such as its files, numbered steps or internal checks; report the
outcome and the reason. Prefer everyday wording: "settings" and "calculated points", "open
items", "checking the model is intact", "the baseline changed while a setting was varied",
"varying one setting at a time".

**Bundled files.** The schema, validator, renderer, template, measurement helpers and
engine behaviour notes are in this skill's own `schema/`, `scripts/`, `assets/` and `references/`.
Paths below are relative to this skill's directory.

## Tools used

| Tool | Purpose |
|---|---|
| `pdm_start`, `pdm_diag`, `pdm_execute`, `pdm_stop`, `pdm_api_reference` | The PDM engine session; every model call runs through `pdm_execute` |
| Agent file tools | The output folder, file checks, `REPORT.md` |

This skill never starts Vivado. The input is an export that already exists. A routed checkpoint
(`.dcp`) is not an input: tell the user to export the report from Vivado themselves with
`report_power -file <name>.txt -xpe <name>.xpe` and give you the `.xpe`.

## Where files go

Create `<output>/` first, default a `pdm-what-if-analysis/` folder inside the
user's current working directory, so the files of `pdm-estimate-power` never sit beside
this one's. Every path given to PDM is absolute.

## Operating rules

Read these before the first tool call. They govern it.

1. **Create the scratch directory first, then start the engine pointed at it.** Use a
   file or shell tool to make `<output>/cache/`, then `pdm_start` with `working_dir`
   set to that path and a `session_id` unique to this run. Read `cwd` back from the
   reply and confirm it. A `working_dir` that does not exist is ignored silently, and a
   session's working directory is fixed once it starts — a session started in the wrong
   place must be abandoned, losing everything bound in it.

   Read `engine_version` from the same reply and check it against **Qualified releases**
   below. Everything this skill claims about engine behaviour is a measurement, not a
   specification, and a measurement belongs to a release.

2. **Import once per session where you can.** The server closes the previous project
   before it creates or opens another, so a second `new_project(xpe_file=…)` starts clean
   and the earlier handle becomes stale. A re-import still discards everything bound to
   the first one; prefer a fresh session when the analysis will go on.

3. **After stating that a PDM call is about to happen, make that call next.** Not a
   status update, not a file read, not a shell command. Saying it twice without doing it
   means stop describing and issue the call.

4. **Do not delegate any part of this flow to a subagent.** A PDM session belongs to the
   conversation that created it, so a subagent reaches no engine and the attempt is lost.

5. **Two attempts at a failing call, then change something. Never a third.** An identical
   request returns an identical result. Record what would not run, put it in `gaps[]`,
   and continue with the parts that do not depend on it.

6. **Fetch block and resource handles again after a write to `process`, a call to
   `select_part` or a `reset()`.** A write through an out-of-date handle raises "Invoked API
   with an invalid python object", which does not name the handle, and `project_generation`
   does not change, so it gives no warning.

7. **Read back after every write, including after a failure.** Mutating calls return
   `None` whether or not they worked.

8. **Measure the cost before spending it, and fill grids in resumable chunks.** Time a
   few real points on this model, derive the chunk size from that measurement, and skip
   grid keys already present. Cost scales with model size and varies several-fold
   between designs, so no fixed number is safe. A grid built inside one call is
   all-or-nothing.

9. **Build the result in the session.** Append each measurement to `power_data` as it is
   produced and write the file once. Re-sending measured numbers as a literal in a later
   call invites a hand-typed number that differs from the calculated one.

10. **Keep the shell out of the measurement loop.** The terminal is for the validator and
    the renderer at the end, nothing else. Timestamps, path checks and value reads all
    belong inside `pdm_execute`, which is a full Python REPL. A run that alternates
    between shell and PDM is the one that calls the shell when it meant to call PDM.

## Qualified releases

    engine    PDM 2026.1 and PDM 2026.2

The two releases differ in some engine behaviours, in both directions —
`references/engine-behaviour.md` says which holds where. If the engine is neither, treat
every note as unconfirmed rather than false.

Two things to check once, at the start, and record in the output:

- **`engine_version`**, from the `pdm_start` reply — the engine actually running.
- **`built_for`**, from `pdm_diag` — the PDM release the server's own API reference
  describes.

**On a mismatch, say so plainly and keep going.** Do not stop: every note below is still
the best information available, and most of them hold across releases. But a surprise on
a mismatched engine is more likely to be a release difference than a mistake in the run,
and the report must let a reader tell those apart. Put the versions in `REPORT.md`.

A mismatch between `engine_version` and `built_for` is worth naming on its own: it means
the server is describing one release's API to you while a different engine executes it.
A call can then be documented and accepted yet have no effect: an unrecognised keyword
returns None rather than raising, so read the result back.

## Starting from a saved model

A saved model is another start: `power_model.pdm` from `pdm-estimate-power`, or `rp_whatif.pdm`
from an earlier run. Open it with
`open_project`, not an import — the one-import rule does not apply — and record
`source.kind` as `pdm_reopen`. Confirm the reopened total equals the estimate's before
measuring anything. Carry the estimate's `assumptions[]` across; the page shows them as
what the starting model rests on.

Do not change the model before measuring. Switching on a block that was powered down moves
the baseline, so the what-if would start from something the estimate never reported. If the
user wants one included, print the inventory in plain text as the last thing in a turn, never beside a question
tool call, which can hide it, make the change deliberately, state the new
baseline as "starting model plus <change>", and put the change in `assumptions[]`.

## Discover, do not assume

Nothing about the device may be hardcoded — not block names, not field names, not ranges,
not which fields are writable. All of it differs between families of the same
architecture, and between two designs on the same part.

Derive a **capability signature** from what the imported project actually exposes, and
drive every later decision from it. Report a block that carries power but offers no
control as a gap, with the reason; never omit it silently.

Two consequences worth stating, because guessing either one costs a call:

- **Field types are discovered, not inferred from the name.** The same concept wants a
  float on one device and a string on another. Read a current value and match its type.
- **How total power is read is a property of the device.** On some devices the scalar
  attributes return a genuine `0.0` rather than null, which no null-guard catches and
  which renders as a plausible zero. Determine the read path once, record it, and use it.

## What this produces

Written to `<output>/`, and all six are required before the run is finished.
Nothing else goes in the output folder. A scenario model, a probe or a helper script you write
along the way belongs in the scratch folder under the engine's `cache/`, so an extra file never
hides a missing required one.

| File | Written by | Content |
|---|---|---|
| `baseline.xpe` | A copy of the supplied `.xpe`; for a `.pdmx` on PDM 2026.1, the data unpacked from it | What PDM imported |
| `baseline.txt` | `write_baseline_text(prj, path)` from the helpers, right after the import and before any sweep | PDM's own text report of the imported baseline |
| `rp_whatif.json` | `pdm_execute` | The measured result. `schema/power_data.schema.json` is its normative contract |
| `dashboard.html` | `scripts/render_dashboard.py` | The interactive page. Rendered from the template, never hand-written |
| `REPORT.md` | file tool | The written findings. Shape in `references/report-skeleton.md` |
| `rp_whatif.pdm` | `prj.save()` | The model itself, so the run can be reopened |

Dashboard values are PDM recomputes: a stop or a measured grid cell. Nothing is interpolated,
so nothing needs an estimate label; if that ever changes, a figure that is not a recompute
must carry the label `est` on the page.

The report and the data carry two audit directions: the model against the export it came from
(`XPE_REPRO`), and every figure against a recompute or a tagged assumption.

A run is complete when `scripts/validate_outputs.py <output>` exits zero. Do not edit
that script to make a run pass.

## Engine behaviour to check before the first call

- `engine_version` is a field of the **`pdm_start` reply**. It is not bound in the REPL;
  referencing it inside `pdm_execute` raises.
- `get_valid_values()` lives on **resources**, not on the project.
- **The importer accepts values the write path rejects.** A record can arrive holding a
  value outside its own field's legal range. Writing such a record back raises, and a
  rejected multi-record write applies none of its values, so one such record discards an
  entire restore batch — a record that cannot be written back must never be swept. `snapshot()` in the helpers separates these out.
- **An imported project is not a fresh one.** A fresh project has empty programmable-logic
  tables; an import fills them with the design. Any fact learned on an empty project says
  nothing about an import.

## What to read, and when

Do not read these up front. Each is named where the work needs it.

- `references/measurement-plan.md` — the phase order: input routing, bootstrap and signature, baseline
  fingerprint, rank contributors, measure which settings interact, grid only those, then
  sliders, advisor and audit. **Read this after the engine is up and the baseline is
  captured**, not before.
- `references/engine-behaviour.md` — the long tail of engine behaviour and the checks to make
  first. Read when a call behaves unexpectedly, or before touching an unfamiliar block.
- `references/report-skeleton.md` — the shape of `REPORT.md`. Read at the writing step.
- `schema/power_data.schema.json` — every emitted field and its meaning. The validator
  reads it; reading it wholesale is rarely necessary.

## What to run

- `scripts/pdm_helpers.py` — the measurement harness: capability signature, fingerprint,
  snapshot and restore, cost measurement, interaction measurement, clustering, and the
  resumable grid driver. Load it with
  `import sys; sys.path.insert(0, SCRIPTS); from pdm_helpers import *`, where `SCRIPTS` is this
  skill's `scripts/` folder as an absolute path. Its docstrings are its documentation.
- `scripts/render_dashboard.py <rp_whatif.json> <dashboard.html>` — substitutes the data
  into the template. It refuses to produce a half-rendered page.
- `scripts/validate_outputs.py <output-dir>` — the completion check. Run it last.

## Close honestly

Every figure on the page traces to a measurement or is marked as unknown. A missing value
is shown as a gap, never as zero. A setting the design holds fixed is reported with the
reason. A sweep whose baseline did not return is kept and flagged, not quietly dropped —
and the report says which numbers that makes unreliable.
