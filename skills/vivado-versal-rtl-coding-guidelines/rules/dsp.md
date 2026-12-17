# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# DSP58 Coding Guidelines (Versal)

Sources: UG1387 *Reset Coding Example — Multiplier*, *Balance Pipeline Depth and SRL Usage*,
*Inference*; UG949 *Reset Coding Example — Multiplier with Synchronous/Asynchronous Reset*;
AM004 *Versal DSP58 Architecture*. For DSP58-specific anti-patterns (NEGATE, pattern detect,
mixed inferred/instantiated cascade, P→C feedback PREG, INT8 constants) reuse the
**versal-rtl-design-advisories** skill — this file covers the authoring templates.
Inline ❌/✅ Verilog + verify-Tcl per guideline.

---

## DSP-1 — Pipeline the multiplier so all DSP58 registers pack (AREG/BREG/MREG/PREG)

**Why:** DSP58 has input (A/B), multiply (M), and output (P) registers. Provide the matching
pipeline stages in RTL so synthesis packs them inside the DSP — giving max Fmax with zero
fabric cost. Too few stages leaves the DSP under-pipelined and slow.
(UG949: *Reset Coding Example — Multiplier with Synchronous Reset*, AREG/BREG=1, MREG=1, PREG=1)

❌ **Bad** — single-stage multiply, no pipeline → MREG/PREG unused, low Fmax
```systemverilog
always_ff @(posedge clk)
  p_q <= a * b;                 // only one register; DSP runs slow
```

✅ **Golden** — input + multiply + output registers all present
```systemverilog
logic [26:0] a_q;  logic [17:0] b_q;
logic [44:0] m_q;  logic [44:0] p_q;
always_ff @(posedge clk) begin
  a_q <= a;  b_q <= b;          // AREG/BREG
  m_q <= a_q * b_q;             // MREG
  p_q <= m_q;                   // PREG
end
```

🔍 **Verify:** all four DSP58 registers are enabled:
```tcl
foreach d [get_cells -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}] { puts "$d A[get_property AREG $d] B[get_property BREG $d] M[get_property MREG $d] P[get_property PREG $d]" }
```

---

## DSP-2 — Use one reset type (synchronous) on the whole DSP pipeline

**Why:** A mix of sync and async reset across the multiplier pipeline forces fabric
registers for some stages — UG1387 shows this adds up to 32 extra fabric registers and
leaves AREG/BREG=0. A single synchronous reset lets every stage pack into the DSP58.
(UG1387: *Reset Coding Example — Multiplier Pipeline Registers with Synchronous and Asynchronous Reset*)

❌ **Bad** — async reset on inputs, sync on output (mixed)
```systemverilog
always_ff @(posedge clk or negedge arst_n)
  if (!arst_n) {a_q,b_q} <= '0;            // async → fabric regs
  else         {a_q,b_q} <= {a,b};
always_ff @(posedge clk)
  if (rst) p_q <= '0; else p_q <= a_q*b_q; // sync
```

✅ **Golden** — synchronous reset everywhere (or no reset on datapath stages)
```systemverilog
always_ff @(posedge clk)
  if (rst) begin a_q<='0; b_q<='0; m_q<='0; p_q<='0; end
  else     begin a_q<=a; b_q<=b; m_q<=a_q*b_q; p_q<=m_q; end
```

🔍 **Verify:** no fabric FFs feeding the DSP, full packing (same Tcl as DSP-1).

---

## DSP-3 — Infer pattern-detect with a direct equality, not an if/else

**Why:** The DSP58 pattern detector is inferred from a direct comparison. Wrapping it in a
conditional assignment hides the pattern and forces fabric compare logic.
(See advisories D1; UG1387 *Inference*)

❌ **Bad**
```systemverilog
always_ff @(posedge clk)
  if (p_q == PATTERN) patdet <= 1'b1;
  else                patdet <= 1'b0;
```

✅ **Golden**
```systemverilog
always_ff @(posedge clk)
  patdet <= (p_q == PATTERN);      // maps to DSP58 PATTERNDETECT
```

🔍 **Verify:** `get_property -quiet USE_PATTERN_DETECT [get_cells <dsp>]` is enabled, and no
fabric comparator on the P bus.

---

## DSP-4 — Keep wide arithmetic in DSP, but control fabric vs DSP explicitly

**Why:** Timing-driven inference may pull small adders into DSP or push wide ops to fabric
unexpectedly. Use `use_dsp` to pin intent. Also balance pipeline depth against SRL usage so
you don't over-register. (UG1387: *Balance Pipeline Depth and SRL Usage*; advisories D4/D8)

❌ **Bad** — large multiply-add left to chance; small counter pulled into a DSP
```systemverilog
assign y = a*b + c*d + e*f;       // unpipelined, mapping ambiguous
```

✅ **Golden** — force DSP for the macc, keep trivial logic in fabric
```systemverilog
(* use_dsp = "yes" *) logic [47:0] y_q;
always_ff @(posedge clk) y_q <= a*b + c*d + e*f;   // pipelined DSP cascade

(* use_dsp = "no" *) logic [3:0] small_cnt;        // stays in fabric
```

🔍 **Verify:** DSP count matches intent and small logic stayed in fabric:
```tcl
puts "DSP: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}]]"
```

---

## Self-review checklist

- [ ] Multiplier/MACC pipelines provide A/B, M, and P stages (all four DSP regs pack)
- [ ] One reset type (synchronous) across the DSP pipeline — no sync/async mix
- [ ] Pattern detect coded as a direct equality, not an if/else
- [ ] `use_dsp` set where fabric-vs-DSP mapping must be controlled
- [ ] For NEGATE / mixed cascade / P→C feedback / INT8 — checked via versal-rtl-design-advisories (if installed)
