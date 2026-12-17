# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# General RTL Coding Guidelines (Versal)

Sources: UG901 *Flip-Flops, Registers, and Latches*, *Coding Guidelines*; UG949 *Control
Signals and Control Sets*, *Reduce the Number of Control Sets*, *Replicate High-Fanout Net
Drivers*, *Allow Register Replication*, *Limit High-Fanout Nets*, *Checking for Feedback
Structures in Registers*. Inline ❌/✅ Verilog + verify-Tcl per guideline.

---

## GEN-1 — Avoid inferred latches: assign every output on every path

**Why:** An incomplete `if`/`case` in a combinational block infers a latch — which is hard
to time, sensitive to glitches, and usually a bug. Use `always_comb`, default-assign all
outputs, and provide `else`/`default`. (UG901: *Flip-Flops, Registers, and Latches*)

❌ **Bad** — missing else → latch on `y`
```systemverilog
always_comb
  if (sel) y = a;          // no else → y holds → latch
```

✅ **Golden** — default assignment covers all paths
```systemverilog
always_comb begin
  y = b;                   // default
  if (sel) y = a;
end
```

🔍 **Verify:** zero latches inferred:
```tcl
puts "LATCH: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]]"
```

---

## GEN-2 — Match operand widths; size constants and intermediates explicitly

**Why:** Width mismatches cause silent truncation or unintended sign/zero extension, and
produce `[Synth 8-327]`-class warnings. Size literals, declare intermediate results wide
enough, and be explicit about signedness. (UG901: *Coding Guidelines*)

❌ **Bad** — sum truncated to 8 bits, carry lost
```systemverilog
logic [7:0] a, b, sum;
assign sum = a + b;        // 9-bit result truncated into 8-bit sum
```

✅ **Golden** — widen the result, size the literal
```systemverilog
logic [7:0] a, b;
logic [8:0] sum;
assign sum = {1'b0, a} + {1'b0, b};   // carry preserved
```

🔍 **Verify:** no width warnings in the synth log:
```tcl
puts "Check synth log for [Synth 8-327]/width warnings"
```

---

## GEN-3 — Use non-blocking (`<=`) for sequential, blocking (`=`) for combinational

**Why:** Mixing assignment styles causes simulation/synthesis mismatches and race-like
behavior. Sequential `always_ff` uses `<=`; combinational `always_comb` uses `=`. Never
assign the same signal from two processes. (UG901: *Coding Guidelines*)

❌ **Bad** — blocking in a clocked block creates ordering bugs
```systemverilog
always_ff @(posedge clk) begin
  a = b;                   // blocking in sequential logic
  c = a;                   // sees NEW a this cycle — sim/synth mismatch risk
end
```

✅ **Golden**
```systemverilog
always_ff @(posedge clk) begin
  a <= b;
  c <= a;                  // pipeline: c gets OLD a
end
```

🔍 **Verify:** behavior matches RTL intent in simulation; lint flags mixed styles.

---

## GEN-4 — Reduce control sets: share enables/resets, don't reset the datapath

**Why:** Each unique {clock, enable, reset} triple is a *control set*. Too many control
sets fragment slices/CLBs and hurt utilization and timing. Share a common enable/reset,
register enables, and avoid resetting datapath registers. (UG949: *Reduce the Number of
Control Sets*, *Control Signals and Control Sets*)

❌ **Bad** — per-bit unique enables and resets
```systemverilog
always_ff @(posedge clk) if (en0) q0 <= d0; else if (r0) q0 <= 0;
always_ff @(posedge clk) if (en1) q1 <= d1; else if (r1) q1 <= 0;   // many control sets
```

✅ **Golden** — shared enable/reset across the group
```systemverilog
always_ff @(posedge clk)
  if (rst)     q <= '0;          // one shared reset
  else if (en) q <= d;           // one shared enable for the bus
```

