<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Measurement plan

The order a run works in. Read this once the engine is up and the baseline is captured.

Field shapes are not here — `schema/power_data.schema.json` is the only place a field's
shape is defined. Engine behaviour is not here either; that is `engine-behaviour.md`.

---

## 0. Input routing

| The user supplied | Do |
|---|---|
| an `.xpe` | import it directly; copy it to `<WS>/baseline.xpe`; once imported, write `<WS>/baseline.txt` with `write_baseline_text(prj, path)` from the helpers |
| a routed `.dcp` | not an input: ask for the Report Power export, `report_power -file <name>.txt -xpe <name>.xpe` run in Vivado, and stop |
| a `.pdmx` | import it with `new_project(<pdm_file>, pdmx_file=<path>)`; record `source.kind` `pdmx_import`; compare the imported total with the file's own if it states one. PDM 2026.1 has no `pdmx_file`: there, write the data it carries to `<WS>/baseline.xpe` with `pdmx_to_xpe(path, <WS>/baseline.xpe)` from the helpers and import that with `xpe_file`, still as `pdmx_import`. If that import fails, the file is not a Report Power export: ask for the `.xpe` and stop |
| a saved model (`power_model.pdm` or `rp_whatif.pdm`) | `open_project`, `source.kind` `pdm_reopen` |

For an `.xpe`, take `source.reported_total_w` from `xpe_reported_total(path, prj.total_power)` in
the helpers, called after the import (the sum of the export's rail powers; the model's total tells
it whether the export is written in milliwatts). For a `.pdmx` or a saved model, `baseline.txt` is written
the same way after the import or reopen.

Anything else: say what is needed and stop. A part number alone is a job for `pdm-estimate-power`.
Record `source.origin` (`xpe`, `pdmx` or `pdm`).

## 1. Bootstrap and capability signature

Scratch directory, then `pdm_start` pointed at it, then `pdm_api_reference` once, then
the helpers:

```python
import sys; sys.path.insert(0, SCRIPTS)   # SCRIPTS: this skill's scripts/ folder, absolute
from pdm_helpers import *
```

Import the export **once**. Then, before touching anything:

```python
PATH = power_read_path(prj)               # 'scalar' or 'summary' — a device property
sig  = capability_signature(prj)          # computed, never looked up
wm   = writable_map(prj)                  # what is writable, and of what type
```

The signature is the identity of this device's exposed surface. Every later decision
derives from it. Two designs with the same signature need characterising once; a design
whose signature contains something with no sweep strategy produces a stated gap, not a
guess.

Record `engine_version` from the **`pdm_start` reply** — it is not bound in the REPL.

## 2. Baseline fingerprint

```python
fp0 = fingerprint(prj, PATH)
```

The baseline is a structure, not a number. Watts alone cannot detect a block that
silently lost records, because two different models reach the same total. Record counts
alone cannot detect value drift. Both are captured; both are compared.

Choose `drift_tolerance_w` here and justify it. It cannot be zero: values are rounded on
read, so writing a captured value back is never exact.

## 3. Rank the contributors

Read the per-block breakdown and sort it. This decides where the effort goes — a block
drawing a small share of a small total is rarely worth a control, and saying so is a
better outcome than a slider nobody should move.

## 4. Find the controls

For each populated resource, take the writable fields — **excluding anything ending
`_power`**, which is a model output — and for each, decide whether it can be a control:

- Does it have at least two legal values?
- Does moving it change the total? Sweep it and look at the span.
- Can every record be written back? `snapshot()` reports the ones that cannot; those
  records are excluded from the sweep entirely.

**Imported projects expose hard blocks through block resources**, so walk
`block_names -> get_block -> get_resource`, never the IP handlers: on an import
`get_ip_handler().names` looks authoritative and is empty. Do not `create`, `delete` or
`add_record` on an imported project; change values in the records it already has.

### The five levers

Every routed-design run covers these five. Each is a control, or a `gaps[]` entry saying why
this device cannot offer it, with what you read back. The validator checks all five.

| Lever | Look for | Note |
|---|---|---|
| junction temperature | `thermal.tj` | clamp with `clamp_tj()` |
| process corner | `process.corner` | re-fetch handles after writing it |
| VCCINT level | the project's core-voltage attribute | can be read-only; read back after writing and record the lever as a gap if the value did not change. Never borrow another rail's option labels |
| clock | the frequency of the clock the largest logic record uses (`get_clock_handler()`) | sweep the top contributors' domains, not all of them. **On an import a clock's `source` can be empty**, and the engine refuses an edit unless it sets a legal one; an empty source cannot be put back, so the edit changes the model for good. Check `get_settings(name)['source']` against `get_setting_valid_values(['source'])` first. If it is not legal, do not edit: record the lever as a gap |
| activity | the writable toggle or output-enable rate fields | names differ by block; `_power` fields are outputs |

