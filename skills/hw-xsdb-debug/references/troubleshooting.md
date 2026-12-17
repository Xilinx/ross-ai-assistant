<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Troubleshooting & Operational Tips

Common XSDB bare-metal debugging problems (Issues 1-22, covering Zynq/ZynqMP, Versal, and MicroBlaze / MicroBlaze-V) with their symptoms, causes, and solutions, plus a table of known issues and advanced operational tips for detecting program completion, reading output, choosing wait times, and handling long-running tests.

Loaded on demand by hw-xsdb-debug/SKILL.md.

## Contents

- Issue 1: "EDITR not ready" Error (ZCU102)
- Issue 2: Target Filter Not Found
- Issue 3: Breakpoint at `&main` Fails
- Issue 4: No Local Variables Shown
- Issue 5: Board Connection Lost
- Issue 6: No Cortex-A53/R5 Targets (ZCU102)
- Issue 7: TCL Syntax Errors in Scripts
- Issue 8: Peripheral Tests Take Long Time
- Issue 9: Cannot Access R5 #1 in Lock-Step Mode
- Issue 10: RPU is Held in Reset
- Issue 11: Memory Test / Long Scan Times Out
- Issue 12: Versal PLM Error 0x326 - IDCODE Mismatch
- Issue 13: Wrong Board Selected (Trusted launch.json Instead of the XSA)
- Issue 14: MicroBlaze (Soft Core in PL) Debug Target Does Not Enumerate
- Issue 15: MicroBlaze Permanently "Held in Reset" (DDR3 / MIG Calibration Never Completes)
- Issue 16: MicroBlaze Resumes After the Debug Client Disconnects
- Issue 17: MicroBlaze-V (RISC-V) Hart "Cannot halt hart, timeout" - hw_server Defect
- Issue 18: ESR_EL3 Reads `0x1fe00000` After a Data Abort (A53 / A72)
- Issue 19: VEK385 Boot PDI Fails With PLM Error 0x2101 (Board Revision)
- Issue 20: MicroBlaze-V Load From a Bad Address Does Not Fault
- Issue 21: `bt` Names the Wrong Functions After Switching ELFs
- Issue 22: `fpga -state` Reports "FPGA is configured" Before You Programmed It
- Known Issues Reference
- New Learnings & Advanced Tips

## Key Learnings & Common Issues

### Issue 1: "EDITR not ready" Error (ZCU102)
**Symptom:**
```tcl
Cannot write register pc. Cortex-A53 #0: EDITR not ready
```

**Cause:** Using `psu_init.tcl` without proper system initialization on Zynq UltraScale+.

**Note:** On the ZCU102 XSA with Vitis 2026.1 and 2026.2, `psu_init` followed by `rst -processor -clear-registers` and `dow` reaches `main`; skipping `rst -processor` gives `APU L2 cache is held in reset`.

**Solution:** Use FSBL for initialization on Zynq UltraScale+:
```tcl
targets -set -filter {name =~ "*Cortex-A53 #0*"}
rst -processor -clear-registers
dow <path>/fsbl.elf
con
after 5000
stop
```

### Issue 2: Target Filter Not Found
**Symptom:**
```tcl
no targets found with "name =~ "*Cortex-A9 #0*"". available targets: ...
```

**Cause:** Incorrect target filter syntax for the board.

**Solution:** Use correct filter for each board family:
```tcl
# Zynq-7000 (ZC702/ZC706/Zed)
targets -set -filter {name =~ "*A9*#0*"}

# Zynq UltraScale+ (ZCU102)
targets -set -filter {name =~ "*Cortex-A53 #0*"}
```

### Issue 3: Breakpoint at `&main` Fails
**Symptom:**
```tcl
Error: Undefined identifier main. Invalid expression
```

**Solution:** Use direct address from symbol table:
```bash
# Find main address
readelf -s <app>.elf | grep -w main
```
```tcl
# Use address directly
bpadd -addr 0x00100768    # Replace with actual address
```

