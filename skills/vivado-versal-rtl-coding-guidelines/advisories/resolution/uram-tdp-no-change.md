<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M5: True dual-port UltraRAM not coded as NO_CHANGE

**Severity:** HIGH | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m5_uram_tdp_mode`

## Root Cause

When both UltraRAM ports write, the UltraRAM supports only NO_CHANGE mode:
each port reads only in cycles where it does not write. RTL that reads a
port in the same cycle it writes (read-first or write-first) cannot map to
UltraRAM; synthesis falls back to other resources or issues an infeasible
`ram_style` warning.

## Detection

The scanner flags `ram_style = "ultra"` memories written from two address
sources where a port's read is not in the "not writing" branch, and UltraRAM
`xpm_memory_tdpram` with WRITE_MODE_A or WRITE_MODE_B other than
`no_change`.

## Before

```verilog
module uram_tdp (
    input  wire        clk,
    input  wire        wea, web,
    input  wire [11:0] addra, addrb,
    input  wire [71:0] dina, dinb,
    output reg  [71:0] douta, doutb
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk) begin
        if (wea) mem[addra] <= dina;
        douta <= mem[addra];
    end
    always @(posedge clk) begin
        if (web) mem[addrb] <= dinb;
        doutb <= mem[addrb];
    end
endmodule
```

## After

```verilog
module uram_tdp (
    input  wire        clk,
    input  wire        wea, web,
    input  wire [11:0] addra, addrb,
    input  wire [71:0] dina, dinb,
    output reg  [71:0] douta, doutb
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk) begin
        if (wea) mem[addra] <= dina;
        else
            douta <= mem[addra];
    end
    always @(posedge clk) begin
        if (web) mem[addrb] <= dinb;
        else
            doutb <= mem[addrb];
    end
endmodule
```

For an XPM, set `.WRITE_MODE_A("no_change")` and `.WRITE_MODE_B("no_change")`.

## Validation

```tcl
set urams [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}]
puts "URAM288E5 cells: [llength $urams]"
foreach u $urams { puts "  $u" }
```

The memory must map to URAM288E5, with no "Infeasible attribute ram_style"
warning in the synthesis log.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: UltraRAM inference capabilities
