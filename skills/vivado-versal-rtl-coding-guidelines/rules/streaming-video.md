# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Streaming Video & Image-Pipeline RTL Guidelines (Versal)

Sources: UG934 *AXI4-Stream Video IP and System Design*; PG044/PG278 (AXI4-Stream Video,
Frame Buffer); PG290 (VPSS). Segments: **broadcast & Pro-AV, automotive vision/ADAS,
medical imaging, machine vision, video conferencing**. Apps: scaling, color-space convert,
deinterlace, OSD/mixing, transcoding front-ends, ISP. The recurring module is an
**AXI4-Stream Video** block with line/frame buffering. Inline ❌/✅ + verify.

---

## VID-1 — Use the AXI4-Stream Video framing convention (SOF on TUSER, EOL on TLAST)

**Why:** AMD video IP and the AXI4-Stream Video protocol mark **Start-Of-Frame on
`TUSER[0]`** and **End-Of-Line on `TLAST`**, with one or more **pixels-per-clock** packed in
`TDATA`. Get this framing wrong and every downstream video block loses sync. (UG934; PG044)

❌ **Bad** — ad-hoc framing flags outside the stream
```systemverilog
output logic frame_start, line_end;     // sideband framing — incompatible with video IP
```

✅ **Golden** — standard video stream framing
```systemverilog
// PPC pixels/clock, each pixel BPC*COMP bits
assign m_tuser = sof;                   // Start-Of-Frame
assign m_tlast = eol;                   // End-Of-Line
assign m_tdata = {pix[PPC-1], ..., pix[0]};
// transfer only when accepted:
wire fire = m_tvalid & m_tready;
```

🔍 **Verify:** stream protocol/video checker passes; SOF once per frame, EOL once per line in sim.

---

## VID-2 — Buffer lines in BRAM/URAM, frames in DDR via the NoC — never infer a huge frame array

**Why:** A full frame is megabytes; inferring it as fabric registers/distributed RAM is
impossible. Line buffers (a few lines for filters/scalers) belong in **BRAM/URAM**; full
**frame buffers** go to external DDR through the NoC AXI master (or the Video Frame Buffer
IP). (PG278; memory.md MEM-1..4)

❌ **Bad** — frame stored on-chip in registers
```systemverilog
logic [23:0] frame [0:1920*1080-1];     // ~50 Mb → will not map
```

✅ **Golden** — line buffer in BRAM (sync read + output reg), frame in DDR
```systemverilog
(* ram_style = "block" *) logic [23:0] linebuf [0:N_LINES*WIDTH-1];
always_ff @(posedge clk) begin
  if (we) linebuf[waddr] <= pix_in;     // sync write
  rd0 <= linebuf[raddr]; pix_out <= rd0; // sync read + output register
end
// full frames: AXI4 master to DDR via NoC (HB-1/HB-3)
```

🔍 **Verify:** BRAM/URAM inferred for line buffers, zero giant LUTRAM:
```tcl
puts "BRAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}]] LUTRAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ CLB.LUTRAM.*}]]"
```

---

## VID-3 — Pipeline per-pixel arithmetic; handle backpressure without dropping pixels

**Why:** Color-space conversion, scaling coefficients, and gamma are multiply-heavy and run at
pixel rate. Pipeline them (map multipliers to DSP58) and propagate `TVALID/TREADY` so a
stalled sink stalls the whole line — never drop or duplicate pixels. (UG934; dsp.md, interfaces.md)

❌ **Bad** — single-cycle CSC, ignores ready
```systemverilog
always_ff @(posedge clk) rgb <= csc_matrix(yuv);  // deep mult, no backpressure
```

✅ **Golden** — pipelined CSC with valid/ready propagation and DSP mults
```systemverilog
(* use_dsp = "yes" *) ...
always_ff @(posedge clk) if (m_tready) begin
  s1 <= mul_stage(yuv); s2 <= add_stage(s1); rgb <= clip(s2);  // pipelined, gated by ready
end
```

🔍 **Verify:** DSP inferred for CSC mults; no pixel loss in sim under random `TREADY` stalls.

---

## VID-4 — Cross the pixel clock to the processing/AXI clock with a video FIFO

**Why:** Sensor/HDMI/SDI pixel clocks differ from the core/NoC clock. Bridge with an async
video FIFO (XPM_FIFO), not hand-coded crossing — preserves framing and avoids tearing. (cdc.md,
xpm-macros.md)

🔍 **Verify:** `report_cdc` clean across the pixel↔core boundary; no under/overflow at line rate.

---

## Self-review checklist

- [ ] Framing uses AXI4-Stream Video convention: SOF on `TUSER`, EOL on `TLAST`, PPC in `TDATA`
- [ ] Line buffers in BRAM/URAM (sync read + output reg); full frames in DDR via NoC
- [ ] Per-pixel arithmetic pipelined to DSP58; `TVALID/TREADY` propagated (no pixel drop)
- [ ] Pixel-clock ↔ core-clock crossing via async video FIFO (XPM_FIFO), framing preserved
- [ ] No multi-megabit frame inferred in fabric registers/LUTRAM
