<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-A2: Carry chains dominate the critical paths

**Severity:** MEDIUM | **Category:** Carry and arithmetic | **Detected by:** `post_synth_checks.tcl` check `a2_lookahead_critical`

## Root Cause

A wide adder, counter or comparator builds one long LOOKAHEAD8 chain. On
Versal, LOOKAHEAD8 has no built-in XOR/MUX, so each stage also needs LUTs,
and a 58- or 64-bit chain plus its input and output logic can take most of
a fast clock period. When the worst setup paths are carry chains, the fix
is to shorten the arithmetic depth per cycle, not to change placement.

## Detection

`post_synth_checks.tcl` inspects the worst failing setup paths, counts
LOOKAHEAD8 cells per path, and groups the paths by endpoint bus. Confirm
the carry chain, not routing or a hard block, accounts for most of the
path delay (`report_timing -of` the reported path).

## Before

```verilog
module acc64 (
    input  wire        clk,
    input  wire [63:0] x,
    output reg  [63:0] acc
);
    reg [63:0] x_r;
    always @(posedge clk) begin
        x_r <= x;
        acc <= acc + x_r;
    end
endmodule
```

## After

```verilog
module acc64 (
    input  wire        clk,
    input  wire [63:0] x,
    output reg  [63:0] acc
);
    reg [63:0] x_r;
    reg [32:0] lo;
    reg [31:0] hi, x_hi_d, lo_d;
    always @(posedge clk) begin
        x_r    <= x;
        lo     <= lo[31:0] + x_r[31:0];
        x_hi_d <= x_r[63:32];
        hi     <= hi + x_hi_d + lo[32];
        lo_d   <= lo[31:0];
        acc    <= {hi, lo_d};
    end
endmodule
```

The accumulator is split into two 32-bit halves with the carry registered
between them; `lo_d` realigns the low half with the high half. `acc` now
appears two cycles later than before. For still wider or faster
arithmetic, map it to a DSP58 (48-bit ALU) instead.

## Validation

```tcl
report_timing -max_paths 10 -setup
set p [lindex [get_timing_paths -max_paths 1 -setup] 0]
puts "worst slack [get_property SLACK $p]; LOOKAHEAD8 on path: [llength [get_cells -quiet -of_objects $p -filter {REF_NAME == LOOKAHEAD8}]]"
```

## References

- UG1273, *Versal Adaptive SoC Design Guide*: CLB primitives (carry chains)
- UG949, *UltraFast Design Methodology Guide*: Reducing logic levels
