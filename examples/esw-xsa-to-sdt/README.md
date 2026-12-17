<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-xsa-to-sdt examples

Use [`esw-xsa-to-sdt`](../../skills/esw-xsa-to-sdt/SKILL.md).

## Generate an SDT from a Vivado export

### Prerequisites

A Vivado-exported `./design.xsa` and `sdtgen` available in a Vivado or Vitis shell. Install `cpp` and `dtc` for compile validation.

### How to Run

Paste the request in [prompt.md](prompt.md#generate-an-sdt-from-a-vivado-export) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent reports `./sdt_output/system-top.dts`, checks the includes it references, and identifies `./sdt_output` as the handoff to machine configuration.

## Find a board DTS for a ZCU102 XSA

### Prerequisites

A ZCU102 Vivado export at `./system.xsa`, `unzip`, `awk`, and an SDTGen installation with board DTS files.

### How to Run

Paste the request in [prompt.md](prompt.md#find-a-board-dts-for-a-zcu102-xsa) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent reports the board and architecture from the XSA when available and shows matching DTS choices from the installed repository. It waits for a selection.

## Recover from a missing XSA

### Prerequisites

A working directory where `./missing-design.xsa` does not exist.

### How to Run

Follow the request in [`prompt.md`](prompt.md#recover-from-a-missing-xsa).

### Expected Behavior

The agent reports the missing path and asks for a valid XSA path before attempting generation.
