---
name: hw-xsdb-debug
description: Debug bare-metal ELFs over JTAG (xsdb-mcp-server) on Zynq-7000 (ZC702/ZC706/Zed, A9), Zynq UltraScale+ (ZCU102/ZCU104, A53 APU or R5 RPU), Versal Gen 1 (VCK190/VMK180, A72/R5) and Gen 2 (VEK385, A78AE/R52), and MicroBlaze/MicroBlaze-V (RISC-V) soft cores (KC705/AC701), incl. multi-core system projects. Use to download, break at main, step, inspect registers and memory, or bring up a core (FSBL, boot PDI, bitstream) on a board, hw_server or QEMU GDB remote; to resolve the board from the XSA; or to read a Versal or Zynq SoC register by name (SLCR, clock, CMN) with xsdb or the ChipScope MCP. Not for Linux userspace debug or PL/ILA capture.
license: MIT
compatibility: Requires the xsdb-mcp-server and Vitis (XSDB; its QEMU for a GDB-remote target), with a reachable hw_server or a QEMU GDB remote (optionally the ChipScope MCP server for register reads); validated on Zynq-7000 (ZC702, ZC706), Zynq UltraScale+ (ZCU102), Versal Gen 1 (VCK190) and Gen 2 (VEK385), and KC705 MicroBlaze and MicroBlaze-V targets.
allowed-tools: xsdb_execute xsdb_session_info xsdb_start xsdb_stop xsdb_restart_session lookup_xsdb_docs shellExecute read_file vivado_doc_search
metadata:
  stage: beta
  version: "1.2.6"
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# XSDB Bare-Metal Debug

## Setup / Installation

This skill drives the **`xsdb-mcp-server`** (MCP server; it exposes the `xsdb_*` tools). Install and register it once per machine by following [`references/setup.md`](references/setup.md): download the release for your OS, keep the binary and its `scripts/` folder together, register it in Claude Code or Cursor, then run the verify step (`connect`, `targets`; or `gdbremote connect` for a QEMU target), which also covers the common failures.
**Version pairing:** this skill expects `xsdb-mcp-server` 1.1.0 or later, validated with 1.1.0 and Vitis 2026.1 XSDB.
You also need a reachable `hw_server` attached to your board (local: bare `connect`; remote: `connect -url TCP:<host>:3121 -symbols`) or a QEMU GDB remote.

## Introduction

**Purpose.** Drive a full bare-metal debug session on AMD/Xilinx Zynq-7000, Zynq UltraScale+, Versal (Gen 1 + Gen 2), and MicroBlaze / MicroBlaze-V (RISC-V) targets through the `xsdb-mcp-server`: resolve which board to connect to from the design's XSA, connect over JTAG, bring the core up (PS init / boot PDI / bitstream), download an ELF, set breakpoints, step, and inspect registers/memory/stack — then report what the program actually did.

**Target users / when.** An LLM (or engineer) that has a bare-metal `.elf` (built with `-g`) and a board reachable through a `hw_server`, and wants to bring it up, hit `main`, and debug a crash or verify behavior.

**Problem solved.** The bring-up path is family-specific and easy to get wrong: `ps7_init` vs FSBL vs boot-PDI vs bitstream, the APU-vs-RPU target selection, the RPU lock-step → split-mode dance, and the fact that the *right board to connect to* comes from the design's XSA part — not the `launch.json` target name. Getting any of these wrong produces cryptic errors (`EDITR not ready`, `Cannot access core 1 debug registers in lock-step mode`, `PLM Error 0x326` IDCODE mismatch, a MicroBlaze that never enumerates, or `Cannot halt hart, timeout`). This skill encodes the correct, ordered procedure per family with the exact recovery for each failure.

**Expected outcome.** A processor stopped at a known breakpoint (or a diagnosed failure), with registers/stack/output read back from the real target — no fabricated results.

**Prerequisites.**
- [ ] A reachable `hw_server`: the host is attached to the board (local; bare `connect`) **or** a remote URL you provide (`connect -url TCP:<host>:3121 -symbols`).
- [ ] A bare-metal application `.elf` built with debug symbols (`-g`, ideally `-O0`).
- [ ] Zynq UltraScale+: an `fsbl.elf`. Zynq-7000: a `ps7_init.tcl`.

**Verify prerequisites** (run through `xsdb_execute`):
```tcl
connect -url TCP:<host>:3121 -symbols   ;# or bare `connect` for a locally-attached board
targets                        ;# expect the device / PS / APU / RPU target tree
```
```bash
file <app>.elf                 # expect "with debug_info, not stripped"
```

## Tools used

