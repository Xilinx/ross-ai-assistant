<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S4: Same module name defined in more than one file

**Severity:** HIGH | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s4_duplicate_module`

## Root Cause

When two source files (often from two different IPs) define a module or
entity with the same name, synthesis compiles both but elaborates only one
definition. Every instance of that name, in both IPs, then uses whichever
definition won. If the two versions differ (ports, parameters, behavior),
one IP silently gets the wrong logic; the problem may show up only in
hardware.

## Detection

The scanner collects every Verilog module and VHDL entity name across the
scanned files and flags names defined in more than one file. Confirm the
two definitions actually differ; identical copies are still a maintenance
risk but cannot change behavior.

## Before

Two IPs ship their own synchronizer with the same name:

```verilog
// ip_a/rtl/sync_cell.v
module sync_cell (input wire clk, input wire d, output reg q);
    reg m;
    always @(posedge clk) begin m <= d; q <= m; end
endmodule

// ip_b/rtl/sync_cell.v  (three stages, different behavior)
module sync_cell (input wire clk, input wire d, output reg q);
    reg m1, m2;
    always @(posedge clk) begin m1 <= d; m2 <= m1; q <= m2; end
endmodule
```

## After

Give each IP its own module name (or a package prefix), or synthesize one
IP out of context so its internal names are isolated:

```verilog
// ip_a/rtl/ipa_sync_cell.v
module ipa_sync_cell (input wire clk, input wire d, output reg q);
    reg m;
    always @(posedge clk) begin m <= d; q <= m; end
endmodule

// ip_b/rtl/ipb_sync_cell.v
module ipb_sync_cell (input wire clk, input wire d, output reg q);
    reg m1, m2;
    always @(posedge clk) begin m1 <= d; m2 <= m1; q <= m2; end
endmodule
```

## Validation

```tcl
set target {sync_cell}   ;# module name from the finding
foreach f [get_files -quiet -filter {FILE_TYPE =~ *Verilog* || FILE_TYPE == VHDL}] { puts $f }
foreach c [get_cells -hier -quiet -filter "ORIG_REF_NAME =~ *${target}* || REF_NAME =~ *${target}*"] {
    puts "$c [get_property -quiet ORIG_REF_NAME $c]"
}
```

Check the synthesis log for warnings about a module being redefined or
overwritten.

## References

- UG896, *Vivado Design Suite User Guide: Designing with IP*: Out-of-context IP synthesis
- UG901, *Vivado Design Suite User Guide: Synthesis*: Synthesis
