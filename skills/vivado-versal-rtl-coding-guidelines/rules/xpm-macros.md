# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# XPM Macros & Primitive-Selection Guidelines (Versal)

Sources: UG895 *Using Xilinx Parameterized Macros*; UG974 *Vivado UltraScale Libraries*
(XPM_MEMORY, XPM_FIFO, XPM_CDC port/parameter reference); UG949 RAM performance. XPMs are
SystemVerilog parameterized macros shipped in `./data/ip/xpm` for the common, error-prone
structures — **memory, ROM, FIFOs, and clock-domain crossings**. Prefer them over
hand-rolled logic whenever the structure is non-trivial. Inline ❌/✅ + verify-Tcl.

---

## XPM-1 — Prefer XPM_MEMORY / XPM_FIFO / XPM_CDC over hand-rolled equivalents

**Why:** These macros are AMD-verified, correctly pipelined, and CDC-safe by construction.
Hand-rolled FIFOs and synchronizers are the most common source of silicon bugs (pointer
CDC, full/empty corner cases, missing ASYNC_REG). Use the macro and parameterize it; only
hand-code when you need something the macro cannot express. (UG895; UG974)

❌ **Bad** — hand-rolled async FIFO with ad-hoc gray pointers and no CDC constraints
```systemverilog
// ~150 lines of pointer logic, easy to get full/empty and CDC wrong
```

✅ **Golden** — instantiate XPM_FIFO_ASYNC, parameters set to intent
```systemverilog
xpm_fifo_async #(
  .FIFO_MEMORY_TYPE("block"), .FIFO_WRITE_DEPTH(512),
  .WRITE_DATA_WIDTH(64), .READ_DATA_WIDTH(64),
  .READ_MODE("fwft"), .CDC_SYNC_STAGES(2),
  .USE_ADV_FEATURES("0707")
) u_fifo (
  .wr_clk(wr_clk), .rd_clk(rd_clk), .rst(wr_rst),
  .din(wr_data), .wr_en(wr_en), .full(full),
  .dout(rd_data), .rd_en(rd_en), .empty(empty)
);
```

🔍 **Verify:** the FIFO maps to BRAM/URAM and `report_cdc` is clean (the macro carries its
own ASYNC_REG + constraints):
```tcl
report_cdc -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/cdc.rpt; puts "FIFO BRAM: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}]]"
```

---

## XPM-2 — Use XPM_MEMORY for RAM/ROM when you want guaranteed mapping + output register

**Why:** `XPM_MEMORY_SPRAM/SDPRAM/TDPRAM/SPROM` expose `MEMORY_PRIMITIVE` (auto/block/
ultra/distributed) and `*_REGISTER` parameters, so you get the output register and the exact
primitive without fighting inference. Ideal when inference is fragile (byte enables, ECC,
deep cascades). (UG974)

✅ **Golden** — single-port URAM with output register via the macro
```systemverilog
xpm_memory_spram #(
  .MEMORY_SIZE(8192*72), .MEMORY_PRIMITIVE("ultra"),
  .ADDR_WIDTH_A(13), .WRITE_DATA_WIDTH_A(72), .READ_DATA_WIDTH_A(72),
  .READ_LATENCY_A(2),          // 2 → output register stage enabled
  .WRITE_MODE_A("read_first")
) u_uram (
  .clka(clk), .ena(en), .wea(we), .addra(addr),
  .dina(din), .douta(dout), .rsta(1'b0), .regcea(1'b1)
);
```

🔍 **Verify:** `URAM` count > 0; no LUTRAM for the large array (same Tcl as MEM-1/MEM-4).

---

## XPM-3 — Primitive-selection decision tree (registers → LUTRAM → BRAM → URAM)

**Why:** Choosing the wrong storage primitive wastes area or fails timing. Pick by depth ×
width and port needs, not habit. (UG949: *Performance Considerations When Implementing RAM*)

```
How big / what shape is the memory?
├─ ≤ ~64 bits, or a small delay line ............ flip-flops / SRL (REGISTER.SRL)
├─ Shallow, async-read-like, ≤ ~256 deep ........ distributed LUTRAM (ram_style="distributed")
├─ Medium (a few Kb – ~1 Mb), sync read ......... BLOCK RAM   (ram_style="block")  + output reg
├─ Deep/wide (≥ ~1–2 Mb), single clock .......... UltraRAM    (ram_style="ultra")  + output reg
└─ Crosses clocks, or needs full/empty .......... XPM_FIFO (async/sync) — never hand-roll
```
Tie-breakers: need true-dual-port + independent clocks → BRAM (URAM is single-clock);
need ECC/byte-write/cascade without inference risk → XPM_MEMORY; ROM → `XPM_MEMORY_SPROM`
or a `case`/initial-file inferred ROM.

🔍 **Verify:** confirm the chosen primitive after synth:
```tcl
puts "FF/SRL:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE=~REGISTER.*}]] LUTRAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE=~CLB.LUTRAM.*}]] BRAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE=~BLOCKRAM.BRAM.*}]] URAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE=~BLOCKRAM.URAM.*}]]"
```

---

## XPM-4 — Enable XPM language support before using the macros

**Why:** Non-project (Tcl) flows must enable XPM libraries or the macros won't elaborate.
(UG895)

✅ **Golden** — in the build script
```tcl
set_property XPM_LIBRARIES {XPM_MEMORY XPM_FIFO XPM_CDC} [current_project]
```
(Project mode auto-includes them; instantiation templates: **Language Templates → XPM**.)

🔍 **Verify:** `synth_design -lint` elaborates the XPM instance without unresolved-module `[Synth 8-*]` errors.

---

## Self-review checklist

- [ ] FIFOs and clock-crossing structures use XPM_FIFO / XPM_CDC, not hand-rolled logic
- [ ] Fragile/large memories use XPM_MEMORY with explicit `MEMORY_PRIMITIVE` + output register
- [ ] Storage primitive chosen via the depth×width decision tree (not by habit)
- [ ] `XPM_LIBRARIES` set in non-project builds