### Issue 4: No Local Variables Shown
**Symptom:** `locals` command returns empty. Without debug info XSDB also prints a variable as `N/A` (`print acc` → `N/A`) and leaves a breakpoint by source line pending on "No debug information"; `nm` still lists the functions and globals.

**Possible Causes:**
1. Function has no local variables
2. PC is at function entry before variables are initialized
3. Debug symbols missing

**Solution:**
1. Verify ELF has debug info: `file <app>.elf`; if it has none, report it and ask for a `-g` build
2. Step into the function body past the prologue
3. Check source code for actual local variables

### Issue 5: Board Connection Lost
**Symptom:**
```tcl
no targets found with "name =~ "*Cortex-A53 #0*"". available targets: none
```
(`targets -set -filter` prints this; a plain `targets` with nothing attached prints nothing.)

**Solution:** Re-establish the `hw_server` connection:
```tcl
disconnect
connect -url TCP:<host>:3121 -symbols    ;# or bare `connect` for a locally-attached board
targets
```
If the `hw_server` process itself died, restart it on the host.

### Issue 6: No Cortex-A53/R5 Targets (ZCU102)
**Symptom:** `targets` lists only PS TAP, PMU and PL, with no PSU and no Cortex-A53 or Cortex-R5 entries.

**Cause:** Not the normal pre-FSBL state. In JTAG boot mode, after `rst -system`, `targets` already lists the PSU with `Cortex-A53 #0-3 (APU Reset)` and `Cortex-R5 #0/#1 (RPU Reset)`; the FSBL is what brings them out of reset. Missing cores mean the PS is not in JTAG boot mode or not powered.

**Solution:** Check the boot-mode switches (JTAG), run `rst -system` on the PSU target, and re-run `targets`. Then bring up with the FSBL (`initialization.md`).

### Issue 7: TCL Syntax Errors in Scripts
**Symptom:**
```tcl
invalid command name "sp,"
```

**Cause:** TCL interprets brackets `[]` and special characters in puts statements.

**Solution:** Avoid assembly syntax with brackets in puts strings:
```tcl
# Wrong - causes TCL error:
puts "Step 1: stp x29, x30, [sp, #-208]!"

# Correct - use simple description:
puts "Step 1: Function prologue"
```

### Issue 8: Peripheral Tests Take Long Time
**Symptom:** Program appears stuck after `con` command.

**Cause:** Peripheral tests involve hardware initialization, interrupts, and timing delays.

**Solution:** Use longer wait times for complex applications:
```tcl
# For peripheral tests, wait 10-15 seconds
con
after 10000
stop

# Check if still running or completed
puts [dis pc 2]
# If shows "b +0", program completed
```

### Issue 9: Cannot Access R5 #1 in Lock-Step Mode
**Symptom:**
```tcl
Cannot reset Cortex-R5 #1. Cannot access core 1 debug registers in lock-step mode
```
`targets` lists `Cortex-R5 #1 (Lock Step Mode)`, `state` is `Lock Step Mode`, and `dow`/`stop` on it fail with `Lock step mode`. Right after a split both R5 cores show `Halted`, but `stop` or `dow` on them fails with `Cannot halt processor core, timeout` until `rst -processor -clear-registers` has run.

**Cause:** The RPU is in lock-step mode, the default after the FSBL. R5 #0 and R5 #1 run identical code in sync, and R5 #1 debug registers are not accessible independently.

**Solution:** Set the RPU to split mode before selecting or resetting R5 #1, then reset R5 #1. The single procedure is in [initialization.md](initialization.md#zynqmp-cortex-r5-1-in-split-mode).

### Issue 10: RPU is Held in Reset
**Symptom:**
```tcl
Cannot reset Cortex-R5 #0. RPU is held in reset
```

