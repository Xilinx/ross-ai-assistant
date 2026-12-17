<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Build order

Read at the build step, after the requirement table is confirmed. The order is load-bearing:
each step depends on the one before it.

1. **Operating conditions.** Junction temperature and process corner first, because every later
   read is priced under them. Write the value, record the statement with `record_step()` and read back.
2. **Clocks.** Create every clock domain the table names. Frequencies are in MHz; if a value
   in the requirement table has no unit, confirm it before writing. A bare number that is read
   as kHz or GHz is accepted and prices wrongly.
3. **Hard blocks.** Memory controllers, transceivers, processors, AI engines and the like,
   whichever the device reports and the table names. These come before soft logic because
   creating one can add records of its own.
4. **NoC and interconnect**, if the device reports one.
5. **Compute blocks**, then **programmable logic** last: logic, memory, DSP. Every logic
   record references a clock using `clock_ref()` from the helpers, which returns the engine's
   own formatted string. A string you build, or a bare float, prices at about nothing.

Save a checkpoint (`prj.save(<output>/cache/before_logic.pdm)`) before step 5 so the model can
be reopened from it if needed. From then on the project's file is the checkpoint: a bare
`prj.save()` writes there, so save `power_model.pdm` by its path every time.

## Recording

Every statement that shapes the model is recorded with `record_step(code)` after it has run:
run the statement, then pass the same text. `power_model.py` is exactly that record. A statement
that raised is not recorded. A read is not a step and is not recorded.

## After every write

- Read the value back. Mutating calls return `None` whether or not they worked.
- Read the records the write could have created. After a hard block, list the resources that
  gained records; any the table does not name becomes a new `pdm_api` row.
- A failed write can leave the power scalars at `nan` until the next good write. Re-read, then
  write something known good before trusting power again.

## Before calling something a gap

A value the engine rejects, or a field that will not take it, is not yet a gap. The legal
values of a field can depend on its parent setting. For each parent value the table could
use, ask the resource again (`get_valid_values()` on the resource, with that parent set) and
keep what you tried in `values_tried[]`. A gap with one attempt behind it is a guess.

## Discovery step

Before the SKU lock, print what the engine reports for this installation, so the user can
see the surface the questions will come from: the family, the block names, the IP types and
the clock handler's setting names. Print only what was returned; name nothing from memory.
