<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M7: UltraRAM read and write paths with different enable or reset

**Severity:** MEDIUM | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m7_uram_enable_mismatch`

## Root Cause

UltraRAM inference matches the RTL against a small set of templates where
the write and the read register share the same enable and reset structure.
When the read register is guarded by an enable or reset that the write path
does not use, the memory no longer matches a URAM template, and synthesis
falls back to LUTRAM or block RAM even though `ram_style = "ultra"` is set.

## Detection

The scanner flags `ram_style = "ultra"` memories whose read sits in a
different clocked block from the write and is guarded by signals the write
guard does not contain. Confirm with the synthesis log that the memory did
not map to URAM288E5.

## Before

```verilog
module en_buf (
    input  wire        clk,
    input  wire        we, re,
    input  wire [11:0] waddr, raddr,
    input  wire [71:0] din,
    output reg  [71:0] dout
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk)
        if (we) mem[waddr] <= din;
    always @(posedge clk)
        if (re) dout <= mem[raddr];
endmodule
```

## After

```verilog
module en_buf (
    input  wire        clk,
    input  wire        en, we,
    input  wire [11:0] waddr, raddr,
    input  wire [71:0] din,
    output reg  [71:0] dout
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk)
        if (en) begin
            if (we) mem[waddr] <= din;
        end
    always @(posedge clk)
        if (en) dout <= mem[raddr];
endmodule
```

## Validation

```tcl
puts "URAM288E5 cells: [llength [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}]]"
puts "LUTRAM cells: [llength [get_cells -hier -quiet -filter {PRIMITIVE_GROUP == DISTRIBUTED_MEMORY}]]"
```

Also confirm the synthesis log has no "Infeasible attribute ram_style"
warning for the memory.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: RAM HDL coding techniques
