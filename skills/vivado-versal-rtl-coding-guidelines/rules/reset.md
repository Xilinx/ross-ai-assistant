# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Reset Coding Guidelines (Versal)

Sources: UG1387 *Resets*, *Tips for Control Signals*, *Reset and Clock Enable Precedence*,
*Reset Coding Example — Multiplier*; UG949 *When and Where to Use a Reset*, *Synchronous vs
Asynchronous Reset*. Every guideline below ships an inline ❌ bad / ✅ golden Verilog pair
and a verify-Tcl snippet.

---

## RST-1 — Prefer synchronous resets; never mix reset types in one pipeline

**Why:** Versal flip-flops natively support synchronous reset. An asynchronous reset that
must be removed (e.g. on a DSP/BRAM pipeline) costs extra fabric registers and LUTs and
blocks register packing into DSP58/BRAM. Mixing sync and async reset across stages of one
pipeline forces fabric registers and degrades QoR.
(UG1387: *Reset Coding Example — Multiplier Pipeline Registers with Synchronous and Asynchronous Reset*)

❌ **Bad** — async reset on a pipeline that targets a DSP/BRAM
```systemverilog
always_ff @(posedge clk or negedge arst_n)   // async → cannot pack into DSP58
  if (!arst_n) acc_q <= '0;
  else         acc_q <= a_q * b_q;
```

✅ **Golden** — synchronous reset, one reset type for the whole pipeline
```systemverilog
always_ff @(posedge clk)
  if (rst)  acc_q <= '0;          // sync reset → packs into DSP58 P register
  else      acc_q <= a_q * b_q;
```

🔍 **Verify:** after synth, DSP packing should be full —
`get_property AREG [get_cells <dsp>]` etc. should read 1, and there should be no extra
fabric FFs feeding the DSP:
```tcl
foreach d [get_cells -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}] { puts "$d A[get_property AREG $d] B[get_property BREG $d] M[get_property MREG $d] P[get_property PREG $d]" }
```

---

## RST-2 — Code reset before clock-enable in the if/else

**Why:** AMD registers give set/reset precedence over clock enable. Testing the enable
first forces the reset into the data path and creates additional logic.
(UG1387: *Reset and Clock Enable Precedence*)

❌ **Bad** — enable tested first
```systemverilog
always_ff @(posedge clk)
  if (ce)        q <= d;
  else if (rst)  q <= 1'b0;   // reset now competes with data → extra LUT
```

✅ **Golden** — reset first, then enable
```systemverilog
always_ff @(posedge clk)
  if (rst)       q <= 1'b0;
  else if (ce)   q <= d;
```

🔍 **Verify:** the FF should have a clean reset control set and no LUT on its D input
emulating the precedence:
```tcl
get_property CONTROL_SETS [get_cells -hier -filter {NAME =~ *q_reg*}]
```

---

## RST-3 — Question every global reset; minimize reset fan-out

**Why:** Not all registers need a reset. Datapath/pipeline registers usually self-flush
after a few cycles. Resetting them adds a high-fanout reset net, extra routing, and can
block shift-register (SRL) and DSP/BRAM inference. Reset only control-path registers
(FSM state, counters that gate behavior, output-valid flags).
(UG1387: *Issues When Trying to Eliminate Reset in HDL Code*; UG949: *When and Where to Use a Reset*)

❌ **Bad** — reset on a pure datapath shift register (blocks SRL inference)
```systemverilog
always_ff @(posedge clk)
  if (rst) {d2,d1,d0} <= '0;
  else     {d2,d1,d0} <= {d1,d0,din};   // reset prevents SRL16/SRL32 packing
```

✅ **Golden** — no reset on the datapath pipeline; rely on flush + FF INIT
```systemverilog
always_ff @(posedge clk)
  {d2,d1,d0} <= {d1,d0,din};            // free to map to one SRL
```

🔍 **Verify:** the delay line should map to SRL, not discrete resettable FFs:
```tcl
puts "SRL: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ REGISTER.SRL.*}]]"
```

---

## RST-4 — Keep clock/enable/reset polarities consistent; never set and reset the same FF

**Why:** No Versal flip-flop primitive has both a set and a reset. Describing both, or
mixing active-high and active-low control polarities, forces extra LUTs to emulate the
missing behavior. Pick one reset polarity (active-high internally is simplest) and one
clock edge for the whole design.
(UG1387: *Tips for Control Signals*; UG901: *Flip-Flops, Registers, and Latches*)

❌ **Bad** — both set and reset on one register
```systemverilog
always_ff @(posedge clk)
  if (set)       q <= 1'b1;
  else if (rst)  q <= 1'b0;   // FF needs both S and R → emulated in LUTs
  else           q <= d;
```

✅ **Golden** — single reset; derive the constant from data
```systemverilog
always_ff @(posedge clk)
  if (rst)  q <= 1'b0;
  else      q <= set ? 1'b1 : d;
```

🔍 **Verify:** no LUT2/LUT3 sitting on the FF control pins; control set count is low:
```tcl
report_control_sets -verbose -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/control_sets.rpt
```

---

## RST-5 — If an asynchronous reset is unavoidable, synchronize its deassertion

**Why:** Asynchronous assertion is fine, but asynchronous *deassertion* near a clock edge
causes metastability/recovery failures. Use an async-assert / sync-deassert reset
synchronizer per clock domain. (UG1387: *Tips for Control Signals*; UG949 *Resets*)

❌ **Bad** — raw async reset used directly, deassertion not synchronized
```systemverilog
always_ff @(posedge clk or posedge arst)
  if (arst) q <= '0; else q <= d;          // arst release can violate recovery
```

✅ **Golden** — async-assert, sync-deassert synchronizer drives an internal reset
```systemverilog
(* ASYNC_REG = "TRUE" *) logic rst_meta, rst_sync;
always_ff @(posedge clk or posedge arst)
  if (arst) {rst_sync, rst_meta} <= 2'b11;
  else      {rst_sync, rst_meta} <= {rst_meta, 1'b0};

always_ff @(posedge clk)                   // consumers use the synchronized reset
  if (rst_sync) q <= '0; else q <= d;
```

🔍 **Verify:** the two reset-sync flops carry ASYNC_REG and survive optimization:
```tcl
get_property ASYNC_REG [get_cells -hier -filter {NAME =~ *rst_meta* || NAME =~ *rst_sync*}]
```

---

## Self-review checklist

- [ ] One reset type (prefer synchronous) across each pipeline — no sync/async mix
- [ ] Reset coded **before** clock-enable in every if/else
- [ ] Datapath/pipeline registers are not reset unless functionally required
- [ ] One reset polarity and one clock edge design-wide; no FF with both set and reset
- [ ] Any async reset has an async-assert / sync-deassert synchronizer (ASYNC_REG)
