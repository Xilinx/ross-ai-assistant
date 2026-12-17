<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Board & Target Catalog

Reference of supported Zynq board families, processor cores, XSDB target-filter syntax, target-tree listings, related build files, and key information-gathering commands for bare-metal debugging.

Loaded on demand by hw-xsdb-debug/SKILL.md.

## Supported Board Families

| Family | Boards | Processor | Default Init Method |
|--------|--------|-----------|---------------------|
| **Zynq-7000** | ZC702, ZC706, Zed, MicroZed | Cortex-A9 | **TCL (ps7_init.tcl)** |
| **Zynq UltraScale+ (APU)** | ZCU102, ZCU104, ZCU106 | Cortex-A53 | **FSBL** |
| **Zynq UltraScale+ (RPU)** | ZCU102, ZCU104, ZCU106 | Cortex-R5 | **FSBL**, then split mode for R5 #1 |
| **Versal Gen 1** | VCK190, VMK180 | Cortex-A72 / R5 | **PDI (`device program`)** |
| **Versal Gen 2** | VEK385 | Cortex-A78AE / R52 | **PDI (`device program`)** |
| **MicroBlaze** (soft, in PL) | KC705, AC701 (any FPGA w/ soft MB) | MicroBlaze | **`fpga -file <bit>` (+ verify `fpga -state`)** |
| **MicroBlaze-V** (soft, RISC-V) | KC705, AC701 (any FPGA w/ soft MB-V) | RISC-V (`Hart`) | **`fpga -file <bit>` + JTAG re-scan** |

## ⚠️ Resolve the board from the XSA part — NEVER from launch.json

**ALWAYS determine which board to connect to from the design's actual target part (the platform XSA / hardware), NEVER from `targetConnectionId`/`name` in `_ide/launch.json`, and NEVER from a component's name.** The `targetConnectionId` is frequently stale or wrong, and component/platform names can be arbitrary or misleading. Only the XSA part is authoritative.

**Resolve the XSA from an APP component (app → platform → xsa):** An app's `<app>/vitis-comp.json` (`"type": "HOST"`) does NOT contain the XSA — it names a platform via its `"platform"` field. Open that platform's `<platform>/vitis-comp.json` (`"type": "PLATFORM"`), read `configuration.xsa` (and `xsaPathInPlatform`) to get the real XSA, then derive the part/board.

```bash
# 1. From the app, find its platform, then that platform's XSA
cat <app>/vitis-comp.json | python3 -c 'import json,sys;print(json.load(sys.stdin)["platform"])'
cat <platform>/vitis-comp.json | grep -iE '"xsa"|xsaPathInPlatform'
find . -name "*.xsa"                              # name usually hints the board

# 2. Confirm the part/board from the XSA contents
unzip -p <platform>/hw/*.xsa xsa.xml | grep -oE 'Part="[^"]+"'   # the first Part= is the device; the second is the board part
# Extracted platform files only (grep does not read inside the XSA zip)
grep -rhoiE "kc705|ac701|zc702|zc706|zcu102|zcu104|vck190|vek385|xc7k325|xc7a200|xc7z020|xc7z045|xczu[0-9a-z]+|xcvc[0-9a-z-]+|xc2ve[0-9a-z-]+" <platform>/hw/ | sort -u

# 3. Cross-check the CPU type (soft MicroBlaze vs hard A9/A53/A72/R5)
cat <app>/vitis-comp.json | grep -iE "cpuType|cpuInstance|platform"
```

**Part → board mapping:**

| Part / XSA hint | Board | CPU |
|-----------------|------------------|-----|
| `xc7k325`, `kc705*` | `kc705` | MicroBlaze / MicroBlaze-V (soft, in PL) |
| `xc7a200`, `ac701*` | `ac701` | MicroBlaze / MicroBlaze-V (soft, in PL) |
| `xc7z020`, `zc702*` | `zc702` (shared: Zed / MicroZed) | Cortex-A9 |
| `xc7z045`, `zc706*` | `zc706` | Cortex-A9 |
| `xczu9eg`, `zcu102*` | `zcu102` | Cortex-A53 / R5 |
| `xcvc1902`, `vck190*` | `vck190` | Cortex-A72 / R5 (Gen 1) |
| `xc2ve*`, `vek385*` | `vek385` | Cortex-A78AE / R52 (Gen 2) |

> A part can map to several boards (e.g. `xc7z020` = ZC702 **and** Zed/MicroZed). When the part is ambiguous, prefer the board named in the XSA metadata or ask the user to confirm — don't assume the first row.

