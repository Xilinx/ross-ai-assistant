<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M9: Shallow memory forced into block RAM

**Severity:** LOW | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m9_shallow_ram_block`

## Root Cause

A memory of 64 words or fewer uses a small fraction of a RAMB18 or RAMB36,
but `ram_style = "block"` (or XPM `MEMORY_PRIMITIVE "block"`) still
consumes a whole block RAM site. Distributed RAM (LUTRAM) implements
shallow memories in a few LUTs and frees block RAM for the memories that
need it.

## Detection

The scanner flags arrays of 64 words or fewer with `ram_style = "block"`,
and block-RAM XPMs whose depth is 64 or fewer. Reject the candidate if the
memory is deliberately in block RAM, for example to use its output register
or to reduce LUT use in a full device.

## Before

```verilog
module coef_lut (
    input  wire        clk,
    input  wire        we,
    input  wire [4:0]  addr,
    input  wire [15:0] din,
    output reg  [15:0] dout
);
    (* ram_style = "block" *) reg [15:0] lut [0:31];
    always @(posedge clk) begin
        if (we) lut[addr] <= din;
        dout <= lut[addr];
    end
endmodule
```

## After

```verilog
module coef_lut (
    input  wire        clk,
    input  wire        we,
    input  wire [4:0]  addr,
    input  wire [15:0] din,
    output reg  [15:0] dout
);
    (* ram_style = "distributed" *) reg [15:0] lut [0:31];
    always @(posedge clk) begin
        if (we) lut[addr] <= din;
        dout <= lut[addr];
    end
endmodule
```

## Validation

```tcl
set target {coef_lut}   ;# memory name from the finding
set mem [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {PRIMITIVE_GROUP == BLOCKRAM || PRIMITIVE_GROUP == DISTRIBUTED_MEMORY}]
foreach c $mem { puts "$c ([get_property REF_NAME $c])" }
puts "Block RAM cells for $target: [llength [filter $mem {PRIMITIVE_GROUP == BLOCKRAM}]]"
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: RAM_STYLE
