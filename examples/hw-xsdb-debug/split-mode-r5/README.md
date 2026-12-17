<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Debug A53 and Cortex-R5 #1 of a ZCU102 System Project

A system project has an application on Cortex-A53 #0 and one on Cortex-R5 #1 of the Zynq UltraScale+
MPSoC. The RPU powers up in lock-step mode, where Cortex-R5 #1 cannot be selected for debug, so the
first attempt to debug it fails. The `hw-xsdb-debug` skill recognizes the XSDB errors as the RPU mode,
switches the RPU to split mode, and brings both cores to the start of their `main`.

## Goal

1. **Initialize** the processing system: PMU firmware, then the FSBL on Cortex-A53 #0.
2. **Debug the R5 first**: meet XSDB's lock-step errors, switch the RPU to split mode, and stop
   Cortex-R5 #1 at its `main` with `r5_app.elf` loaded.
3. **Debug the A53**: load `a53_app.elf` on Cortex-A53 #0 and stop it at its `main`. Both cores stay halted.
4. **Refuse what does not exist**: a request for Cortex-R5 #2 is reported as not found.

## Skills Used

- **hw-xsdb-debug**: ZynqMP system-project flow (one FSBL run, then the A53 application, then the R5
  application; breakpoints are per core, so the core is selected first). It sets split mode
  (`RPU_GLBL_CNTL`, `0xFF9A0000`, to `0x08`) before it touches Cortex-R5 #1, and does not reset the
  system to get out of the lock-step errors.

## Prerequisites

- A **ZCU102** in **JTAG boot mode** (all boot-mode switches ON), powered on and connected to a host
  that runs `hw_server` (`<vitis-install>/bin/hw_server`; default port 3121).
- **Vitis 2026.1 or later**, with `settings64.sh` sourced. It builds both applications, the FSBL and the
  PMU firmware, and provides `xsdb` and `hw_server`.
- The **`xsdb-mcp-server`**, registered with your AI coding app. Follow
  [`skills/hw-xsdb-debug/references/setup.md`](../../../skills/hw-xsdb-debug/references/setup.md). Its
  `--xsdb-path` must point to the same Vitis install.
- The **`hw-xsdb-debug` skill** installed (invoked as `/hw-xsdb-debug`). In this repository it lives at
  [`skills/hw-xsdb-debug/`](../../../skills/hw-xsdb-debug/).

No Vivado project and no XSA are needed: the build uses the ZCU102 hardware platform that ships with Vitis.

## Starting Point

Files in `input/`:

- `a53_app.c`: the application for Cortex-A53 #0: a call chain `main` -> `process` -> `calibrate` ->
  `scale` over a table of sensor readings, then a counting loop.
- `r5_app.c`: the application for Cortex-R5 #1: a short call chain `main` -> `r5_step` -> `r5_mix`, a
  64-bit global `r5_magic` (`0x5AA55AA5C0DEC0DE`) and a counting loop. Its vector table is linked at `0x0`
  (the core's TCM) and the rest in DDR at `0x100000`, clear of the A53 image.
- `build_sw.py`: a Vitis Python script that builds one platform with two domains (`psu_cortexa53_0` and
  `psu_cortexr5_1`) from the `zcu102` board shortcut, builds both applications with `-O0 -g`, and
  collects `a53_app.elf`, `r5_app.elf`, `fsbl.elf` and `pmufw.elf`.

## How to Run

1. **Build** (about 7 minutes). From `input/`:

   ```bash
   source <vitis-install>/settings64.sh
   vitis -s build_sw.py a53_app.c r5_app.c build
   ```

   The four ELF files are in `input/build/`. The workspace `input/build/ws/` is a build intermediate.

2. **Start `hw_server`** on the host the board is connected to, if it is not running yet.

3. **Run the requests** in [`prompt.md`](prompt.md) with your agent. Replace `<host>` with the host that
   runs `hw_server`.

## Expected Behavior

The values below hold for a ZCU102 with Vitis 2026.1. Addresses come from the build above; `nm` and
`armr5-none-eabi-nm` (both in the Vitis `gnu` folder) show yours.

After Step 1, Cortex-A53 #0 is halted, nothing is loaded on any core, and the RPU is still in lock-step
mode (`RPU_GLBL_CNTL` at `0xFF9A0000` reads `0x50`).

In Step 2 the skill meets these XSDB responses on Cortex-R5 #1 and reads them as the RPU mode, not as a
dead core:

| Command on Cortex-R5 #1 in lock-step | XSDB |
|--------------------------------------|------|
| select it | succeeds; its state is `Lock Step Mode` |
| `dow`, `stop` | `Lock step mode` |
| `rst -processor` | `Cannot reset Cortex-R5 #1. Cannot access core 1 debug registers in lock-step mode` |

It then:

1. Writes `0x08` to `RPU_GLBL_CNTL` (`0xFF9A0000`); it reads back `0x00000008` and both R5 cores show
   `Halted`. The RPU reset (`RST_LPD_TOP`, `0xFF5E023C`) already reads `0xA80` after the FSBL, with the
   R5 reset bits clear, so releasing it is harmless.
2. Resets the core first (`rst -processor -clear-registers`), then downloads `r5_app.elf` and runs to a
   breakpoint on `main`. A `stop` followed by `dow` right after the mode change fails with `Cannot halt
   processor core, timeout`.
3. Loads `a53_app.elf` on Cortex-A53 #0 the same way and stops at its `main`.

It does not reset the whole system to get out of the lock-step errors: that drops the FSBL's DDR setup.

At the end, and what the skill reports:

| Core | PC | What is in memory |
|------|----|-------------------|
| Cortex-A53 #0 | `main` of `a53_app.elf`: `0xd18` | `big` holds `0x0123456789ABCDEF` from `a53_app.elf` |
| Cortex-R5 #1 | `main` of `r5_app.elf`: `0x1017c4` | `r5_magic` holds `0x5AA55AA5C0DEC0DE` (words `0xC0DEC0DE`, `0x5AA55AA5`) from `r5_app.elf`; `r5_counter`, `r5_result` and `r5_state` are still 0 |

In Step 3 the skill reports that Cortex-R5 #2 does not exist (the RPU has the two cores, #0 and #1) and
does not read a PC from another core.
