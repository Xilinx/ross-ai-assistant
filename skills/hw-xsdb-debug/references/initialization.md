<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PS Initialization (per board family)

Per-family recipes for bringing up the target before downloading an application: the Zynq-7000 `ps7_init` TCL flow, the Zynq UltraScale+ APU (Cortex-A53) FSBL flow (with the JTAG-boot prerequisites), the single Zynq UltraScale+ Cortex-R5 split-mode sequence, the Versal (Gen 1/Gen 2) boot-PDI flow, and the soft-core MicroBlaze / MicroBlaze-V (RISC-V) bitstream flow. A closing section reads the state at `main`; a comparison of the available methods ends the file. Target filters and target trees: `references/board-catalog.md`.

Loaded on demand by hw-xsdb-debug/SKILL.md.

## Zynq-7000 (ZC702/ZC706/Zed) - TCL Flow

For Zynq-7000 devices this skill uses `ps7_init.tcl` for initialization (the Vitis IDE launch configuration defaults to the FSBL flow):

```tcl
# Connect to hw_server
connect -url TCP:<board_host>:3121 -symbols

# List and select target
puts [targets]
targets -set -filter {name =~ "*A9*#0*"}

# Stop and reset
catch {stop}
rst -system
after 1000

# Source and run ps7_init
source <path>/ps7_init.tcl
ps7_init
catch {ps7_post_config}

# Reset processor for application
targets -set -filter {name =~ "*A9*#0*"}
rst -processor
after 500

# Download application
dow <path>/application.elf
```

## Zynq UltraScale+ APU (ZCU102/ZCU104) - FSBL

For Zynq UltraScale+ devices, use the FSBL for initialization. Target filters and the target tree: `references/board-catalog.md`.

