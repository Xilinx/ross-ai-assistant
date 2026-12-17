<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D2: Complex multiply split into separately registered real products

**Severity:** HIGH | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d2_complex_mult_split`

## Root Cause

Versal has a dedicated complex-multiply resource, DSPCPLX (two DSP58 sites
working as a pair). Synthesis recognizes a complex multiply when the real
and imaginary results are formed directly from the registered inputs. When
each of the four real products (ar*br, ai*bi, ar*bi, ai*br) is captured in
its own register first, the structure no longer matches the complex
template, so synthesis builds four independent DSP58 multipliers plus adders.

## Detection

The scanner looks for four registered products whose operands form the
complex cross pattern, with one product subtracted from another to form the
real part. Confirm that the four products really are one complex multiply
(same operand pairs, real = rr - ii, imaginary = ri + ir).

## Before

```verilog
module cmult (
    input  wire               clk,
    input  wire signed [17:0] ar, ai, br, bi,
    output reg  signed [36:0] pr, pi
);
    reg signed [17:0] ar_d, ai_d, br_d, bi_d;
    reg signed [35:0] m_rr, m_ii, m_ri, m_ir;
    always @(posedge clk) begin
        ar_d <= ar; ai_d <= ai; br_d <= br; bi_d <= bi;
        m_rr <= ar_d * br_d;
        m_ii <= ai_d * bi_d;
        m_ri <= ar_d * bi_d;
        m_ir <= ai_d * br_d;
        pr   <= m_rr - m_ii;
        pi   <= m_ri + m_ir;
    end
endmodule
```

## After

```verilog
module cmult (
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

If inference still does not produce DSPCPLX for your widths, instantiate
DSPCPLX directly (see the UG1344 primitive template).

## Validation

```tcl
puts "DSPCPLX cells: [llength [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}]]"
puts "DSP58 cells:   [llength [get_cells -hier -quiet -filter {REF_NAME == DSP58}]]"
report_utilization -hierarchical -hierarchical_depth 2
```

A successful fix shows one DSPCPLX per complex multiply instead of four DSP58s.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: complex multiplier coding examples
- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: DSPCPLX
