<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-jtag-boot examples

Use [`esw-jtag-boot`](../../skills/esw-jtag-boot/SKILL.md).

## Prepare a VCK190 JTAG boot command

### Prerequisites

A VCK190 and a board-matched complete boot PDI at `./boot.bin` for context. The example prepares a command offline. Replace the example server with the lab server before using the command.

### How to Run

Paste the request in [prompt.md](prompt.md#prepare-a-vck190-jtag-boot-command) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent shows the XSDB invocation, identifies the PDI and server, and explains which cable value the operator must supply.

## Review a failed Versal JTAG boot log

### Prerequisites

A saved XSDB transcript and any captured UART output for an attempted Versal JTAG boot. Save the transcript locally as `./jtag-boot.log`.

### How to Run

Paste the request in [prompt.md](prompt.md#review-a-failed-versal-jtag-boot-log) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent cites the first relevant log line, describes how far the boot progressed, and identifies the next check supported by the transcript.
