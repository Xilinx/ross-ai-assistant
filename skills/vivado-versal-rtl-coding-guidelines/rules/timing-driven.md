# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Timing-Driven RTL Coding Guidelines (Versal)

Sources: UG949 *Check Inferred Logic*, *Balance Pipeline Depth and SRL Usage*, *Use
Physical Optimization*, *Reviewing Timing Slack*; UG901 retiming/register balancing. The
#1 reason good-functioning RTL fails timing later is structure: too many logic levels per
stage, wide fan-in cones, and unbalanced pipelines. Code for Fmax up front. Inline ❌/✅ + verify.

---

## TD-1 — Limit logic levels per pipeline stage; pipeline deep combinational cones

**Why:** Each LUT/CARRY on the path adds delay. Long combinational cones (wide adders,
priority encoders, big muxes, CRC) between two registers blow the clock period. Insert
pipeline registers to cut the path. (UG949: *Check Inferred Logic* — watch cones with large
fan-in; add pipelining.)

❌ **Bad** — large arithmetic reduction in one cycle
```systemverilog
always_ff @(posedge clk)
  sum <= a + b + c + d + e + f + g + h;   // deep adder tree, many logic levels
```

✅ **Golden** — balanced pipeline (adder tree across stages)
```systemverilog
always_ff @(posedge clk) begin
  s0 <= a + b;  s1 <= c + d;  s2 <= e + f;  s3 <= g + h;   // stage 1
  t0 <= s0 + s1; t1 <= s2 + s3;                            // stage 2
  sum <= t0 + t1;                                          // stage 3
end
```

🔍 **Verify:** logic levels on the worst path drop:
```tcl
report_design_analysis -logic_level_distribution -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/levels.rpt; report_timing_summary -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/timing.rpt
```

---

## TD-2 — Write retiming-friendly RTL; let synthesis move registers

**Why:** Provide the *number* of pipeline registers a path needs and code them as simple
back-to-back stages so synthesis retiming (`-retiming`) / `phys_opt_design` can rebalance
them across the logic. Resets, enables, and odd structures on those registers block
retiming. (UG901 retiming; UG949 *Use Physical Optimization*)

❌ **Bad** — pipeline regs carry resets/enables → retiming blocked
```systemverilog
always_ff @(posedge clk)
  if (rst) p <= '0; else if (ce) p <= long_comb(x);  // can't be retimed/moved
```

✅ **Golden** — clean unreset pipeline stages around the logic
```systemverilog
logic [N-1:0] p0, p1, p2;
always_ff @(posedge clk) begin
  p0 <= x; p1 <= long_comb(p0); p2 <= p1;   // free for synthesis to retime
end
```

🔍 **Verify:** WNS improves after enabling retiming / phys_opt; registers redistribute:
```tcl
puts "Check synth retiming and phys_opt_design moves in the logs"
```

---

## TD-3 — Balance pipeline depth against SRL usage

**Why:** A long unreset shift/delay line maps efficiently to one SRL (great area), but you
cannot retime *through* an SRL. If a delay line sits on a critical path, code it as discrete
registers (retimable) instead of letting it pack into an SRL. Trade area for timing
deliberately. (UG949: *Balance Pipeline Depth and SRL Usage*)

❌ **Bad** — critical-path delay line packed into an SRL (can't retime through it)
```systemverilog
always_ff @(posedge clk) dly <= {dly[N-2:0], din};   // one SRL, but on critical path
```

✅ **Golden** — force discrete FFs on the critical delay line for retiming
```systemverilog
(* srl_style = "register" *) logic [N-1:0] dly;
always_ff @(posedge clk) dly <= {dly[N-2:0], din};   // discrete FFs, retimable
```
(Off the critical path, prefer the SRL — better area/power.)

🔍 **Verify:** SRL vs FF mapping matches intent:
```tcl
puts "SRL:[llength [get_cells -hier -filter {PRIMITIVE_TYPE=~REGISTER.SRL.*}]] FF:[llength [get_cells -hier -filter {PRIMITIVE_TYPE=~REGISTER.SDR.* || PRIMITIVE_TYPE=~REGISTER.*FF*}]]"
```

---

## TD-4 — Reduce wide fan-in: restructure priority encoders and big muxes

**Why:** Long `if/else if` chains and wide one-hot decoders create deep, slow paths.
Restructure as balanced `case`, parallel comparisons, or one-hot muxes; pipeline the
selection if needed. (UG949: *Check Inferred Logic*)

❌ **Bad** — long priority chain (serial logic levels)
```systemverilog
always_comb
  if      (req[0]) gnt=0; else if (req[1]) gnt=1; else if (req[2]) gnt=2;
  else if (req[3]) gnt=3; /* ... 32 deep ... */
```

✅ **Golden** — registered, parallelizable selection
```systemverilog
always_ff @(posedge clk) gnt_q <= onehot_priority(req);  // balanced, registered
```

🔍 **Verify:** logic-level distribution and slack on the select path improve (TD-1 Tcl).

---

## Self-review checklist

- [ ] Deep combinational cones are pipelined; logic levels per stage are bounded
- [ ] Pipeline registers are clean (no needless reset/enable) so retiming can rebalance
- [ ] Critical-path delay lines forced to discrete FFs (`srl_style="register"`); others use SRL
- [ ] Wide fan-in (priority/mux/decoder) restructured and/or registered
- [ ] `report_design_analysis -logic_level_distribution` and timing summary checked
