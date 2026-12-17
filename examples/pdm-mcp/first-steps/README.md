<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# PDM MCP: First Steps

A first session with the PDM MCP Server and no workflow skill: create a power estimate for a
device, import a Vivado power report, and find what to change to lower the total. Every figure
comes from PDM's own calculation, and the project stays loaded between the requests.

## What you need

- The PDM MCP Server 2026.12.1, connected to your AI client. See the
  [PDM MCP Server setup guide](../../../docs/getting-started/pdm-mcp.md).
- PDM 2026.1 or 2026.2.
- No Vivado and no board. The power report is the routed-design export in
  [`edge-vision-xpe-whatif/input/`](../../pdm-what-if-analysis/edge-vision-xpe-whatif/input/).

## Starting point

Copy this folder and `../../pdm-what-if-analysis/edge-vision-xpe-whatif/input/vivado_timing_closed.xpe`
to a working directory. The requests use absolute paths: PDM only accepts an absolute path for the
files it reads and writes.

## How to run

Paste the three requests in [`prompt.md`](prompt.md) into one chat, in order, replacing
`<workdir>` with the absolute path of your working directory.

## Expected behavior

1. **Estimate:** the assistant creates a project for `xcvc1902-vsva2197-2MP-e-S`, adds the clock
   and the logic, and reports the total, static and dynamic power at 25 °C and at 85 °C. It saves
   the project to `<workdir>/first-steps.pdm`.
2. **Import:** a project is created from the `.xpe` and replaces the first one in the session
   (a session holds one project at a time, which is why step 1 saves it). The assistant reports
   static and dynamic power per block, read from PDM.
3. **Tune:** the assistant reopens `first-steps.pdm`, ranks the blocks by dynamic power, tries
   the changes it proposes (including junction temperature) in PDM, and reports the total after
   each one.

The first request takes longer than the others while PDM starts. Later requests reuse the same
session.
