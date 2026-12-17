<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# `REPORT.md` — shape and honesty rules

Read at the writing step. Every run of a flow produces the same shape, so two runs can be compared side by side.
Two skeletons follow: the what-if report, then the estimate report.

The dashboard is for exploring. The report is for the record: what was measured, what was
not, and what the reader should not trust.

---

## Skeleton: what-if report

```markdown
# Power what-if — <design name>

**<total> W** imported baseline · <static> W static / <dynamic> W dynamic
<part> · <family> · process <corner> · Tj <temp> °C · PDM <engine_version>
Server <server_version>, reference built for <built_for>.
Total measures the <die | board>. Source: <export file>, <design state>, <data version>.

One sentence: the largest lever found, and what it is worth.

## Where the design came from
<The export file imported (its Vivado version and design state if it states them), a
`.pdmx` imported, or a saved model reopened. Name the files written next to the report:
`baseline.txt`, and `baseline.xpe` when an `.xpe` was imported.>

## What the import assumed
<The import's own warnings, in the reader's words. Clocks invented for unclocked logic,
clocks matched by frequency, records renamed, voltages skipped. If none, say so.>

## Where the power goes
<block breakdown, watts and % of dynamic, largest first>
One sentence naming the dominant block and whether that was expected.

## What moves it
<one row per control: range measured, span in watts, whether a rebuild is needed>
One sentence naming the knob that actually matters.

## What settings do to each other
<the measured interactions, the threshold used, and the spot checks>
State plainly whether combining settings here is additive or not, and by how much.

## Recommended moves
<ranked by measured saving; operating-point changes separated from rebuild-required ones>

## Is the model still the imported model
<the audit rows: what was checked, the result, the value. First row, always: the model's
total against the export's own total, with the difference. Never tuned to close it.>

## Not represented
<contributors carrying real power with no control, each with the reason and values tried>

## Assumptions
<every input not traceable to the import, tagged, with its effect on the total>
```

---

## Rules

**Verdict first.** Total, corner and temperature on the first screen, nothing above them.

**Say what "total" measures.** Die and board totals are different quantities and can
differ by a large, non-constant margin. A board total compared against a device thermal
budget is silently wrong.

**Tag every figure with what produced it** — a measurement, or an assumption. A number
that no measurement produced and no requirement asked for is an invented number, however
reasonable it looks.

**A gap is a finding, not an omission.** A block that draws real power but exposes no
writable field belongs in the report with the reason. Silence reads as "nothing there".

**Name the unreliable numbers.** A sweep whose baseline did not return is kept and
flagged rather than dropped — and the report must say which figures it makes suspect.
Dropping it hides the problem; keeping it without saying so is worse.

**Quantise honestly.** Where a model offers only fixed steps and the design sits between
them, say which step was used and in which direction it errs.

**Report the cost.** What the measurement pass actually took, and what was measured
versus skipped. If a coarser grid was chosen to fit a budget, say what was given up —
silent truncation reads as full coverage.

**Keep the report about this design.** Do not describe PDM internals; state the figures,
their basis and the open items.

**Close on the scope of the analysis.** Behavioural equivalence, silicon measurement and
anything the export did not carry are outside what this analysis computes. Say so under
"Outside this analysis", so the numbers are read for what they are.

## Skeleton: estimate report

```markdown
# Power estimate — <part requested>

**<verdict>** — <total> W against <budget> W budget, <margin> W margin
(or: **No budget stated** — nothing here says whether this fits.)
<total> W · <static> W static / <dynamic> W dynamic · <part> · process <corner> · Tj <temp> °C
PDM <engine_version>; server <server_version>, reference built for <built_for>.
Engine requested: <version or "none asked">. <Warning here if it differs.>

One sentence: the largest contributor, and what the figure rests on.

## Device
<The four parts of the SKU, and who fixed each: base device, package, speed grade,
temperature grade.>

## Requirements this model was built to
<The table the user confirmed: id, requirement, source, block, value, status. Every row
modelled or named as a gap.>

## Where the power goes
<block breakdown, watts and % of dynamic, largest first>

## Power rails
<rail characteristics and power delivery, as the engine reports them, under the rail
consolidation used. If the part has no power design, say so here.>

## What moves it
<junction temperature and process corner first, then every defaulted input: range
measured, span in watts>

## Does the model match the requirements
<one audit row per requirement: modelled and read back, or the gap>

## Not represented
<each block or IP the device has that is not in the estimate, with its state and what it
would take to include it>

## Assumptions
<every value the user did not supply, tagged default or derived, with its effect on
the total>
```

Rules specific to the estimate:

**Verdict first, and recomputed.** OK below 80% of the stated budget, AT RISK from there to
the budget, OVER above it. No budget means NO_BUDGET and the report says so plainly rather
than implying the figure is acceptable.

**The cool-die default is named.** If junction temperature was not supplied, quote the
hot-case figure beside it.

**Files.** List the files written: `REPORT.md`, `power_data.json`, `power_model.pdm`,
`power_model.py`, `power.pwr`, `power_rail.xdc` (Versal parts; on other parts say PDM does not
export it for this part and quote its message), and `dashboard.html` when the dashboard was
requested.
