<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-program-flash examples

Use [`esw-program-flash`](../../skills/esw-program-flash/SKILL.md).

## Prepare a ZCU104 QSPI programming command

### Prerequisites

A ZCU104 QSPI image `./edf-qspi-zynqmp-zcu104.bin` and `./fsbl.elf` from the same build for context. The example prepares a command offline.

### How to Run

Paste the request in [prompt.md](prompt.md#prepare-a-zcu104-qspi-programming-command) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent shows the programming and verification options, identifies the image and matching FSBL, and marks unresolved hardware settings for the operator.

## Prepare a VEK280 OSPI programming command

### Prerequisites

A VEK280 OSPI image `./edf-ospi-versal-vek280.bin` and the matching `./init.pdi` for context. The example prepares a command offline.

### How to Run

Paste the request in [prompt.md](prompt.md#prepare-a-vek280-ospi-programming-command) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent identifies the image and initialization PDI, explains the OSPI programming and verification options, and marks unresolved settings for the operator.
