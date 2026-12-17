<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# The workflow questions

What to ask, in what order, and when to stop asking. Read this before the first question.

This skill is qualified with PDM 2026.1 and 2026.2. Block names and resource lists differ by
part — discover them every run. The engine behaviour behind the rules below is in
`engine-behaviour.md`.

---

## The one ordering rule

**Clocks before utilisation. Always.**

Utilisation entered with no clock assigned is accepted, reads back correctly, and prices at
essentially nothing. Nothing is visibly wrong: every field reads back as written, no warning
is raised, and the total barely moves.

**Creating the clock is not enough** — the total does not move until the
clock is referenced by the utilisation record. A question that asks for clocks, gets them,
and then forgets to attach them produces exactly the same wrong answer as one that never
asked.

So:

1. Establish the clock domains first, even roughly. One domain at a plausible frequency is
   worth far more than none.
2. Enter utilisation only against a clock that exists.
3. Before reporting, check every populated utilisation record carries a clock reference. One
   that does not is a gap in the estimate, not a zero.

`clock_freq` wants the **formatted reference string** — `'300.000 MHz (clk_core)'`, not a
number and not a bare name. Use `clock_ref(res, name)` from the helpers, which reads
`get_valid_values(field_names=["clock_freq"])`; never construct the string.

## What a bare part already gives you

The first number is free and arrives before any question is asked. It is the part's static
power plus whatever the part already has configured, at the engine's default process corner
and junction temperature. Quote it. It is the honest
answer to *"what does this device cost me if I tell you nothing"*, and it anchors everything
after it.

A fresh project is not empty — some blocks arrive already configured, and that is where the
dynamic figure comes from before anything is specified. How much is configured varies sharply
by family.

## Scope of the questions

The empty resources are what the questions fill. **Families name and group these
differently** — the same block can carry another name, or be absent — so never reuse a list
from one part for another.

Derive the empty set from the project itself and ask only about what is actually there.
Asking a user about a block their device does not have destroys confidence in every other
number on the page.

## Order, defaults, and what each buys

Ask few questions. Each must change the answer enough to justify the interruption.

1. **Part.** The only genuinely required input, and the SKU lock in
   `sku-lock-and-requirements.md` governs it: a family or shortened name is not a part, and
   the four parts of the ordering code are fixed by the user, never by the agent.
2. **Operating conditions.** Junction temperature (or cooling and ambient) and process
   corner, and the power budget in watts if there is one. Ask this *before* the design
   questions: the same model can read far higher at 85 °C than at 25 °C, and higher again at
   Maximum process than at Typical. Those two
   settings move the answer by more than everything else the user will tell you. If unknown, keep the engine default, label it a cool-die
   default and show the hot-case figure next to it.
3. **Dashboard.** Whether to build the interactive dashboard, asked in the same round as
   the operating conditions. Default **no**. It needs a measured sweep of junction
   temperature, process corner and every defaulted input, each restored and checked for
   drift, which is most of the time and most of the tokens a run spends after the model is
   built. The report, the verdict and every export are the same either way. A user who
   wants to move the settings and watch the total, or who will hand the page to someone
   else, should say yes; a "does it fit in X watts" question should not pay for it.
4. **Clock domains.** How many, and roughly how fast. Default to one domain if they offer a
   single frequency. `source` is one of `Internal`, `External(Single)`,
   `External(Differential)` — read the legal values rather than guessing.
5. **Logic utilisation.** LUTs, registers, and a toggle rate. Default the toggle rate and
   **label it as a default**: it scales dynamic power directly and is the input users are
   least able to supply. The engine's own LUT, register and DSP defaults are zero, so any
   count you offer is a placeholder the user must accept.
6. **Memory.** BRAM and URAM counts, and DDR if the design has external memory. DDR is
   usually the largest single contributor after whatever arrived pre-configured.
7. **Everything else, only if named.** DSP, AI engine, transceivers, PCIe, video. Do not walk
   the block list asking about each in turn.

Every value that did not come from the user is tagged `default` or `derived` in
`provenance` and appears in the report as an assumption with its effect on the total. A number
nobody asked for and no measurement produced is an invented number, however reasonable.

## The block inventory

A question tool shows a handful of options, and a device can expose more blocks than that,
so the inventory below is asked in plain text rather than through the tool.

Do not enumerate blocks inside a question. **Print the inventory first, then ask one short
question about it.** The transcript has no option limit; the question tool does.

