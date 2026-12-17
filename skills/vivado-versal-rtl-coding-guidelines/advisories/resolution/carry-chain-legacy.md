<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-A1: Legacy CARRY4 or CARRY8 instantiated

**Severity:** HIGH | **Category:** Carry and arithmetic | **Detected by:** `scan_rtl.py` rule `a1_legacy_carry`

## Root Cause

Versal CLBs replace CARRY8 with LOOKAHEAD8, which has no MUXCY or XORCY.
Vivado migrates an instantiated CARRY4 or CARRY8 automatically, but the
result is a LOOKAHEAD8 plus extra LUTs that recreate the old primitive's
behavior, so the structure is larger and slower than the one synthesis
would infer from behavioral arithmetic. AMD recommends not instantiating
CLB primitives that Versal no longer supports and re-synthesizing the RTL.

## Detection

The scanner flags CARRY4 and CARRY8 instantiations outside inactive
`ifdef` branches and comments. The same instance is also reported by
VRDA-G2 (UltraScale+ primitives); the report keeps one finding.

## Before

```verilog
module fast_adder (
    input  wire       clk,
    input  wire [7:0] a, b,
    output reg  [8:0] s
);
    wire [7:0] prop = a ^ b;
    wire [7:0] co, o;
    CARRY8 #(.CARRY_TYPE("SINGLE_CY8")) u_carry (
        .CI(1'b0), .CI_TOP(1'b0), .DI(a), .S(prop), .CO(co), .O(o)
    );
    always @(posedge clk) s <= {co[7], o};
endmodule
```

## After

```verilog
module fast_adder (
    input  wire       clk,
    input  wire [7:0] a, b,
    output reg  [8:0] s
);
    always @(posedge clk) s <= a + b;
endmodule
```

## Validation

```tcl
puts "CARRY4/CARRY8 left: [llength [get_cells -hier -quiet -filter {REF_NAME == CARRY4 || REF_NAME == CARRY8}]]"
puts "LOOKAHEAD8: [llength [get_cells -hier -quiet -filter {REF_NAME == LOOKAHEAD8}]]"
set target {fast_adder}   ;# instance from the finding
set cells [get_cells -hier -quiet -filter "NAME =~ *${target}*"]
if {[llength $cells]} { report_utilization -cells $cells }
```

## References

- UG1273, *Versal Adaptive SoC Design Guide*: CLB primitives (carry chains)
- UG901, *Vivado Design Suite User Guide: Synthesis*: Arithmetic inference
