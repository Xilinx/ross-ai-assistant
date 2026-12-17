# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Versal RTL Coding Guidelines — REPORT (Multi-Topic Example)

**Module:** `eth_rx_pipeline`  **Target:** `xcvc1902-vsva2197-2MP-e-S`  **Date:** 2026-06-07
**Outcome:** ✅ All applied guidelines verified after one fix iteration; zero advisory findings.

A streaming receive datapath that crosses a GT user clock into the system clock, buffers in a
FIFO, runs an FSM, and feeds a NoC AXI master — exercises CDC, XPM, interfaces, timing-driven,
and hard-block rules together.

**Intent:** GT→system streaming RX pipeline (CDC + FIFO + FSM + NoC AXI master).
ROUTED_RULES=[cdc.md, xpm-macros.md, interfaces.md, timing-driven.md, versal-hardblocks.md, fsm.md, references/rtl-xdc-pairing.md]

## 1. Guidelines Applied
| Topic | Rule(s) | Action |
|-------|---------|--------|
| cdc / xpm | CDC-3, XPM-2 | GT→system crossing via `XPM_FIFO_ASYNC` (FWFT) instead of hand-coded async FIFO |
| xpm | XPM-4 | Enabled `set_property XPM_LIBRARIES {XPM_FIFO XPM_CDC}` on the project |
| interfaces | IF-1, IF-2, IF-3 | AXI-Stream `valid` from local state only; payload held stable; skid buffer on the stalling path |
| timing-driven | TD-1, TD-2 | CRC reduction pipelined into 3 stages; pipeline regs left unreset for retiming |
| versal-hardblocks | HB-1 | NoC NMU driven with protocol-correct AXI4; variable latency tolerated via backpressure |
| fsm | FSM-2, FSM-3 | `fsm_encoding="one_hot"`; explicit default state |
| rtl↔xdc | (pairing ref) | Emitted `set_max_delay -datapath_only` + `set_bus_skew` companion XDC for the crossing |

## 2. Generated / Updated Files
- `rtl/eth_rx_pipeline.sv` — created (actual names: `gt_rxusrclk`, `sys_clk`, `m_axis_tvalid`)
- `constraints/eth_rx_cdc.xdc` — companion CDC constraints (per references/rtl-xdc-pairing.md)

## 3. Verification Evidence
**Lint (`synth_design -lint`):** 0 errors, 0 critical warnings.

**Inference check:**
```
BRAM: 2   URAM: 0   DSP: 1   LATCH: 0
ASYNC_REG: 6   XPM_LIBRARIES: XPM_FIFO XPM_CDC
```
`report_cdc`: all crossings via XPM_FIFO/XPM_CDC; no unsafe/missing-synchronizer paths.

**Timing structure:** `report_design_analysis -logic_level_distribution` — worst-path levels
dropped from 9 → 4 after the CRC pipeline split (TD-1).

**First pass flagged:** CDC-1 — a 1-bit status crossing lacked `ASYNC_REG`. Fixed by routing
it through `XPM_CDC_SINGLE` (Step 2 → re-verify), then clean.

**versal-rtl-design-advisories:** 0 HIGH, 0 MEDIUM findings.

## 4. Result
✅ Multi-domain RTL follows Versal coding guidelines across CDC, XPM, AXI interfaces,
timing-driven pipelining, and the NoC boundary; lints clean, infers intended primitives,
ships paired XDC, and passes the advisory gate.
