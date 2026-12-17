<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D5: Inferred and instantiated DSPs mixed in one cascade

**Severity:** HIGH | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d5_mixed_cascade`

## Root Cause

DSP58 columns have dedicated cascade paths (PCOUT to PCIN, ACOUT to ACIN,
BCOUT to BCIN) that avoid general routing. Synthesis can build such a
cascade between DSPs it infers, and you can build one between DSPs you
instantiate, but it cannot join an inferred DSP to an instantiated one. A
chain that mixes the two styles is connected through fabric routing (for
example inferred P into an instantiated C port), which adds delay and LUTs.

## Detection

The scanner flags a DSP58 or DSP48E5 instance whose cascade or data input is
driven by the result of an inferred multiply in the same module. Confirm the
two stages are meant to form one MAC chain.

## Before

```verilog
module mac2 (
    input  wire        clk,
    input  wire [26:0] x0, x1,
    input  wire [23:0] y0, y1,
    output wire [57:0] p
);
    reg [57:0] stage0;
    always @(posedge clk) stage0 <= x0 * y0;

    DSP58 #(.AREG(1), .BREG(1), .CREG(1), .MREG(1), .PREG(1)) u_stage1 (
        .CLK(clk), .A(x1), .B(y1), .C(stage0),
        .OPMODE(9'b110000101), .ALUMODE(4'b0000), .P(p)
    );
endmodule
```

## After

All behavioral, so synthesis can build the cascade itself:

```verilog
module mac2 (
    input  wire               clk,
    input  wire signed [26:0] x0, x1,
    input  wire signed [23:0] y0, y1,
    output reg  signed [57:0] p
);
    reg signed [50:0] m0, m1;
    reg signed [57:0] s0;
    always @(posedge clk) begin
        m0 <= x0 * y0;
        m1 <= x1 * y1;
        s0 <= m0;
        p  <= s0 + m1;
    end
endmodule
```

The other option is to instantiate every stage and connect PCOUT to PCIN explicitly.

## Validation

```tcl
set dsps [get_cells -hier -quiet -filter {REF_NAME == DSP58}]
foreach dsp $dsps {
    set net [get_nets -quiet -of_objects [get_pins -quiet $dsp/PCIN[0]]]
    set drv [get_cells -quiet -of_objects [get_pins -quiet -leaf -filter {DIRECTION == OUT} -of_objects $net]]
    puts "$dsp PCIN\[0\] driven by: [get_property -quiet REF_NAME $drv]"
}
if {[llength $dsps]} { report_timing -from $dsps -max_paths 5 }
```

## References

- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: cascade paths
- UG901, *Vivado Design Suite User Guide: Synthesis*: DSP block inference
