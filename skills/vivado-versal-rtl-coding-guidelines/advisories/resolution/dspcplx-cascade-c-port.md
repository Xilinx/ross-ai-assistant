<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-C4: DSPCPLX cascade with the C port unconnected or driven from fabric

**Severity:** MEDIUM | **Category:** DSPCPLX cascade | **Detected by:** `scan_rtl.py` rule `c4_cascade_c_port`

## Root Cause

In a DSPCPLX cascade the stages use the dedicated cascade inputs (ACIN,
BCIN, PCIN). Leaving C_RE or C_IM unconnected, or driving them from fabric
logic, blocks correct cascade mapping. The libraries guide expects unused C
ports to be tied High (all ones), with OPMODE not selecting C. DONT_TOUCH on
cascade nets has a similar effect because it prevents the tool from moving
those connections onto the dedicated cascade routing.

## Detection

The scanner flags DSPCPLX instances that use a cascade input while C_RE or
C_IM is missing, empty or non-constant, and DONT_TOUCH attributes on nets
connected to DSPCPLX cascade ports. Confirm C is not part of the intended
arithmetic in that stage.

## Before

```verilog
module cplx_tail (
    input  wire        clk,
    input  wire [17:0] a_re, a_im, b_re, b_im,
    input  wire [57:0] c_fabric,
    input  wire [57:0] pcin_re, pcin_im,
    output wire [57:0] p_re, p_im
);
    DSPCPLX #(.PREG_RE(1), .PREG_IM(1)) u_cplx (
        .CLK(clk), .A_RE(a_re), .A_IM(a_im), .B_RE(b_re), .B_IM(b_im),
        .C_RE(c_fabric), .C_IM({58{1'b1}}),
        .PCIN_RE(pcin_re), .PCIN_IM(pcin_im), .P_RE(p_re), .P_IM(p_im)
    );
endmodule
```

## After

```verilog
module cplx_tail (
    input  wire        clk,
    input  wire [17:0] a_re, a_im, b_re, b_im,
    input  wire [57:0] pcin_re, pcin_im,
    output wire [57:0] p_re, p_im
);
    DSPCPLX #(.PREG_RE(1), .PREG_IM(1)) u_cplx (
        .CLK(clk), .A_RE(a_re), .A_IM(a_im), .B_RE(b_re), .B_IM(b_im),
        .C_RE({58{1'b1}}), .C_IM({58{1'b1}}),
        .PCIN_RE(pcin_re), .PCIN_IM(pcin_im), .P_RE(p_re), .P_IM(p_im)
    );
endmodule
```

Check the OPMODE settings so that the tied-off C value is not selected.

## Validation

```tcl
foreach c [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}] {
    set drv [get_cells -quiet -of_objects [get_pins -quiet -leaf -of_objects [get_nets -quiet -of_objects [get_pins -quiet $c/C_RE[0]]] -filter {DIRECTION == OUT}]]
    puts "$c C_RE\[0\] driver: [get_property -quiet REF_NAME $drv]"
}
puts "DONT_TOUCH nets: [llength [get_nets -hier -quiet -filter {DONT_TOUCH == TRUE}]]"
```

A tied-off C port is driven by VCC (or GND for a deliberate zero).

## References

- UG1344, *Versal Architecture Prime Series Libraries Guide*: DSPCPLX port descriptions
- UG1353, *Versal Architecture AI Core Series Libraries Guide*: DSPCPLX ("if this port is not used, tie all bits High")
