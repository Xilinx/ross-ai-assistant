<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D9: INT8 DSP inputs tied to constants removed by optimization

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d9_int8_constant_operand`

## Root Cause

The DSP58 INT8 mode packs several 8-bit multiplies into one DSP. When one
operand of an INT8 multiply is a register that only ever holds a constant
(a fixed filter tap, for example), constant propagation can remove the
register before DSP inference runs. The multiply then becomes a constant
multiply in fabric and the INT8 packing is lost. A DSP58 instantiated with
DSP_MODE("INT8") and a port tied to a constant has the same problem.

## Detection

The scanner flags multiplier operand registers that are loaded only from a
literal or parameter, and DSP58 instances in INT8 mode with A, B or D tied
to a constant. Confirm that the design relies on INT8 packing for that
multiply.

## Before

```verilog
module tap8 (
    input  wire              clk,
    input  wire signed [7:0] x,
    output reg  signed [15:0] y
);
    localparam signed [7:0] TAP0 = 8'sd23;
    reg signed [7:0] coef;
    always @(posedge clk) begin
        coef <= TAP0;
        y    <= coef * x;
    end
endmodule
```

## After

```verilog
module tap8 (
    input  wire              clk,
    input  wire signed [7:0] x,
    output reg  signed [15:0] y
);
    localparam signed [7:0] TAP0 = 8'sd23;
    (* keep = "true" *) reg signed [7:0] coef;
    always @(posedge clk) begin
        coef <= TAP0;
        y    <= coef * x;
    end
endmodule
```

## Validation

```tcl
set target {tap}   ;# register or instance from the finding
set dsp [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {REF_NAME == DSP58}]
puts "DSP58 for $target: [llength $dsp]"
foreach d $dsp { puts "  $d DSP_MODE=[get_property -quiet DSP_MODE $d]" }
```

## References

- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: INT8 mode
- UG901, *Vivado Design Suite User Guide: Synthesis*: KEEP