**Rule of thumb:** the XSA name / part is authoritative; the `launch.json` target name is a hint at best. Treat a mismatch as a red flag and trust the XSA.

## Processor Cores on Zynq UltraScale+

| Core Type | Cores | Target Filter | Notes |
|-----------|-------|---------------|-------|
| **APU** (Application) | Cortex-A53 #0-3 | `*Cortex-A53 #0*` | 64-bit ARMv8 |
| **RPU** (Real-time) | Cortex-R5 #0-1 | `*Cortex-R5 #0*` | 32-bit ARMv7-R |

**Important:** RPU (R5) cores default to **lock-step mode**. To debug R5 #1 or run R5 cores independently, you must enable **split mode** (a ZynqMP setting: `RPU_GLBL_CNTL` at 0xFF9A0000 = 0x08; lock-step is 0x50). Sequence: [`initialization.md`](initialization.md#zynqmp-cortex-r5-1-in-split-mode); summary in SKILL.md Step 3c.

## Target-Filter Syntax by Family

### Zynq-7000 (Cortex-A9)

```tcl
# Correct filter for Cortex-A9
targets -set -filter {name =~ "*A9*#0*"}
```

### Zynq UltraScale+ APU (Cortex-A53)

```tcl
# Correct filter for Cortex-A53
targets -set -filter {name =~ "*Cortex-A53 #0*"}
```

### Zynq UltraScale+ RPU (Cortex-R5)

```tcl
# Cortex-R5 #0
targets -set -filter {name =~ "*Cortex-R5 #0*"}

# Cortex-R5 #1 (requires split mode!)
targets -set -filter {name =~ "*Cortex-R5 #1*"}
```

**Note:** R5 cores are 32-bit (ARMv7-R); R52 is 32-bit ARMv8-R. Their registers are 32-bit. Use `rrd lr` and `rrd r11` (not r30/r29 which are A53-specific).

### Versal Gen 1 (Cortex-A72 / R5) and Gen 2 (Cortex-A78AE / R52)

```tcl
# Versal Gen 1 (VCK190): APU Cortex-A72, RPU Cortex-R5
targets -set -filter {name =~ "*Cortex-A72 #0*"}
targets -set -filter {name =~ "*Cortex-R5 #0*"}

# Versal Gen 2 (VEK385): APU Cortex-A78AE, RPU Cortex-R52 (note the #x.y numbering:
# Cortex-A78AE #0.0 is cluster 0, core 0; there is no "Cortex-A78AE #0")
targets -set -filter {name =~ "*Cortex-A78AE #0.0*"}
targets -set -filter {name =~ "*Cortex-R52 #0.0*"}

# The device itself (for rst -system / IDCODE / device program)
targets -set -filter {name =~ "*Versal*"}
```

**launch.json `core` → target filter:**

| launch.json core | Target filter | Device |
|------------------|---------------|--------|
| `psv_cortexa72_0` | `*Cortex-A72 #0*` | Versal Gen 1 (VCK190) |
| `cortexa78_0` | `*Cortex-A78AE #0.0*` | Versal Gen 2 (VEK385) |
| `psv_cortexr5_0` | `*Cortex-R5 #0*` | Versal Gen 1 |

Split mode is a ZynqMP RPU setting; R5 #0 on Versal needs no split write. A72/A78AE are 64-bit ARMv8-A (use `r30`/`r29` like A53); R5 (ARMv7-R) and R52 (ARMv8-R) are 32-bit (use `lr`/`r11`).

### MicroBlaze (soft core in PL)

```tcl
targets -set -filter {name =~ "*xc7k325t*"}     ;# first select the FPGA device to program it
targets -set -filter {name =~ "*MicroBlaze #0*"} ;# appears only AFTER fpga -state = configured
```

### MicroBlaze-V (RISC-V soft core)

```tcl
targets -set -nocase -filter {name =~ "*Hart*#0"} ;# RISC-V harts, NOT "MicroBlaze #0"
```

The RISC-V core appears as `RISC-V at USER2` → `Hart #0` (a phantom `MicroBlaze #0 (Invalid context)` may also show — ignore it). If only `BSCAN JTAG at USER2` appears after `fpga`, `disconnect`+`connect` to re-scan JTAG.

## Available Targets

### ZC702 / ZC706 / Zed

```tcl
# Available targets on ZC702/ZC706/Zed:
#   1  APU
#      2  ARM Cortex-A9 MPCore #0
#      3  ARM Cortex-A9 MPCore #1
#   4  xc7z020 (or xc7z045 for ZC706)
```

### ZCU102

