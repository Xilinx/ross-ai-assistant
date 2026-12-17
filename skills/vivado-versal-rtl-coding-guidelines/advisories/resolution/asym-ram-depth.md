<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M2: Asymmetric RAM whose size exceeds 32-bit arithmetic

**Severity:** MEDIUM | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m2_asym_ram_too_deep`

## Root Cause

Asymmetric RAM inference (different write and read widths) computes the
memory size and the width ratio from the parameters. When the address width
is above 31 bits or the total size reaches 2^31 bits, that arithmetic can
overflow, and the inferred memory no longer matches the RTL. Memories that
large do not fit on-chip anyway; they are usually a parameter mistake or a
buffer that belongs in external memory.

## Detection

The scanner flags asymmetric XPMs and UG901-style asymmetric RAM modules
(`WIDTHA`/`WIDTHB`, `SIZEA`/`SIZEB`, `ADDRWIDTHA`/`ADDRWIDTHB`) whose address
width is above 31 or whose size reaches 2^31 bits. Confirm the parameters
that are actually passed in the instantiation.

## Before

```verilog
module asym_ram #(
    parameter WIDTHA     = 4,
    parameter SIZEA      = 1 << 32,
    parameter ADDRWIDTHA = 32,
    parameter WIDTHB     = 16,
    parameter SIZEB      = 1 << 30,
    parameter ADDRWIDTHB = 30
) (
    input  wire                  clkA, clkB, weA,
    input  wire [ADDRWIDTHA-1:0] addrA,
    input  wire [ADDRWIDTHB-1:0] addrB,
    input  wire [WIDTHA-1:0]     diA,
    output reg  [WIDTHB-1:0]     doB
);
    reg [WIDTHA-1:0] ram [0:SIZEA-1];
    integer i;
    always @(posedge clkA)
        if (weA) ram[addrA] <= diA;
    always @(posedge clkB)
        for (i = 0; i < 4; i = i + 1)
            doB[i*WIDTHA +: WIDTHA] <= ram[{addrB, i[1:0]}];
endmodule
```

## After

```verilog
module asym_ram #(
    parameter WIDTHA     = 4,
    parameter SIZEA      = 1 << 20,
    parameter ADDRWIDTHA = 20,
    parameter WIDTHB     = 16,
    parameter SIZEB      = 1 << 18,
    parameter ADDRWIDTHB = 18
) (
    input  wire                  clkA, clkB, weA,
    input  wire [ADDRWIDTHA-1:0] addrA,
    input  wire [ADDRWIDTHB-1:0] addrB,
    input  wire [WIDTHA-1:0]     diA,
    output reg  [WIDTHB-1:0]     doB
);
    reg [WIDTHA-1:0] ram [0:SIZEA-1];
    integer i;
    always @(posedge clkA)
        if (weA) ram[addrA] <= diA;
    always @(posedge clkB)
        for (i = 0; i < 4; i = i + 1)
            doB[i*WIDTHA +: WIDTHA] <= ram[{addrB, i[1:0]}];
endmodule
```

If the application needs more capacity, instantiate several banks and
decode the upper address bits outside the RAM module.

## Validation

```tcl
set target {asym_ram}   ;# memory name from the finding
set mem [filter [get_cells -hier -quiet -filter "NAME =~ *${target}*"] {PRIMITIVE_GROUP == BLOCKRAM || PRIMITIVE_GROUP == DISTRIBUTED_MEMORY}]
puts "Memory primitives for $target: [llength $mem]"
foreach c $mem { puts "  $c ([get_property REF_NAME $c])" }
```

Also check the synthesis log for RAM inference messages on the memory.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: Asymmetric RAMs
