<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Power estimate from a product brief

Turn the requirements document of an automotive-style edge vision box into a power estimate, and
check it against the brief's 30 W budget.

## Goal

The product is built around a Versal AI Edge Series Gen 2 device (XC2VE3558-SFVA1440-2MP-E-S). It
captures one 1080p60 camera through the image signal processor, drives a 4K video codec, runs
pre-processing in the fabric and DSP blocks, and uses four LPDDR5 controllers and PCIe. The brief
fixes the operating point: Typical process, 45 °C junction temperature, 30 W power budget.

## Prerequisites

- The PDM MCP Server 2026.12.1 and PDM 2026.1 or 2026.2, with early-access devices enabled.
- The `pdm-estimate-power` skill installed.

## Structure and input files

- `input/PRODUCT-BRIEF.md` is the requirements document, a fictional brief written for this
  example.
- `prompt.md` has the prompt to give the assistant.
- `results/` holds the files of one recorded run, without the `.pdm` model file.

## How to run

Follow [`prompt.md`](prompt.md). In an interactive session the skill asks its questions first
(confirm the device, the requirements, any budget). The recorded run was non-interactive: it used
the defaults for anything the brief leaves open and listed them in the report.

A run takes about 10 minutes.

## Expected output

The skill writes seven files to a `pdm-estimate-power/` folder: `REPORT.md`, `power_data.json`,
`dashboard.html`, `power_model.pdm`, `power_model.py`, `power.pwr` and `power_rail.xdc`. The
dashboard is made because the prompt asks for it; without that request there is no
`dashboard.html`. `results/` holds all of them except `power_model.pdm`: the examples do not
include `.pdm` files, and `power_model.py` rebuilds the same model. Open `dashboard.html` in a
browser to move the settings and see the calculated totals.

In the recorded run on PDM 2026.1:

| | Value |
|---|---|
| Total power | 19.880 W (1.568 W static, 18.312 W dynamic) |
| Verdict against 30 W | **OK**, 10.120 W of margin |
| Largest contributors | I/O (3.785 W, mostly the four LPDDR5 interfaces) and the application processor (3.573 W) |
| Worst case | at Maximum process and 100 °C the same design reads 31.52 W, over the budget |

The report labels every assumption and default, and lists what could not be modelled.

Your numbers will differ slightly. The assistant makes judgement calls where the brief is silent.
The verdict and the main contributors should agree.
