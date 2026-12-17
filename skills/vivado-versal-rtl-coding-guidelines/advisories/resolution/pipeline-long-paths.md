<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T1: Unpipelined path to a hard block across the device

**Severity:** HIGH | **Category:** Timing and constraints | **Detected by:** `post_synth_checks.tcl` check `t1_hardblock_paths`

## Root Cause

CIPS, NoC master and slave units (NMU/NSU), AI Engine interfaces and other
hard blocks sit at fixed locations. Programmable logic that talks to them
may be placed far away, and a path that goes straight from the hard-block
pin into deep fabric logic (or from logic on the other side of the device
into the hard block) cannot meet timing at typical interface clocks.
Pipeline registers near the hard block, plus one or more stages along the
route, break the distance into reachable segments.

## Detection

`post_synth_checks.tcl` looks for failing setup paths whose start or end is
a cell in a CIPS, NoC, SmartConnect or AI Engine hierarchy, grouped by
endpoint. Confirm the path has no register between the hard-block pin and
the failing logic.

## Before

```verilog
module axis_sink (
    input  wire         clk,
    input  wire [511:0] s_tdata,
    input  wire         s_tvalid,
    output wire         s_tready,
    output reg  [31:0]  checksum
);
    assign s_tready = 1'b1;
    integer i;
    reg [31:0] sum;
    always @(*) begin
        sum = 32'd0;
        for (i = 0; i < 16; i = i + 1) sum = sum ^ s_tdata[32*i +: 32];
    end
    always @(posedge clk) if (s_tvalid) checksum <= checksum + sum;
endmodule
```

## After

```verilog
module axis_sink (
    input  wire         clk,
    input  wire [511:0] s_tdata,
    input  wire         s_tvalid,
    output wire         s_tready,
    output reg  [31:0]  checksum
);
    assign s_tready = 1'b1;
    reg [511:0] data_q;
    reg         valid_q, valid_q2;
    reg [31:0]  sum_q;
    integer i;
    reg [31:0] sum;
    always @(*) begin
        sum = 32'd0;
        for (i = 0; i < 16; i = i + 1) sum = sum ^ data_q[32*i +: 32];
    end
    always @(posedge clk) begin
        data_q   <= s_tdata;
        valid_q  <= s_tvalid;
        sum_q    <= sum;
        valid_q2 <= valid_q;
        if (valid_q2) checksum <= checksum + sum_q;
    end
endmodule
```

With backpressure, use an AXI4-Stream or AXI register slice (or a skid
buffer) rather than plain registers so `tready` is also pipelined.

## Validation

```tcl
set target {noc}   ;# hard-block instance (NoC, CIPS, DDRMC, GT, AIE) from the finding
set hb [get_cells -hier -quiet -filter "NAME =~ *${target}*"]
puts "Cells matching $target: [llength $hb]"
if {[llength $hb]} {
    report_timing -from $hb -max_paths 10
    report_timing -to $hb -max_paths 10
}
```

After implementation, no failing path should start or end at the hard
block, and the first register should be placed near it.

## References

- UG1273, *Versal Adaptive SoC Design Guide*: PL interfaces to hard blocks
- UG949, *UltraFast Design Methodology Guide*: Pipelining