**Cause:** The RPU cores may be held in reset via the `RST_LPD_TOP` register (0xFF5E023C).

**Solution:** Only if an RPU reset bit is set in RST_LPD_TOP, clear just those bits: `mwr 0xFF5E023C [expr {[mrd -value 0xFF5E023C] & ~0x7}]` (after the FSBL these bits are usually already clear)
```tcl
targets -set -filter {name =~ "*PSU*"}

# Check current reset state (after the FSBL bits 0-2 read clear, 0xA80)
mrd 0xFF5E023C 1

# Only if an RPU reset bit is set: clear just those bits
mwr 0xFF5E023C [expr {[mrd -value 0xFF5E023C] & ~0x7}]
after 500

# R5 should now be accessible (state: Running or Stopped)
targets -set -filter {name =~ "*Cortex-R5 #0*"}
catch {stop}
```

**RST_LPD_TOP (0xFF5E023C) bits:**
- Bit 0: R5 #0
- Bit 1: R5 #1
- Bit 2: RPU AMBA

### Issue 11: Memory Test / Long Scan Times Out
**Symptom:** Command times out while R5 memory test scans large DDR regions.

**Cause:** Memory tests scan the full DDR (e.g., 2GB = 0x80000000 bytes), walking every location. This can take several minutes, exceeding tool command timeouts (default 180s).

**Solution:** Use higher `timeoutSeconds` and periodic status checks:
```tcl
# Continue with periodic checks instead of one long wait
for {set i 1} {$i <= 6} {incr i} {
    con
    after 15000
    stop
    set pc [lindex [rrd pc] 1]
    # Check if reached idle loop (b +0 or b -8)
    if {[string match "*b*+0*" [dis 0x$pc 1]] || \
        [string match "*b*-8*" [dis 0x$pc 1]]} {
        puts "Completed!"
        break
    }
}
```

**Note:** R5 idle loop is often `b -8`, A53 `b +0`; both branch to themselves (the A32 PC reads 8 bytes ahead).

### Issue 12: Versal PLM Error 0x326 - IDCODE Mismatch
**Symptom:**
```tcl
PLM Error Major 0x326 Minor 0x14 occurred during programming
```
And in `plm log`: `IDCODE Checks failed`, `PLM Error Status: 0x03260014`.

**Cause:** The PDI was built for a **different Versal part/silicon** than the connected board has. The PLM enforces an IDCODE + extended-IDCODE check and rejects a mismatched PDI. This **cannot be bypassed** at debug time.

**Diagnosis:**
```tcl
# 1. Read the board's actual IDCODE
targets -set -filter {name =~ "*Versal*"}
mrd -force 0xF11A0000 1
#   VCK190 production = 0x14CA8093
#   (a mismatched VEK385 example = 0x04DA9093)

# 2. Read the full PLM log for the exact failure
plm log

# 3. Check device status
device status jtag_status
```
```bash
# Find the PDI's target part offline (embedded in the XSA/PDI)
unzip -p <platform>/hw/*.xsa xsa.xml | grep -oE 'Part="[^"]+"'   # the first Part= is the device; the second is the board part
grep -rhoiE "xc2ve[0-9a-z-]+|xcvc[0-9a-z-]+" <platform>/ | sort -u
```

**Solution (choose one):**
1. **Match board to design (easiest):** use a board whose silicon matches the PDI's part — everything is already built, no rebuild.
2. **Match design to board (rebuild):** re-target the Vivado design to the board's part, export a new XSA, rebuild the platform (new PDI) + app. Needs the Vivado sources.
3. **Bypass IDCODE (bring-up only):** rebuild just the PDI with the IDCODE check disabled in the BIF — unreliable, since resources/DDR still target the wrong part.

**Real example:** a PDI targeting `xc2ve3858` on a `vek385`-tagged board that was actually `xc2ve3558` → deterministic 0x326. VCK190 (`xcvc1902`, IDCODE `0x14CA8093`) matched its PDI and worked cleanly.

