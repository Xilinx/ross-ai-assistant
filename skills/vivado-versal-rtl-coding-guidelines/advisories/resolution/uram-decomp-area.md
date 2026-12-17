<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M6: Multi-URAM memory with no RAM_DECOMP attribute

**Severity:** MEDIUM | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m6_uram_no_ram_decomp`

## Root Cause

A URAM288E5 holds 4K x 72 bits. A memory deeper or wider than that is split
across several URAMs, and the default split favors performance, which can
use noticeably more URAMs than needed. The RAM_DECOMP attribute (Vivado
2024.1 and later) with the value `area` asks synthesis for the
decomposition that uses the fewest URAMs, at the cost of extra output
multiplexing.

## Detection

The scanner flags `ram_style = "ultra"` arrays deeper than 4096 words or
wider than 72 bits with no `ram_decomp` attribute. An explicit
`ram_decomp = "power"` is a deliberate power/area trade and is not a
finding, and XPM memories or URAM primitives are out of scope because the
attribute only applies to inferred arrays. Confirm the URAM count matters (device near full, or the memory is
replicated).

## Before

```verilog
module deep_buf (
    input  wire        clk,
    input  wire        we,
    input  wire [12:0] waddr, raddr,
    input  wire [71:0] din,
    output reg  [71:0] dout
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:8191];
    always @(posedge clk) begin
        if (we) mem[waddr] <= din;
        dout <= mem[raddr];
    end
endmodule
```

## After

```verilog
module deep_buf (
    input  wire        clk,
    input  wire        we,
    input  wire [12:0] waddr, raddr,
    input  wire [71:0] din,
    output reg  [71:0] dout
);
    (* ram_style = "ultra", ram_decomp = "area" *) reg [71:0] mem [0:8191];
    always @(posedge clk) begin
        if (we) mem[waddr] <= din;
        dout <= mem[raddr];
    end
endmodule
```

## Validation

```tcl
puts "URAM288E5 cells: [llength [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}]]"
report_utilization -hierarchical -hierarchical_depth 3
```

Compare the URAM count and the worst read path slack before and after the
change.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: RAM_DECOMP
