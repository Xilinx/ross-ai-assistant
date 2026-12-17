<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-G2: UltraScale+ primitives instantiated in Versal RTL

**Severity:** HIGH | **Category:** UltraScale+ to Versal migration | **Detected by:** `scan_rtl.py` rule `g2_usplus_primitives`

## Root Cause

Versal replaces DSP48E2 with DSP58, RAMB36E2/RAMB18E2 with RAMB36E5/RAMB18E5,
URAM288 with URAM288E5, and CARRY8 with LOOKAHEAD8. Vivado migrates many
instantiated UltraScale+ primitives automatically, but the result emulates
the old primitive rather than using the new one well (for example a DSP58
restricted to DSP48E2 widths, or extra LUTs around a LOOKAHEAD8), and some
attributes have no Versal equivalent. Behavioral RTL or XPMs let synthesis
infer the Versal resources directly.

## Detection

The scanner flags instantiations of UltraScale+ primitives (DSP48E2,
RAMB36E2, RAMB18E2, FIFO36E2, FIFO18E2, URAM288, CARRY8 and others) outside
inactive `ifdef` branches and comments. A CARRY4/CARRY8 instance is also
reported by VRDA-A1; the report keeps one finding.

## Before

```verilog
module mul_stage (
    input  wire        clk,
    input  wire [26:0] a,
    input  wire [17:0] b,
    output wire [47:0] p
);
    DSP48E2 #(
        .AREG(1), .BREG(1), .MREG(1), .PREG(1),
        .USE_MULT("MULTIPLY")
    ) u_dsp (
        .CLK(clk),
        .A({3'b000, a}), .B(b),
        .OPMODE(9'b000000101), .ALUMODE(4'b0000), .INMODE(5'b00000),
        .CEA2(1'b1), .CEB2(1'b1), .CEM(1'b1), .CEP(1'b1),
        .P(p)
    );
endmodule
```

## After

```verilog
module mul_stage (
    input  wire        clk,
    input  wire [26:0] a,
    input  wire [17:0] b,
    output reg  [47:0] p
);
    reg [26:0] a_r;
    reg [17:0] b_r;
    reg [44:0] m_r;
    always @(posedge clk) begin
        a_r <= a;
        b_r <= b;
        m_r <= a_r * b_r;
        p   <= {{3{1'b0}}, m_r};
    end
endmodule
```

The register stages match the AREG/BREG, MREG and PREG pipeline of the
original, so synthesis packs them into one DSP58. For memories, use
`xpm_memory_*` or behavioral arrays; for FIFOs, `xpm_fifo_*`.

## Validation

```tcl
set legacy [get_cells -hier -quiet -filter {REF_NAME == DSP48E2 || REF_NAME == DSP48E5 || REF_NAME =~ RAMB*E2 || REF_NAME =~ FIFO*E2 || REF_NAME == URAM288 || REF_NAME == CARRY8}]
puts "UltraScale+ primitives or compatibility macros left: [llength $legacy]"
foreach c $legacy { puts "  $c ([get_property REF_NAME $c])" }
puts "DSP58: [llength [get_cells -hier -quiet -filter {REF_NAME == DSP58}]]"
```

Synthesis maps an instantiated DSP48E2 to the DSP48E5 compatibility macro (a
DSP58 limited to DSP48E2 widths), so a netlist can show no DSP48E2 cells while
the port is still pending. After the fix the first count is 0.

## References

- UG1273, *Versal Adaptive SoC Design Guide*: Migrating to Versal (CLB primitives)
- UG1344, *Versal Architecture Prime Series Libraries Guide*: Versal primitives
