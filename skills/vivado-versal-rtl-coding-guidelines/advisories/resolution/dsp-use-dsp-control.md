<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D4: DSP versus fabric mapping left to synthesis where the designer has an intent

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** agent review (context check `d4_use_dsp_intent`)

## Root Cause

Without a USE_DSP attribute, synthesis chooses between DSP58 and fabric for
each multiplier and wide adder from its own timing and area estimates.
Timing-driven inference can move arithmetic the designer meant to keep in
fabric (for example to save DSPs for a later block) into DSP58s, or leave
arithmetic in fabric that must use a DSP. The RTL alone cannot show intent,
so this check needs the designer's statement or a design document.

## Detection

Ask whether any arithmetic must stay in fabric or must use a DSP. Record the
answer in `review.json` under `context_checks` for VRDA-D4: PASS when there
is no such intent or it is already expressed with USE_DSP, FINDING (with
file, line and snippet) when an intent exists and the attribute is missing,
NOT_VERIFIED when nobody can say.

## Before

```verilog
module ctrl_math (
    input  wire        clk,
    input  wire [15:0] a, b,
    output reg  [31:0] y
);
    always @(posedge clk) y <= a * b;
endmodule
```

## After

```verilog
(* use_dsp = "no" *)
module ctrl_math (
    input  wire        clk,
    input  wire [15:0] a, b,
    output reg  [31:0] y
);
    always @(posedge clk) y <= a * b;
endmodule
```

Use `use_dsp = "yes"` instead when the arithmetic must map to a DSP58.

## Validation

```tcl
set target {ctrl_math}   ;# instance from the finding
puts "DSP58 under $target: [llength [get_cells -hier -quiet -filter "REF_NAME == DSP58 && NAME =~ *${target}*"]]"
report_utilization -hierarchical -hierarchical_depth 3
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: USE_DSP
- UG912, *Vivado Design Suite Properties Reference Guide*: USE_DSP
