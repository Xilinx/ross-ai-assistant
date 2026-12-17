<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D6: DSP58 P output fed back to C with PREG disabled

**Severity:** HIGH | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d6_p_to_c_no_preg`

## Root Cause

An accumulator built by routing the DSP58 P output back into its own C input
only has a register in the loop if PREG is enabled. With PREG(0) the loop
runs from the C input through the post-adder to P and back through fabric
routing in a single cycle. That path is long, and it also wastes the
internal P feedback the DSP58 provides through OPMODE.

## Detection

The scanner flags a DSP58 or DSP48E5 instance with PREG set to 0 whose C
port is driven by its own P output, directly or through one continuous
assignment. Confirm that the loop is intended as an accumulator.

## Before

```verilog
module acc_c (
    input  wire        clk,
    input  wire [26:0] a,
    input  wire [23:0] b,
    output wire [57:0] acc
);
    wire [57:0] p_out;
    assign acc = p_out;
    DSP58 #(.AREG(1), .BREG(1), .CREG(1), .MREG(1), .PREG(0)) u_acc (
        .CLK(clk), .A(a), .B(b), .C(p_out),
        .OPMODE(9'b110000101), .ALUMODE(4'b0000), .P(p_out)
    );
endmodule
```

## After

Enable PREG and use the internal P feedback instead of the C port:

```verilog
module acc_c (
    input  wire        clk,
    input  wire [26:0] a,
    input  wire [23:0] b,
    output wire [57:0] acc
);
    DSP58 #(.AREG(1), .BREG(1), .CREG(0), .MREG(1), .PREG(1)) u_acc (
        .CLK(clk), .A(a), .B(b), .C(58'd0),
        .OPMODE(9'b000100101), .ALUMODE(4'b0000), .P(acc)
    );
endmodule
```

Confirm the OPMODE encoding for "P + M" against the DSP58 OPMODE table in
AM004 for your configuration.

## Validation

```tcl
set target {acc}   ;# accumulator register from the finding
foreach dsp [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {REF_NAME == DSP58}] {
    puts "$dsp PREG=[get_property -quiet PREG $dsp]"
}
set regs [get_cells -hier -quiet -filter "NAME =~ *${target}* && IS_SEQUENTIAL"]
if {[llength $regs]} { report_timing -to $regs -max_paths 3 }
```

## References

- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: DSP58 registers and OPMODE
- UG1344, *Versal Architecture Prime Series Libraries Guide*: DSP58 primitive (PREG)
