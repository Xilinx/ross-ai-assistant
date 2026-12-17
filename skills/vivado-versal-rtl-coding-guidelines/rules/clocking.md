# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Clocking Coding Guidelines (Versal)

Sources: UG1387 *Clocking Guidelines*, *Converting Clock Gating to Clock Enable*,
*Using Gated Clocks*, *Gating the Clock Buffer*, *Use Clock Enable Pins of Dedicated Clock
Buffers*, *Inference (BUFG)*; UG949 *Clock Enables*, *Creating Clock Enables*, *Reducing
Clock Skew*; Versal clocking architecture (BUFGCE_DIV / MMCM / DPLL / XPLL / BUFG_GT,
CLOCK_DELAY_GROUP, per-region global-clock budget); PG353 (GTY/GTM GT clocks). Inline ❌/✅
Verilog + verify-Tcl per guideline.

---

## CLK-1 — Use clock enables, not gated clocks, in the fabric

**Why:** A LUT- or AND-gated clock creates skew, fails timing analysis, and wastes a global
clock resource. Versal FFs have a dedicated CE pin — convert any gating condition into a
clock enable on the register. (UG1387: *Converting Clock Gating to Clock Enable*)

❌ **Bad** — clock gated by fabric logic
```systemverilog
wire gated_clk = clk & enable;     // glitch-prone, skewed, unanalyzable
always_ff @(posedge gated_clk)
  q <= d;
```

✅ **Golden** — free-running clock + clock enable
```systemverilog
always_ff @(posedge clk)
  if (enable) q <= d;              // uses the FF's dedicated CE pin
```

🔍 **Verify:** there must be no LUT driving a clock pin; the enable becomes a control set:
```tcl
foreach c [get_pins -hier -filter {IS_CLOCK && DIRECTION==IN}] { set src [get_cells -of [get_nets -of $c]]; if {[get_property PRIMITIVE_GROUP $src] eq "LUT"} { puts "WARN gated clock at $c" } }
```

---

## CLK-2 — Drive a real clock through a global buffer (BUFG), not fabric

**Why:** Vivado auto-inserts a BUFG for clock structures, but only when the source is
recognized as a clock. Deriving a "clock" by registering or dividing in fabric and then
clocking other logic with it bypasses the global network → huge skew. Use a clock enable,
an MMCM/PLL/DPLL output, or `BUFGCE_DIV` for division. (UG1387: *Inference*; UG949 *Reducing Clock Skew*)

❌ **Bad** — divide-by-2 "clock" generated in fabric
```systemverilog
always_ff @(posedge clk) clk_div2 <= ~clk_div2;
always_ff @(posedge clk_div2) q <= d;   // clk_div2 routed on fabric → skew
```

✅ **Golden** — keep one clock, gate the slow domain with a toggling enable
```systemverilog
always_ff @(posedge clk) tick_div2 <= ~tick_div2;   // enable pulse, not a clock
always_ff @(posedge clk)
  if (tick_div2) q <= d;                             // single clock domain
```
(For a true divided clock, instantiate `BUFGCE_DIV` / MMCM rather than fabric division.)

🔍 **Verify:** the design should not contain fabric-sourced clock nets:
```tcl
puts "Fabric clocks: [llength [get_clocks -quiet -filter {SOURCE_PINS == \"\"}]]"; report_clock_networks -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/clk_net.rpt
```

---

## CLK-3 — When gating is truly required, use the buffer clock-enable pin

**Why:** If a clock genuinely must stop (power), use the dedicated `CE` pin of a global
clock buffer (`BUFGCE`) instead of fabric gating. The enable is glitch-free and the clock
stays on the global network. (UG1387: *Use Clock Enable Pins of Dedicated Clock Buffers*,
*Gating the Clock Buffer*)

❌ **Bad** — fabric AND gate to stop the clock
```systemverilog
wire clk_en_gated = clk & power_en;   // not glitch-free
```

✅ **Golden** — instantiate BUFGCE and drive its CE
```systemverilog
BUFGCE u_bufgce (
  .I  (clk_in),
  .CE (power_en),     // glitch-free enable on the global buffer
  .O  (clk_gated)
);
```

🔍 **Verify:**
```tcl
puts "BUFGCE: [llength [get_cells -hier -filter {REF_NAME =~ BUFGCE*}]]"
```

---

## CLK-4 — Keep enables simple; let the tool build the clock-enable network

**Why:** Wide, deeply-combinational enable expressions create large control sets and high
fan-out. Register the enable, or split it, so each register sees a clean CE.
(UG949: *Creating Clock Enables*, *Control Signals and Control Sets*)

❌ **Bad** — heavy combinational enable replicated across many FFs
```systemverilog
always_ff @(posedge clk)
  if ((a|b)&c&~d&(e^f)) bus_q <= bus_d;   // big control set on a wide bus
```

✅ **Golden** — register the enable once, reuse it
```systemverilog
logic en_q;
always_ff @(posedge clk) en_q <= (a|b)&c&~d&(e^f);
always_ff @(posedge clk)
  if (en_q) bus_q <= bus_d;               // clean, shared CE
```

🔍 **Verify:** fewer/larger control sets:
```tcl
report_control_sets -verbose -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/control_sets.rpt
```

---

## CLK-5 — Power: prefer clock enables and BUFGCE for dynamic power, not fabric gating

