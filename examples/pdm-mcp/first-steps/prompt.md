<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Prompts

Paste each request into the same chat, in order. Replace `<workdir>` with the absolute path of
your working directory.

## 1. Power estimate

> Create a power estimate for XCVC1902-VSVA2197-2MP-e-S with a 300 MHz clock, 50,000 LUTs and 50,000 registers at a 12.5% toggle rate on that clock. Tell me the total, static and dynamic power at a junction temperature of 25 °C and again at 85 °C, then save the project to `<workdir>/first-steps.pdm`.

## 2. Import an existing design

> Import my design from `<workdir>/vivado_timing_closed.xpe` and show me the breakdown of static vs dynamic power by block.

## 3. Find and tune high-power contributors

> Open `<workdir>/first-steps.pdm`, identify which blocks consume the most dynamic power, and tell me what I can change, including junction temperature, to lower the total power.
