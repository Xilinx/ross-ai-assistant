<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T4: Wide buses causing routing congestion

**Severity:** MEDIUM | **Category:** Timing and constraints | **Detected by:** implementation only (`t4_wide_bus_congestion`, reported NOT_VERIFIED by this skill)

## Root Cause

Buses of 256 bits and more (crossbars, wide multiplexers, packet
reformatters) concentrate routing demand where their sources and loads
meet. If the logic is spread across a large area, or many such buses pass
through one region, the router runs out of tracks, detours, and timing
fails on paths that look short in the netlist.

## Detection

This check needs a placed design. Run `report_design_analysis -congestion`
(or the congestion analysis skill) and trace congested windows to the
cells driving wide buses. This skill reports VRDA-T4 as NOT_VERIFIED
unless you supply that evidence as a context check.

## Before

```verilog
module wide_mux (
    input  wire          clk,
    input  wire [2:0]    sel,
    input  wire [4095:0] in_flat,
    output reg  [511:0]  out
);
    always @(posedge clk) out <= in_flat[sel*512 +: 512];
endmodule
```

## After

```verilog
module wide_mux (
    input  wire          clk,
    input  wire [2:0]    sel,
    input  wire [4095:0] in_flat,
    output reg  [511:0]  out
);
    reg  [1023:0] stage1;
    reg  [2:0]    sel_q;
    wire [11:0]   base = {sel[2:1], 10'd0};
    always @(posedge clk) begin
        stage1 <= in_flat[base +: 1024];
        sel_q  <= sel;
        out    <= sel_q[0] ? stage1[1023:512] : stage1[511:0];
    end
endmodule
```

The two-stage multiplexer lets the first stage sit near its sources. If
the bus logic is still spread out, group it with `USER_CLUSTER` or a pblock
so its loads are placed together.

## Validation

```tcl
report_design_analysis -congestion -min_congestion_level 3
report_timing_summary -max_paths 10
```

## References

- UG949, *UltraFast Design Methodology Guide*: Congestion
- UG912, *Vivado Design Suite Properties Reference Guide*: USER_CLUSTER
