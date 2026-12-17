# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# UG Section Index — Versal RTL Coding Guidelines

Maps each rule topic to the authoritative AMD documentation section. Use `vivado_doc_search`
to pull the live text when authoring or justifying a fix.

> **Documentation baseline: Vivado 2025.1.** The UG/PG section names below track the 2025.1
> release; the guidelines apply to **Vivado 2024.1 and later** (2025.1+ recommended for full
> Versal inference). Do **not** cite per-file document versions elsewhere in the skill — this
> is the single pinned baseline. When a section is renamed in a newer release, update it here
> only.

## UG1387 — Versal Adaptive SoC HW/IP/Platform Development Methodology
RTL Coding Guidelines chapter:
- Resets · Tips for Control Signals · When and Where to Use a Reset
- Reset and Clock Enable Precedence
- Reset Coding Example — Multiplier Pipeline Registers with Sync and Async Reset
- Issues When Trying to Eliminate Reset in HDL Code
- Checking for Reset Signals on the Address/Read-Data Registers
- Reset Guidelines for DFX Use Cases
- Converting Clock Gating to Clock Enable · Using Gated Clocks · Gating the Clock Buffer
- Use Clock Enable Pins of Dedicated Clock Buffers · Inference (BUFG)
- Scenarios Preventing Block RAM Output Register Inference
- Checking for Multi-Fanout on the Output of Read Data Registers
- Checking for Feedback Structures in Registers
- Balance Pipeline Depth and SRL Usage · Replicate High-Fanout Net Drivers

## UG949 — UltraFast Design Methodology
- Control Signals and Control Sets · Reduce the Number of Control Sets · Reducing Control Sets
- Resets · Synchronous Reset vs Asynchronous Reset
- Reset Coding Example — Multiplier with Synchronous / Asynchronous Reset
- Clock Enables · Creating Clock Enables · Reducing Clock Skew
- Performance Considerations When Implementing RAM
- Allow Register Replication · Limit High-Fanout Nets in Congested Areas

## UG901 — Vivado Design Suite User Guide: Synthesis (HDL Coding Techniques)
- Flip-Flops, Registers, and Latches · Coding Guidelines
- Single-Port / Simple-Dual-Port Block RAM templates (Write-First / Read-First / No-Change)
- RAM_STYLE attribute · CASCADE_HEIGHT (Versal/UltraScale BRAM+URAM cascade control)
- Inferring UltraRAM (same clock both ports · TDP = NO_CHANGE only · 0-reset SRVAL · pipeline = rows+columns)
- MAX_FANOUT (local medium/low-fanout only; not global high-fanout nets)
- One-Hot / Gray / Johnson / Sequential State Encoding · FSM_ENCODING (+ Verilog Example)
- ASYNC_REG (+ Verilog Example)

## UG974 — Vivado UltraScale Libraries (XPM)
- XPM_CDC_* (single, handshake, async FIFO) for verified multi-bit crossings
- XPM_MEMORY_* / XPM_FIFO_* parameterized macros

## UG895 — Using Xilinx Parameterized Macros
- Enabling XPM libraries (`set_property XPM_LIBRARIES`); XPM_MEMORY/XPM_FIFO/XPM_CDC usage

## UG903 — Using Constraints (RTL ↔ XDC pairing)
- `set_max_delay -datapath_only`, `set_bus_skew`, `set_false_path`, `set_multicycle_path` for CDC

## UG1037 — AXI Reference / AXI protocol (ARM IHI 0022)
- ready/valid handshake rules, AXI4 / AXI4-Lite / AXI4-Stream channel behavior

## Versal hard-block IP guides
- PG313 (NoC) · UG1273/PG358 (AI Engine) · PG347 (DDRMC) · PG353 (GTY/GTM) · PG346/CPM (PCIe)

## Safety, reliability & security
- AM007 *Versal Memory Resources* — UltraRAM / Block RAM ECC
- UG901 `DONT_TOUCH` — preserve TMR / key logic from optimization
- WP462 — SEU resilience and mitigation (config scrubbing)
- ISO 26262 / DO-254 — functional-safety RTL context (automotive / AI Edge / aerospace)

## RF & wide datapath
- PG269 *RF Data Converter* — RF-ADC/RF-DAC PL AXI4-Stream, samples-per-clock (SSR), I/Q
- UG949 high-fanout / wide-bus timing for 400G+ networking

## Domain datapaths (segment-specific)
- UG934 / PG044 / PG278 — AXI4-Stream Video framing (SOF/EOL), frame/line buffers (video)
- PG314 (MRMAC) / PG203 (CMAC) / VitisNetP4 — Ethernet packet bus, TKEEP/TLAST (networking)
- PG242 (JESD204C) / PG074 (Aurora 64B66B) — alignment, elastic buffer, gearbox, deskew
- PG109 (FFT) / PG149 (FIR) / AM004 — DSP building-block behavior (wireless / radar)

## AM004 — Versal DSP58 Architecture Manual
- DSP58 register packing (AREG/BREG/MREG/PREG) · PATTERNDETECT · NEGATE port

## Topic → primary section quick map
| Topic | Primary | Backup |
|-------|---------|--------|
| reset | UG1387 Resets / Precedence | UG949 Resets |
| clocking | UG1387 Converting Clock Gating to Clock Enable | UG949 Clock Enables |
| memory | UG901 BRAM templates | UG1387/UG949 BRAM output register |
| dsp | UG949 Multiplier sync-reset example | AM004 / advisories |
| fsm | UG901 FSM_ENCODING | — |
| cdc | UG901 ASYNC_REG | UG974 XPM_CDC |
| general | UG949 Control Sets / High-Fanout | UG901 Coding Guidelines |
| xpm-macros | UG895 / UG974 | — |
| interfaces | UG1037 AXI Reference / AXI protocol | UG949 Control Signals |
| timing-driven | UG949 Check Inferred Logic / Balance Pipeline & SRL | UG901 retiming |
| versal-hardblocks | UG1387 / PG313 / UG1273 / PG347 / PG353 / PG346 | reactive debug skills |
| safety-reliability | AM007 ECC / UG901 DONT_TOUCH / WP462 SEU | ISO 26262 / DO-254 |
| security | UG901 DONT_TOUCH / Versal security methodology | — |
| rf-datapath | PG269 RF Data Converter | UG949 high-fanout / wide-bus |
| streaming-video | UG934 / PG044 / PG278 | broadcast / automotive vision |
| packet-processing | PG314 MRMAC / PG203 CMAC / VitisNetP4 | data center / networking |
| dsp-datapath | AM004 / PG149 FIR / PG109 FFT | wireless / radar |
| high-speed-io | PG242 JESD204C / PG074 Aurora | RF / defense / broadcast SDI |
