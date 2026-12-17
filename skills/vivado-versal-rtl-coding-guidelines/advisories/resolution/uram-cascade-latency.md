<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M1: Cascaded UltraRAM with too little read latency

**Severity:** HIGH | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m1_uram_cascade_latency`

## Root Cause

A memory deeper than 4K x 72 is built from several URAM288E5 cascaded in a
column. Read data and enables travel through every URAM in the cascade, so
a deep cascade with a short read pipeline puts several URAM delays in one
clock cycle. Typical failing paths show `URAM288E5` repeated in the logic
levels. With a cascade of four to eight URAMs, use a read latency of 4 or
more so synthesis can place pipeline registers along the cascade.

## Detection

The scanner computes the cascade height from MEMORY_SIZE and the data width
of UltraRAM XPMs (or reads CASCADE_HEIGHT when set) and flags height 4 or
more with READ_LATENCY below 4. Confirm the memory is on a clock fast
enough for the cascade delay to matter.

## Before

```verilog
module frame_buf (
    input  wire        clk,
    input  wire        we,
    input  wire [14:0] waddr, raddr,
    input  wire [71:0] din,
    output wire [71:0] dout
);
    xpm_memory_sdpram #(
        .MEMORY_PRIMITIVE("ultra"),
        .MEMORY_SIZE(32768*72),
        .WRITE_DATA_WIDTH_A(72),
        .READ_DATA_WIDTH_B(72),
        .ADDR_WIDTH_A(15),
        .ADDR_WIDTH_B(15),
        .READ_LATENCY_B(2)
    ) u_mem (
        .clka(clk), .ena(1'b1), .wea(we), .addra(waddr), .dina(din),
        .clkb(clk), .enb(1'b1), .addrb(raddr), .doutb(dout)
    );
endmodule
```

## After

```verilog
module frame_buf (
    input  wire        clk,
    input  wire        we,
    input  wire [14:0] waddr, raddr,
    input  wire [71:0] din,
    output wire [71:0] dout
);
    xpm_memory_sdpram #(
        .MEMORY_PRIMITIVE("ultra"),
        .MEMORY_SIZE(32768*72),
        .WRITE_DATA_WIDTH_A(72),
        .READ_DATA_WIDTH_B(72),
        .ADDR_WIDTH_A(15),
        .ADDR_WIDTH_B(15),
        .READ_LATENCY_B(4)
    ) u_mem (
        .clka(clk), .ena(1'b1), .wea(we), .addra(waddr), .dina(din),
        .clkb(clk), .enb(1'b1), .addrb(raddr), .doutb(dout)
    );
endmodule
```

Update the consumer of `dout` for the extra two cycles. If latency cannot
change, set `CASCADE_HEIGHT` lower and accept more URAMs.

## Validation

```tcl
set urams [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}]
foreach u $urams {
    puts "$u CASCADE_ORDER_A=[get_property -quiet CASCADE_ORDER_A $u] OREG_B=[get_property -quiet OREG_B $u]"
}
if {[llength $urams]} { report_timing -from $urams -max_paths 5 }
```

## References

- AM007, *Versal Adaptive SoC Memory Resources Architecture Manual*: UltraRAM cascade
- UG901, *Vivado Design Suite User Guide: Synthesis*: CASCADE_HEIGHT
