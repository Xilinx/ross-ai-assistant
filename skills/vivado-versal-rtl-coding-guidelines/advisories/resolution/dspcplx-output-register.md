<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-C1: Complex multiply output not registered

**Severity:** HIGH | **Category:** DSPCPLX cascade | **Detected by:** `scan_rtl.py` rule `c1_cplx_output_unregistered`

## Root Cause

A DSPCPLX (or an inferred complex multiply) whose output is not registered
leaves the full multiply-add path, plus the routing to the next stage, in
one clock cycle. At typical Versal clock rates that path does not close.
Enabling PREG_RE and PREG_IM and adding one register in fabric after the
DSPCPLX fixes it; for an FFT butterfly, plan for about 7 cycles of latency
instead of 5.

## Detection

The scanner flags complex products formed in continuous assignments or
combinational blocks, and DSPCPLX instances with PREG_RE(0) or PREG_IM(0).
Confirm the output feeds logic in the same clock domain without a register.

## Before

```verilog
module cplx_comb (
    input  wire               clk,
    input  wire signed [17:0] ar, ai, br, bi,
    output wire signed [36:0] pr, pi
);
    reg signed [17:0] ar_d, ai_d, br_d, bi_d;
    always @(posedge clk) begin
        ar_d <= ar; ai_d <= ai; br_d <= br; bi_d <= bi;
    end
    assign pr = ar_d * br_d - ai_d * bi_d;
    assign pi = ar_d * bi_d + ai_d * br_d;
endmodule
```

## After

```verilog
module cplx_comb (
    input  wire               clk,
    input  wire signed [17:0] ar, ai, br, bi,
    output reg  signed [36:0] pr, pi
);
    reg signed [17:0] ar_d, ai_d, br_d, bi_d;
    reg signed [36:0] pr_d, pi_d;
    always @(posedge clk) begin
        ar_d <= ar; ai_d <= ai; br_d <= br; bi_d <= bi;
        pr_d <= ar_d * br_d - ai_d * bi_d;
        pi_d <= ar_d * bi_d + ai_d * br_d;
        pr   <= pr_d;
        pi   <= pi_d;
    end
endmodule
```

For an instantiated DSPCPLX, set `.PREG_RE(1)` and `.PREG_IM(1)` and register
P_RE / P_IM once more in fabric.

## Validation

```tcl
set cplx [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}]
puts "DSPCPLX cells: [llength $cplx]"
foreach c $cplx {
    puts "  $c PREG_RE=[get_property -quiet PREG_RE $c] PREG_IM=[get_property -quiet PREG_IM $c]"
}
if {[llength $cplx]} { report_timing -from $cplx -max_paths 5 }
```

## References

- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: DSPCPLX
- UG1344, *Versal Architecture Prime Series Libraries Guide*: DSPCPLX primitive (PREG_RE, PREG_IM)
