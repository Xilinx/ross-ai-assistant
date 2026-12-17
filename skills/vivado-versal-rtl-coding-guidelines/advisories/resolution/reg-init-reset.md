<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S3: Control register with no initial value and no reset

**Severity:** MEDIUM | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s3_ctrl_reg_no_init`

## Root Cause

A register with neither a reset nor a declared initial value has an
undefined starting value in RTL simulation (X) and a tool-chosen INIT in
hardware. For datapath registers that is harmless, but for control
registers (state, valid, busy, counters, flags) the design can start in an
unintended state, and simulation will not show it.

## Detection

The scanner flags registers whose names look like control signals (state,
valid, busy, count, flag, done, enable, ...) that are assigned in a clocked
block with no reset branch and have no initial value. Reject the candidate
if the register is provably overwritten before anything uses it.

## Before

```verilog
module pkt_ctrl (
    input  wire clk,
    input  wire rst,
    input  wire start,
    input  wire busy_in,
    output reg  out_valid
);
    reg pkt_valid;
    always @(posedge clk) begin
        pkt_valid <= start & ~busy_in;
    end
    always @(posedge clk) begin
        if (rst) out_valid <= 1'b0;
        else     out_valid <= pkt_valid;
    end
endmodule
```

## After

```verilog
module pkt_ctrl (
    input  wire clk,
    input  wire rst,
    input  wire start,
    input  wire busy_in,
    output reg  out_valid
);
    reg pkt_valid;
    always @(posedge clk) begin
        if (rst) pkt_valid <= 1'b0;
        else     pkt_valid <= start & ~busy_in;
    end
    always @(posedge clk) begin
        if (rst) out_valid <= 1'b0;
        else     out_valid <= pkt_valid;
    end
endmodule
```

An initial value (`reg pkt_valid = 1'b0;`) is also acceptable on AMD
devices when no runtime reset is needed.

## Validation

```tcl
set target {pkt_valid}   ;# register (pkt_valid for pkt_valid_reg) from the finding
foreach c [get_cells -hier -quiet -filter "NAME =~ *${target}*_reg* && IS_SEQUENTIAL"] {
    puts "$c INIT=[get_property -quiet INIT $c] R=[get_nets -quiet -of_objects [get_pins -quiet $c/R]]"
}
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: Register initialization and resets
