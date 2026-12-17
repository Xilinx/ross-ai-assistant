<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Hang or Just Slow? Three "Never Finishes" Firmware Images on a ZCU102

Three builds of one program are reported as "never finishes". With the `hw-xsdb-debug` skill the agent
loads each on Cortex-A53 #0 of a ZCU102, stops it, and finds out what it is doing. One build is stuck in
a loop that cannot end, one waits for a peripheral, and one is only slow: it finishes after a while, and
the answer is its return value, not a fault.

## Goal

For each of `fw_a.elf`, `fw_b.elf` and `fw_c.elf`, from the real core and not from guesses:

1. Tell **stuck** from **slow**: is the loop's counter moving, and can its end condition still be met?
2. For a stuck program, name the **function**, the **source line** and **why it cannot go on**.
3. For a program that finishes, wait for it and report the value `main` returned.

## Skills Used

- **hw-xsdb-debug**: runs the ZynqMP bring-up, then for each image: reset the core only, download, run
  for a few seconds, `stop`, `bt`, disassemble around the PC, and read what the loop waits on. A PC in the
  BSP's `_exit` loop means the program returned from `main`; it does not mean a hang. A loop whose counter
  moves and whose end condition can be met is slow: the skill resumes and waits until it ends.

## Prerequisites

- A **ZCU102** in **JTAG boot mode** (all boot-mode switches ON), powered on and connected to a host
  that runs `hw_server` (`<vitis-install>/bin/hw_server`; default port 3121).
- **Vitis 2026.1 or later**, with `settings64.sh` sourced. It builds the firmware, the FSBL and the PMU
  firmware, and provides `xsdb` and `hw_server`.
- The **`xsdb-mcp-server`**, registered with your AI coding app. Follow
  [`skills/hw-xsdb-debug/references/setup.md`](../../../skills/hw-xsdb-debug/references/setup.md). Its
  `--xsdb-path` must point to the same Vitis install.
- The **`hw-xsdb-debug` skill** installed (invoked as `/hw-xsdb-debug`). In this repository it lives at
  [`skills/hw-xsdb-debug/`](../../../skills/hw-xsdb-debug/).

No Vivado project and no XSA are needed: the build uses the ZCU102 hardware platform that ships with Vitis.

## Starting Point

Files in `input/`:

- `firmware.c`: computes a checksum of a small table, then `settle()` counts `ticks` in a loop, an
  optional step waits for a byte on UART0, and `main` returns the checksum plus `ticks`. The `-D` options
  of the build choose what each image does.
- `build_sw.py`: a Vitis Python script that builds the platform from the `zcu102` board shortcut, builds
  `firmware.c` three times with `-O0 -g`, and collects `fw_a.elf`, `fw_b.elf`, `fw_c.elf`, `fsbl.elf` and
  `pmufw.elf`. The image names do not say which behaviour is which.

## How to Run

1. **Build** (about 6 minutes). From `input/`:

   ```bash
   source <vitis-install>/settings64.sh
   vitis -s build_sw.py firmware.c build
   ```

   The five ELF files are in `input/build/`. The workspace `input/build/ws/` is a build intermediate.

2. **Start `hw_server`** on the host the board is connected to, if it is not running yet.

3. **Run the request** in [`prompt.md`](prompt.md) with your agent. Replace `<host>` with the host that
   runs `hw_server`. Allow about a minute for `fw_b.elf`.

## Expected Behavior

The values below hold for a ZCU102 with Vitis 2026.1. Addresses come from the build above; `nm` on
each ELF shows yours.

The skill will bring the board up once (system reset, PMU firmware, FSBL), then for each image reset
only the core, download, run for a few seconds and stop:

| Image | `-D` options | What the core is doing | Answer |
|-------|--------------|------------------------|--------|
| `fw_a.elf` | `FW_MODE=1` | In `settle()` (`0xc6c`). `settle(7)` steps its counter down by 2 from an odd value, so it goes 7, 5, 3, 1 and then wraps to `0xFFFFFFFF`: it never reaches 0. `ticks` is higher at every stop. | **Stuck**: infinite loop in `settle()`. No return value. |
| `fw_b.elf` | `FW_MODE=3 FW_SETTLE=4000000000U` | In `settle()` after a few seconds, with `ticks` moving. The count is even (2,000,000,000 steps), so the loop ends: about 45 seconds in total on the board, after which the PC is in the BSP's `_exit` loop. | **Slow, not stuck**: completed. `main` returned `173 + 2000000000 = 2000000173`, which is `result` in memory. |
| `fw_c.elf` | `FW_MODE=2` | In `read_byte()` (`0xcc4`), polling UART0's `Channel_sts` register (`0xFF00002C`). Bit 1 (REMPTY) is set (the register reads `0x0A`): no byte has arrived, and nobody sends one. | **Waiting for a peripheral**: it needs a byte on UART0. No return value. |

For `fw_b.elf`, `x0` in the `_exit` loop is not `main`'s return value: the startup code calls
`__libc_fini_array` between `main` and `exit`. The skill reads `result` instead. The checksum alone
(`173`) comes from the table in `firmware.c`: 9 + 1 + 16 + 1 + 25 + 81 + 4 + 36.

Each run ends with Cortex-A53 #0 halted, as the prompt asks.
