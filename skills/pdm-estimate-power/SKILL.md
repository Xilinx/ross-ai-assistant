---
name: pdm-estimate-power
description: >-
  Builds a power and thermal budget in PDM for an AMD device from a part number or specification,
  locking the exact SKU first and checking the total against a stated budget (OK, AT RISK or
  OVER). Publishes a report, rail data, .pwr and .xdc exports and a replayable script, with every
  value PDM-calculated and every assumption labelled, and a dashboard when the user asks for one.
  Use when the user asks to "estimate power for <part>", "does this fit in X watts", "power budget
  for <part>", "thermal budget", "how much power will this device draw", or "run a PDM estimate",
  states a device with its resources, clocks and utilisation and asks what it draws, or supplies a
  power specification. Requires the PDM MCP server. Not for a part lookup or list, a comparison of
  one setting (such as Typical against Maximum process), or a part name that does not exist:
  answer those directly. Not for an implemented Vivado design - use
  pdm-what-if-analysis.
license: MIT
compatibility: "Requires the PDM MCP server and a PDM installation that enables the target part. Standalone; no Vivado needed."
metadata:
  version: "1.0.3"
  stage: beta
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Power and thermal budget from a part number

Lock the SKU, agree the requirements, build the model in PDM, and report a number whose
every input is the user's answer or a labelled default, against a budget if one was given.

**Start only on a clear request.** This flow starts a PDM engine and can run long measurement jobs. Begin when the user has asked for it or has supplied the input it needs. If power is only mentioned in passing, ask whether they want this flow before starting an engine.

**Speak plainly.** Talk to the user about their design and the PDM release in ordinary
engineering terms: say what the engine does and which releases it applies to. Do not describe
this skill's own structure, such as its files, numbered steps or internal checks; report the
outcome and the reason. Prefer everyday wording: "confirming the exact part", "a leakage-only
figure", "the list of requirements", "open items", "where a value came from", "settings" and
"calculated points", "the list of blocks on this device", "a default that assumes a cool die".

**Bundled files.** The schema, validator, renderer, template, measurement helpers and
engine behaviour notes are in this skill's own `schema/`, `scripts/`, `assets/` and `references/`.
Paths below are relative to this skill's directory.

## Tools used

| Tool | Purpose |
|---|---|
| `pdm_start`, `pdm_diag`, `pdm_execute`, `pdm_stop` | The PDM engine session; every model call runs through `pdm_execute` |
| `pdm_api_reference` | Exact call shapes; read it once before writing code |
| Agent file tools | `REPORT.md`, the output folder |
| The client's question tool, if any | The question rounds |

## Operating rules

Read these before the first tool call.

1. **Create the output folder, then start the engine pointed at its `cache/`.** Confirm the
   folder with the user first — default is a `pdm-estimate-power/` folder inside their
   current working directory, so a second flow's files never sit beside this one's.
   `pdm_start` with `working_dir` set to `<output>/cache` and a unique `session_id`; read
   `cwd` back. A `working_dir` that does not exist is ignored silently.
2. **Record the engine.** Take `engine_version` from the `pdm_start` reply and `built_for`
   from `pdm_diag`, and put both in the report. This skill is qualified with PDM
   2026.1 and 2026.2; on any other engine, treat a surprise as a possible release
   difference, not a mistake.
3. **After stating that a PDM call is about to happen, make that call next.**
4. **No subagents.** A PDM session belongs to the conversation that created it.
5. **Two attempts at a failing call, then change something. Never a third.** Record what
   would not run in `gaps[]` and continue.
6. **Read back after every write, including after a failure.** Mutating calls return
   `None` whether or not they worked. After a *failed* write the power scalars can read
   `nan` until the next successful write — re-read values, then write something known good
   before trusting power again.
7. **Clocks before utilisation, and every utilisation record must carry a clock.** See
   below; this is the rule that decides whether the number is right.
8. **Everything not supplied by the user is labelled.** `provenance` is `user`,
   `default` or `derived`, and every non-`user` value appears in the report as an
   assumption with its effect on the total.
9. **Record the build.** After each write that shapes the model succeeds, record the same
   statement with `record_step()` from the helpers, so `power_model.py` is what produced the number. Save `power_model.pdm` as
   soon as the part exists and again after each answer, always by its path: remove the old
   file, then `prj.save('<output>/power_model.pdm')`. Never a bare `prj.save()`: after a save to
   another path, such as the checkpoint in `references/build-order.md`, it writes that file
   instead. The last save comes after the last change to the model, sweeps restored; read
   `prj.total_power` back, and it must equal the total you report.
