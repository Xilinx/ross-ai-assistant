<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D1: Pattern detect coded as if/else instead of an equality expression

**Severity:** HIGH | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d1_pattern_detect_ifelse`

## Root Cause

The DSP58 has a built-in pattern detector that compares the P output with a
PATTERN value. Synthesis maps a comparison onto it only when the RTL assigns
the equality result directly. An `if (p == PATTERN) det <= 1; else det <= 0;`
statement is treated as a conditional register load, so the 58-bit compare
is built from fabric LUTs and carry logic beside the DSP.

## Detection

The scanner flags an if/else on an equality of a product, accumulator or
DSP output that only assigns 1 and 0 to the same register. Confirm that the
compared signal is the DSP result (product or accumulator) and that the
register has no other function in either branch.

## Before

```verilog
module mac_det (
    input  wire               clk,
    input  wire signed [26:0] a,
    input  wire signed [23:0] b,
    output reg  signed [57:0] acc,
    output reg                hit
);
    reg signed [50:0] prod;
    always @(posedge clk) begin
        prod <= a * b;
        acc  <= acc + prod;
    end
    always @(posedge clk) begin
        if (acc == 58'h0)
            hit <= 1'b1;
        else
            hit <= 1'b0;
    end
endmodule
```

## After

```verilog
module mac_det (
    input  wire               clk,
    input  wire signed [26:0] a,
    input  wire signed [23:0] b,
    output reg  signed [57:0] acc,
    output reg                hit
);
    reg signed [50:0] prod;
    always @(posedge clk) begin
        prod <= a * b;
        acc  <= acc + prod;
        hit  <= (acc == 58'h0);
    end
endmodule
```

## Validation

After synthesis the comparison should live inside the DSP58, so its
PATTERNDETECT output drives the detect register and no wide LUT compare
remains in front of it.

```tcl
set target {hit}   ;# detect register from the finding
foreach dsp [get_cells -hier -quiet -filter {REF_NAME == DSP58}] {
    set net [get_nets -quiet -of_objects [get_pins -quiet $dsp/PATTERNDETECT]]
    set loads [get_pins -quiet -leaf -filter {DIRECTION == IN} -of_objects $net]
    if {[llength $loads]} { puts "$dsp PATTERNDETECT drives [llength $loads] load(s)" }
}
set cmp [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {PRIMITIVE_GROUP == CLB}]
puts "LUT compare cells for $target: [llength $cmp]"
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: DSP block inference, pattern detect coding example
- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: Pattern detect logic
