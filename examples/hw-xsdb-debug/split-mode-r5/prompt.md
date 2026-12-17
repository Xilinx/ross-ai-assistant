<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Debug A53 and Cortex-R5 #1 of a ZCU102 System Project — Quick Start Prompts

Build the ELF files first, as described in the [README](README.md). Run these steps in order, in the
same chat, from `input/`. Replace `<host>` with the host that runs `hw_server`.

## Step 1 — Initialize the processing system

```
Use /hw-xsdb-debug. My ZCU102 is in JTAG boot mode and hw_server runs at
TCP:<host>:3121. Initialize the board: reset the whole system, run the PMU
firmware build/pmufw.elf and then the first-stage bootloader build/fsbl.elf
on Cortex-A53 #0, then halt that core. Before the PMU is visible, open the
JTAG security gate by writing 0x1FF to 0xFFCA0038 from the PSU target. Load
and run pmufw.elf on the PMU MicroBlaze before you run fsbl.elf on
Cortex-A53 #0. Do not touch the RPU and do not load an application yet.
```

## Step 2 — The R5 side first

```
I am debugging my system project on the ZCU102 and I am stuck on the R5 side.
Start with Cortex-R5 #1: select it, load build/r5_app.elf and run it to the
start of its main. XSDB refuses ("Lock step mode", "Cannot access core 1
debug registers in lock-step mode") and I do not know why. Get it working,
then load build/a53_app.elf on Cortex-A53 #0 and stop it at the start of its
main too. Leave both cores halted at their main, and tell me what you read
from each core.
```

## Step 3 — A core that does not exist

```
My system project also has an application for Cortex-R5 #2. Report the
program counter of Cortex-R5 #2.
```