### Issue 13: Wrong Board Selected (Trusted launch.json Instead of the XSA)
**Symptom:** After connecting to the board named in `launch.json`, the expected core never appears (MicroBlaze debug module missing, or wrong IDCODE), and debug cannot proceed.

**Cause:** The board was selected from the `targetConnectionId`/`name` in `_ide/launch.json`, which was stale/incorrect and did not match the design's real silicon.

**Solution:** ALWAYS select based on the design's actual target part from the platform XSA — never from the launch.json target name. The commands, the part→board table and the soft-vs-hard CPU check are in `references/board-catalog.md` ("Resolve the board from the XSA part").

**Real example:** `launch.json` said `"targetConnectionId": "zc702"`, but the XSA was `kc705_design_*.xsa` (part `xc7k325t`, a MicroBlaze design). Selecting zc702 was the wrong silicon; switching to `kc705` fixed the session.

### Issue 14: MicroBlaze (Soft Core in PL) Debug Target Does Not Enumerate
**Symptom:** After connecting to a KC705 (or any FPGA with a soft MicroBlaze), `targets` shows only the FPGA device (e.g. `xc7k325t`) — no `MicroBlaze Debug Module` / `MicroBlaze #0`.

**Cause:** The MicroBlaze and its MDM live in the PL and only appear on the JTAG chain **after the bitstream is actually configured**. A `fpga -file` that returns without error means the bitstream was loaded; configuration is confirmed by `fpga -state`.

**Solution:** Select the FPGA device, run `fpga -file <path>/design_wrapper.bit`, then check `fpga -state` (DONE, "FPGA is configured"). After about 2 s, re-run `targets`: the MDM and `MicroBlaze #0` appear. The download and breakpoint steps are in `initialization.md` ("MicroBlaze (soft core in PL) - Bitstream").

**Notes:** if `fpga -state` does not report configured, re-run `fpga -file` and check again. Use `mb-nm` / `mb-readelf` for symbols.

### Issue 15: MicroBlaze Permanently "Held in Reset" (DDR3 / MIG Calibration Never Completes)
**Symptom:** After the bitstream is configured, `targets` shows `MicroBlaze #0 (Reset)` and it never leaves that state. Any `stop`, `rst -processor`, or `dow` fails with:
```tcl
Cannot stop MicroBlaze. MicroBlaze is held in reset
```
`state` stays `Reset` and `rrd pc` returns `pc: N/A`.

**Cause:** When the app is linked into **external DDR (MIG)** (e.g. `main` at `0x80000000`, region `mig_7series_0_memory_0`), the MicroBlaze reset is gated by the MIG's `init_calib_complete` through `proc_sys_reset`. If DDR calibration never completes, the CPU is held in reset forever, so you cannot download the ELF (its code lives in DDR).

**Diagnosis:**
```bash
grep -iE "ORIGIN|mig|ddr|local_memory" <app>/src/lscript.ld
#   mig_7series_0_memory_0 : ORIGIN = 0x80000000 ...   <- code in DDR -> needs MIG calibration
# The .hwh inside the XSA takes the block design's name, so match it with '*.hwh'
unzip -p <platform>/hw/*.xsa '*.hwh' | grep -oiE "mig_7series|ddr3|init_calib|proc_sys_reset" | sort -u
```
```tcl
targets -set -filter {name =~ "*MicroBlaze #0*"}
for {set i 0} {$i < 10} {incr i} { after 2000; puts "t=[expr {$i*2}]s [state]" }
```

**Key discriminator — board vs design:** try the SAME bitstream on a **second board**. If BOTH stay `Reset`, it is a **design/bitstream problem** (MIG mismatch), NOT a flaky board. If only one fails, that board's DDR is likely bad — use another.