10. **Keep the shell out of the model-building loop.** The terminal is for the validator
    and renderer at the end.

## The one failure that matters

Logic entered with no clock assigned is accepted, reads back correctly, and prices at
about nothing. Creating a clock changes nothing by itself; the total moves only when the
utilisation record *references* it, using the string `clock_ref()` returns from the engine's
own valid values, never one you build.

So establish clocks first, enter utilisation against clocks that exist, and before
reporting read back the clock each utilisation record carries and list them in
`model_inputs.utilisation` (`resource`, `record`, `clock_ref`), with `static_only` set to
match. The validator fails the run on any record whose `clock_ref` is empty. One that
does not is a gap, never a zero.

## Asking questions

This is a workflow, not a form: ask when the request is under-specified, and accept a
specification when one is supplied. If the user gives a file or pasted text (part,
operating conditions, budget, clocks, logic, memory), read it first, put what it states
into the requirement table with source `user`, and ask only about what it leaves out or
states unclearly. A fully specified request needs no questions beyond the SKU and
requirement confirmations.

The question rounds work the same in any client. Ask by **capability, not by tool name**:

- If your client offers a structured question tool (single or multiple choice), use it —
  one call per round, at most four questions, each with the options in
  `references/estimate-questions.md`. Check your available tools before falling back; these
  are examples to recognise, not requirements. A client without one gets plain text.
- Otherwise ask in plain text, in the fixed format in `references/estimate-questions.md`
  ("The ask-block"): numbered options, the default marked, and a line saying one short reply
  is enough.

| What you are asking | Form |
|---|---|
| Part, output folder, junction temperature, process corner, budget, clocks, logic, memory | **The question tool, whenever the client has one.** A part number is free text: offer two or three parts the engine listed and let the user type theirs under "Other". |
| The block inventory and the requirement table (text the user must read first) | **Plain text, last thing in the turn, no tool call.** A question dialog can cover text sent in the same turn. |
| Any question, when the client has no question tool | Plain text in the ask-block format. |

A round of more than four questions is split into two rounds, not asked as text. Ask the
whole round at once, offer a default for everything that has one, and accept a reply that
answers only some of it — anything unanswered takes its labelled default. Never ask an
open-ended question where a short list exists. Do not name a particular client's tool to the
user, and never ask the user to pick a tool or a path for you through the question
tool — those are blockers to state plainly.

When the request already states the part, the resources, the clocks and any budget, or the user says
not to ask questions, do not ask: take the labelled default for everything not stated and list
those defaults in the report.

## Flow

`references/estimate-questions.md` holds the questions, defaults and reasoning. Read it
before the first question. The steps are in order; do not skip ahead.

1. **Discover.** Start the engine, then print what this installation reports: family, block
   names, IP types, the clock handler's settings (`references/build-order.md`). Name
   nothing from memory; the surface differs between parts and installations.
2. **Lock the SKU** (`references/sku-lock-and-requirements.md`). Engine version check, part
   available, part fully specified, four parts echoed and confirmed, then `new_project()`
   once. A part that will not resolve may simply not be enabled in this installation; say
   that, offer what `get_parts` lists, and never name a family the engine did not return.
   An agent-chosen speed grade, package or temperature grade means the check has not passed.
3. **Quote the free number.** A bare part already has a total, usually mostly static (leakage) power. State
   it before asking more.
4. **Ask operating conditions and the budget first.** Junction temperature (or the cooling
   and ambient that set it), process corner, and a power budget in watts if there is one.
   In the same round ask whether they want the interactive dashboard (default **no**): it
   adds a measured sweep of the main settings, which takes longer and uses more of the
   conversation than the estimate itself. Record the answer in `power_data.json` as
   `dashboard.requested`.
   Junction temperature and process corner set static power and can change an estimate
   substantially. If the user does not know, keep the engine default, **label it
   a cool-die default**, and quote the hot-case figure beside it. Recommend Maximum for a
   power budget; Typical reads lower and is not a worst case.
5. **Then the few questions that move the design:** clock domains, logic, memory. Offer a
   default for each and label it. The engine's own LUT, register and DSP defaults are
   **zero**, so a default means a placeholder you propose and the user accepts — never a
   silent one. Ask about other blocks only if named, and only blocks this device exposes.
6. **Requirement table** (same reference). Print it, get a yes, model only what is in it.
7. **Static-only check.** If clocks and utilisation are not forthcoming, say plainly that
   the figure is leakage only, quote it, and let the user choose between accepting it
   and answering more. Never present it as a design estimate.
8. **Build** in the order in `references/build-order.md`, reading back after every write.
9. **Measure, export, replay, validate, report** (`references/outputs.md`).

