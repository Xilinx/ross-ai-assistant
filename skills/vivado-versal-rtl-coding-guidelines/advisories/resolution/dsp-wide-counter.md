<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D7: Counter wider than 48 bits targeted at DSP

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d7_wide_dsp_counter`

## Root Cause

The Binary Counter LogiCORE IP can place a counter in a single DSP, which
supports up to 48 bits in that mode. It does not cascade DSPs, so a wider
counter configured for DSP implementation does not build as a DSP counter.
A behavioral counter wider than 48 bits forced into DSPs with
`use_dsp = "yes"` has the same limit.

## Detection

The scanner flags a `c_counter_binary*` instance whose Q output connects to
a signal wider than 48 bits, and behavioral counters wider than 48 bits that
carry `use_dsp = "yes"`. Open the IP configuration (.xci) to confirm the
implementation is set to DSP48.

## Before

```verilog
module cnt64 (
    input  wire        clk,
    output reg  [63:0] count
);
    (* use_dsp = "yes" *) reg [63:0] cnt_dsp;
    always @(posedge clk) begin
        cnt_dsp <= cnt_dsp + 1;
        count   <= cnt_dsp;
    end
endmodule
```

## After

Leave the counter in fabric (or build a cascaded DSP counter from the DSP
Macro IP or a Vivado language template):

```verilog
module cnt64 (
    input  wire        clk,
    output reg  [63:0] count
);
    reg [63:0] cnt_fab;
    always @(posedge clk) begin
        cnt_fab <= cnt_fab + 1;
        count   <= cnt_fab;
    end
endmodule
```

## Validation

```tcl
set target {cnt}   ;# counter register from the finding
set regs [get_cells -hier -quiet -filter "NAME =~ *${target}*_reg* && IS_SEQUENTIAL"]
puts "Counter cells for $target: [llength $regs] ([llength [filter $regs {REF_NAME == DSP58}]] DSP58)"
if {[llength $regs]} { report_timing -to $regs -max_paths 3 }
```

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: USE_DSP
- PG105, *Binary Counter LogiCORE IP Product Guide*
