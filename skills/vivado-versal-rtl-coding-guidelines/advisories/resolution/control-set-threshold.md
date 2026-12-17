<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S5: Control-set explosion in a replicated design

**Severity:** MEDIUM | **Category:** Coding style | **Detected by:** `post_synth_checks.tcl` check `s5_control_sets`

## Root Cause

A control set is the unique combination of clock, clock enable and
set/reset driving a register. Registers can share a slice only when they
share a control set, so tens of thousands of unique control sets leave many
slices partly filled, spread logic out, and hurt placement and timing. The
usual source is many small register groups, each with its own decoded
enable or reset, replicated across a design (configuration registers,
per-lane state).

## Detection

`post_synth_checks.tcl` reads the total from `report_control_sets` and
flags more than 10,000 unique control sets. Confirm where they come from
with `report_control_sets -hierarchical`.

## Before

Each 2-bit field gets its own decoded enable, so one instance creates 64
control sets of 2 registers; 200 instances create 12,800.

```verilog
module cfg_regs (
    input  wire         clk,
    input  wire         wr,
    input  wire [5:0]   addr,
    input  wire [1:0]   d,
    output reg  [127:0] q
);
    integer i;
    always @(posedge clk)
        for (i = 0; i < 64; i = i + 1)
            if (wr && addr == i) q[2*i +: 2] <= d;
endmodule
```

## After

Keep the low-fanout enables in the data path so all fields share one
control set:

```verilog
module cfg_regs (
    input  wire         clk,
    input  wire         wr,
    input  wire [5:0]   addr,
    input  wire [1:0]   d,
    output reg  [127:0] q
);
    integer i;
    (* extract_enable = "no" *) reg [127:0] q_r;
    always @(posedge clk)
        for (i = 0; i < 64; i = i + 1)
            if (wr && addr == i) q_r[2*i +: 2] <= d;
    always @(*) q = q_r;
endmodule
```

Or apply it globally by re-running synthesis with a threshold, which moves
enables that drive fewer registers than the threshold into the data path:

```tcl
synth_design -top top -part xcvc1902-vsva2197-2MP-e-S -control_set_opt_threshold 8
```

## Validation

```tcl
report_control_sets -verbose
report_control_sets -hierarchical -hierarchical_depth 3
```

The "Total control sets" figure should drop well below 10,000; check that
LUT usage did not grow more than the slice packing gained.

## References

- UG949, *UltraFast Design Methodology Guide*: Control sets
- UG901, *Vivado Design Suite User Guide: Synthesis*: synth_design options (-control_set_opt_threshold), EXTRACT_ENABLE