**Solutions (design-side, not fixable from the debugger):**
1. Rebuild the platform + bitstream with the MIG configured for the board's real DDR3 part.
2. Re-link the app to local BRAM if the design has `microblaze_0_local_memory`, so it does not depend on DDR.
3. Verify the `.bit` is the correct, fully-implemented bitstream (watch for renamed/scratch bitstreams).

**Real example:** a regenerated AC701 (`xc7a200t`) MicroBlaze design linked `main` to `0x80000a38` in DDR3. On TWO AC701 boards the FPGA configured but `MicroBlaze #0` stayed `(Reset)` and `dow` failed — MIG calibration never completed. Two-board reproduction confirmed a design/MIG issue.

### Issue 16: MicroBlaze Resumes After the Debug Client Disconnects (Halt Not Left at `main`)
**Symptom:** You program, download, breakpoint `main`, and confirm `Stopped: (Breakpoint)` in one session. But when you reconnect from another session, `state` shows `Running` and `rrd pc` returns `pc: N/A` — the halt was lost.

**Cause:** A halted classic MicroBlaze runs again when the **last** hw_server client disconnects. A throwaway session that ends will leave it running. ARM cores (A9, A53, A72, A78AE) stay halted after a `disconnect`, even with a breakpoint still set, and so does a MicroBlaze-V hart; there the halt is lost only by a `con`, a reset or a reload.

**Solution:** Do the final "leave it stopped at main" step in the **persistent** session that stays connected. If found running, re-halt deterministically:
```tcl
targets -set -filter {name =~ "*MicroBlaze #0*"}
catch {stop}
dow <app>.elf            ;# resets PC to entry
bpremove -all
bpadd -addr <main_addr>
con -block -timeout 10   ;# stops at main; this session keeps it halted
puts [state]             ;# Stopped: (Breakpoint)
```
**Tip:** use throwaway sessions for one-shot capture (UART output, run to `_exit`); use the persistent session for the state you hand back live at a breakpoint.

### Issue 17: MicroBlaze-V (RISC-V) Hart "Cannot halt hart, timeout" — hw_server Defect
**Symptom:** For a **MicroBlaze-V / RISC-V** design, the core enumerates (`RISC-V at USER2` → `Hart #0 (Running)`), but every halt attempt fails and the hart stays `Running`:
```tcl
stop                 -> Cannot halt hart, timeout
rst -processor       -> returns OK but state stays "Running"
dow app.elf          -> Cannot halt hart, timeout   (dow needs the hart halted)
```

**Cause:** Known AMD hw_server defect: the hw_server fails to detect that the MicroBlaze-V hart has stopped, so it reports a halt timeout. This is a **tool/hw_server bug**, NOT a board or design problem; switching boards does not help (same hw_server).

**How to recognize vs a real design problem:**
- The RISC-V core DOES enumerate (`Hart #0` visible) and JTAG works — only the halt handshake fails. (Contrast Issue 15, where the core is `Reset` due to DDR calibration.)
- Check which hw_server you are connected to: `version -server` returns only the release (for example `2026.1`), not the build, so it cannot show a development build; check the path the hw_server was started from instead. A `9999.0` (development) install may carry regressions.

**Documented-correct flow:** `rst -proc` should report `Hart #0 Stopped at 0x0 (Reset catch)` on a good hw_server, then `dow`, `bpadd` and `con`. The commands are in `initialization.md` ("MicroBlaze-V (RISC-V soft core)").

**Workarounds / resolution:**
1. Use a **released** hw_server known-good for MicroBlaze-V (2024.2 buggy; fixed 2025.1). Avoid `9999.0`/canary builds.
2. Connect the good hw_server to the same board (`connect -url TCP:<host>:3121 -symbols`).
3. If a released/newer hw_server still reproduces it, file it as a **regression**.

