<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis AI Engine Component (vitis-aie)

Create and build a Vitis AI Engine (AIE) component/graph from a
shipped example or custom sources on an AIE-capable Versal part. Headless by default: the Vitis
Python API runs through `vitis -s` on Linux from any shell, agent or CI job (Windows unverified; the AIE
build needs aietools, absent on Windows). The Vitis IDE is optional.
Create-only by default, build (x86sim / hw) on request.

## Tested clients and models

| Client | Models Tested | Date |
| --- | --- | --- |
| Claude Code | Claude Opus 5.5, Claude Sonnet 5.5, Claude Haiku 5.5 | 2026-11-19 |
