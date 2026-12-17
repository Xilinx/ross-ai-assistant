<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T2: Debug cores or DONT_TOUCH on high-fanout nets during timing closure

**Severity:** HIGH | **Category:** Timing and constraints | **Detected by:** `post_synth_checks.tcl` check `t2_debug_dont_touch`

## Root Cause

ILA and VIO cores add probe connections, memory and clocking to the design,
and mark the probed nets so they survive optimization. DONT_TOUCH on a net
or its driver has the same effect on a smaller scale: the tools cannot
replicate the driver, merge it, or move logic across it. On a high-fanout
net that blocks exactly the optimizations (replication, retiming,
global-buffer decisions) that timing closure relies on. Keep debug cores
and DONT_TOUCH out of the design used for final timing closure.

## Detection

`post_synth_checks.tcl` lists ILA/VIO cells and nets with DONT_TOUCH set
and more than 100 loads. Confirm the DONT_TOUCH is not required for a
documented reason (for example a hand-placed synchronizer).

## Before

```verilog
module ctrl_bcast (
    input  wire         clk,
    input  wire         en_in,
    input  wire [127:0] d,
    output reg  [127:0] q
);
    (* dont_touch = "true" *) reg en_dt;
    always @(posedge clk) begin
        en_dt <= en_in;
        if (en_dt) q <= d;
    end
endmodule
```

## After

```verilog
module ctrl_bcast (
    input  wire         clk,
    input  wire         en_in,
    input  wire [127:0] d,
    output reg  [127:0] q
);
    reg en_r;
    always @(posedge clk) begin
        en_r <= en_in;
        if (en_r) q <= d;
    end
endmodule
```

Remove ILA/VIO instances (or their `mark_debug` nets) from the closure
build; add them back in a separate debug build. For a reset or enable net
that should not be promoted to a global buffer, set
`CLOCK_BUFFER_TYPE NONE` on it instead of DONT_TOUCH.

## Validation

```tcl
puts "Debug cores: [get_debug_cores -quiet]"
foreach n [get_nets -hier -quiet -filter {DONT_TOUCH == TRUE && FLAT_PIN_COUNT > 101}] {
    puts "$n fanout [expr {[get_property FLAT_PIN_COUNT $n] - 1}]"
}
```

Both lists should be empty in the closure build.

## References

- UG908, *Vivado Design Suite User Guide: Programming and Debugging*: Debug cores
- UG912, *Vivado Design Suite Properties Reference Guide*: DONT_TOUCH, CLOCK_BUFFER_TYPE