```tcl
# Available targets on ZCU102:
#   1  PS TAP
#      2  PMU
#      3  PL
#   4  PSU
#      5  RPU (Reset)
#         6  Cortex-R5 #0
#         7  Cortex-R5 #1
#      8  APU
#         9  Cortex-A53 #0
#        10  Cortex-A53 #1
#        11  Cortex-A53 #2
#        12  Cortex-A53 #3
```

### Versal (VCK190 Gen 1 / VEK385 Gen 2)

```tcl
# From `targets` after connect (before/after PDI):
#   1  Versal xcvc1902           <- Gen 1 (VCK190); or "Versal Gen 2 xc2ve3858" (VEK385)
#      2  RPU
#         3  Cortex-R5 #0         (Gen 1) / Cortex-R52 #x.y (Gen 2)
#         4  Cortex-R5 #1
#      5  APU
#         6  Cortex-A72 #0        (Gen 1) / Cortex-A78AE #x.y (Gen 2)
#         7  Cortex-A72 #1
#      8  PPU
#         9  MicroBlaze PPU       (runs the PLM)
#     10  PSM                  (Gen 1 only)
#     11  MicroBlaze PSM       (Gen 1 only)
#     ...  PMC, PL, DPC
# Gen 2 (VEK385) has no PSM row: RPU clusters of Cortex-R52 #n.0 / #n.1, APU,
# PPU, ASU (Hart #0), PMC, PL, DPC. Right after the boot PDI the R52 cores are
# listed but `rrd pc` reads N/A until the core is brought up.
```

### MicroBlaze / MicroBlaze-V (KC705 / AC701)

```tcl
# BEFORE fpga -file: only the FPGA device is on the chain
#   1  xc7k325t
# AFTER fpga -state = "FPGA is configured" (classic MicroBlaze):
#   1  xc7k325t
#      2  MicroBlaze Debug Module at <location>   (e.g. USER2)
#         3  MicroBlaze #0
# AFTER fpga + JTAG re-scan (MicroBlaze-V / RISC-V):
#   1  xc7k325t
#      2  RISC-V at USER2
#         3  Hart #0
#      (a phantom "MicroBlaze #0 (Invalid context)" may also appear — ignore it)
```

## Related Files by Board Family

### Zynq-7000 (ZC702/ZC706/Zed)

| File | Purpose | Typical Location |
|------|---------|------------------|
| `ps7_init.tcl` | PS initialization | `<app>/_ide/psinit/` |
| `fsbl.elf` | First Stage Boot Loader | `<platform>/export/<platform>/sw/boot/` |
| `*.elf` | Application | `<app>/build/` |
| `*.xsa` | Hardware description | `<platform>/hw/` |

### Zynq UltraScale+ (ZCU102/ZCU104)

| File | Purpose | Typical Location |
|------|---------|------------------|
| `psu_init.tcl` | PS initialization (not recommended) | `<app>/_ide/psinit/` |
| `fsbl.elf` | First Stage Boot Loader | `<platform>/export/<platform>/sw/boot/` |
| `*.elf` | APU (A53) Application | `<app>/build/` |
| `<app>.elf` | RPU (R5) Application | `<app>/build/` |
| `*.xsa` | Hardware description | `<platform>/hw/` |

### Versal (VCK190/VEK385)

| File | Purpose | Typical Location |
|------|---------|------------------|
| `<board>.pdi` | Boot PDI (PLM inits PMC/PS/DDR/NoC) | `<app>/_ide/bootimage/resources/` or `<platform>/hw/sdt/*.pdi` |
| `launch.json` | `debugType: baremetal-versal`, names `pdiFile` + `core` | `<app>/_ide/` |
| `*.elf` | Application (A72/A78AE or R5/R52) | `<app>/build/` |
| `*.xsa` | Hardware description | `<platform>/hw/` |

The fixed `vek385.xsa` shipped with Vitis (`$XILINX_VITIS/data/embeddedsw/lib/fixed_hwplatforms/`) holds two PDIs, `vek385_boot.pdi` and `vek385_pld.pdi`; bring-up needs only `vek385_boot.pdi`. That XSA is built for the Rev A board; on a Rev B board its boot PDI fails DDR calibration (troubleshooting Issue 19).

### MicroBlaze / MicroBlaze-V (KC705/AC701)

| File | Purpose | Typical Location |
|------|---------|------------------|
| `*.bit` | Bitstream (configures the soft core + MDM into PL) | `<platform>/hw/` or design export |
| `*.elf` | Application (MicroBlaze or RISC-V) | `<app>/build/` |
| `lscript.ld` | Linker script — shows if code is in local BRAM or DDR/MIG | `<app>/src/` |
| `*.xsa` | Hardware description | `<platform>/hw/` |

