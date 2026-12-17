<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# RPU (Cortex-R5) registers

Register map, mode/reset bits, lock-step error messages, memory layout and the R5-vs-A53 register differences for the Zynq UltraScale+ RPU (Cortex-R5). The procedure (split mode, reset release, reset, download) is in `references/initialization.md` → "ZynqMP: Cortex-R5 #1 in split mode".
Loaded on demand by hw-xsdb-debug/SKILL.md.

## Key registers

| Register | Address | Purpose |
|----------|---------|---------|
| **RPU_GLBL_CNTL** | `0xFF9A0000` | Controls lock-step vs split mode |
| **RST_LPD_TOP** | `0xFF5E023C` | Controls RPU (R5) resets |
| RPU_0_CFG | `0xFF9A0100` | R5 #0 configuration |
| RPU_1_CFG | `0xFF9A0200` | R5 #1 configuration |

## RPU_GLBL_CNTL (0xFF9A0000) values

- `0x50` = Lock-step mode (default) - R5 #1 not accessible
- `0x08` = Split mode - both R5 cores independent (SLSPLIT bit 3)

## RST_LPD_TOP (0xFF5E023C) bits

- Bit 0: R5 #0 reset
- Bit 1: R5 #1 reset
- Bit 2: RPU AMBA reset
- Bit 3: OCM reset
- Bit 4: RPU PGE (power island) reset
- Other bits (USB, APM, SWDT, FPD resets, ...) are not RPU resets: leave them as they are. Power-on value `0x00188FDF`.

A set bit holds that block in reset. Release only bits 0-2, and only if one is set (read-modify-write, see the procedure); never write `0x0`, which clears every LPD reset bit. After the FSBL the register usually reads `0xA80` (bits 7, 9, 11 set; bits 0-2 clear), so nothing needs releasing.

## What XSDB reports in lock-step mode

| Action on Cortex-R5 #1 in lock-step | XSDB |
|---|---|
| `targets` / `state` | `Cortex-R5 #1 (Lock Step Mode)` / `Lock Step Mode` (`targets -set` itself succeeds) |
| `dow`, `stop` | `Lock step mode` |
| `rst -processor` | `Cannot reset Cortex-R5 #1. Cannot access core 1 debug registers in lock-step mode` |

These mean the RPU mode, not a dead core: set split mode; do not reset the system to get out of them. After the split write both R5 cores show `Halted`, but `stop` and `dow` fail with `Cannot halt processor core, timeout` until `rst -processor -clear-registers` runs on the core.

## R5 memory layout

- R5 applications built by Vitis link to **DDR** (from `0x100000`); only the vector table (`.vectors`) is at `0x0`, in ATCM. Take `main` from the ELF (`readelf -s`).
- TCM, as the R5 sees it: ATCM `0x0`, BTCM `0x20000`. Global addresses for R5 #0: ATCM `0xFFE00000`, BTCM `0xFFE20000`.
- `0xFFFC0000` is **OCM** (256 KB), not TCM.
- R5 idle loop: `b -8`, an A32 branch to self (the PC reads 8 bytes ahead); A53: `b +0`, an A64 branch to self.

## R5 vs A53 register differences

| Aspect | Cortex-A53 (APU) | Cortex-R5 (RPU) |
|--------|------------------|------------------|
| Architecture | ARMv8-A (64-bit) | ARMv7-R (32-bit) |
| Link Register | `r30` | `lr` |
| Frame Pointer | `r29` | `r11` |
| Registers | r0-r30, 64-bit (over hw_server; `x0`-`x30` on a QEMU GDB remote) | r0-r12, 32-bit |
| Reset flag | `-clear-registers` | `-clear-registers` |

## Versal RPU (Cortex-R5 / R52)

On **Versal** the RPU is brought up by the boot PDI. R5 #0 is accessible in the default lock-step mode after `device program` + `rst -processor`: it needs no split-mode write, and the `RST_LPD_TOP` release (`0xFF5E023C`) above is ZynqMP-only. `RPU_GLBL_CNTL` is at `0xFF9A0000` on Versal Gen 1 as well. Gen 1 exposes `Cortex-R5 #x`; Gen 2 (VEK385) exposes `Cortex-R52 #x.y`. Both are 32-bit (R5 is ARMv7-R, R52 is ARMv8-R; use `lr`/`r11`), expose the `pl390` GIC register group, and idle at `b -8`. "R5 TCM will be cleared" on `dow` is normal (add `-skip-tcm-clear` to skip). See `references/initialization.md` → "Versal (VCK190 Gen 1 / VEK385 Gen 2) - Boot PDI".
