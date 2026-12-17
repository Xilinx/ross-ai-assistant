<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# What-if analysis from a Vivado power export

Import the power report of a routed design into PDM and see what changes if you change the
operating conditions or the design, without running implementation again.

## Goal

The export was made with Report Power on a routed design implemented in Vivado 2026.1 for the
same device as the `edge-vision-power-budget` example (vectorless activity). The skill imports it,
compares the model with the export, ranks the contributors and measures how the total moves with
junction temperature, process corner, clocks and activity.

## Prerequisites

- The PDM MCP Server 2026.12.1 and PDM 2026.1 or 2026.2, with early-access devices enabled.
- The `pdm-what-if-analysis` skill installed.

## Structure and input files

- `input/vivado_timing_closed.xpe` is the Report Power export of the routed design.
- `prompt.md` has the prompt to give the assistant.
- `results/` holds the files of one recorded run, without the `.pdm` model file.

## How to run

Follow [`prompt.md`](prompt.md).

A run takes about 10 minutes. Every value is a PDM recalculation, so a design with many settings
takes longer.

## Expected output

The skill writes six files to a `pdm-what-if-analysis/` folder: `REPORT.md`,
`dashboard.html`, `rp_whatif.json`, `rp_whatif.pdm`, `baseline.xpe` and `baseline.txt`.
`results/` holds all of them except `rp_whatif.pdm`: the examples do not include `.pdm` files, and
importing `input/vivado_timing_closed.xpe` again rebuilds the model. Open `dashboard.html` in a
browser to move the settings and see the calculated totals.

In the recorded run on PDM 2026.1:

| | Value |
|---|---|
| Imported baseline | 26.064 W (7.762 W static, 18.301 W dynamic) at Typical process and 100 °C |
| Largest lever | Junction temperature: 6.87 W between 25 °C and 100 °C, all of it leakage |
| Design settings | The I/O output-enable rate and the A78 CPU load and clock lead; each moves the total by 0.9 W to 1.5 W across the range measured |
| Worst case | Maximum process at 100 °C reads 31.355 W |
| Settings measured | 9, with all 36 pairs checked for interaction |

The report also compares the model with the export. Here the imported model reads 14 % below the
sum of the export's rail powers (26.064 W against 30.432 W), mostly on the A78 CPU supply. The skill
reports such a gap and does not adjust the model to close it.

Your numbers will differ slightly between runs, and the list of settings can differ between
models.
