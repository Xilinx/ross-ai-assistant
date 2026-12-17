# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Versal RTL Coding Guidelines — REPORT (Clean Example)

**Module:** `pkt_fifo_ram`  **Target:** `xcvc1902-vsva2197-2MP-e-S`  **Date:** 2026-06-07
**Outcome:** ✅ All applied guidelines verified; zero advisory findings.

**Intent:** High-Fmax 8K×72 simple dual-port RAM mapped to UltraRAM with output registers.
ROUTED_RULES=[memory.md, reset.md]

## 1. Guidelines Applied
| Topic | Rule(s) | Action |
|-------|---------|--------|
| memory | MEM-1, MEM-2, MEM-3 | Synchronous read, output register added, no reset on RAM regs |
| memory | MEM-4 | Explicit write-first mode; `ram_style="ultra"` for 8K×72 |
| reset | RST-2, RST-3 | Reset coded before enable; datapath pipeline left unreset |

## 2. Generated / Updated Files
- `rtl/pkt_fifo_ram.sv` — created from MEM golden template (actual ports: `axi_aclk`, `wr_en`, `wr_data`)

## 3. Verification Evidence
**Lint (`synth_design -lint`):** 0 errors, 0 critical warnings.

**Inference check:**
```
BRAM: 8   URAM: 4   DSP: 0   LATCH: 0
DOA_REG=1 DOB_REG=1   RAM_MODE=write_first
```
Memory mapped to URAM with output registers enabled — matches intent.

**versal-rtl-design-advisories:** 0 HIGH, 0 MEDIUM findings.

## 4. Result
✅ RTL follows Versal coding guidelines, lints clean, infers the intended URAM with output
registers, and passes the advisory gate. Ready for synthesis in the full design.