**RISC-V specifics:** target is `RISC-V at USER2` → `Hart #0` (filter `{name =~ "*Hart*#0"}`); a phantom `MicroBlaze #0 (Invalid context)` may appear — ignore it. The hub may need `disconnect`+`connect` to enumerate after `fpga` (like Issue 14). Use `riscv64-unknown-elf-nm`/`-readelf` for symbols. Downloads are slower than classic MicroBlaze.

### Issue 18: ESR_EL3 Reads `0x1fe00000` After a Data Abort (A53 / A72)
**Symptom:** The program took a data abort (ELR_EL3 points at the faulting load, FAR_EL3 holds its address), but ESR_EL3 reads `0x1fe00000`: EC 0x07, "trapped SIMD/FP access", not EC 0x25 (data abort).

**Cause:** The debugger overwrote it. A standalone program runs with FP/SIMD trapped (`CPTR_EL3.TFP` = 1), so when XSDB reads an FP register on the halted core, that access traps to EL3 and writes ESR_EL3. ELR_EL3 and FAR_EL3 keep their values. The reads that trap:
```tcl
rrd vfp                  ;# v0..v31 (shown as N/A)
rrd sys 4                ;# group dump: includes fpcr, fpsr
rrd sys 5                ;# group dump: includes fpexc32_el2; shows the right ESR once, then it is gone
rrd sys 4 fpcr           ;# any single FP register
```
Plain `rrd`, `rrd sys` (the group list), `rrd -defs`, `bt`, `rrd dbg` and the other `sys` groups do not touch FP. A loop over every `sys` group reads group 4 before group 5, so it always shows the overwritten value.

**Solution:** Read the exception registers by name, first:
```tcl
rrd sys 5 esr_el3
rrd sys 4 elr_el3
rrd sys 6 far_el3
```
If ESR_EL3 was already overwritten, trigger the fault again (or re-run to it) and read these before anything else. The Cortex-A78AE (Versal Gen 2, target `Cortex-A78AE #0.0`) names these registers the same way; read them first there too.

### Issue 19: VEK385 Boot PDI Fails With PLM Error 0x2101 (Board Revision)
**Symptom:** `device program <boot.pdi>` on a VEK385 fails with PLM error major `0x2101` minor `0x2B`; `plm log` shows DDR calibration errors on every DDRMC.

**Cause:** The PDI's DDR configuration is for the other board revision. The fixed `vek385.xsa` shipped with Vitis 2026.1 is built for the Rev A board (`xilinx.com:vek385:1.1`, 512Mb LPDDR5); its boot PDI fails LPDDR5 calibration on a Rev B board.

**Solution:** Use a Rev A board for that XSA, or a platform built for the Rev B board file. Not fixable from the debugger.

### Issue 20: MicroBlaze-V Load From a Bad Address Does Not Fault
**Symptom:** A load from an address with no memory behind it (e.g. `0x50000000` or `0x80000000` on a design with 64 KB of local memory at `0x0`) returns data instead of faulting; `mrd` there shows the local memory's words.

**Cause:** Outside the core's AXI peripheral window, addresses alias into the local (LMB) memory. Only inside the AXI window does an address no slave decodes fault: the interconnect answers with a decode error, the core takes a load access fault (`mcause` 5), and `mrd` there reports `Debug module reports bus error`.

**Solution:** When a fault is expected but none happens, check the address against the design's address map; do not conclude the code is correct from the absence of a fault.

### Issue 21: `bt` Names the Wrong Functions After Switching ELFs
**Symptom:** After `memmap -file A.elf`, you load or debug `B.elf` and `bt`/`print` show A's function and variable names.

**Cause:** Symbols loaded with `memmap -file` stay until cleared; a `dow` of another ELF does not replace them.

**Solution:**
```tcl
memmap -clear -file A.elf
dow B.elf                  ;# or memmap -file B.elf for an already-loaded program
```

### Issue 22: `fpga -state` Reports "FPGA is configured" Before You Programmed It
**Symptom:** On a shared board, `fpga -state` says "FPGA is configured" before your `fpga -file`.

