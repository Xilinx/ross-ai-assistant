<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D8: Adder-only logic forced into DSPs with use_dsp

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d8_adder_use_dsp`

## Root Cause

By default synthesis maps adders, subtractors and accumulators without a
multiply to fabric. `use_dsp = "yes"` on such logic forces it into DSP58
ALUs. Adder-only DSP mapping has produced results that differ from RTL
simulation, so any block configured this way needs a post-synthesis
functional check before you rely on it.

## Detection

The scanner flags `use_dsp = "yes"` on a signal or module whose assignments
contain only additions or subtractions. Confirm there is no multiply on the
same signal and that DSP mapping was intended.

## Before

```verilog
module sum33 (
    input  wire        clk,
    input  wire [31:0] u, v,
    output reg  [32:0] sum
);
    (* use_dsp = "yes" *) reg [32:0] sum_dsp;
    always @(posedge clk) begin
        sum_dsp <= u + v;
        sum     <= sum_dsp;
    end
endmodule
```

## After

```verilog
module sum33 (
    input  wire        clk,
    input  wire [31:0] u, v,
    output reg  [32:0] sum
);
    reg [32:0] sum_r;
    always @(posedge clk) begin
        sum_r <= u + v;
        sum   <= sum_r;
    end
endmodule
```

If DSP mapping is required for area, keep the attribute only after the
post-synthesis simulation below matches RTL simulation, and report any
mismatch to AMD support.

## Validation

```tcl
set target {sum}   ;# register (sum for sum_reg) from the finding
set dsp [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {REF_NAME == DSP58}]
puts "DSP58 implementing $target: [llength $dsp]"
foreach d $dsp { puts "  $d" }
write_verilog -force -mode funcsim post_synth_funcsim.v
```

Simulate `post_synth_funcsim.v` with the RTL testbench and compare the results with RTL
simulation.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: USE_DSP
- UG900, *Vivado Design Suite User Guide: Logic Simulation*: post-synthesis functional simulation
