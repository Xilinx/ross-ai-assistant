<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Convert a Flat RTL Project to DFX

A small flat Kintex UltraScale+ project (`xcku5p-ffvb676-2-e`) converted to a
Dynamic Function eXchange (DFX) project with the
[vivado-convert-flat-to-dfx](../../../skills/vivado-convert-flat-to-dfx/)
skill. The filter instance `u_filt` becomes the reconfigurable partition (RP).

## What the Example Shows

- The skill reads the part and top from the project file before opening it.
  It works only on a copy (`flat_rtl_dfx/`) and leaves `flat_rtl/` unchanged.
- The candidate list marks `u_dbg` as **BLOCK**, because it contains a
  `BSCANE2` configuration primitive, which must stay in static logic.
- After you confirm the one-way conversion, the skill sets `PR_FLOW` and
  creates the partition definition, the first RM and a Standard DFX
  configuration attached to `impl_1`. It does not launch any run.
- It splits `top.xdc` into a static XDC and an RM XDC. The multicycle path
  inside `u_filt` moves to the RM XDC (`SCOPED_TO_REF rp_filter`). The false
  path from `u_ctrl` into `u_filt` is a boundary constraint. The `LOC` on a
  cell inside `u_filt` is an RP-specific physical constraint.
- It writes `REPORT.md` and `constraint-migration-report.md`.

## You Need

- Vivado 2026.1 or later, with the Vivado MCP server.
- No board. Pblocks, implementation and `pr_verify` are not part of this
  skill, so the example stops before them.

## Input

- `input/src/`: `top.v` (static top), `rp_filter.v` (the RP), `ctrl_regs.v`
  (static registers), `dbg_wrap.v` (static, with `BSCANE2`).
- `input/constraints/top.xdc`: clock, I/O, an RM-internal multicycle path, a
  boundary false path and an RM-internal `LOC`.
- `input/create_project.tcl`: creates `input/flat_rtl/flat_rtl.xpr` with
  the sources imported into the project.

## How to Run

Use the requests in [prompt.md](prompt.md).

## Expected Result

| Item | Value |
|---|---|
| RP | `u_filt` (module `rp_filter`) |
| Partition definition and RM | One of each, for example `rp_filter_pd` and `rp_filter_rm1` |
| Configuration | `config_1`, `PARTITION_CELL_RMS = u_filt:rp_filter_rm1`, set on `impl_1` |
| Runs | `rp_filter_rm1_synth_1` and `rp_filter_rm1_impl_1` created, not launched |
| Constraints | Static XDC in `constrs_1`, RM XDC attached to the RM, original `top.xdc` disabled in the copy |
| Reports | `vivado_agentic_ai_reports/vivado-convert-flat-to-dfx/REPORT.md` and `constraint-migration-report.md` |

The report's next steps are RM synthesis, a pblock for `u_filt`,
implementation and `pr_verify`.
