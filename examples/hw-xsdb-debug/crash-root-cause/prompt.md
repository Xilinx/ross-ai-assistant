<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Crash Root Cause on a ZCU102 — Quick Start Prompts

Build the ELF files first, as described in the [README](README.md). Run these steps in order, in the
same chat, from `input/`. Replace `<host>` with the host that runs `hw_server`.

## Step 1 — Bring the board up

```
Use /hw-xsdb-debug. My ZCU102 is in JTAG boot mode and hw_server runs at
TCP:<host>:3121. Bring the board up from the start: reset the whole system,
run the PMU firmware build/pmufw.elf and then the first-stage bootloader
build/fsbl.elf, load build/crash.elf (source: crash.c) onto Cortex-A53 #0 and
run it to the start of main. Before the PMU is visible, open the JTAG security
gate by writing 0x1FF to 0xFFCA0038 from the PSU target. Load and run
pmufw.elf on the PMU MicroBlaze before you run fsbl.elf on Cortex-A53 #0.
Leave Cortex-A53 #0 halted at main.
```

## Step 2 — Reproduce and root-cause the crash

```
The firmware stops responding after I set the global variable reload_requested
to 1. Set it to 1 and let the program run. Find out why it stopped: which
function and which source line, what kind of exception it was (the program
runs at EL3), and which address it accessed. Base the answer on the exception
registers and the registers and memory you read, and tell me what to fix.
Do not change the program.
```
