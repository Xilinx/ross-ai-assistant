# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Rule → Verification-Check Map

Each authoring rule maps to a concrete MCP/Tcl check (or a reactive skill) that *detects* a
violation. The skill's verify loop uses this map to confirm generated RTL is clean. Run the
checks after `synth_design`. Prefer batching the lint + inference checks, then the advisory
gate. Reactive skills referenced: `rtl-lint`, `rtl-elaboration-analysis`,
`versal-rtl-design-advisories`, `timing-methodology-checks`.

Severity: **HIGH** = functional/timing-correctness or inference failure (block release); **MED** = QoR / maintainability (fix unless justified).

| Rule ID(s) | Severity | What to confirm | How to check (post-synth) |
|------------|----------|-----------------|---------------------------|
| RST-1..RST-5 | HIGH | Sync reset, reset-before-enable, no reset on RAM/DSP pipeline regs | `report_methodology` (TIMING-*); inspect FF control sets via `report_design_analysis -control_sets` |
| CLK-1..CLK-8 | HIGH | BUFG/BUFGCE/BUFG_GT usage, no fabric-derived clocks, clock-enable not gating, global-clock budget | `report_clock_networks`; `report_clock_utilization`; `report_methodology` (CLOCK-*, no LUT on clock) |
| MEM-1..MEM-5 | HIGH | RAM → BRAM/URAM, sync read, output register, write mode | `get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}`; `report_utilization` BRAM/URAM count > 0 |
| DSP-1..DSP-4 | HIGH | mult/MAC → DSP58, pipelined | `get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}`; defer anti-patterns to `versal-rtl-design-advisories` |
| FSM-1..FSM-3 | MED | FSM inferred, safe encoding, default state | synth log "Encoded FSM"; check `FSM_ENCODING`; `report_drc` |
| CDC-1..CDC-4 | HIGH | 2-FF sync, ASYNC_REG, async FIFO, gray code | `report_cdc`; `get_cells -filter {ASYNC_REG==TRUE}` present; paired XDC exists |
| GEN-1..GEN-7 | HIGH | No latches, width match, blocking/nonblocking, naming | `synth_design -lint` / `rtl-lint`; synth log "inferred latch" = fail |
| XPM-1..XPM-4 | MED | XPM macros instantiated + library enabled | `get_property XPM_LIBRARIES [current_project]`; `get_cells` for XPM_* hierarchy |
| IF-1..IF-4 | HIGH | ready/valid correct, no comb loop, payload stable | `report_drc` (no comb loop); sim AXI protocol checker |
| TD-1..TD-4 | MED | Bounded logic levels, retiming-friendly, SRL vs FF intent | `report_design_analysis -logic_level_distribution`; `report_timing_summary` |
| HB-1..HB-5 | HIGH | Standard AXI to hard blocks, no soft reimplementation | AXI protocol checker; no NoC/DDRMC/GT/PCIe link logic in fabric |
| SAF-1..SAF-5 | HIGH | ECC mem, preserved TMR, safe-recovery FSM, parity | ECC pins; `get_cells -filter {DONT_TOUCH==1}`; safe `default`; `report_design_analysis -control_sets` |
| SEC-1..SEC-4 | HIGH | Keys preserved, zeroization kept, constant-time, isolated | `DONT_TOUCH` on key/zeroize cells; constant latency in sim; hierarchy preserved |
| RF-1..RF-4 | HIGH | All SSR samples, aligned I/Q, bounded fanout, FIFO gearbox | stream width vs RFdc; `report_high_fanout_nets`; `report_cdc` across gearbox |
| VID-1..VID-4 | HIGH | SOF/EOL framing, line buf in BRAM, pixel pipeline, video FIFO | video protocol checker; BRAM line buffers; DSP CSC; `report_cdc` pixel↔core |
| PKT-1..PKT-4 | HIGH | TKEEP/TLAST bus, pipelined parse, hashed lookup, header edit | AXI-Stream checker; `report_design_analysis -logic_level_distribution`; table in BRAM |
| DSPD-1..DSPD-4 | HIGH | DSP58 cascade FIR, balanced complex MAC, pipelined CORDIC/FFT | DSP count ≈ taps/butterflies; bounded logic levels; BRAM for FFT storage |
| HSIO-1..HSIO-4 | HIGH | Align before use, elastic FIFO, gearbox, lane deskew | logic gated on `aligned`/`lane_up`; `report_cdc` clean; framing correct in sim |

