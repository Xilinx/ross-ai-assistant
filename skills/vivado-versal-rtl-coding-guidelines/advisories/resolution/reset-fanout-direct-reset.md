<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T5: High-fanout reset without DIRECT_RESET

**Severity:** MEDIUM | **Category:** Timing and constraints | **Detected by:** `post_synth_checks.tcl` check `t5_reset_fanout`

## Root Cause

A synchronous reset that reaches tens of thousands of registers is a
high-fanout timing path. Synthesis may also merge the reset into the D-input
logic of some registers (to share LUTs) rather than using their dedicated
reset pins, which spreads the reset across the datapath and makes
replication harder. DIRECT_RESET on the reset signal tells synthesis to
connect it straight to the register reset pins.

## Detection

`post_synth_checks.tcl` flags nets that drive more than 10,000 register
R/S/CLR/PRE pins when no DIRECT_RESET is set on the net or its driver.
Confirm the net is a reset (not an enable) and whether it is already
replicated or on a global buffer.

## Before

```verilog
module big_pipe (
    input  wire         clk,
    input  wire         rst,
    input  wire [127:0] d,
    output wire [127:0] q
);
    reg [127:0] stage [0:79];
    integer i;
    always @(posedge clk)
        for (i = 0; i < 80; i = i + 1)
            if (rst) stage[i] <= 128'd0;
            else     stage[i] <= (i == 0) ? d : stage[i-1];
    assign q = stage[79];
endmodule
```

## After

```verilog
module big_pipe (
    input  wire         clk,
    (* direct_reset = "yes" *) input wire rst,
    input  wire [127:0] d,
    output wire [127:0] q
);
    reg [127:0] stage [0:79];
    integer i;
    always @(posedge clk)
        for (i = 0; i < 80; i = i + 1)
            if (rst) stage[i] <= 128'd0;
            else     stage[i] <= (i == 0) ? d : stage[i-1];
    assign q = stage[79];
endmodule
```

Also consider whether every register needs the reset at all; datapath
registers that are flushed by valid signals usually do not.

## Validation

```tcl
set rst [get_nets -hier -filter {NAME =~ *rst*} -quiet]
foreach n $rst {
    set loads [llength [get_pins -quiet -leaf -of_objects $n -filter {DIRECTION == IN && (REF_PIN_NAME == R || REF_PIN_NAME == S)}]]
    puts "$n reset-pin loads: $loads DIRECT_RESET=[get_property -quiet DIRECT_RESET $n]"
}
report_high_fanout_nets -max_nets 10
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: DIRECT_RESET
- UG949, *UltraFast Design Methodology Guide*: Resets
