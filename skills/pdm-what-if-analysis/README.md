<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PDM What-If Analysis

Version 1.0.2, Beta. Requires the PDM MCP Server 2026.11.1 and PDM 2026.1 or 2026.2. License: MIT.

An AI skill that takes the power report of a routed Vivado design, or a saved PDM model, and
shows what changes if you change the operating conditions or the design, without running
implementation again.

## What it does

- Imports your Vivado Report Power export (`.xpe`, or `.pdmx`) into PDM, or reopens a saved PDM model.
- Checks that the imported model reproduces the numbers in your export.
- Ranks what contributes most to the power.
- Recalculates the total in PDM as it varies junction temperature, core voltage, process corner,
  clock and activity, and how the biggest levers combine.
- Publishes a dashboard and a written report. Every value is a PDM recalculation, none is
  interpolated.
- If a setting cannot be changed on your design, it is listed as an open item with the reason,
  never faked.

## What you need to provide

A Vivado Report Power export of the routed design, or a saved PDM model. In Vivado:

```
report_power -file design_power.txt -xpe design_power.xpe
```

A `.pdmx` file, written by Report Power from Vivado 2026.2, works as well. A routed checkpoint (`.dcp`)
is not read directly in this release.

## When to use it

- "I exported a `.xpe` from our implementation run: <path>. Import it into PDM and tell me where
  the power goes by block, then show me what changes if we hold the junction at 85 C, and what the
  Maximum process corner would add to the total."
- "What should we cut in this design to save the most power?"
- "Run a power what-if on my saved model <path>."

It is not meant for a new estimate from a part number or from resources and clocks you describe.
For that, use `pdm-estimate-power`.

## What you get

Everything is written to a `pdm-what-if-analysis/` folder in your current working
folder.

| File | What it is |
|---|---|
| `REPORT.md` | The written findings |
| `dashboard.html` | The interactive what-if dashboard |
| `rp_whatif.json` | All measured results in one file |
| `rp_whatif.pdm` | The PDM model, so you can open it again |
| `baseline.xpe` | A copy of the export you supplied |
| `baseline.txt` | PDM's own text report of the imported baseline |

## Install

Copy this folder into your AI client's skills folder:

- Claude Code: `~/.claude/skills/pdm-what-if-analysis/`
- GitHub Copilot in VS Code: `.github/skills/pdm-what-if-analysis/` in your working
  folder. Copilot reads skills only from there

The PDM MCP Server must be connected as well. See its `INSTALL.md`.

## Good to know

- A run starts a PDM engine and recalculates many points, so it takes several minutes.
- Qualified with PDM 2026.1 and PDM 2026.2. On another release the skill says so and carries on.