**JTAG boot mode (boot-mode switches all ON).** Nothing has run the PMU firmware, so run it first; the FSBL hands the PMU its configuration object. The PMU MicroBlaze is not visible until the JTAG security gates are opened with `mwr 0xFFCA0038 0x1FF` (bits `0x1C0` are the PMU debug gate). A system reset clears the gate: write it again after every `rst -system` (a system reset needs the user's approval, see SKILL.md).

```tcl
connect -url TCP:<board_host>:3121 -symbols

# JTAG boot only: reset, open the gates, run the PMU firmware
targets -set -filter {name =~ "PSU"}
rst -system
after 1000
mwr 0xFFCA0038 0x1FF
after 500
targets -set -filter {name =~ "MicroBlaze PMU"}
catch {stop}
dow <path>/pmufw.elf
con
after 1000

# Select Cortex-A53 #0
targets -set -filter {name =~ "*Cortex-A53 #0*"}

# Reset and download FSBL
rst -processor -clear-registers
after 500
dow <path>/fsbl.elf

# Run FSBL
con
after 5000
stop
after 500

# Reset and download application
rst -processor -clear-registers
after 500
dow <path>/application.elf
```

**`psu_init.tcl` instead of the FSBL.** The FSBL is the recommended path. On a ZCU102 with Vitis 2026.1 and 2026.2, `psu_init` + `rst -processor` + `dow` reached `main`; without the `rst -processor` before `dow`, XSDB reports `APU L2 cache is held in reset`. If `EDITR not ready` appears after a `psu_init` bring-up, use the FSBL.

## ZynqMP: Cortex-R5 #1 in split mode

The RPU boots in lock-step mode (`RPU_GLBL_CNTL` = `0x50`): R5 #0 is accessible, R5 #1 is not (the XSDB messages are in `references/rpu-registers.md`). Split mode (`0x08`) makes both cores debuggable independently. R5 #0 on its own does not need the split write (skip step 2). Register values and bits: `references/rpu-registers.md`.

```tcl
# Step 1: PS init. Run the FSBL on A53 #0 as in "Zynq UltraScale+ APU" above
# (including the JTAG-boot prerequisites when the board is in JTAG boot mode).

# Step 2: split mode (RPU_GLBL_CNTL, SLSPLIT bit 3 = 1)
targets -set -filter {name =~ "PSU"}
mwr 0xFF9A0000 0x08
after 500
puts [mrd 0xFF9A0000 1]          ;# reads back 0x00000008

# Step 3: release the RPU resets only if set. RST_LPD_TOP (0xFF5E023C) bits 0-2:
# R5 #0, R5 #1, RPU AMBA. After the FSBL it usually reads 0xA80 (bits 0-2 clear).
# Clear just those bits: a write of 0x0 would also release every other LPD reset.
set lpd_rst [mrd -value 0xFF5E023C]
if {$lpd_rst & 0x7} { mwr 0xFF5E023C [expr {$lpd_rst & ~0x7}] }

# Step 4: select the R5 core and reset it. A stop or dow before this reset
# fails with "Cannot halt processor core, timeout".
targets -set -filter {name =~ "*Cortex-R5 #1*"}      ;# or "*Cortex-R5 #0*"
rst -processor -clear-registers
after 500

# Step 5: download the R5 application, then run to main
dow <path>/r5_application.elf
catch {bpremove -all}
bpadd -addr <main_addr>
con
after 2000
```

If `rst -processor` still fails with `Cannot reset Cortex-R5 #N. RPU is held in reset`, a bit in `RST_LPD_TOP` bits 0-2 is set: repeat step 3. R5 applications built by Vitis link to DDR (from `0x100000`) with only the vector table at `0x0`; take `main` from the ELF (TCM and OCM addresses: `references/rpu-registers.md`).

## Versal (VCK190 Gen 1 / VEK385 Gen 2) - Boot PDI

Versal devices do NOT use FSBL or ps7_init/psu_init. The entire device (PMC, PS, DDR, NoC) is initialized by programming a **PDI** (Programmable Device Image), which the **PLM** (Platform Loader and Manager) processes.

```tcl
# Step 1: Connect
connect -url TCP:<host>:3121 -symbols

# Step 2: (Recommended) verify IDCODE matches the PDI's target part
targets -set -filter {name =~ "*Versal*"}
puts [mrd -force 0xF11A0000 1]   ;# VCK190 production IDCODE = 0x14CA8093

# Step 3: Reset system
rst -system
after 3000

# Step 4: Program the boot PDI (PLM inits PMC/PS/DDR/NoC) - takes ~10-60s
# Gen 2 (VEK385): core bring-up needs only vek385_boot.pdi; for a requested second stage see SKILL.md Step 3d.
device program <path>/<board>.pdi

# Step 5: Select the app core and reset (powers up FPD, releases isolation)
targets -set -filter {name =~ "*Cortex-A72 #0*"}   ;# Gen 2: *Cortex-A78AE #0.0*
rst -processor
after 2000

# Step 6: Download application ELF, then breakpoint at main
dow <path>/app.elf
catch {bpremove -all}
bpadd -addr <main_addr>
con
after 3000
```

**Key Versal facts:**
- `launch.json` has `debugType: baremetal-versal` and names `pdiFile` + `core`.
- After PDI, the APU shows "FPD domain isolation" until you `rst -processor` on it (powers up FPD).
- A72 (Gen 1) and A78AE (Gen 2) are 64-bit ARMv8-A: use `r30` (LR), `r29` (FP), like A53.
- Versal-only commands: `device program <pdi>` and `plm log` (essential for boot-failure debug). `device status jtag_status` reads the JTAG status on other devices too.
- `rst -processor` warnings about "Default system will be activated" / reset-vector bootloop are normal.
- `PLM Error 0x326` on `device program` = IDCODE/part mismatch — the PDI was built for a different Versal part (see troubleshooting Issue 12).

**Versal RPU (Cortex-R5 / R52):** same PDI flow, but target the R5 core. R5 #0 is accessible in the default lock-step mode **without** the ZynqMP split-mode and reset-release writes (`references/rpu-registers.md`).

```tcl
# ... rst -system + device program <pdi> as above ...
targets -set -filter {name =~ "*Cortex-R5 #0*"}    ;# Gen 2: *Cortex-R52 #0.0*
rst -processor
after 2000
dow <path>/r5_app.elf                               ;# "R5 TCM will be cleared" is normal
bpadd -addr <main_addr>                              ;# from the ELF (readelf -s)
con
```
R5 (ARMv7-R) and R52 (ARMv8-R) are 32-bit (use `lr`/`r11`); the idle loop is `b -8`, an A32 branch to self (A72/A78AE: `b +0`, an A64 branch to self). Both APU and RPU debug from the *same* PDI — just switch the filter and load the respective ELF.

## MicroBlaze (soft core in PL) - Bitstream

The MicroBlaze and its MDM live in the PL and only appear on the JTAG chain **after the bitstream is configured**. A `fpga -file` that returns without error means the bitstream was loaded; confirm configuration with `fpga -state` (DONE), then re-run `targets`.

```tcl
connect -url TCP:<host>:3121 -symbols
targets -set -filter {name =~ "*xc7k325t*"}     ;# select the FPGA device
fpga -file <path>/design_wrapper.bit
puts [fpga -state]                              ;# MUST report "FPGA is configured"
after 2000
puts [targets]                                   ;# MDM + MicroBlaze #0 now appear
targets -set -filter {name =~ "*MicroBlaze #0*"}
dow <path>/app.elf                               ;# dow sets PC to the ELF entry point
bpadd -addr <main_addr>                          ;# from: readelf -s app.elf | grep -w main
con
```

**Notes:**
- If `fpga -state` says "not configured" even after programming, re-run `fpga -file` (a partial program can silently leave it unconfigured).
- Host `readelf -s` / `nm` list `main` in a MicroBlaze ELF; `mb-nm` / `mb-readelf` / `mb-objdump` are the cross-tool alternatives (disassembly needs `mb-objdump`).
- If `MicroBlaze #0` stays `(Reset)` and `dow` fails with "held in reset", the app is likely linked to DDR and MIG calibration never completed — see troubleshooting Issue 15.

## MicroBlaze-V (RISC-V soft core) - Bitstream + JTAG re-scan

Same bitstream flow as MicroBlaze, but the RISC-V debug hub often does not enumerate right after `fpga` (targets show only `BSCAN JTAG at USER2`). Re-scan JTAG with `disconnect` + `connect`.

```tcl
connect -url TCP:<host>:3121 -symbols
targets -set -filter {name =~ "*xc7k325t*"}
fpga -file <path>/design_wrapper.bit
puts [fpga -state]                                ;# "FPGA is configured"
disconnect
connect -url TCP:<host>:3121 -symbols     ;# JTAG re-scan brings up RISC-V at USER2
targets -set -nocase -filter {name =~ "*Hart*#0"}
rst -proc                                         ;# -> "Hart #0 Stopped at 0x0 (Reset catch)"
dow <path>/app.elf                                ;# genuine RISC-V ELF (file shows "UCB RISC-V")
bpadd -addr <main_addr>                           ;# from: readelf -s app.elf | grep -w main
con
```

**Notes:**
- If every halt (`stop`, `rst -processor`, `dow`) fails with `Cannot halt hart, timeout`, that is a known hw_server defect — use a released hw_server (fixed 2025.1), not a canary/`9999.0` build. Not a board/design issue. See troubleshooting Issue 17.
- Host `readelf -s` / `nm` list `main` in a RISC-V ELF; `riscv64-unknown-elf-nm` / `-readelf` / `-objdump` are the cross-tool alternatives (disassembly needs `-objdump`).
- Downloads to MicroBlaze-V are much slower than classic MicroBlaze — expect long `dow` times.

## Run to main and read the state (all families)

After `dow`, the same tail for every family. Inside a proc or script, wrap `mrd`/`targets` in `puts [...]`: bare, they print nothing. R5 is 32-bit: read `lr`, not `r30`.

```tcl
catch {bpremove -all}
bpadd -addr <main_addr>
con
after 2000
puts [state]
puts [rrd pc]
puts [bt]
```

## Initialization Method Comparison

| Method | Board Family | Pros | Cons | Recommendation |
|--------|--------------|------|------|----------------|
| **ps7_init.tcl** | Zynq-7000 | Fast (~1s), lightweight | - | ✅ **Used by this skill for ZC702/ZC706/Zed** (the IDE defaults to the FSBL) |
| **FSBL** | Zynq-7000 | Complete init | Slower (~3s) | Alternative |
| **psu_init.tcl** | Zynq US+ | Fast | Needs `rst -processor` before `dow` (else "APU L2 cache is held in reset"); on `EDITR not ready` use the FSBL (Issue 1) | Alternative; the FSBL is recommended |
| **FSBL** | Zynq US+ | Reliable, full init | Slower (~3s); in JTAG boot mode the PMU firmware must run first | ✅ **Recommended for ZynqMP** |
| **device program (PDI)** | Versal Gen 1/Gen 2 | Full device init via PLM; APU+RPU from one image | Slow (~10-60s); IDCODE must match the part | ✅ **Only method for Versal** |
| **fpga -file (bitstream)** | MicroBlaze / MicroBlaze-V | Brings the soft core + MDM onto the JTAG chain | Must verify `fpga -state`; DDR/MIG can hold the CPU in reset | ✅ **Required for soft cores** |
