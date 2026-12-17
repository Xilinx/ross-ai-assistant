<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# First XSDB Debug Session on a QEMU ZCU102 — Quick Start Prompts

Build `demo.elf` and start QEMU first, as described in the [README](README.md). Then run these steps
in order, in the same chat. Run them from the folder that holds `demo.elf`, `main.c` and `start.S`.

## Step 1 — Connect, load, stop at main

```
Use /hw-xsdb-debug. A QEMU ZCU102 model with a GDB server is running at
127.0.0.1:1234 and has not run any code yet. Connect XSDB to it, select
Cortex-A53 core 0, load demo.elf (source: main.c and start.S in this folder)
and run it to the start of main. Report the program counter, the stack
pointer, the link register and the exception level the core runs at.
```

## Step 2 — Read memory

```
Read these from target memory, taking the addresses from the ELF's symbol
table: the first four entries of the global array table, the 64-bit global
big in hex, and the first entry of the array sensors (id, gain, flags,
offset, name).
```

## Step 3 — Backtrace

```
Run until the function scale is entered for the first time. Report the
backtrace with every frame, and the two arguments of scale.
```

## Step 4 — Find a fault

```
Set the global trigger_fault to 1 and let the program run. Something should go
wrong. Stop the core, say where it is, and use the exception registers to tell
me which function and source line took the exception and what kind of
exception it was.
```