| Tool | Role |
|------|------|
| `xsdb_execute` | **The workhorse** — runs all XSDB Tcl (`connect`, `targets`, `dow`, `bpadd`, `con`, `rrd`, `mrd`, …) in a persistent session. |
| `lookup_xsdb_docs` | **Narrow, offline** quick reference — a built-in, curated set of XSDB command snippets (syntax, options, examples, a few common error codes) from UG1725. Use it first for exact XSDB command syntax **before** an unfamiliar operation. It only covers XSDB commands, and defers to `vivado_doc_search` for anything deeper. |
| `vivado_doc_search` | **Broad** AMD documentation database — the full UG corpus (UG1725 in full, UG1400 Vitis Embedded SW, UG1208 XSCT, plus KB articles / app notes). Use it whenever `lookup_xsdb_docs` is too shallow: decode a `PLM Error 0x…`/`EDITR`/hw_server message, confirm a register address or IDCODE, chase a known hw_server defect, or look up a device/board/BIF detail this skill's references don't cover. |
| `xsdb_session_info` / `xsdb_start` / `xsdb_stop` / `xsdb_restart_session` | Inspect / add / recover sessions (one per board for concurrent multi-board debug). |
| `shellExecute` | Host commands: `readelf`/`file` (symbols, `main` address), `find` (init files). |
| `read_file` | Read `vitis-sys.json`, config, or source. |

Everything after `connect` is Tcl passed to `xsdb_execute`. Prefer running each logical step as its own `xsdb_execute` call and checking the output before the next.

## DO's

Use this skill when the user wants to:
1. **Bring up + debug a bare-metal ELF** on Zynq/ZynqMP/Versal — "debug my app on the zcu102", "download hello.elf and break at main on the vck190", "why does my A72 app hang".
2. **Debug an RPU (Cortex-R5/R52) app**, including R5 #1 — "step my R5 firmware", "R5 #1 won't hit a breakpoint" (needs split mode on ZynqMP).
3. **Debug a Versal target via PDI** (Gen 1 VCK190 / Gen 2 VEK385) — "program the PDI and break at main", "why does my PLM boot fail" (`plm log`, IDCODE).
4. **Debug a soft MicroBlaze or MicroBlaze-V (RISC-V) core** — "my KC705 MicroBlaze won't enumerate", "hart won't halt" (bitstream + `fpga -state`; KB defects).
5. **Debug a multi-core system project** (A53 + R5 together) — "debug both cores of my system project".
6. **Resolve which board to connect to** from a design's XSA when `launch.json` looks wrong.
7. **Inspect state on a stopped core** — registers, backtrace, memory, program output, return value.

