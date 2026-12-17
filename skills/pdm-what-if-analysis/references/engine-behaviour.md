<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PDM engine behaviour

Checks to make before a result is published, the ones that matter most first.

Behaviour differs by release, in both directions; where it does, the entry names the release.
Check `engine_version` before relying on a release-specific entry.

Two numbers say which entries apply: `engine_version` from the `pdm_start` reply is the engine
executing the calls, and `built_for` from `pdm_diag` is the release the server's embedded API
reference describes. Record both, so a reader can tell a release difference from an error in
the run.

---

## Results to verify: nothing raises, so check the answer

### A second import merges into the first

A second `new_project(xpe_file=…)` in one session does not replace the model. The new
import is merged into the project the call reports having superseded.

`project_generation` increments and the engine logs the supersede, so every signal says
the project is clean.

**On 2026.1 the total does not move at all**, which is worse rather than better. Each
re-import duplicates the clock and logic records, and the duplicates arrive with no usable
clock — so they price at zero (see the no-clock behaviour below) and the corrupted model reports
exactly the right number. On 2026.2 the total does move, by an amount that can be small or
more than double. Either way the size of the change in the total says nothing about the
size of the problem.

**The duplicates are invisible to `get_values()`**, because they share a name with the
record they duplicate and the returned dict collapses them. On 2026.1, after three imports:

```
len(record_names)   6      ['...Unassigned_Clock LUTs', '...Unassigned_Clock'] x3
len(get_values())   2
```

So the one reliable check is `len(res.record_names) != len(res.get_values())`. Neither the
total, nor `get_values()`, nor the warnings will tell you.

**The PDM MCP server handles it:** it closes the previous project before `new_project()` or
`open_project()` creates the next, so a later import starts clean on both releases. The engine itself,
run outside the server, still has the problem: there, import once per session or call
`prj.close()` first, which restores the first import's record count and total exactly.

### Scalar power attributes can be a genuine `0.0`

On some devices `prj.total_power` and its siblings return a real `0.0` float rather than
null, and the only live number is in a summary table — sometimes as a formatted *string*
(`'1.680 W'`) needing a parse. A null-guard does not catch `0.0`, so the page renders a
plausible zero.

Determine the read path once with `power_read_path()` and record it in the output.

### Writes to attributes that do not apply are accepted and ignored

A project attribute that does not apply to the part accepts any value, changes nothing,
and reports only through the MCP reply's **`warnings` array**. Out-of-range junction
temperature behaves the same way: the device maximum is advisory, and PDM will return
very large or negative power rather than refusing.

Capture `warnings` as a result channel, not as noise.

### Re-fetch handles after `reset()`, `select_part()` or a process change

`prj.reset()` invalidates every block and resource handle fetched earlier. On some releases
`select_part()` and writing `prj.process` do too. A write through an invalid handle raises

```
RuntimeError: Invoked API with an invalid python object
```

which does not mention the handle. Fetch the block and resource again after any of these
calls; it is harmless on every release. `reset()` also removes everything imported into the
project, so it is not an undo of your last write.

### Utilisation beyond the part is accepted and priced

Nothing rejects a logic record claiming more resources than the device has. The guard
exists in the utilisation summary but nothing pushes it forward; ask explicitly.

### A logic record with no clock contributes almost nothing

Utilisation without `clock_freq` prices at almost nothing, with every field reading back as written.

**Creating the clock is not enough.** The total is the same before and after
`clock_handler.create()`. It moves only when the utilisation record references the clock. `clock_freq` wants the formatted string from
`get_valid_values(field_names=["clock_freq"])`, never one you construct.

---

## Loud: raises, and the message is a finding

### The importer accepts values the write path rejects

A record can arrive from an import holding a value outside its own field's declared legal
range, for example a toggle rate above 1.0. Writing it back raises, and a rejected batch
applies none of its values, so a sweep that includes it completes, the restore raises, and
the model stays at the swept value. Call `snapshot()` before a sweep: it leaves out every
record that cannot be written back, and each goes in `gaps[]`.

### A rejected batch applies none of its values

A multi-record or multi-field write with one illegal value applies none of it: the legal part
is never applied. Read the records back after any rejection; on some releases a malformed
write can also remove records. Atomicity is a safety property, but only once unrestorable
records are excluded.

After a rejected write, read the values back. Do not read *power* until a write has succeeded;
see the next entry.

### After a rejected write, refresh power before reading it

After a rejected write, re-read the values, then make one known-good write before reading
power again: on 2026.1 the power figures can read `nan`, or a value that is not the model's,
until the next successful write. Any successful write refreshes them. Test power with
`math.isnan` as well as against a tolerance: `abs(after - before) > tol` is false when `after`
is `nan`.

### A write that raises is a finding

`get_valid_values()` is the field's declared range, not a guarantee: a value inside it can
still be rejected. A value that raises is a finding: record it in `gaps[]` with the values
tried, and do not widen or guess around it.

### Out-of-range writes name the legal range

The message carries the bounds. Read them rather than guessing again. For example:

