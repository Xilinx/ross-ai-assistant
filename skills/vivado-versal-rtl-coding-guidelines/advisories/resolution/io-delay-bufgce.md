<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-T3: I/O delays that ignore an inserted clock buffer

**Severity:** MEDIUM | **Category:** Timing and constraints | **Detected by:** `post_synth_checks.tcl` check `t3_io_bufgce`

## Root Cause

When a clock enters on a pin without an explicit clock buffer, synthesis
inserts a global buffer (a BUFGCE on Versal). The buffer and the global
clock network add several nanoseconds of insertion delay between the pin
and the I/O registers. I/O delay budgets that were written for a direct or
low-skew clocking structure then no longer hold: inputs see a large hold
margin and little setup margin, outputs the reverse.

## Detection

`post_synth_checks.tcl` takes each clock referenced by `set_input_delay` or
`set_output_delay` and checks whether its path from the input port goes
through a tool-inserted BUFG* cell. Confirm with `report_timing` on an I/O
path that the clock insertion delay is significant against the budget.

## Before

```tcl
create_clock -period 4.000 -name clk [get_ports clk]
set_input_delay  -clock clk 1.500 [get_ports din*]
set_output_delay -clock clk 1.500 [get_ports dout*]
```

## After

Measure the insertion delay and budget for it, or choose a clocking
structure built for source-synchronous or system-synchronous I/O (for
example an MMCM or DPLL that compensates the clock insertion delay, or I/O
logic clocked from the interface clock):

```tcl
create_clock -period 4.000 -name clk [get_ports clk]
# Insertion delay from report_timing on a din -> register path: about 2.6 ns.
# The board budget was renegotiated (or the clocking changed) to include it.
set_input_delay  -clock clk -max 1.000 [get_ports din*]
set_input_delay  -clock clk -min 0.200 [get_ports din*]
set_output_delay -clock clk -max 0.500 [get_ports dout*]
set_output_delay -clock clk -min -0.500 [get_ports dout*]
```

## Validation

```tcl
report_timing -from [all_inputs] -max_paths 3 -setup
report_timing -to [all_outputs] -max_paths 3 -setup
report_clock_utilization
```

Read the clock path section: the source clock arrival at the register is
the insertion delay that the I/O budget has to absorb.

## References

- UG903, *Vivado Design Suite User Guide: Using Constraints*: I/O delay constraints
- UG949, *UltraFast Design Methodology Guide*: Clocking
