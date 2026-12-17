<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M3: UltraRAM with byte-write enables coded as read-first or write-first

**Severity:** HIGH | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m3_uram_bytewrite_mode`

## Root Cause

During a byte write, the Versal UltraRAM does not return valid read data on
that port. Only NO_CHANGE behavior (the read register holds its value while
writing) is supported for byte-write UltraRAM. RTL that reads the same port
in the same cycle as a byte write describes read-first or write-first
behavior; synthesis either cannot map it to UltraRAM or the simulation and
hardware disagree.

## Detection

The scanner flags `ram_style = "ultra"` memories written per byte whose read
on the same address is not guarded by "no write this cycle", and UltraRAM
`xpm_memory_spram`/`xpm_memory_tdpram` with BYTE_WRITE_WIDTH_A below the
data width and WRITE_MODE_A other than `no_change`. Confirm the read uses
the write port's address.

## Before

```verilog
module uram_bw (
    input  wire        clk,
    input  wire        en,
    input  wire [7:0]  we,
    input  wire [11:0] addr,
    input  wire [63:0] din,
    output reg  [63:0] dout
);
    (* ram_style = "ultra" *) reg [63:0] mem [0:4095];
    integer i;
    always @(posedge clk) begin
        if (en) begin
            for (i = 0; i < 8; i = i + 1)
                if (we[i]) mem[addr][i*8 +: 8] <= din[i*8 +: 8];
            dout <= mem[addr];
        end
    end
endmodule
```

## After

```verilog
module uram_bw (
    input  wire        clk,
    input  wire        en,
    input  wire [7:0]  we,
    input  wire [11:0] addr,
    input  wire [63:0] din,
    output reg  [63:0] dout
);
    (* ram_style = "ultra" *) reg [63:0] mem [0:4095];
    integer i;
    always @(posedge clk) begin
        if (en) begin
            for (i = 0; i < 8; i = i + 1)
                if (we[i]) mem[addr][i*8 +: 8] <= din[i*8 +: 8];
            if (~|we)
                dout <= mem[addr];
        end
    end
endmodule
```

For an XPM, set `.WRITE_MODE_A("no_change")`.

## Validation

```tcl
set urams [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}]
puts "URAM288E5 cells: [llength $urams]"
foreach u $urams { puts "$u BWE_MODE_A=[get_property -quiet BWE_MODE_A $u]" }
```

The memory must map to URAM288E5 (no LUTRAM fallback in the synthesis log),
and post-synthesis simulation must match RTL simulation for byte writes.

## References

- UG1273, *Versal Adaptive SoC Design Guide*: UltraRAM primitives (byte write enables)
- UG901, *Vivado Design Suite User Guide: Synthesis*: UltraRAM inference capabilities
