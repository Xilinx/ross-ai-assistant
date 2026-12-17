# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Versal RTL Coding Guidelines — REPORT (Violations Found & Fixed Example)

**Module:** `mac_pipeline`  **Target:** `xcvp1202-vsva2785-2MP-e-S`  **Date:** 2026-06-07
**Outcome:** ⚠️ 2 issues found on first pass → fixed → ✅ re-verified clean.

**Intent:** Fully pipelined multiplier-accumulate packed into a single DSP58.
ROUTED_RULES=[dsp.md, reset.md]

## 1. Guidelines Applied
| Topic | Rule(s) | Action |
|-------|---------|--------|
| dsp | DSP-1 | Added A/B input registers plus M and P pipeline stages for full DSP58 packing |
| dsp / reset | DSP-2 | Converted the mixed async/sync reset on the multiplier pipeline to a single synchronous reset |

## 2. Generated / Updated Files
- `rtl/mac_pipeline.sv` — rewritten (actual names: `clk`, `rst`, `a_q`, `b_q`, `m_q`, `p_q`); port list and behavior preserved, only the coding style changed to drive full DSP58 packing

## 3. Verification Evidence

**Issues detected (first pass) and fixes applied:**
| # | Rule | Symptom | Fix applied |
|---|------|---------|-------------|
| 1 | DSP-2 | Mixed async/sync reset on multiplier pipeline → `AREG=0, BREG=0` (32 extra fabric FFs) | Converted all pipeline registers to synchronous reset |
| 2 | DSP-1 | Single-stage multiply → `MREG=0, PREG=0`, low Fmax | Added A/B input regs, M and P pipeline stages |

**Before → After (DSP-2):**
❌ Before — mixed reset, DSP under-packed
```systemverilog
always_ff @(posedge clk or negedge arst_n)
  if (!arst_n) {a_q,b_q} <= '0; else {a_q,b_q} <= {a,b};
always_ff @(posedge clk) if (rst) p_q <= '0; else p_q <= a_q*b_q;
```
✅ After — single synchronous reset, full pipeline
```systemverilog
always_ff @(posedge clk)
  if (rst) begin a_q<='0; b_q<='0; m_q<='0; p_q<='0; end
  else     begin a_q<=a; b_q<=b; m_q<=a_q*b_q; p_q<=m_q; end
```

**Lint / inference / advisories (first pass → after fix):**
| Check | First pass | After fix |
|-------|-----------|-----------|
| `synth_design -lint` | 0 err, 1 crit-warn (control set) | 0 err, 0 crit-warn |
| DSP packing (AREG/BREG/MREG/PREG) | 0/0/0/1 | 1/1/1/1 |
| Fabric FFs feeding DSP | 32 | 0 |
| versal-rtl-design-advisories | 1 HIGH (D-mixed) | 0 |

## 4. Result
✅ After applying DSP-1 and DSP-2, the multiplier-accumulate packs fully into one DSP58
(AREG/BREG/MREG/PREG = 1) with zero fabric overhead and a clean advisory report.