🔍 **Verify:** control-set count is low:
```tcl
report_control_sets -verbose -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/control_sets.rpt
```

---

## GEN-5 — Manage high-fanout nets: register and replicate drivers

**Why:** A single driver feeding thousands of loads (resets, enables, mode bits) can't meet
timing — the net can't be routed with low skew. Register the signal and allow/force
replication so each region has a local copy. Prefer register replication over `max_fanout` on
**global** high-fanout nets — AMD recommends `max_fanout` only on **local** medium/low-fanout
signals inside a hierarchy, since it replicates sub-optimally on global nets. (UG949:
*Replicate High-Fanout Net Drivers*, *Allow Register Replication*, *Limit High-Fanout Nets*;
UG901 v2026.1: *MAX_FANOUT*)

❌ **Bad** — one combinational driver to a huge fanout
```systemverilog
assign mode = cfg[3];      // drives 5000 loads from one source
```

✅ **Golden** — register it and bound fanout (tool replicates)
```systemverilog
(* max_fanout = 100 *) logic mode_q;
always_ff @(posedge clk) mode_q <= cfg[3];
```

🔍 **Verify:** worst fanout is bounded after synth:
```tcl
report_high_fanout_nets -max_nets 20 -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/hfn.rpt
```

---

## GEN-6 — Avoid combinational feedback loops in registers

**Why:** A register whose input combinationally depends on its own output (outside a proper
accumulator) creates an unintended latch/oscillator and unroutable timing. Break feedback
with a clean registered stage. (UG1387/UG949: *Checking for Feedback Structures in Registers*)

❌ **Bad** — combinational self-feedback
```systemverilog
always_comb nxt = nxt ^ in;     // nxt depends on itself combinationally
always_ff @(posedge clk) q <= nxt;
```

✅ **Golden** — feed back through the register only
```systemverilog
always_ff @(posedge clk) q <= q ^ in;   // registered feedback (e.g. LFSR/accum)
```

🔍 **Verify:** no combinational loops reported:
```tcl
puts "Check synth log for combinational loop warnings; LATCH count:"; llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]
```

---

## GEN-7 — Use SystemVerilog safety idioms (`default_nettype none`, `unique`/`priority`, enums)

**Why:** Implicit nets hide typos as 1-bit wires; bare `case` without full coverage infers
latches or mismatches sim vs synth; magic-number states are unreadable. SV idioms catch these
at compile time. (UG901 coding guidelines)

❌ **Bad** — implicit nets, unqualified case, raw state numbers
```systemverilog
case (state)                 // no default → latch risk; no unique check
  0: y = a;
  1: y = b;
endcase
```

✅ **Golden** — strict nets, typed enum, qualified case
```systemverilog
`default_nettype none        // at top of file; `default_nettype wire at end
typedef enum logic [1:0] {IDLE, RUN, DONE} state_e;
state_e state;
always_comb begin
  y = '0;                    // default assign → no latch
  unique case (state)        // tools/sim flag overlap or missing coverage
    IDLE: y = a;
    RUN:  y = b;
    DONE: y = c;
  endcase
end
```
Use `unique`/`priority` to state intent; keep a `default`/pre-assignment so synthesis never
infers a latch even if a case value is missed.

🔍 **Verify:** lint clean, no inferred latch:
```tcl
puts "LATCH:[llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]] (expect 0)"
```

---

## Self-review checklist

- [ ] No inferred latches — combinational blocks default-assign all outputs
- [ ] Operand/result widths matched; literals sized; signedness explicit
- [ ] `<=` in sequential, `=` in combinational; no signal driven by two processes
- [ ] Control sets minimized (shared enable/reset, no datapath reset)
- [ ] High-fanout nets registered and fanout-bounded (replication allowed)
- [ ] No combinational feedback loops; feedback passes through a register
- [ ] SV safety: `default_nettype none`, typed enums, `unique`/`priority` case with default
