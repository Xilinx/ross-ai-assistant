<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T6: LOC-constrained registers clocked through an inserted buffer

**Severity:** MEDIUM | **Category:** Timing and constraints | **Detected by:** `post_synth_checks.tcl` check `t6_loc_bufg`

## Root Cause

Registers with a fixed LOC (for example near an I/O bank or a hard block)
are placed exactly where the constraint says. If their clock comes through
a global buffer that synthesis inserted, the placer chooses that buffer's
location on its own, possibly far from the LOC sites. The clock then
travels a long way to reach the fixed registers, adding insertion delay
and skew relative to the data, which shows up as setup failures on paths
that are physically short.

## Detection

`post_synth_checks.tcl` finds registers with IS_LOC_FIXED set whose clock
net is driven by a BUFG* cell matching the tool-inserted naming pattern
(`*_BUFG_inst`). Confirm the buffer's placed location after
implementation.

## Before

```tcl
create_clock -period 4.000 -name clk [get_ports clk]
set_property LOC SLICE_X40Y40 [get_cells loc_q_reg]
```

## After

Either place the clock buffer explicitly near the LOC sites, or keep the
tool from inserting a global buffer on that clock when local routing is
enough:

```tcl
create_clock -period 4.000 -name clk [get_ports clk]
set_property LOC SLICE_X40Y40 [get_cells loc_q_reg]
set_property CLOCK_BUFFER_TYPE NONE [get_nets clk]
```

If the clock fans out widely, instantiate a BUFGCE in RTL and constrain it
to a clock region next to the LOC sites instead.

## Validation

```tcl
foreach b [get_cells -hier -quiet -filter {REF_NAME =~ BUFG*}] {
    puts "$b LOC=[get_property -quiet LOC $b] CLOCK_REGION=[get_property -quiet CLOCK_REGION [get_sites -quiet -of_objects $b]]"
}
set fixed [get_cells -hier -quiet -filter {IS_LOC_FIXED == 1 && PRIMITIVE_GROUP == REGISTER}]
if {[llength $fixed]} { report_timing -to $fixed -max_paths 5 }
```

## References

- UG912, *Vivado Design Suite Properties Reference Guide*: CLOCK_BUFFER_TYPE
- UG949, *UltraFast Design Methodology Guide*: Clocking
