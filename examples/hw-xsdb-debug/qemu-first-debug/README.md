<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# First XSDB Debug Session on a QEMU ZCU102

Debug a small bare-metal program on the QEMU model of the ZCU102 that ships with Vitis. No board
and no `hw_server` are involved. The `hw-xsdb-debug` skill connects XSDB to the model's GDB server,
loads the program, stops at `main`, reads memory and registers, takes a backtrace, and finds where a
data abort happened.

This is the place to start: it shows the XSDB flow of the skill (connect, select a core, load, set a
breakpoint by address, run, inspect) without the board bring-up that the board examples add.

## Goal

1. **Connect** XSDB to the QEMU GDB server and select Cortex-A53 core 0.
2. **Load** `demo.elf` and **stop at `main`**. Report the program counter, stack pointer and link register.
3. **Read memory**: the `table` array, the 64-bit `big`, and the first `sensors` entry.
4. **Backtrace**: stop in `scale()` and report every frame down to `_start`.
5. **Find a fault**: set `trigger_fault`, let the program run, and report where it took a data abort.

## Skills Used

- **hw-xsdb-debug**: drives XSDB through the `xsdb-mcp-server`. For a QEMU target it uses
  `gdbremote connect` (not `connect`), takes addresses from `nm` or `readelf`, and reads the exception
  registers of EL1 (the model starts at EL1, without EL3 firmware).

## Prerequisites

- **Vitis 2026.1 or later**, with `settings64.sh` sourced. It provides `xsdb`, the
  `aarch64-none-elf-gcc` compiler and the QEMU model.
- A Linux host with **glibc 2.38 or later** (for example Ubuntu 24.04). The QEMU that ships with Vitis
  2026.1 needs it; on an older host (such as RHEL 8) it does not start.
- The **`xsdb-mcp-server`**, registered with your AI coding app. Follow
  [`skills/hw-xsdb-debug/references/setup.md`](../../../skills/hw-xsdb-debug/references/setup.md). Its
  `--xsdb-path` must point to the same Vitis install.
- The **`hw-xsdb-debug` skill** installed (invoked as `/hw-xsdb-debug`). In this repository it lives at
  [`skills/hw-xsdb-debug/`](../../../skills/hw-xsdb-debug/).

## Starting Point

Files in `input/`:

- `main.c`: the program. A few globals (`table`, `big`, `sensors`, `counter`, `result`), a call chain
  `main` -> `process` -> `calibrate` -> `scale`, and a loop that runs forever. If `trigger_fault` is
  non-zero, the loop calls `do_fault()`, which loads from an address outside the A53's physical address
  range.
- `start.S`: entry point, stack, and an EL1 vector table. Every exception stops in `fault_spin` after it
  records `ESR_EL1`, `FAR_EL1` and `ELR_EL1` in the globals `fault_esr`, `fault_far` and `fault_elr`.
- `link.ld`: places the program at `0x100000`, with a 16 KB stack above it.
- `Makefile`: builds `demo.elf` with `-g -O0`.

## How to Run

1. **Build the program** (from a copy of `input/`):

   ```bash
   source <vitis-install>/settings64.sh
   cd input
   make
   ```

   `<vitis-install>` is the Vitis folder that contains `bin/xsdb`. `make` writes `demo.elf`.

2. **Start QEMU** in a second terminal, with the same environment:

   ```bash
   $XILINX_VITIS/data/emulation/qemu/comp/qemu_edf/sysroots/x86_64-amdedfsdk-linux/usr/bin/qemu-system-aarch64 \
     -M xlnx-zcu102 -m 1G -nographic -serial null -monitor none \
     -S -gdb tcp:127.0.0.1:1234
   ```

   `-S` keeps the cores halted; `-gdb` opens the GDB server on port 1234. QEMU prints nothing and keeps
   running. Stop it with `Ctrl-C` when you are done. Start it again for each new session: the cores stay
   where the debugger left them.

3. **Run the request** in [`prompt.md`](prompt.md) with your agent, in the folder that holds `demo.elf`.

## Expected Behavior

The values below come from a run with Vitis 2026.1 on Ubuntu 24.04 (QEMU 8.2). Addresses are those of
the `demo.elf` that `make` builds from the files in `input/`; `nm demo.elf` shows yours.

The skill will:

1. Run `gdbremote connect 127.0.0.1:1234` and list the target: one `GdbClient` with four
   `cortex-a53-arm-cpu apu-cpu[N]` cores. The cores may show `(Running)` even though QEMU holds them. It
   selects core 0 and syncs the state with `catch {stop}`, which gives `Stopped: (Suspended)`.
2. Load `demo.elf` and set a breakpoint on the numeric address of `main` (from `nm`), run, and report
   `Stopped: (Breakpoint)` with `pc = 0x1019d4`, `sp = 0x105c80`, `x30 = 0x100818` (the instruction after
   `bl main` in `_start`) and `cpsr = 0x400003c5` (EL1h: bits [3:2] are `01`).
3. Read the memory with addresses from the symbol table, not from `print &table`:

   | What | Address | Value |
   |------|---------|-------|
   | `table[0..3]` | `0x101b38` | `2 3 5 7` (all 16 entries are the first 16 primes) |
   | `big` | `0x101b88` | `0x0123456789ABCDEF` |
   | `sensors[0]` | `0x101b90` | `id=101 gain=3 flags=5 offset=-40 name="temp"` |

4. Set a breakpoint on `scale` (`0x101850`), run, and report this backtrace, with `x0 = 2` and `x1 = 3`
   (the arguments `v` and `g`; `locals` there still shows zeros because the function prologue has not run):

   ```
   0  0x101850 scale(): main.c, line 35
   1  0x101894 calibrate()+36: main.c, line 39
   2  0x101928 process()+116: main.c, line 46
   3  0x1019f0 main()+28: main.c, line 69
   4  0x100818 _start()+24: start.S, line 12
   ```

5. Write `1` to `trigger_fault` (`0x101bdc`), resume and stop the core. The core is parked in
   `fault_spin` (`0x101824`). `ELR_EL1 = 0x101994` is the load in `do_fault()`, `main.c` line 60
   (`result = *p;`), and `ESR_EL1 = 0x96000000`: a data abort taken without a change of exception level
   (EC `0x25`), address size fault at level 0 (DFSC `0x00`). The globals `fault_esr`, `fault_far` and `fault_elr`
   hold the same syndrome, the address the load used (`0x0000100000000000`, beyond the A53's 40-bit physical
   address range) and the ELR.

Not available on this target, and reported as such rather than guessed: `fpga -state`, `jtag targets`,
and the PS and PMU registers (for example `0xFFCA0000`), because a GDB remote exposes only the CPUs.
`FAR_EL1` is not a register name on this target either; read the global `fault_far` (`0x101bf0`) instead.

## Next

The board examples build on this one and add the board bring-up:
[`crash-root-cause`](../crash-root-cause/), [`hang-or-slow`](../hang-or-slow/) and
[`split-mode-r5`](../split-mode-r5/).