## Discover, do not assume

Block names, resource names, field names, field types and legal values differ between
families, and the same block can carry a different name or be absent. Derive the empty
resources from the project and ask only about those. Use `capability_signature()`,
`writable_map()`, `power_read_path()`, `clock_ref()`, `read_rails()`, `record_step()` and
`write_model_script()` from the shared helpers (`scripts/pdm_helpers.py`); load
them with `import sys; sys.path.insert(0, SCRIPTS); from pdm_helpers import *`, where `SCRIPTS`
is this skill's `scripts/` folder as an absolute path.

API shape (2026.1 and 2026.2): blocks and resources come from `get_block()` / `get_resource()`;
records are created by `resource.set_values({name: {...}})` — there is no `create()` on a
resource; the clock handler's valid-value call is `get_setting_valid_values([...])` and
takes a **list**.

## Say what is not in it

A total cannot show what it leaves out. Before finishing, list **every block or IP the
device has that is not in the estimate**, each with its state — `powered down`, `not
configured`, `engine-owned` — and what it would take to include it. Put them in `gaps[]`
and in the report's "Not represented" section. A block that is powered down draws nothing,
and "reports no power" is not an explanation: say it is off and that switching it on will
raise the total. The user chooses what to include from the printed inventory described
in `references/estimate-questions.md`; do not rely on a question's option list to carry it.

## What this produces

Five files in the output folder, always required (`references/outputs.md` has how each is
written and checked):

`power_data.json` · `REPORT.md` · `power_model.pdm` · `power_model.py` · `power.pwr`

`power_rail.xdc`, required on Versal parts. PDM exports it for Versal only: on UltraScale+ and
Kria parts `export_xdc` raises, which is the engine's limit, not a failed run. Then set
`"xdc": {"written": false, "reason": "<the engine's message>"}` in `power_data.json` and say in
the report that PDM does not export rail constraints for this part. Never mark it unwritten on
a Versal part or for any other failure.

`dashboard.html`, when the user asked for the dashboard. Without it,
`power_data.json` says `"dashboard": {"requested": false}` and no `dashboard.html` is
written.

Nothing else goes in the output folder. A scenario model, a probe or a helper script you write
along the way belongs in the scratch folder under the engine's `cache/`, so an extra file never
hides a missing required one.

Also in `power_data.json`: the SKU lock, the requirement table, the budget and verdict, the
rail data and the replay result. The verdict leads the report, and the dashboard when there
is one. With no budget it says **No budget stated**, never an implied pass.

In `source`, an estimate sets `kind` to `part_selection` and `origin` to `part`, whether the
request named a part or supplied a written specification; the specification file, when there
is one, goes in `path`.

### Controls (only when the dashboard was requested)

Without the dashboard, skip this section: `controls[]` and `combination.clusters[]` stay
empty and none of the sweeps below are run. With it, the validator rejects an empty
`controls[]`. An estimate has no sweep of its own, so build them as single-axis
measurements, each restored and checked for drift:

- **Always:** junction temperature (`thermal.tj`, stops across the device's legal range,
  baseline included) and process corner (`process.corner`). The validator fails an estimate
  that has neither a control nor a `gaps[]` entry explaining why. Give both the group name
  `Environment` in `block`; every other control names a block the device reported.
- **Every input that came from a default:** toggle rates, activity levels and the like,
  with `provenance: "default"`.

Junction temperature and process corner interact strongly, so measure that pair with
`interaction()` and, above the threshold, fill a grid cluster for it. A process write can
invalidate handles on some releases; re-fetch afterwards.

Run `scripts/validate_outputs.py <output>` last, and do not edit it to make a
run pass.

## Where this stops

This flow ends at a calculated estimate. It does not sweep and does not measure how
settings interact. When the next question is "what if I changed this", offer the what-if
skill, say what it adds — measured response per setting and measured interaction rather
than an assumption that effects add — and do not start it. It reopens `power_model.pdm`.

## Finish

Say which engine session is still running and that the model is saved to `power_model.pdm`
either way. If the dashboard was declined, say it can still be added: it is built from the
saved model, sets `dashboard.requested` to true and runs the sweeps then. Ask whether to
stop the session; do not stop it unasked, since the what-if handoff may want it. State
whether the validator's schema layer ran — if `jsonschema` was missing it did not, and shape
errors would not have been caught.

## Close honestly

Every figure traces to a measurement, a user answer, or a labelled default. A missing
value is a gap, never a zero. Say what the estimate does not cover: behaviour, silicon
measurement, and anything the user did not tell us. The verdict is only as good as the
budget and the operating conditions behind it; name both.
