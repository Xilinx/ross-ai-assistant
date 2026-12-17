<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-B1: Cascaded, initialized block RAM not validated before hardware

**Severity:** HIGH | **Category:** Block RAM hardware safety | **Detected by:** `post_synth_checks.tcl` check `b1_bram_cascade_init`

## Root Cause

Deep memories are split across several block RAMs and chained through the
dedicated cascade ports. When those memories also carry initial contents
(ROMs, coefficient tables, preloaded buffers), synthesis optimizes the
stored data together with the cascade structure. That combination has
caused designs that pass RTL simulation to fail in hardware. The risk is
low, but the failure is expensive to debug, so cascaded and initialized
block RAMs are worth one extra validation run before going to hardware.

## Detection

`post_synth_checks.tcl` lists block RAM cells whose CASCADE_ORDER_A is
FIRST, MIDDLE or LAST and whose INIT_xx properties are not all zero, grouped
by memory. Every group found is a candidate; confirm it by running the
validation below.

## Before

```verilog
module coef_rom (
    input  wire        clk,
    input  wire [15:0] addr,
    output reg  [3:0]  dout
);
    reg [3:0] coef [0:65535];
    initial $readmemh("coef.mem", coef);
    always @(posedge clk) dout <= coef[addr];
endmodule
```

## After

```verilog
module coef_rom (
    input  wire        clk,
    input  wire [15:0] addr,
    output reg  [3:0]  dout
);
    (* cascade_height = 1 *) reg [3:0] coef [0:65535];
    initial $readmemh("coef.mem", coef);
    always @(posedge clk) dout <= coef[addr];
endmodule
```

Apply `cascade_height = 1` only if the comparison below shows a difference,
or as a precaution on memories whose failure would be hard to diagnose; it
uses more block RAMs and output multiplexing. Without editing the RTL, the
same property can be set from an XDC file used in synthesis:
`set_property CASCADE_HEIGHT 1 [get_cells coef_reg]`. Set it per memory: the
global `synth_design -max_bram_cascade_height` option did not remove block
RAM cascades on Versal in Vivado 2025.2 or 2026.1.

## Validation

Run in the open synthesized design, once on the baseline and again after
adding CASCADE_HEIGHT 1 and re-running synthesis:

```tcl
set casc [get_cells -hier -quiet -filter {PRIMITIVE_GROUP == BLOCKRAM && CASCADE_ORDER_A != NONE}]
puts "Cascaded block RAMs: [llength $casc]"
foreach c $casc { puts "  $c CASCADE_ORDER_A=[get_property CASCADE_ORDER_A $c]" }
write_verilog -mode funcsim -force post_synth_netlist.v
```

After the fix the memory's cells no longer appear in the list (synthesis
also reports Synth 8-6039, "This RAM won't be implemented using cascade
chain"). Run the same testbench on the RTL and on both netlists. If the
baseline netlist disagrees with RTL while the non-cascaded one agrees, keep
CASCADE_HEIGHT 1 for production and contact AMD support with the design.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: CASCADE_HEIGHT
- UG912, *Vivado Design Suite Properties Reference Guide*: CASCADE_HEIGHT
- UG900, *Vivado Design Suite User Guide: Logic Simulation*: Post-synthesis functional simulation
