<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# System projects (multi-core A53 + R5)

A **system project** contains multiple applications running on different cores (for example an A53/APU app plus an R5/RPU app). This reference covers identifying the components, the full A53 + R5 debug flow, running both cores concurrently, and the key points to remember.

Loaded on demand by hw-xsdb-debug/SKILL.md.

## Identifying System Project Components

Identify the components from `vitis-sys.json`.

```bash
# Read the system project config
cat <system_project>/vitis-sys.json

# Look for "externalComponentRefs" - lists the component apps:
#   "externalComponentRefs": [
#     "a53_peripheral_tests",   <- runs on A53 (APU)
#     "r5_memory_tests"         <- runs on R5 (RPU)
#   ]
# And "platform": "<platform name or path to the .xpfm>" (the board comes from the platform's XSA)
```

**Determine core per component:** a component name may hint at the core (a53_*, r5_*) but is not a rule. Confirm with `file <component>/build/<component>.elf` (64-bit AArch64 = A53, 32-bit ARM = R5) or the component's domain/BSP processor.

## Complete System Project Debug Flow (A53 + R5)

```tcl
connect -url TCP:<host>:3121 -symbols

# ===== Step 1: FSBL Initialization (once, via A53 #0) =====
# JTAG boot mode: run the PMU firmware first (references/initialization.md, Zynq UltraScale+ APU)
targets -set -filter {name =~ "*Cortex-A53 #0*"}
rst -processor -clear-registers
after 500
dow <path>/fsbl.elf
con
after 5000
stop
after 500

# ===== Step 2: Setup A53 Application =====
targets -set -filter {name =~ "*Cortex-A53 #0*"}
rst -processor -clear-registers
after 500
dow <path>/a53_app.elf
catch {bpremove -all}
bpadd -addr <a53_main_addr>
con
after 2000
# A53 now stopped at main

# ===== Step 3: Setup R5 Application =====
# Run steps 2-5 of "ZynqMP: Cortex-R5 #1 in split mode" in references/initialization.md
# (the FSBL already ran in step 1; split mode in step 2 is needed only for R5 #1).
# R5 now stopped at main
```

## Running Both Cores

```tcl
# Continue R5
targets -set -filter {name =~ "*Cortex-R5 #0*"}
catch {bpremove -all}
con

# Continue A53
targets -set -filter {name =~ "*Cortex-A53 #0*"}
catch {bpremove -all}
con

# Both cores now run independently/concurrently
```

## Key Points for System Projects

| Point | Detail |
|-------|--------|
| FSBL | Run ONCE - initializes PS for all cores |
| Breakpoints | Per-core; select target before setting bp |
| Target switching | Use `targets -set -filter` to switch cores |
| R5 setup | R5 #1 needs split mode (R5 #0 does not); `rst -processor -clear-registers` on the R5 before `dow` (`references/initialization.md` → "ZynqMP: Cortex-R5 #1 in split mode") |
| Concurrent run | Each core runs its own app independently |
| Memory tests | Can take minutes (2GB DDR scan) |
