<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-C2: DSPCPLX instances missing from the synthesized netlist

**Severity:** MEDIUM | **Category:** DSPCPLX cascade | **Detected by:** `post_synth_checks.tcl` check `c2_dspcplx_missing`

## Root Cause

Synthesis may optimize away or remap DSPCPLX instances, for example when
their operands are narrow enough to look cheaper in fabric, or when an
output is unused. The design then loses the complex-multiply resource the
RTL asked for, and the remaining logic no longer matches the intended
latency or resource plan.

## Detection

`post_synth_checks.tcl` compares the DSPCPLX count in `candidates_rtl.json`
with the DSPCPLX cells in the synthesized netlist. Confirm which instance is
missing (search the netlist for its hierarchical name) and whether its
outputs are actually used.

## Before

```verilog
module cmac_stage (
    input  wire        clk,
    input  wire [17:0] ar, ai, br, bi,
    output wire [57:0] p_re, p_im
);
    DSPCPLX u_cmac (
        .CLK(clk),
        .A_RE(ar), .A_IM(ai), .B_RE(br), .B_IM(bi),
        .C_RE({58{1'b1}}), .C_IM({58{1'b1}}),
        .P_RE(p_re), .P_IM(p_im)
    );
endmodule
```

## After

```verilog
module cmac_stage (
    input  wire        clk,
    input  wire [17:0] ar, ai, br, bi,
    output wire [57:0] p_re, p_im
);
    (* dont_touch = "true" *)
    DSPCPLX u_cmac (
        .CLK(clk),
        .A_RE(ar), .A_IM(ai), .B_RE(br), .B_IM(bi),
        .C_RE({58{1'b1}}), .C_IM({58{1'b1}}),
        .P_RE(p_re), .P_IM(p_im)
    );
endmodule
```

If the instance was removed because its outputs are unconnected, fix the
connection instead; DONT_TOUCH on unused logic only preserves dead hardware.

## Validation

```tcl
set cplx [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}]
puts "DSPCPLX cells: [llength $cplx]"
foreach c $cplx { puts "  $c" }
```

The count must equal the DSPCPLX instantiations reported by `scan_rtl.py`
(`inventory.DSPCPLX`).

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: DONT_TOUCH
- UG1344, *Versal Architecture Prime Series Libraries Guide*: DSPCPLX primitive
