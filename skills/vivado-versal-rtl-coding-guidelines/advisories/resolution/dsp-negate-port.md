<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D3: Conditional product negation expected to use the DSP58 NEGATE port

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d3_behavioral_negate`

## Root Cause

The DSP58 has a NEGATE port that flips the sign of the multiplier output in
the DSP. Synthesis does not reliably map a behavioral select between a
product and its negation (`y <= sel ? -prod : prod;`) onto that port. The
negation and the mux are then built in fabric after the DSP, which costs
LUTs and adds a carry chain to the output path.

## Detection

The scanner flags a select whose two branches are the same product with and
without a minus sign. Confirm that the operand is a DSP product (not a plain
input) and that the select is a run-time signal.

## Before

```verilog
module neg_mac (
    input  wire               clk,
    input  wire               sub,
    input  wire signed [26:0] a,
    input  wire signed [23:0] b,
    output reg  signed [50:0] y
);
    reg signed [50:0] prod;
    always @(posedge clk) begin
        prod <= a * b;
        y    <= sub ? -prod : prod;
    end
endmodule
```

## After

```verilog
module neg_mac (
    input  wire        clk,
    input  wire        sub,
    input  wire [26:0] a,
    input  wire [23:0] b,
    output wire [57:0] y
);
    DSP58 #(
        .AREG(1), .BREG(1), .MREG(1), .PREG(1),
        .USE_MULT("MULTIPLY")
    ) u_mac (
        .CLK(clk),
        .A({7'd0, a}),
        .B(b),
        .NEGATE({2{sub}}),
        .OPMODE(9'b000000101),
        .ALUMODE(4'b0000),
        .P(y)
    );
endmodule
```

Check the NEGATE width, pipeline register and OPMODE settings against the
DSP58 template in UG1344 for your Vivado release.

## Validation

```tcl
set target {neg}   ;# register from the finding
foreach dsp [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {REF_NAME == DSP58}] {
    puts "$dsp NEGATE nets: [get_nets -quiet -of_objects [get_pins -quiet $dsp/NEGATE*]]"
}
set luts [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {PRIMITIVE_GROUP == CLB}]
puts "LUT/carry cells left for $target: [llength $luts]"
```

## References

- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: A, B, C, and D ports (NEGATE)
- UG1344, *Versal Architecture Prime Series Libraries Guide*: DSP58 primitive