**Why:** Clock enables (and stopping a clock at the dedicated buffer with `BUFGCE`) reduce
dynamic power without the skew/timing hazards of fabric clock gating. For coarse, safe power
reduction, gate the clock at the buffer; for fine-grained, use FF clock enables. This keeps
the clock tree clean while still saving toggling power. (UG949 Clock Enables; UG1387 Gating
the Clock Buffer)

✅ **Golden** — coarse power gating at the dedicated buffer
```systemverilog
BUFGCE u_bufgce (.I(clk_in), .CE(block_active), .O(clk_block));  // stops clock to idle block
```
Drive `CE` from a registered, glitch-free enable. Avoid fabric AND-gated clocks (skew, holds).

🔍 **Verify:** clock reaches the block through a `BUFGCE`, not a LUT:
```tcl
puts "BUFGCE:[llength [get_cells -hier -filter {REF_NAME =~ BUFGCE*}]]"
```

---

## CLK-6 — Generate derived clocks with Versal clock primitives, never fabric

**Why:** On Versal a divided, phase-shifted, or frequency-synthesized clock must come from a
dedicated primitive — **`BUFGCE_DIV`** (integer divide), **MMCM/DPLL/XPLL** (synthesis,
phase, deskew) — driven onto a global buffer. Fabric-generated clocks bypass the clock tree,
are unanalyzable, and burn a global resource. Versal clock-modifying blocks live in the
clock regions; instantiate them (or the Clocking Wizard IP) rather than coding division in
logic. (UG1387: *Inference (BUFG)*; Versal clocking architecture)

❌ **Bad** — divided clock built in fabric
```systemverilog
always_ff @(posedge clk) clk_div4 <= (cnt==2'd3) ? ~clk_div4 : clk_div4;  // fabric clock
```

✅ **Golden** — integer divide on a dedicated buffer
```systemverilog
BUFGCE_DIV #(.BUFGCE_DIVIDE(4)) u_div (.I(clk_in), .CE(1'b1), .CLR(1'b0), .O(clk_div4));
```
For non-integer ratios, phase shift, or jitter filtering, instantiate an MMCM/DPLL/XPLL
(Clocking Wizard) output instead.

🔍 **Verify:** derived clocks originate from a clock primitive, not fabric:
```tcl
foreach c [get_clocks -quiet] { puts "$c src=[get_property -quiet SOURCE_PINS $c]" }; puts "DIV/MMCM/PLL: [llength [get_cells -hier -filter {REF_NAME =~ BUFGCE_DIV* || REF_NAME =~ MMCM* || REF_NAME =~ *PLL*}]]"
```

---

## CLK-7 — Bring transceiver / hard-block clocks in on the right buffer

**Why:** A GT (GTY/GTM) recovered/user clock, and other hard-block output clocks, must enter
the fabric through the matching dedicated buffer — **`BUFG_GT`** for GT clocks — not a generic
route or fabric. Using the wrong buffer (or none) adds skew, fails the Versal clock rules, and
can leave the clock unconstrained. Keep the GT user clock on `BUFG_GT`, and cross into the
system domain with a proper CDC (see `rules/cdc.md`). (PG353 GTY/GTM; UG1387 clocking)

✅ **Golden** — GT user clock on its dedicated buffer
```systemverilog
BUFG_GT u_gt_bufg (.I(gt_txoutclk), .CE(1'b1), .CLR(1'b0), .CEMASK(1'b0), .CLRMASK(1'b0),
                   .DIV(3'd0), .O(gt_usrclk));   // GT clock stays on the GT clock network
```

🔍 **Verify:** GT clocks use `BUFG_GT`:
```tcl
puts "BUFG_GT: [llength [get_cells -hier -filter {REF_NAME =~ BUFG_GT*}]]"
```

---

## CLK-8 — Respect the Versal global-clock budget; group related clocks

**Why:** Each Versal clock region has a finite number of global clock tracks. Needless
distinct clocks (unnecessary MMCM outputs, one-off divided clocks, redundant buffers) exhaust
the budget and force routing detours / clock-placement failures. Reuse clocks, prefer clock
enables over new domains, and keep clocks that must stay phase-aligned in a
**`CLOCK_DELAY_GROUP`** so the tool balances their roots. (UG949 *Reducing Clock Skew*;
UG1387 clocking)

✅ **Golden** — align related generated clocks with a delay group (XDC)
```tcl
set_property CLOCK_DELAY_GROUP core_grp [get_nets {clk_core_net clk_core_div2_net}]
```
Keep the global-clock count per region within budget; collapse look-alike clocks into one
clock + enables where behavior allows.

🔍 **Verify:** count distinct global clocks and check for over-allocation:
```tcl
puts "Global clocks: [llength [get_clocks -quiet]]  BUFGCE/DIV/GT: [llength [get_cells -hier -filter {REF_NAME =~ BUFGCE* || REF_NAME =~ BUFGCE_DIV* || REF_NAME =~ BUFG_GT*}]]"; report_clock_utilization -quiet -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/clk_util.rpt
```

---

## Self-review checklist

- [ ] No fabric-gated clocks — gating conditions are coded as clock enables
- [ ] No clocks generated by fabric registers/dividers; use BUFGCE_DIV/MMCM/DPLL/XPLL
- [ ] Genuine clock stops use BUFGCE.CE, not fabric AND gates
- [ ] Enable expressions are registered/simple to keep control sets small
- [ ] Power: idle blocks gated at BUFGCE / via clock enables, never fabric AND gates
- [ ] GT / hard-block clocks enter on the dedicated buffer (BUFG_GT), not fabric
- [ ] Global-clock count kept within the per-region budget; phase-aligned clocks share a CLOCK_DELAY_GROUP