## Finding Key Information

### Find main() Address

```bash
readelf -s <app>.elf | grep -w main
# Example output: 236: 00100768    52 FUNC    GLOBAL DEFAULT    1 main
```

**Soft cores** (host `readelf`/`nm` also list their symbols; the cross tools are needed for disassembly):
```bash
mb-nm <app>.elf | grep -w main                    # classic MicroBlaze
mb-readelf -s <app>.elf | grep -w main
riscv64-unknown-elf-nm <app>.elf | grep -w main   # MicroBlaze-V (RISC-V)
file <app>.elf                                     # confirms "UCB RISC-V" vs MicroBlaze vs ARM
```

### Find All Functions

```bash
readelf -s <app>.elf | grep FUNC | head -20
```

### Check Debug Symbols

```bash
file <app>.elf
# Should show: "with debug_info, not stripped"
```

### Find Init Files

```bash
# Zynq-7000
find . -name "ps7_init.tcl"

# Zynq UltraScale+
find . -name "psu_init.tcl"
find . -name "fsbl.elf"

# Versal (boot PDI)
find . -name "*.pdi"

# MicroBlaze / MicroBlaze-V (bitstream)
find . -name "*.bit"
```

## Quick Reference Card

```tcl
┌─────────────────────────────────────────────────────────────┐
│                   QUICK REFERENCE                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ZYNQ-7000 (ZC702/ZC706/Zed):                              │
│    Target Filter: {name =~ "*A9*#0*"}                       │
│    Init Method:   ps7_init.tcl (TCL flow)                   │
│    Processor:     ARM Cortex-A9                             │
│                                                             │
│  ZYNQ ULTRASCALE+ APU (ZCU102/ZCU104):                     │
│    Target Filter: {name =~ "*Cortex-A53 #0*"}              │
│    Init Method:   FSBL                                      │
│    Processor:     ARM Cortex-A53 (64-bit)                   │
│                                                             │
│  ZYNQ ULTRASCALE+ RPU (Cortex-R5):                         │
│    Target Filter: {name =~ "*Cortex-R5 #0*"}  (or #1)      │
│    Init Method:   FSBL + split mode (R5 #1)                 │
│    Split Mode:    mwr 0xFF9A0000 0x08  (for R5 #1)          │
│    Processor:     ARM Cortex-R5 (32-bit)                    │
│                                                             │
│  VERSAL GEN 1 (VCK190):                                    │
│    Target Filter: {name =~ "*Cortex-A72 #0*"}             │
│    Init Method:   device program <board>.pdi               │
│    IDCODE check:  mrd -force 0xF11A0000 1 (0x14CA8093)      │
│    Processor:     ARM Cortex-A72 (64-bit)                   │
│                                                             │
│  VERSAL GEN 2 (VEK385):                                    │
│    Target Filter: {name =~ "*Cortex-A78AE #0.0*"}         │
│    Init Method:   device program <board>.pdi               │
│    Processor:     ARM Cortex-A78AE (64-bit)                │
│                                                             │
│  MICROBLAZE (soft, KC705/AC701):                          │
│    Target Filter: {name =~ "*MicroBlaze #0*"}             │
│    Init Method:   fpga -file <bit>; verify fpga -state     │
│    Symbols:       mb-nm / mb-readelf                        │
│                                                             │
│  MICROBLAZE-V / RISC-V (soft):                             │
│    Target Filter: {name =~ "*Hart*#0"}  (-nocase)          │
│    Init Method:   fpga -file <bit>; disconnect+connect      │
│    Symbols:       riscv64-unknown-elf-nm                    │
│                                                             │
├─────────────────────────────────────────────────────────────┤
│  VERSAL-ONLY COMMANDS:                                      │
│    device program <pdi>       - Program PDI (init device)   │
│    plm log                    - PLM log (boot debug)        │
│  ALSO: device status jtag_status - Boot/DONE status         │
│    mrd -force 0xF11A0000 1    - Read IDCODE                 │
├─────────────────────────────────────────────────────────────┤
│  COMMON COMMANDS:                                           │
│    bt        - Backtrace                                    │
│    rrd       - Read registers                               │
│    nxt       - Step over                                    │
│    stp       - Step into                                    │
│    con       - Continue                                     │
│    stop      - Halt                                         │
│    mrd       - Read memory                                  │
│    dis       - Disassemble                                  │
│    bpadd     - Add breakpoint                               │
│    bplist    - List breakpoints                             │
│    bpremove  - Remove breakpoint                            │
└─────────────────────────────────────────────────────────────┘
```
