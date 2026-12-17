<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PDM Estimate Power

Version 1.0.2, Beta. Requires the PDM MCP Server 2026.11.1 and PDM 2026.1 or 2026.2. License: MIT.

An AI skill that turns a part number or a short specification into a power and thermal
estimate in AMD Power Design Manager (PDM), and checks it against your budget.

## What it does

- Confirms the exact device (SKU) with you before anything is built.
- Lists the requirements it understood, such as clocks, logic, memory, transceivers and operating
  conditions, and asks you to confirm them before it changes the model.
- Builds the model in PDM and reports total, static and dynamic power, the supply rails and the
  junction temperature.
- Gives a clear verdict against your budget: OK, AT RISK or OVER. With no budget it says
  "No budget stated" and never implies a pass.
- Every number comes from PDM's own calculation. Every assumption and default is labelled.

## When to use it

Ask in your own words, for example:

- "Estimate power for xcvc1902-vsva2197-2MP-e-S with a 300 MHz clock, 50k LUTs and 50k registers
  at 85 C. Does it fit in 8 W?"
- "How much power will 1000 DSP slices at 500 MHz draw on an XCVM1402?"
- "Build a thermal budget for an xczu7ev: ambient 55 C, 60% LUT, 40% DSP, 200 MHz."

It is not meant for part lists or lookups, for comparing a single setting, or for analysing a
routed Vivado design. For a design you have already implemented, use
`pdm-what-if-analysis`.

## What you get

Everything is written to a `pdm-estimate-power/` folder in your current working folder, which you can
change when it asks.

| File | What it is |
|---|---|
| `REPORT.md` | The written findings. The verdict comes first |
| `power_data.json` | All results and inputs in one file |
| `power_model.pdm` | The PDM project, so you can open it again |
| `power_model.py` | A script that rebuilds the same model |
| `power.pwr` | PDM's own power report |
| `power_rail.xdc` | Supply-rail and thermal constraints for Vivado (Versal parts; PDM does not export it for UltraScale+ or Kria) |
| `dashboard.html` | An interactive dashboard, only when you ask for one |

The dashboard adds time, because PDM recalculates the model across temperature, process corner
and the biggest contributors. Say "no dashboard" for a faster run.

## Install

Copy this folder into your AI client's skills folder:

- Claude Code: `~/.claude/skills/pdm-estimate-power/`
- GitHub Copilot in VS Code: `.github/skills/pdm-estimate-power/` in your working folder. Copilot
  reads skills only from there

The PDM MCP Server must be connected as well. See its `INSTALL.md`.

## Good to know

- It asks a few questions in one or two rounds. A short reply is enough, and anything you leave
  unanswered takes its labelled default.
- If your request already states the part, resources, clocks and budget, or you say not to ask
  questions, it goes ahead with labelled defaults and lists them in the report.
- A run starts a PDM engine and takes a few minutes.
- Qualified with PDM 2026.1 and PDM 2026.2. On another release the skill says so and carries on.