Voltage controls take the group name `Environment` in `block`, like temperature and corner.
Every other control's `block` must be the block name exactly as `breakdown[]` spells it (the
engine's own summary names, with their capitals), not the resource's name.

A field that does not move the total is **dead**. It goes to `gaps[]` with the values
tried, never to `controls[]`. A slider that does nothing teaches a reader the tool is
broken.

Project-level attributes — junction temperature, process corner, voltage — are controls
too, and are usually the largest. Clamp temperature with `clamp_tj()`; the device maximum
is advisory and PDM will return nonsense beyond it while warning only in the reply.

## 5. Measure the cost, then size the work

```python
cost = measure_cost(prj, key, field, sample_values, PATH)
ppc  = points_per_call(cost["seconds_per_point"])
```

Cost scales with model size, not with the number of axes, and varies several-fold
between designs. Measure it on **this** model. Report the number and what it implies;
if the full grid would be expensive, say so and offer a coarser one rather than
silently spending the time.

## 6. Measure which settings interact

Adding two separate deltas is valid only when the settings do not influence each other,
and whether they do is a measured property of this design — not a rule.

```python
inter = interaction(prj, setters, a, b, PATH)      # one measured point per pair
```

`W(A)` and `W(B)` are already known from the single-axis sweeps, so a pair costs **one**
point, not four. Feed the pairs to `cluster_axes(pairs, threshold_w)`.

State the threshold in the output. It is the entire justification for the grid: fold one
borderline pair in and the grid multiplies; leave a real interaction out and the combined
totals are wrong. Spot-check a few pairs afterwards and record the checks — a cluster map
asserted without them is an assumption.

Expect different answers on different designs. The same pair that interacts strongly on
one design can measure zero on another. That is the point of measuring.

## 7. Fill the grids, in resumable chunks

```python
grid = {}                                  # bound once, survives across calls
fill_grid(prj, cluster, axis_stops, setters, grid, PATH, limit=ppc)
```

Call it repeatedly until `complete` is true. Keys already present are skipped, so an
interrupted pass resumes instead of restarting, and a re-run costs nothing.

Grid stops and control stops must be the **same list**. A control position with no grid
entry is a position the reader can reach and the page cannot answer.

Write each axis only when its index changes, cheapest axis innermost. The write is the
cost; a properly nested loop is worth more than any other optimisation.

## 8. Restore and prove it

After every sweep, restore and compare against `fp0`. A sweep that did not restore
poisons every later measurement, so it is flagged `clean: false` and **kept** — dropping
it hides the problem. The report must then say which numbers it makes unreliable.

Restore is per-device. Writing captured values back works where the values are legal;
where it does not, say so rather than leaving silent drift.

## 9. Build the result

Append to `power_data` as each measurement is produced. Never re-send measured numbers as
a literal in a later call — a hand-typed number is a number that can differ from the
calculated one, and the grid alone is hundreds of entries.

## 10. Advisor, scenarios, audit

- **Advisor** — rank the levers by measured saving, and say whether acting on each needs
  a rebuild or is an operating-point change. Those are different decisions. Temperature,
  process corner and voltage are `rebuild: false`; toggle rate, clock frequency and memory
  rate are `rebuild: true`. Every `new_total_w` is a total PDM produced for a stop or grid
  cell — never arithmetic done by hand. The validator checks this and the ordering.
- **Scenarios** — a named combined point is measured as one reading, not assembled from
  separate deltas.
- **Audit** — two directions, every row typed so the renderer never guesses:
  1. **Does the model reproduce the export?** An `XPE_REPRO` row, always first, a `pair` of
     the export's own total (`source.reported_total_w`) and the model's. If the Vivado text
     report was written, cross-check it too. Report the difference whatever it is — a model
     that differs is reported, never tuned until it matches.
  2. **Does every figure trace to a recompute or a tagged assumption?** The advisor, stops,
     grid cells and scenarios are PDM reads from this run; anything else is in
     `assumptions[]` with a tag. The validator enforces the first half.
  Keep the "still the imported model" row and one `clean` row per sweep as before.

## 11. Publish and check

```
python3 scripts/render_dashboard.py <rp_whatif.json> <dashboard.html>
python3 scripts/validate_outputs.py <output-dir>
```

The run is finished when the validator exits zero — not before, and not by editing the
validator.