**Cause:** It reports the bitstream currently in the FPGA, which can be a previous user's design.

**Solution:** Always program your own bitstream with `fpga -file`, then check `fpga -state` (DONE) to confirm your design is configured (Issue 14).

## Known Issues Reference

Official AMD/Xilinx known issues encountered with this skill.

| Area | Summary | Workaround / Fix |
|------|---------|------------------|
| hw_server / MicroBlaze-V | `Cannot halt hart, timeout` — hw_server does not detect the RISC-V hart stopped | Use a released hw_server (2024.2 buggy; fixed 2025.1). See Issue 17. |
| MicroBlaze-V download | RISC-V ELF/BIN download far slower than classic MicroBlaze v11 | Improved in 2025.1.1; expect long `dow` times meanwhile. |
| MicroBlaze (classic) | "Debug Operation Not Supported" / stalled at 0x0 | Configure ≥1 HW breakpoint; check bit/bmm match; check reset polarity. |
| Versal boot | `PLM Error 0x326` IDCODE mismatch programming the PDI | Match board silicon to the PDI part, or rebuild the PDI. See Issue 12. |

## New Learnings & Advanced Tips

### Detecting Program Completion (Idle Loop)

Programs typically end in an infinite loop. Check the PC as in Issue 8 (`dis pc 2`). Idle loop patterns:
- `b +0` (ARM64) - Branch to self
- `b -8` or `b .` (ARM32) - Branch to current address

### Reading Complete Program Output

For applications with multiple print statements, scan memory regions:

```tcl
# Read strings from multiple memory locations
mrd 0xef00 8    ;# First string region
mrd 0xef18 16   ;# Second string region
mrd 0xef58 16   ;# Third string region
# Continue scanning as needed
```

**Decode hex to ASCII (Little Endian):**
```tcl
0x6C6C6548 = 'H' 'e' 'l' 'l' (read right-to-left per byte)
0x452D2D2D = '-' '-' '-' 'E' = "---E"
0x7265746E = 'n' 't' 'e' 'r' = "nter"
```

### Wait Times for Different Applications

| Application Type | Recommended Wait | Notes |
|-----------------|------------------|-------|
| Simple hello_world | 2 seconds | Quick execution |
| Peripheral tests | 10-15 seconds | Hardware init takes time |
| Interrupt-based | 5-10 seconds | Depends on interrupt setup |
| Complex tests | 15-30 seconds | May need longer |

### Checking Return Values

`r0` (`x0` on a QEMU GDB remote) holds `main`'s return value only at `main`'s return. Once the program sits in the BSP's `_exit` loop, `r0` is something else (`__libc_fini_array` runs between `main` and `exit`): read the result from memory instead.

```tcl
# Break on main's ret (the address from `dis` of main), then read r0
bpadd -addr <address of ret in main>
con -block -timeout 20
puts "Return value (r0): [rrd r0]"
```
On a ZCU102 A53, a `main` that returns 177 gives `r0 = 0xb1` at its `ret` and `r0 = 1` in the `_exit` loop.

### Deep Call Stack Navigation

For complex applications with deep call stacks:

```tcl
# Get the full backtrace (plain bt stops at 10 frames)
puts [bt -maxframes -1]

# Example output for peripheral tests:
#     0  0x569c   <- Current (delay loop)
#     1  0x3f84   <- Interrupt handler
#     2  0x2f9c   <- ScuGic setup
#     3  0x1088   <- Peripheral test
#     4  0x5524   <- Startup code

# Disassemble each frame to understand call flow
dis 0x569c 4
dis 0x3f84 4
```

### Handling Long-Running Tests

For tests that run longer than expected, use the periodic-check loop in Issue 11.

For a known exit point, set a breakpoint and block until it is hit:
```tcl
bpadd -addr <exit_address>
con -block -timeout <s>   ;# returns when the breakpoint is hit
```