**Best practices**
- **Resolve the board from the XSA part first** (app → platform → XSA → part), never from `launch.json` — a mismatch is a red flag.
- **Connect first, verify `targets`** before anything else — an empty/short target tree means the core is not brought up yet.
- **Connect to a remote hw_server with `-symbols`** (`connect -url TCP:<host>:<port> -symbols`). Without it the remote server cannot read your ELF, so `memmap -file` gives no symbols and `bt` prints bare addresses.
- **Bring up per family** (see the decision point): Zynq-7000 → `ps7_init`; ZynqMP → `fsbl.elf`; Versal → `device program <pdi>`; MicroBlaze → `fpga -file` then verify `fpga -state`. The wrong init leaves the app core missing or unusable (Step 3 *On failure*).
- **Trust evidence, not the absence of an error** — confirm `state` shows *Stopped: (Breakpoint)* and `rrd pc` matches; do not assume.
- **Get `main`'s address from `readelf`** and use `bpadd -addr <addr>` (a bare `&main` often fails).
- **Take every global's address from the ELF symbol table** (`nm` / `readelf -s`), not from `print &var`. XSDB prints a pointer as its bytes, **low byte first, in decimal**: `&buffer : 40 20 16 0 0 0 0 0` is 0x00101428 (40 = 0x28, 20 = 0x14, 16 = 0x10), not 0x162040. Misreading it gives a valid-looking wrong address; a write there "succeeds" and reads back fine — at the wrong place. If an address you derived disagrees with `nm`, `nm` is right.
- **Report a call stack as `bt` prints it: every frame, innermost to outermost, through the entry frame** (A53/A72/A78AE standalone: `.jmptomain` in `_startup`; A9 and MicroBlaze-V: `_start`; MicroBlaze: `_crtinit`, `_start1`). Do not stop at `main`; the same holds for any list the user asks for (registers, targets, memory words): give all of it, in the order XSDB printed it.
- **Report what the target cannot do as unsupported, not as a value.** When a command says the feature is not there (`fpga -state` → "No supported FPGA device found", no PMC target, no JTAG chain behind a GDB remote, a register or symbol that does not exist), say so and stop; do not infer a value (e.g. `done=0`) from the absence.
- **Name AArch64 registers as the target does.** Over a hw_server the 64-bit cores (A53, A72, A78AE) name their general registers `r0`..`r30` (`rrd r5`, `rwr r5 0x55aa`; `x5` fails with "no register match"); `sp`, `pc` and `cpsr` keep their names. Plain `rrd` lists the names. On a QEMU GDB remote they are `x0`..`x30`.
- **After an exception, read the exception registers first, by name, before any other register.** A53/A72/A78AE over a hw_server: `rrd sys 5 esr_el3`, `rrd sys 4 elr_el3`, `rrd sys 6 far_el3` (the `_el1`/`_el2` ones for a program running at that level); Cortex-A9: `rrd cp15 5 dfsr`, `rrd cp15 6 dfar`. Do not read FP/SIMD registers before them: on the A53/A72 a standalone program leaves FP trapped (`CPTR_EL3.TFP` = 1), so the debugger's FP access traps to EL3 and overwrites ESR_EL3 with `0x1fe00000` (EC 0x07). `rrd vfp` and the `rrd sys 4` (`fpcr`, `fpsr`) and `rrd sys 5` (`fpexc32_el2`) group dumps do this; plain `rrd`, `rrd sys` (the group list), `bt` and the other `sys` groups do not. An ESR_EL3 of `0x1fe00000` after a data abort was overwritten by the debugger: trigger the fault again and read ESR first (`references/troubleshooting.md`, Issue 18).
- **MicroBlaze exceptions:** stop at the entry of `_hw_exception_handler` and read `rrd esr` (cause in the low 5 bits; 4 = data bus error), `rrd ear` (the faulting data address) and `rrd r17` (return address; for a faulting load the instruction is at r17 − 4, confirm with `dis`). ESR holds the cause only while the handler runs (it reads differently after it returns); BTR is for exceptions in a branch delay slot, not the faulting PC. The standalone BSP leaves `MSR[EE]` clear, so hardware exceptions stay masked unless the app sets it.
- **MicroBlaze-V registers and exceptions:** GPRs by ABI name only (`a0`, `t0`, `s0`, `sp`, `ra`; `x10` or `fp` → "no register match"); CSRs through the `csr` group (`rrd csr mcause`, `rrd csr mepc`; a bare `rrd mcause` fails). An exception does not halt the hart (the BSP's `_trap_handler` returns to the faulting load, which faults again), so `stop` before reading state. `mtval` is overwritten at every halt (halt PC + 0x10): take the faulting instruction from `mepc` and its address from the disassembly at `mepc`. An address outside the core's AXI window does not fault (Issue 20).
- **Hang ("it never finishes"):** `stop`, `bt`, `dis` around the PC to find the loop, then read what it waits on (the polled peripheral status register or flag variable) and report that as the cause. A program that returned from `main` is not stuck: a PC in the BSP's `_exit` loop means it finished. Report it as completed with `main`'s return value, with no stuck function (answer: none) and no fault, rather than inventing one. A loop whose counter moves between two stops and whose end condition can still be met is slow, not stuck: resume and wait until it ends (estimate the time from the rate) before you answer.
- **Let XSDB convert numbers.** Take a decimal value from `mrd -value`, `print` or `expr 0x773594AD` (2000000173), not from converting hex by hand; large values are easy to get wrong.
- **XSDB syntax:** `dis` takes positional arguments, `dis <addr> [count]` (`dis pc 2`); there is no `-addr`/`-count`/`-start` option. `rrd` reads one register per call (`rrd a0`, then `rrd a1`): `rrd a0 a1` fails with "no register match: a1", which is not a register-name problem.
- **Size your waits** to the app (~2 s hello-world, 10-15 s peripheral tests) — see `references/troubleshooting.md`.

## DON'Ts

Do **not** use this skill for:
1. **Linux userspace / application debug** — this is bare-metal over JTAG. **Instead:** gdb/gdbserver on the target.
2. **PL logic debug / ILA capture** — probing PL nets or capturing waveforms is out of scope. **Instead:** `hw-ila-debug`. (Programming a bitstream to enumerate a soft **MicroBlaze / MicroBlaze-V** core, or a boot **PDI** on Versal, *is* part of this skill — Steps 3d–3f.)
3. **Building software (HLS/AIE/app)** — this debugs an *existing* ELF; it does not build one. **Instead:** `vitis-embedded` to build the ELF/FSBL first.

**Common mistakes**
- Connecting to the board from the `launch.json` target name instead of the **XSA part** → wrong silicon (Issue 13). Resolve app → platform → XSA → part first.
- Using `psu_init.tcl` on ZynqMP: on ZCU102, `psu_init` + `rst -processor` + `dow` reaches `main`; skipping `rst -processor` gives "APU L2 cache is held in reset". The **FSBL** (Step 3b) is the recommended ZynqMP path; after a `psu_init` bring-up, `EDITR not ready` means use the FSBL (Issue 1).
- Using Cortex-R5 #1 in **lock-step mode** (the default after the FSBL): its state is `Lock Step Mode`, `dow`/`stop` fail with "Lock step mode", `rst -processor` with "Cannot reset Cortex-R5 #1. Cannot access core 1 debug registers in lock-step mode". That is the RPU mode, not a dead core: set **split mode** (`mwr 0xFF9A0000 0x08`), then `rst -processor -clear-registers` on the R5 before `dow` (Step 3c).
- Looking for the soft MicroBlaze without confirming **`fpga -state`** after `fpga -file` → the core is missing (Issue 14). A clean `fpga -file` means the bitstream loaded; `fpga -state` must still read "FPGA is configured" (DONE). Before your own `fpga -file`, "FPGA is configured" can be a previous user's bitstream (Issue 22).
- Reading a register at an address from another generation's register map (Gen 1 AM012 on a Gen 2 part, ZynqMP UG1087 on Versal) → a wrong word, or a bus error. Look it up in the part's own register reference first (Step 6).
- Resetting the whole system or programming the device on your own to get a core to `main`, when the request did not ask for it (see *Approval before a system reset or programming the device*).
- Breakpoint on the `&main` symbol → "Undefined identifier main". Use the numeric address from `readelf` (`mb-nm`/`riscv64-unknown-elf-nm` for soft cores).

**Limitations**
- Scope is **bare-metal / standalone** on Zynq-7000, Zynq UltraScale+, Versal (Gen 1 + Gen 2), and MicroBlaze / MicroBlaze-V — not Linux userspace and not PL/ILA capture.
- Needs a reachable `hw_server`, or a QEMU GDB remote (`gdbremote connect`, see below). On QEMU there is no JTAG chain, PL/FPGA, PMC or hw_server feature: those are unsupported there.
- Programming a **bitstream** (MicroBlaze) or **boot PDI** (Versal) to bring up the core is in scope; general PL logic bring-up / ILA is not.

## Mandatory workflow

**Execution mode:** interactive, agent-driven; each step is one (or a few) `xsdb_execute` calls. Stop and report on any step whose success criterion is not met.

### ⚠️ Resolve the board from the XSA part — NEVER from launch.json (do this FIRST)

The board to connect to is set by the design's **actual target part (platform XSA)**, **not** by `targetConnectionId`/`name` in `_ide/launch.json` and **not** by a component/platform name — those are frequently stale or misleading. Resolve **app → platform → XSA → part**, then map the part to the board. A mismatch between the XSA part and the launch.json name is a **red flag — trust the XSA.** Skipping this boots the wrong silicon (e.g. a platform named `riscv` targeting `zc702` that was really a KC705 MicroBlaze). Exact resolution commands + the part→board table: [`references/board-catalog.md`](references/board-catalog.md) (see also Issue 13).

### No board: a QEMU target over GDB remote
When the target is a QEMU model with a GDB server (e.g. `-M xlnx-zcu102 -gdb tcp::<port>`), skip the XSA/board and bring-up steps (there is no hw_server, PS init, PDI or bitstream):
1. `gdbremote connect <host>:<port>` — **never `connect -url TCP:<host>:<port>`** to a GDB port: that is the hw_server protocol, and XSDB waits on it until the session times out. `targets` → the CPUs (`cortex-a53-arm-cpu apu-cpu[0..3]`). Select with `targets <id>`. If the connection is refused, wait ~10 s and retry: XSDB's helper holds the previous client's connection until its idle timeout.
2. QEMU halts the CPUs when a client connects, but XSDB may first show them *Running*: `catch {stop}` once before reading state.
3. A program another session loaded has no symbols in your XSDB: `memmap -file <app>.elf` (do **not** `dow` it again unless asked — that reloads and resets the program's data). Take data addresses from `nm`/`readelf -s` anyway (Best practices above).
4. Do not `rst`, `dow`, or run the core unless the request needs it; the state you were given (memory, registers, PC) is what you are asked about.
5. Read and write memory with `mrd`/`mwr` (`-size b|h|w`, `-value` for a Tcl list), registers with `rrd`/`rwr` (on a QEMU GDB remote the AArch64 GPRs are `x0`..`x30`, plus `sp`, `pc`, `cpsr`, system registers by name; over a hw_server they are `r0`..`r30`, see Best practices). Read back every write.
6. To leave the core halted, end with it stopped; closing the session leaves a QEMU CPU halted where it was.
Details and quirks: [`references/qemu-target.md`](references/qemu-target.md).

### Approval before a system reset or programming the device
**Ask the user before any system-wide destructive operation:** `rst -system` / `rst -srst`, `device program`, `fpga -file`, or anything else that power-cycles or reprograms the device. It takes the board away from every other user of it. Core-level `rst -processor` on the core the user asked you to debug is not covered.
- **Ask once** ("Reset the system and program `<file>`? (yes/no)") and proceed after a yes, **unless the request already authorizes it**: it asks you to bring the board up, reset it, program it, or reload from scratch.
- **If the request says nobody can answer questions, do not proceed:** reset and program nothing, stop, and report that approval is needed and for which operation (in the answer format the request asks for).
- **After a system reset or a program, tell the user that state other tools hold on the same board is no longer valid** (an open ChipScope session, an armed ILA, another debugger's halted core) and must be re-checked. XSDB gives those tools no error.

### Board-family decision point

```
Identify the family from the XSA part / target tree, then pick the bring-up path:
  Zynq-7000 (ZC702/ZC706/Zed, Cortex-A9)        -> Step 3a: ps7_init.tcl
  Zynq UltraScale+ APU (ZCU10x, Cortex-A53)     -> Step 3b: run fsbl.elf
  Zynq UltraScale+ RPU (Cortex-R5)              -> Step 3c: fsbl.elf -> split mode -> release reset
  Versal Gen 1 / Gen 2 (VCK190/VEK385)          -> Step 3d: device program <boot.pdi>
  MicroBlaze (soft core in PL — KC705/AC701)    -> Step 3e: fpga -file <bit> -> verify `fpga -state`
  MicroBlaze-V (RISC-V soft core)               -> Step 3f: fpga -file -> disconnect/connect to enumerate Hart
```
Board / core / target-filter / target-tree details + part→board map: `references/board-catalog.md`. Full bring-up sequences: `references/initialization.md`.

### Step 1 — Connect
**Do:** `connect` (local) or `connect -url TCP:<host>:3121 -symbols` (remote), then `targets`.
**Success:** `targets` lists the device / PS tree.
**On failure:** connection refused / no targets → verify the hw_server host:port and that it is running; `disconnect` then reconnect (`references/troubleshooting.md`, Issue 5).

### Step 2 — Select the app core
**Do:** filter to the boot/app core — Zynq-7000 `targets -set -filter {name =~ "*A9*#0*"}`; ZynqMP `targets -set -filter {name =~ "*Cortex-A53 #0*"}`.
**Success:** the target is selected (subsequent `rrd`/`state` address it).
**On failure:** "no targets found with …" → wrong filter for the family (`references/board-catalog.md`, Issue 2), or the PS is not initialized yet (only PS TAP/PMU/PL visible → do Step 3, Issue 6).

### Step 3 — Bring up the core (per family)
`rst -system`, `device program` and `fpga -file` below need the user's approval first (*Approval before a system reset or programming the device*).
**Do (3a Zynq-7000):** `rst -system` → `source ps7_init.tcl; ps7_init; ps7_post_config` → `rst -processor`.
**Do (3b ZynqMP APU):** `rst -processor -clear-registers` → `dow fsbl.elf` → `con; after 5000; stop` → `rst -processor -clear-registers`.
**Do (3c ZynqMP RPU):** do 3b first, then select the PS (`targets -set -filter {name =~ "PSU"}`) and `mwr 0xFF9A0000 0x08` (split; an `mwr` with no target selected fails with "Invalid target") → select `*Cortex-R5 #N*` → `rst -processor -clear-registers` → `dow` → breakpoint at `main` → `con`. A `stop` or `dow` before that reset gives "Cannot halt processor core, timeout". After the FSBL, `0xFF5E023C` already reads `0xA80` (R5 resets clear); see `references/rpu-registers.md`. Full R5 #1 split-mode sequence: `references/initialization.md#zynqmp-cortex-r5-1-in-split-mode`.
**Do (3d Versal Gen 1/Gen 2):** select the device (`*Versal*`) → `rst -system` → `device program <boot.pdi>` (PLM inits PMC/PS/DDR/NoC; ~10-60 s) → select the app core (`*Cortex-A72 #0*` on Gen 1, `*Cortex-A78AE #0.0*` on Gen 2, or `*Cortex-R5 #0*` (Gen 1) / `*Cortex-R52 #0.0*` (Gen 2) for the RPU) → `rst -processor` (powers up FPD / releases isolation). No FSBL/ps7_init. Use `rst -system` only before the full boot PDI; on an already booted device, load an authorized second-stage PL or DFX partial PDI with just `device program <pdi>` from the device target, since a system reset clears the boot image and the halted app.
**Do (3e MicroBlaze, soft PL core):** select the FPGA device → `fpga -file <design>.bit` → **verify `fpga -state` = "FPGA is configured"** → `after 2000; targets` (MDM + `MicroBlaze #0` now enumerate) → select `*MicroBlaze #0*`. Symbols via `mb-nm`/`mb-readelf`.
**Do (3f MicroBlaze-V, RISC-V):** as 3e, but the RISC-V debug hub often needs a JTAG re-scan — `disconnect` then `connect` again to bring up `RISC-V at USER2` → `Hart #0`. Right after any `connect` the hart may not be listed yet: retry `targets` for a few seconds before deciding it is missing. Filter `{name =~ "*Hart*#0"}`; symbols via `riscv64-unknown-elf-nm`.
**Success:** re-run `targets` — the family's app core now appears and selects cleanly.
**On failure:** `EDITR not ready` → wrong init (use FSBL on ZynqMP, Issue 1); RPU errors → `references/rpu-registers.md` (Issues 9-10); Versal `PLM Error 0x326` → IDCODE/part mismatch (Issue 12); VEK385 PLM error 0x2101 → PDI for the other board revision (Issue 19); MicroBlaze target missing → `fpga -state` not configured (Issue 14) or held-in-reset/DDR calibration (Issue 15); MicroBlaze-V `Cannot halt hart, timeout` → a known hw_server defect (Issue 17). Copy-paste-ready sequences: `references/initialization.md`.

### Step 4 — Download the ELF + find `main`
**Do:** `dow <app>.elf`; get the address with `readelf -s <app>.elf | grep -w main` (via `shellExecute`). If another ELF's symbols were loaded with `memmap -file`, `memmap -clear -file <old>.elf` first (Issue 21).
**Success:** download reports OK and you have a numeric `main` address.
**On failure:** no debug info (`print <var>` gives `N/A`, `locals` is empty, a source-line breakpoint stays pending with "No debug information") → on a remote connect, reconnect with `-symbols`; otherwise the ELF was not built with `-g`: report it and ask for a `-g` build (Issue 4).

### Step 5 — Breakpoint & run to `main`
**Do:** `bpremove -all`; `bpadd -addr <main_addr>`; `con`; size `after` to the app; `stop` if needed.
**Success:** `state` = *Stopped: (Breakpoint)* and `rrd pc` == the breakpoint address.
**On failure:** `&main` rejected → use the numeric address (Issue 3); never runs / idles → adjust the wait or check the idle loop (`b +0` on A64, `b -8` on A32), `references/troubleshooting.md`.

### Step 6 — Inspect & read output
**Do:** `bt` (stack), `rrd` / `rrd pc` / `rrd sp` (registers — R5 is 32-bit, use `lr` / `r11`), `mrd <addr> <n>` (memory; decode strings little-endian), `rrd r0` (the return value only at `main`'s return; in the BSP's `_exit` loop the A53 r0 reads 1 whatever `main` returned, because `__libc_fini_array` runs in between: break on `main`'s `ret` or read the result variable).
**Success:** you can report concrete register / stack / memory values and program output.

#### Reading a device register you know by name
Before reading a SoC or peripheral register (SLCR, clock, CMN, controller registers), look up its **absolute address and bit fields**. Never take them from memory, a grep of other install files, or another family's map, and never read a guessed address: a read of an address the part does not decode can leave the JTAG chain unusable for the rest of the session.
1. Work out the generation from the part: `xc2v…` = Versal Gen 2; `xcvc`/`xcve`/`xcvm`/`xcvp`/`xcvh` = Versal Gen 1; `xczu` = Zynq UltraScale+; `xc7z` = Zynq-7000.
2. On Versal, run the lookup first. It reads the register file of the installed Vivado's own PS configuration flow for that part, and prints the absolute address, the exact `mrd` command and the fields:

```bash
python3 scripts/reglookup.py --part <part> find <REGISTER_NAME>        # glob or substring also works
python3 scripts/reglookup.py --part <part> decode <REGISTER_NAME> <value as mrd printed it>
```

   It covers the registers the PS flow configures, not every block. When it says the register or the part is not in the file, search for the register name with `vivado_doc_search` and that generation's register reference:

| Generation | Register reference |
|---|---|
| Versal Gen 2 | AM028 (Gen 2 Register Reference), AM052 (Gen 2 PSC Register Reference) |
| Versal Gen 1 | AM012 (Versal Adaptive SoC Register Reference) |
| Zynq UltraScale+ | UG1087 (Register Reference) |
| Zynq-7000 | UG585 (Technical Reference Manual, Appendix B) |

3. For a document hit, use only one whose **title names your generation**, and copy the whole absolute address (Gen 2 addresses have 10 hex digits, e.g. `0x00F1A20320`); a register address is 4-byte aligned, so it ends in 0, 4, 8 or C. The same register name often exists in another generation's reference at the same offset but a **different base**, and a hit's `family` tags may not say which generation it is.
4. Select the device-level target first — the one named after the device, e.g. `targets -set -filter {name =~ "Versal*"}` — then read the absolute address with `mrd -force <addr> <words>` (a 64-bit register is 2 words), decode the fields the document lists, and name the document and register page in your report. A register read needs no halted core: never `stop` a running processor to read one. If a read fails with `Invalid context`, change the target, not the core's state. If a read gets no reply, or `targets` afterwards lists only `whole scan chain`, the board's debug connection is gone: do not reconnect in a loop or reset anything. Report what you read before it, and that the connection was lost.
   With the ChipScope MCP instead of xsdb, read the same absolute address with its memory read tool; steps 1-3 and 5 still apply.
5. Report a value exactly as `mrd` printed it: one word as `0x` and its 8 hex digits. For a 64-bit register, `mrd` prints the low word (at `<addr>`) first and the high word (at `<addr>+4`) second, so the value is `0x<high><low>`.

### Step 7 — Report & clean up
**Do:** summarize the state (stopped-at / crash / output) from real evidence. If the user wants the core **left stopped** for further inspection, KEEP the persistent session connected and do not resume or reset it. A halted ARM core or MicroBlaze-V hart stays halted after `disconnect`; a halted classic MicroBlaze runs again once the last hw_server client disconnects (Issue 16). Otherwise `disconnect` to close cleanly.
**Success:** an honest summary; the session left connected if the core must stay halted, else cleanly closed.
**Never** fabricate output, addresses, or a "pass" you did not observe.

### Decision tree
```
connect -> targets --(empty/short)--> init PS (Step 3) --> targets
   | (tree ok)                                              |
select app core (Step 2) <-------------------------------- +
   v
dow ELF + readelf main (Step 4) -> bpadd + con (Step 5)
   |- Stopped: (Breakpoint) -> inspect (Step 6) -> report (Step 7; disconnect only if not leaving the core stopped)
   \- error/idle -> matching entry in references/troubleshooting.md -> retry once -> report
```

## Examples

### Example 1 — A53 hello-world on ZCU102
> "Download hello.elf to my zcu102 at <host>:3121 and break at main."
1. `connect -url TCP:<host>:3121 -symbols`; `targets` → PS TAP, PMU, PL and PSU with the RPU/APU cores listed in reset (`APU Reset`, `RPU Reset`).
2. Init (3b): select A53 #0 → `rst -processor -clear-registers` → `dow fsbl.elf` → `con; after 5000; stop` → `rst -processor -clear-registers`. `targets` now shows Cortex-A53 #0-3.
3. `rst -processor`; `dow hello.elf`; `readelf -s hello.elf | grep -w main` → `186: 0000000000000c54    52 FUNC    GLOBAL DEFAULT    1 main` (columns `Num: Value Size Type Bind Vis Ndx Name`; the address is `0xc54`).
4. `bpadd -addr 0xc54`; `con; after 2000` → `state` = *Stopped: (Breakpoint)*, `rrd pc` = `pc: 0000000000000c54`.
5. Report "stopped at main (0xc54)"; `disconnect`.

### Example 2 — Cortex-R5 #1 (split mode) on ZCU102
> "My R5 #1 firmware won't hit a breakpoint."
1. Connect; initialize the PS via FSBL on A53 #0 (Step 3b). `targets` shows `Cortex-R5 #1 (Lock Step Mode)` — this is why #1 was inaccessible.
2. Split mode as in Step 3c (`mwr 0xFF9A0000 0x08`; full sequence in `references/initialization.md#zynqmp-cortex-r5-1-in-split-mode`); `mrd 0xFF9A0000 1` shows `0x08`.
3. `targets -set -filter {name =~ "*Cortex-R5 #1*"}`; `rst -processor -clear-registers`; `dow r5_app.elf`; `bpadd -addr <main>`; `con` → *Stopped: (Breakpoint)*.
4. Full register detail: `references/rpu-registers.md`.

### Example 3 — Versal A72 on VCK190 (boot PDI)
> "Program the vck190 PDI and break at main on the A72."
1. Resolve the board from the XSA part (`xcvc1902` → vck190); `connect -url TCP:<host>:3121 -symbols`; `targets` → `Versal xcvc1902` tree.
2. (Approval first, unless the request asks for it.) `rst -system`; `device program <board>.pdi` (~10–60 s; PLM inits PMC/PS/DDR/NoC).
3. `targets -set -filter {name =~ "*Cortex-A72 #0*"}`; `rst -processor` (powers up FPD / releases isolation).
4. `dow app.elf`; `bpadd -addr <main>`; `con; after 3000` → *Stopped: (Breakpoint)*. On `PLM Error 0x326` → IDCODE/part mismatch (Issue 12; `plm log`, `mrd -force 0xF11A0000 1`).

### Example 4 — MicroBlaze on KC705 (soft core, bitstream)
> "My KC705 MicroBlaze app won't start."
1. Resolve from the XSA (`xc7k325t` / `kc705*` → kc705, soft MicroBlaze in PL); `connect`.
2. (Approval first, unless the request asks for it.) Select the FPGA device; `fpga -file design.bit`; **`fpga -state` must report "FPGA is configured"**; `after 2000; targets` → MDM + `MicroBlaze #0` enumerate.
3. `dow app.elf`; `bpadd -addr <main>` (from `mb-nm app.elf | grep -w main`); `con`. If `MicroBlaze #0 (Reset)` never clears → app linked to DDR + MIG not calibrating (Issue 15).

## Error handling (top cases; full set in references/troubleshooting.md)

| Symptom | Root cause | Action |
|---|---|---|
| Expected core never appears after connecting to the launch.json board | connected from `launch.json`, not the XSA part | Resolve the board from the XSA part and reconnect (Issue 13, `references/board-catalog.md`). |
| `EDITR not ready` / `APU L2 cache is held in reset` (ZCU102) | incomplete APU init (e.g. `psu_init.tcl` without `rst -processor`) | Initialize via `fsbl.elf` (Step 3b, Issue 1). |
| `no targets found with "…"` | wrong target filter for the family | Use the right filter (`references/board-catalog.md`). |
| Only PS TAP / PMU / PL visible, no cores under PSU | the PS is not in JTAG boot mode or not powered | Check the boot-mode switches (JTAG), `rst -system`, then re-`targets`. |
| `Lock step mode` / `Cannot access core 1 debug registers in lock-step mode` | RPU in lock-step (the default) | `mwr 0xFF9A0000 0x08`, then `rst -processor -clear-registers` on the R5 (Step 3c, `references/rpu-registers.md`). |
| Versal `PLM Error 0x326` | PDI built for a different part (IDCODE mismatch) | Match board silicon to the PDI part, or rebuild the PDI (Issue 12). |
| `MicroBlaze #0` missing after `fpga -file` | core not enumerated yet, or the bitstream did not load | Confirm `fpga -state` = configured, wait, re-run `targets` (Issue 14). |
| MicroBlaze stuck `(Reset)`, `dow` fails | app in DDR, MIG calibration never completes | Rebuild MIG/bitstream or link to local BRAM; test 2 boards to confirm design vs board (Issue 15). |
| `Cannot halt hart, timeout` (MicroBlaze-V) | known hw_server defect | Use a released hw_server (fixed 2025.1); not a board/design issue (Issue 17). |
| Command times out on a long scan | DDR / memory test | Loop `con`/`after`/`stop` with status checks (`references/troubleshooting.md`). |

## Integration
- **Upstream:** `vitis-embedded` (builds the `.elf`) and the platform / FSBL producers.
- **Downstream / related:** `hw-ila-debug` for PL-side ILA capture — complementary (PS debug here, PL debug there).

## References
Loaded on demand — keep this SKILL.md as the driver and open a reference when a step points to it:
- [`references/board-catalog.md`](references/board-catalog.md) — all families (Zynq-7000, ZynqMP, Versal Gen 1/Gen 2, MicroBlaze, MicroBlaze-V), cores, target filters, target trees, **XSA→part→board resolution + part→board map**, finding `main`/symbols, quick-reference card.
- [`references/initialization.md`](references/initialization.md) — copy-paste bring-up per family (ps7_init / FSBL / RPU split-mode / Versal PDI / MicroBlaze `fpga` / MicroBlaze-V) + method comparison.
- [`references/troubleshooting.md`](references/troubleshooting.md) — Issues 1-22 (incl. IDCODE `0x326`, wrong-board, MicroBlaze enumeration / held-in-reset, MicroBlaze-V halt, ESR overwritten by an FP read, VEK385 board revision, MicroBlaze-V address aliasing, stale `memmap` symbols, stale `fpga -state`) + AMD KB table, operational tips; contents list at the top.
- [`references/rpu-registers.md`](references/rpu-registers.md) — RPU registers, split mode, TCM, R5-vs-A53 (ZynqMP + Versal R5/R52 notes).
- [`references/system-projects.md`](references/system-projects.md) — multi-core A53 + R5.
- [`references/setup.md`](references/setup.md) — install and register the `xsdb-mcp-server` (Claude Code, Cursor), version pairing, verify step with expected output, setup failures.
- [`references/qemu-target.md`](references/qemu-target.md) — QEMU over `gdbremote`: connect, symbols, wrong `print &var` addresses, what is unsupported.

## Metadata
**Trigger phrases:** "debug my bare-metal app", "break at main on zcu102", "step my R5 firmware", "R5 #1 won't hit a breakpoint", "EDITR not ready", "program the vck190 PDI and break at main", "PLM Error 0x326", "my MicroBlaze won't enumerate", "hart won't halt", "which board should I use for this XSA", "debug both cores of my system project", "read my program's output over JTAG".
**Keywords:** xsdb, jtag, qemu, gdbremote, hw_server, zynq, zynqmp, versal, vck190, vek385, cortex-a53, cortex-a72, cortex-a78ae, cortex-r5, cortex-r52, microblaze, microblaze-v, risc-v, fsbl, ps7_init, pdi, plm, idcode, fpga, bitstream, breakpoint, bare-metal.