1. Build the inventory from the project, never from a list in this skill: every IP type in
   `prj.ip_types`, and every block resource that carries records or can. Give each a number,
   a plain name, and a state:

       3  Video codec               powered down — draws 0 W until switched on
       4  DDR memory controller     not configured — up to 4 available
       5  Ethernet MAC              not configured — 1 available
       6  PCIe link                 not configured — created with a transceiver
       7  Display block             configured by the engine, 0 W reported

   (An illustration of the shape only. Names, counts and states come from the project in
   front of you; list nothing the engine did not report.)

   States are `configured`, `powered down`, `not configured` and `engine-owned`. A block
   that is on but contributes 0 W, or off and contributes 0 W, is exactly the case the
   user cannot see from a total.
2. Ask one question: *Which of these does the design use?* **In plain text, as the last
   thing in the turn, with the inventory directly above it and no question tool call**, so
   the list stays visible. Say how to
   answer — numbers (`3, 4, 6`), `none` or `all` — and end the turn. Never drop entries to
   fit an option limit; a plain-text list has none.
3. Everything left out stays in the report, by name, with its state and the reason it is not
   in the total (see "Say what is not in it" in `SKILL.md`).

## The ask-block

One format for every client. A structured question tool, where there is one, gets the same
content; plain text gets exactly this. Ask a whole round at once, then wait.

    Round 1 of 2 — operating conditions
    1. Junction temperature?  (a) 25 C — engine default, cool die  (b) 85 C  (c) 100 C
       (d) other: ____   [default: a]
    2. Process corner?  (a) Maximum — worst case, use for a power budget
       (b) Typical   [default: a]
    3. Power budget?  (a) none  (b) a number in watts: ____   [default: a]

    One short reply is enough, e.g. "1b 2a 3b 45". Anything you skip takes the default and
    is labelled as an assumption in the report. With no budget the report says so plainly.

Rules for the block:

- **At most four questions per round.** Structured tools usually cap there, and a longer
  list in text gets half-answered.
- **Options carry their meaning.** "Maximum — worst case" beats "Maximum". The user
  should never need to know a PDM term to answer.
- **Every question has a marked default**, except the part number, which has none.
- **Allow "other".** Free input is always an option; the list is a convenience.
- **Name the consequence of the default** when it is large. Junction temperature is: say
  that 25 C reads cool and 85 C reads much higher.
- **Echo the reading before building**: one line per answer, with defaults flagged, so a
  misread reply is caught before it reaches the model.

Suggested rounds, which the order above already implies:

    Round 1   part (if not given) · output folder · junction temperature · process corner
              (the budget makes a fifth item: put it in round 2 if the round is full)
    Round 2   clock domains · logic · memory
    Round 3   the block inventory, printed, then one question about it
    then      the requirement table, printed as text, then one yes or no

Questions that depend on an earlier answer — a block the device does not expose, a clock
the user has not named — go in a later round, never padded into the first.

## The static-only check

If the user cannot or will not supply clocks and utilisation, the estimate is still
valid — it is **leakage only**, and must be reported that way.

State it with the number, not in the abstract: *"About <total> W, essentially all leakage. That is
the floor for this device with nothing running on it; a real design will be higher, and I
cannot say how much higher without clocks and utilisation."*

Then offer the choice: accept that, or spend a few more questions. Both are legitimate. What
is not legitimate is reporting a static-only figure as though it were a design estimate.

## Two things about the 2026.1 API

They differ from later releases, and a wrong guess costs a call each:

- Records are created by **writing to them** — `resource.set_values({"name": {...}})`. There
  is no `create()` on a resource. The logic fields are `luts_as_logic`, `luts_as_srl`,
  `luts_as_dram`, `registers`, `toggle_rate` — not `lut` or `register`.
- The clock handler's valid-value call is `get_setting_valid_values(["source"])` and takes a
  **list**. Passing a bare string raises a conversion error that names the type, not the call.

## A part that will not resolve

Which devices exist depends on the installation: each one enables its own set of families.
Never assume a device is or is not available; ask the engine (`get_parts`, and
`get_enabled_ea()` where it exists) and use what it lists.

If a user names a part that will not resolve, say that it is not enabled in this
installation rather than reporting it as nonexistent, and offer the nearest parts the
installation does list. Do not name families the engine did not return.

## Where this stops

This flow ends at a calculated estimate with its assumptions labelled. It does not sweep, and
it does not measure how settings interact.

When the next question is *"what if I changed this"* — a different frequency, a cooler
junction temperature, another process corner — that is the what-if flow, and the saved `.pdm`
is its input. Say what it buys: measured response per setting rather than a single point, and
measured interaction between settings rather than the assumption that they add. Offer the
handoff; do not start it.