```
Value '99999' for field 'routing_complexity' in record '...' is outside the valid range [0,...
```

---

## Structural: true, and easy to assume otherwise

### An imported project is not a fresh one

A fresh project has **empty** programmable-logic tables: logic, clock, BRAM and IO all hold
no records. An import fills them, often with more than a thousand records across twenty or
more resources.

Any capability fact gathered on an empty project says nothing about an import.

### `ip_types` lists what the device supports, not what the design instantiates

An imported design can report several IP types while most of their handlers are empty.
Code that iterates `ip_types` expecting instances finds nothing and reports no gap.

### Writability is per design, not per architecture

On a Versal import, `logic`, `bram` and `clock` fields can all be read-only while `io_config`
is writable; on an UltraScale+ import `logic_config.toggle_rate` can be writable.
Same field names, different answer. Discover it every run.

### Field types are not inferable from the name

`toggle_rate` wants a **float** on one device; `active_blocks` wants a **string** on
another; `data_rate` can be a string enum (`'Async'`) sitting among numeric fields. Read
a current value and match its type. A wrong type raises rather than corrupting, but costs
a call each time.

### Block names are not stable within an architecture

Versal AI Core exposes `aie / noc_ddrmc / pl_pcie4 / gty / cpm`; Versal Premium adds
`dcmac / hsc / ilkn / cpm5 / gtm`, and other families name these blocks differently again. The `ps` block is a different object with the same name on
UltraScale+, and some devices have no `ps` block at all.

This is why no block name may be hardcoded anywhere in this skill.

### Cost scales with model size

The time per sweep point grows with the number of records in the model: a large import can
cost several times as much per point as a small one, so the number of points that fit in one
call differs by design. Any constant written into prose is wrong for most designs.

Reads are effectively free. The **write** is the cost, and it costs per *call*, not per
record: one `set_values` covering every record costs the same as one covering a single
record.

### Some devices report no static/dynamic split at all

Where the split does not exist, every static and dynamic figure is null — not zero — and
the dashboard shows a gap. Where "total" is board-level rather than die-level, it
includes memory, regulators and board losses, and is not comparable with a device thermal
budget.

---

## Also worth knowing

- `engine_version` is a field of the **`pdm_start` reply**, not a REPL global.
- `get_valid_values()` is on **resources**, not on the project.
- `remove_records()` on a nonexistent name is a silent no-op.
- Mutating calls return `None` whether or not they worked.
- An `.xpe` can contain duplicate XML attributes, which breaks strict XML parsing. Parse
  leniently, or report the file rather than working around it silently.

---

## Exports and the power design (PDM 2026.1 and later)

- `prj.export_text(path, format='pwr', overwrite=False)` writes the sectioned power report
  (`pwr` is the only format). `prj.export_xdc(path, thermal_constraints='Junction',
  enable_rails=True, overwrite=False)` writes the constraints; the legal
  `thermal_constraints` values are in `prj.xdc_thermal_constraints`. With `enable_rails=False`
  the supply-rail lines are removed. **`export_xdc` works for Versal parts only.** On UltraScale+
  and Kria parts it raises (PDM 2026.2 and later: "The operation is not supported for
  UltraScale+."; on 2026.1 the engine logs that and the server reports that no file was produced),
  even though `xdc_thermal_constraints` still lists values there.
- **`export_python` does not exist on 2026.1**, and nothing else writes a standalone script of
  the model. Record the build instead: `record_step()` and `write_model_script()` in the
  helpers.
- `prj.save(path)` has no overwrite flag; saving to an existing path raises.
- `prj.get_power_design()` returns a power design (or `None` where the part has none).
  Its `get_summary('power_rail_characteristics')` and `get_summary('power_delivery_design')`
  return dicts keyed by rail (or rail group) name, each value a dict of columns;
  `power_rail_consolidation` and `power_rail_consolidation_modes` hold the consolidation
  setting and its legal values. Column names differ by part, so read them, never assume them.
- `new_project(<pdm_file>, part='', process='Maximum', pdmx_file='', xpe_file='')` is the one
  import call: a `.pdmx` goes in `pdmx_file`, an `.xpe` in `xpe_file`. A `.pdmx` carries the same
  design data as the `.xpe` from the same Report Power run and imports to the same model.
  `pdmx_file` is available from PDM 2026.2; on PDM 2026.1, unpack the `.pdmx` with
  `pdmx_to_xpe()` from the helpers and import the result with `xpe_file`. Compare the
  imported total with the file's own figure, if it states one, before trusting the model.

### An imported clock can have an empty `source`

Some imported clocks have an empty `source`, which is not a legal value, so editing their
frequency is refused. Before editing an imported clock, check that its source is one of
`get_setting_valid_values(['source'])`; if it is not, leave the clock unchanged and record a gap.

### `vccint_voltage` can be fixed on an import

On some imports, writing each legal-looking `vccint_voltage` value raises nothing and the
attribute reads back unchanged, with no change in total. A write that reads back unchanged is
not a control: record it as a gap with what you tried.
