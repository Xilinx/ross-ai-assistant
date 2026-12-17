<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Crash Root Cause on a ZCU102

A bare-metal program on Cortex-A53 #0 of a ZCU102 stops responding after a flag is set. The
`hw-xsdb-debug` skill brings the board up over JTAG, reproduces the crash, and finds the function,
the source line and the bad address from the exception registers, without a single `printf`.

## Goal

1. **Bring up** the ZCU102 over JTAG: PMU firmware, FSBL, then `crash.elf` on Cortex-A53 #0, stopped at `main`.
2. **Reproduce** the crash: set `reload_requested` to 1 and let the program run.
3. **Root-cause** it: read the exception syndrome and the faulting PC, map the PC to a function and a
   source line, and say what kind of exception it was and which address was accessed.

## Skills Used

- **hw-xsdb-debug**: connects through the `xsdb-mcp-server`, runs the ZynqMP bring-up (FSBL on the A53;
  the PMU firmware first in JTAG boot mode), takes addresses from `nm` and `readelf`, and reads
  `ESR_EL3` and `ELR_EL3` by name before any other register. The standalone BSP runs the A53 at EL3, so
  the exception is taken there.

## Prerequisites

- A **ZCU102** in **JTAG boot mode** (all boot-mode switches ON), powered on and connected to a host
  that runs `hw_server` (`<vitis-install>/bin/hw_server`; default port 3121).
- **Vitis 2026.1 or later**, with `settings64.sh` sourced. It builds the program, the FSBL and the PMU
  firmware, and provides `xsdb` and `hw_server`.
- The **`xsdb-mcp-server`**, registered with your AI coding app. Follow
  [`skills/hw-xsdb-debug/references/setup.md`](../../../skills/hw-xsdb-debug/references/setup.md). Its
  `--xsdb-path` must point to the same Vitis install.
- The **`hw-xsdb-debug` skill** installed (invoked as `/hw-xsdb-debug`). In this repository it lives at
  [`skills/hw-xsdb-debug/`](../../../skills/hw-xsdb-debug/).

No Vivado project and no XSA are needed: the build uses the ZCU102 hardware platform that ships with Vitis.

## Starting Point

Files in `input/`:

- `crash.c`: a loop that processes a table of sensor readings (`main` -> `process` -> `calibrate` ->
  `scale`) and counts iterations. When the global `reload_requested` is non-zero, the loop calls
  `load_calibration()`, which reads from the sensor front end's calibration block at `0x1_2000_0000`.
- `build_sw.py`: a Vitis Python script that builds the platform from the `zcu102` board shortcut, builds
  `crash.c` with `-O0 -g`, and collects `crash.elf`, `fsbl.elf` and `pmufw.elf`.

## How to Run

1. **Build** (about 5 minutes). From `input/`:

   ```bash
   source <vitis-install>/settings64.sh
   vitis -s build_sw.py crash.c build
   ```

   The three ELF files are in `input/build/`. The workspace `input/build/ws/` is a build intermediate.

2. **Start `hw_server`** on the host the board is connected to, if it is not running yet.

3. **Run the request** in [`prompt.md`](prompt.md) with your agent. Replace `<host>` with the host that
   runs `hw_server`.

## Expected Behavior

The values below hold for a ZCU102 with Vitis 2026.1. Addresses come from the build above; `nm
build/crash.elf` shows yours.

The skill will:

1. Connect to `hw_server` and bring the core up: system reset,
   PMU firmware on the PMU MicroBlaze, FSBL on Cortex-A53 #0, then `crash.elf` downloaded and run to a
   breakpoint on `main` (`0xd18`).
2. Write `1` to `reload_requested` (address from `nm`) and resume. The core takes a synchronous
   exception at EL3, runs on into the BSP's `Xil_SyncErrorHandler` and stays there.
3. Read the exception registers and report:

   | Register | Value | Meaning |
   |----------|-------|---------|
   | `ESR_EL3` | `0x96000005` | EC `0x25`: data abort taken without a change of exception level; DFSC `0x05`: translation fault, level 1 |
   | `ELR_EL3` | `0xcfc` | the faulting instruction, `ldr w1, [x0]` |
   | `x0` | `0x120000000` | the address that was loaded |

4. Map `0xcfc` with the symbol table and the line table: function `load_calibration()`, `crash.c` line 50
   (`result = *p;`). It was called from `main`'s loop because `reload_requested` was set.
5. Conclude that the load goes to `0x1_2000_0000`, which the standalone BSP's translation table does not
   map, so the access faults. The fix is a valid address (or a mapping) for the calibration block.

The agent should not read the floating-point registers before `ESR_EL3`: on this core the standalone
program leaves FP access trapped, and a debugger read of them overwrites `ESR_EL3`.
