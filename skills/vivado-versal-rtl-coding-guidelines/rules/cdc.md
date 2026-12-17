# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Clock-Domain Crossing (CDC) Coding Guidelines (Versal)

Sources: UG901 *ASYNC_REG*, *ASYNC_REG Verilog Example*; UG949 CDC and *Resets*; UG1387
*Tips for Control Signals* (synchronize async-reset deassertion). For multi-bit and bus
crossings, prefer the verified XPM_CDC macros (UG974) over hand-rolled logic. Inline ❌/✅
Verilog + verify-Tcl per guideline.

---

## CDC-1 — Cross a single-bit control with a two-flop synchronizer marked ASYNC_REG

**Why:** A signal sampled across asynchronous clocks can go metastable. A two- (or three-)
flop synchronizer resolves it; `ASYNC_REG=TRUE` keeps the flops together, prevents
optimization/replication, and tells the placer to pack them for best MTBF. (UG901: *ASYNC_REG*)

❌ **Bad** — single flop, no attribute → metastability propagates downstream
```systemverilog
always_ff @(posedge clk_dst) sig_dst <= sig_src;   // one stage, unprotected
```

✅ **Golden** — two-flop synchronizer with ASYNC_REG
```systemverilog
(* ASYNC_REG = "TRUE" *) logic [1:0] sync_ff;
always_ff @(posedge clk_dst)
  sync_ff <= {sync_ff[0], sig_src};
assign sig_dst = sync_ff[1];
```

🔍 **Verify:** the synchronizer flops carry ASYNC_REG and were not merged away:
```tcl
get_property ASYNC_REG [get_cells -hier -filter {NAME =~ *sync_ff*}]; report_cdc -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/cdc.rpt
```

---

## CDC-2 — Never synchronize a multi-bit bus bit-by-bit; use handshake or async FIFO

**Why:** Independently synchronizing each bit of a bus lets bits arrive on different
cycles → data incoherence. Cross a single "valid" with a synchronizer and capture the
(stable) bus on the destination side, or use an asynchronous FIFO / XPM_CDC_HANDSHAKE.
(UG949 CDC; UG974 XPM_CDC)

❌ **Bad** — every bus bit through its own 2-FF sync
```systemverilog
(* ASYNC_REG="TRUE" *) logic [7:0] d_meta, d_dst;
always_ff @(posedge clk_dst) begin
  d_meta <= data_src;          // 8 independent crossings → skewed/incoherent
  d_dst  <= d_meta;
end
```

✅ **Golden** — synchronize the control, latch the stable data (MCP/handshake)
```systemverilog
(* ASYNC_REG="TRUE" *) logic [1:0] vld_sync;
always_ff @(posedge clk_dst) vld_sync <= {vld_sync[0], src_valid};
always_ff @(posedge clk_dst)
  if (vld_sync[1]) data_dst <= data_src;   // bus stable while valid is high
```
For streaming data, instantiate an async FIFO / `XPM_CDC_HANDSHAKE` instead.

🔍 **Verify:** `report_cdc` shows recognized (safe) crossings, no unsynchronized bus paths:
```tcl
report_cdc -details -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/cdc.rpt
```

---

## CDC-3 — Use gray-coded pointers across clocks in async FIFOs

**Why:** A binary count crossing clocks can be sampled mid-transition with multiple bits
changing → a wrong value. Gray code changes one bit per step, so a metastable sample is at
most off by one — safe for FIFO full/empty generation. (UG949 CDC)

❌ **Bad** — binary write pointer synchronized into the read domain
```systemverilog
(* ASYNC_REG="TRUE" *) logic [4:0] wptr_bin_sync [0:1];
// multi-bit binary pointer → multiple bits change at once, unsafe
```

✅ **Golden** — convert to gray, synchronize, convert back
```systemverilog
logic [4:0] wptr_bin, wptr_gray;
assign wptr_gray = wptr_bin ^ (wptr_bin >> 1);          // bin → gray

(* ASYNC_REG="TRUE" *) logic [4:0] wgray_s1, wgray_s2;
always_ff @(posedge clk_rd) {wgray_s2, wgray_s1} <= {wgray_s1, wptr_gray};
```

🔍 **Verify:** crossing flops are ASYNC_REG; FIFO pointer paths recognized by report_cdc.

---

## CDC-4 — Synchronize asynchronous reset deassertion per clock domain

**Why:** Async assertion is fine, but releasing an async reset near a clock edge violates
recovery/removal. Use an async-assert / sync-deassert synchronizer in each domain (see
RST-5 in `reset.md`). (UG1387: *Tips for Control Signals*)

✅ **Golden** — see [reset.md](reset.md) RST-5 (reset synchronizer with ASYNC_REG).

🔍 **Verify:** `report_cdc` lists no asynchronous reset crossings without a synchronizer.

---

## Self-review checklist

- [ ] Every single-bit async crossing uses a ≥2-flop synchronizer with `ASYNC_REG="TRUE"`
- [ ] No multi-bit bus is synchronized bit-by-bit — use valid+capture, handshake, or async FIFO
- [ ] Async-FIFO pointers are gray-coded across the clock boundary
- [ ] Async-reset deassertion is synchronized per domain
- [ ] `report_cdc` is clean (no unrecognized/unsynchronized crossings)
