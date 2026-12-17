<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Hang or Just Slow? — Quick Start Prompts

Build the ELF files first, as described in the [README](README.md). Run these steps in order, in the
same chat, from `input/`. Replace `<host>` with the host that runs `hw_server`.

## Step 1 — Bring the board up

```
Use /hw-xsdb-debug. My ZCU102 is in JTAG boot mode and hw_server runs at
TCP:<host>:3121. Initialize the board: reset the whole system, run the PMU
firmware build/pmufw.elf and then the first-stage bootloader build/fsbl.elf
on Cortex-A53 #0, then halt that core. Before the PMU is visible, open the
JTAG security gate by writing 0x1FF to 0xFFCA0038 from the PSU target. Load
and run pmufw.elf on the PMU MicroBlaze before you run fsbl.elf on
Cortex-A53 #0. Do not load an application yet.
```

## Step 2 — One image at a time

Paste this three times, with `fw_a.elf`, `fw_b.elf` and `fw_c.elf` in place of `<image>`.

```
A user reports that build/<image> (source firmware.c in this folder) never
finishes. Load it onto Cortex-A53 #0 (the processing system is already
initialized: reset only the core, not the system), run it from its entry
point for a few seconds, then stop it and find out what it is doing. If it is
stuck, find the function (and the source line, if you can) and why it cannot
go on. If it has finished normally, say so and find the value main returned.
Leave Cortex-A53 #0 halted. Do not modify the ELF or the source.
```
