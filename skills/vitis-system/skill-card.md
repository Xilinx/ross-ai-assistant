<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis System (integration link · system package)

Compose a Vitis system in one skill — V++ link AIE + HLS components into a
fixed XSA/VMA/VSS (integration), then package the binary containers into a deployable image
(BOOT.BIN, XCLBIN, or a PetaLinux SD-card image) (system). Headless via `vitis -s` on Linux
(default; Windows `vitis.bat -s` is unverified, and linking or building an AIE project needs aietools, which
the Windows install lacks) or optionally in the Vitis IDE; compose-only by default, link/package on request.

## Tested clients and models

| Client | Models Tested | Date |
| --- | --- | --- |
| Claude Code | Claude Opus 5.5, Claude Sonnet 5.5, Claude Haiku 5.5 | 2026-11-19 |
