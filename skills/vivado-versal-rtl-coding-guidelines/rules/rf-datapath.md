# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# RF & Wide High-Speed Datapath RTL Guidelines (Versal)

Sources: PG269 *RF Data Converter* (RF-ADC/RF-DAC PL interface); AXI4-Stream; UG949 wide-bus
timing. Segments that demand this: **Versal RF series — wireless / 5G, radar, test &
measurement, SATCOM**, and **Premium networking at 400G+ / SmartNIC** (very wide segmented
buses). The common challenge: many samples per clock packed into one wide AXI-Stream word,
where naive per-sample logic explodes timing and area. Inline ❌/✅ + verify.

---

## RF-1 — Interface the RF-ADC/RF-DAC over AXI4-Stream with the tile's samples-per-word format

**Why:** RF data converters exchange data with the PL as parallel AXI4-Stream words, each
carrying multiple samples (super-sample rate, SSR) per clock at the converter's PL clock.
Your RTL must accept/produce the exact word width and sample packing the RFdc tile uses, with
a correct `TVALID/TREADY` handshake. (PG269 *RF-DAC/ADC Programmable Logic Data Interface*)

❌ **Bad** — assuming one sample per clock
```systemverilog
always_ff @(posedge clk) sample_q <= adc_tdata[15:0];  // drops 7 of 8 SSR samples
```

✅ **Golden** — process all SSR samples in the word in parallel
```systemverilog
localparam SPC = 8;                                  // samples per clock from RFdc config
logic signed [15:0] s [0:SPC-1];
always_comb for (int i=0;i<SPC;i++) s[i] = adc_tdata[i*16 +: 16];
always_ff @(posedge clk) if (adc_tvalid)
  for (int i=0;i<SPC;i++) y[i] <= filter(s[i]);      // parallel per-lane processing
```

🔍 **Verify:** stream width matches the tile; protocol checker clean; no dropped samples in sim.

---

## RF-2 — Process I/Q lanes symmetrically and keep them aligned

**Why:** Complex (I/Q) flows carry interleaved or paired I and Q samples. Treating them
asymmetrically (different pipeline depth, one reset, one not) misaligns the constellation.
Pipeline I and Q identically and keep them in the same valid domain. (PG269 I/Q datapath)

❌ **Bad** — unequal I/Q pipelines → misalignment
```systemverilog
always_ff @(posedge clk) i_q <= i_d;            // 1 stage
always_ff @(posedge clk) {q2,q1} <= {q1,q_d};   // 2 stages → I/Q skew
```

✅ **Golden** — matched I/Q pipelines
```systemverilog
always_ff @(posedge clk) begin
  i_q <= i_d; q_q <= q_d;                        // identical depth, same valid
end
```

🔍 **Verify:** I and Q have equal register depth; sim shows aligned I/Q at the output.

---

## RF-3 — For very wide buses, register/pipeline the spread; don't fan one signal across all lanes

**Why:** At 400G+ networking and high SSR RF, datapaths are hundreds–thousands of bits wide.
A single control/valid driving every lane combinationally becomes a high-fanout, slow net.
Register and replicate control per lane group; pipeline cross-lane reductions. (UG949
high-fanout + TD-1 pipelining)

❌ **Bad** — one enable feeding a 1024-bit datapath combinationally
```systemverilog
always_ff @(posedge clk) if (en) wide_q <= wide_d;  // en fans out to 1024 FFs, 1 control set
```

✅ **Golden** — pipelined, per-group registered control (let tool replicate)
```systemverilog
(* max_fanout = 64 *) logic en_q;
always_ff @(posedge clk) en_q <= en;                // registered, replicable enable
always_ff @(posedge clk) if (en_q) wide_q <= wide_d;
```

🔍 **Verify:** fanout bounded and timing met on the wide path:
```tcl
report_design_analysis -logic_level_distribution -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/wide.rpt; report_high_fanout_nets -max_nets 10
```

---

## RF-4 — Handle gearbox / rate-change with a FIFO, not ad-hoc clock crossing

**Why:** RF and high-speed networking often bridge a converter/SerDes rate to a system rate
(gearboxing, e.g. 64b/66b, SSR↔system). Do it with a proper async/rate-change FIFO
(XPM_FIFO), not hand-rolled pointer logic — which gets CDC and back-pressure wrong. (See
cdc.md / xpm-macros.md; PG269 clocking)

✅ **Golden:** cross the converter PL clock to the system clock through `XPM_FIFO_ASYNC`
(FWFT), sized for the SSR word; apply the paired CDC XDC (references/rtl-xdc-pairing.md).

🔍 **Verify:** `report_cdc` clean across the gearbox; no overflow/underflow in sim at line rate.

---

## Self-review checklist

- [ ] AXI4-Stream width and samples-per-clock match the RFdc tile; all SSR samples processed
- [ ] I and Q lanes have identical pipeline depth and share the same valid domain
- [ ] Wide-bus control/valid is registered and fanout-bounded; cross-lane logic pipelined
- [ ] Rate/gearbox changes use XPM_FIFO with paired CDC constraints, not hand-rolled pointers
- [ ] `report_high_fanout_nets` / logic-level distribution checked on the wide datapath