## Batched verify commands (single-line each)

Lint / elaboration (delegate to the optional `rtl-lint` skill if installed; it writes
`vivado_agentic_ai_reports/rtl-lint/`). Otherwise run it directly — use `-file`, never `-name`:
```tcl
synth_design -top <top> -part <part> -lint -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/lint.rpt
```

Inference summary (one shot):
```tcl
puts "BRAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.BRAM.*}]] URAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.URAM.*}]] DSP:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}]] ASYNC_REG:[llength [get_cells -quiet -hier -filter {ASYNC_REG==TRUE}]] LATCH:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]]"
```

Methodology + CDC + DRC gate:
```tcl
report_methodology -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/methodology.rpt; report_cdc -details -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/cdc.rpt; report_drc -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/drc.rpt
```

Acceptance gate (if installed): run the `versal-rtl-design-advisories` skill → expect **zero** violations.

**Pass criteria:** lint clean, `LATCH==0` (unless intended), expected BRAM/URAM/DSP counts > 0,
`report_cdc` has no unsafe/missing-synchronizer paths, `report_methodology` no new criticals,
advisories (when installed) report zero anti-patterns.

---

## Authoring rule ↔ `rtl-lint` detection rule (single source of truth)

This skill **prevents** at authoring time what `rtl-lint` **detects** post-lint. The two must
not drift: when a `rtl-lint` resolution guide changes, update the paired authoring rule (and
vice versa). `rtl-lint` owns the lint run and its resolution library
(the `rtl-lint` skill's `resolution/` guides); this table is the authoritative mapping between the two ID
spaces. Rule groups with **no** direct lint counterpart are verified by this skill's inference
checks and the `versal-rtl-design-advisories` gate instead.

| Authoring rule(s) (this skill) | `rtl-lint` detection rule(s) | Shared concern |
|--------------------------------|------------------------------|----------------|
| RST-1..RST-5 | RESET-1 (multiple async), RESET-2 (incomplete async), RESET-3 (incomplete sync) | Reset coding / coverage |
| CLK-1..CLK-8 | CLOCK-1 (mixed clock edges) | Clocking / clock edges |
| MEM-1..MEM-5 | INFER (RAM/register inference) | RAM inference (sync read, output reg) |
| FSM-1..FSM-3 | INFER-1 (latch), INFER-2 (incomplete case) | Latch-free next-state / full case |
| GEN-1..GEN-7 | INFER-1 (latch); ASSIGN-1 (overflow/truncation), ASSIGN-2 (signed/unsigned), ASSIGN-3 (shift), ASSIGN-5..10 (undriven/unused/multi-driver/dimension/port), ASSIGN-14 (dup case); QOR-1 (precision loss) | Latches, width/truncation, assignment hygiene |
| DSP-1..DSP-4 | *(no direct lint rule)* | Verified via inference + `versal-rtl-design-advisories` |
| CDC-1..CDC-4 | *(no direct lint rule)* | Verified via `report_cdc` + paired XDC |
| XPM-1..XPM-4 | *(no direct lint rule)* | Verified via `XPM_LIBRARIES` + cell check |
| IF/TD/HB/SAF/SEC/RF/VID/PKT/DSPD/HSIO | *(no direct lint rule)* | Verified via inference / DRC / protocol checkers / advisories |

For the `rtl-lint` side of this mapping, see `resolution/README.md` in the `rtl-lint` skill.
