<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-C3: keep_hierarchy on DSPCPLX modules blocks cascade formation

**Severity:** HIGH | **Category:** DSPCPLX cascade | **Detected by:** `scan_rtl.py` rule `c3_keep_hierarchy_cplx`

## Root Cause

Synthesis forms DSPCPLX cascades (PCOUT to PCIN between stages) by
optimizing across module boundaries. `keep_hierarchy = "yes"` on a module
that contains a DSPCPLX or a complex multiply, or on instances of such a
module, freezes that boundary. The stages are then connected through fabric
routing instead of the dedicated cascade, which costs timing and LUTs.

## Detection

The scanner flags keep_hierarchy on modules that contain a DSPCPLX instance
or a complex-multiply pattern, and on instances of those modules (Verilog
attribute or VHDL attribute specification). Also check XDC files for
`set_property KEEP_HIERARCHY` on the same cells.

## Before

```verilog
(* keep_hierarchy = "yes" *)
module cplx_stage (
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

## After

```verilog
module cplx_stage (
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

## Validation

```tcl
foreach c [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}] {
    set pc [get_nets -quiet -of_objects [get_pins -quiet $c/PCIN_RE[*]]]
    puts "$c PCIN_RE connected: [expr {[llength $pc] > 0}]"
}
puts "KEEP_HIERARCHY cells: [get_cells -hier -quiet -filter {KEEP_HIERARCHY == yes || KEEP_HIERARCHY == TRUE}]"
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: KEEP_HIERARCHY
- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: DSPCPLX cascade
