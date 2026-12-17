<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-G1: Migrated design limited by carry chains on critical paths

**Severity:** HIGH | **Category:** UltraScale+ to Versal migration | **Detected by:** `post_synth_checks.tcl` check `a2_lookahead_critical` (with migration set)

## Root Cause

UltraScale+ CARRY8 includes the XOR and MUX stages of each bit. The Versal
LOOKAHEAD8 does not, so the same adder needs an extra LUT level before the
carry chain, and long chains are slower overall. Arithmetic that met timing
on UltraScale+ (wide counters, accumulators, comparators in one cycle) can
become the critical path after migration even at the same clock rate.

## Detection

When the design is marked as migrated from UltraScale+
(`migration_from_usplus` in `review.json`, or `::VRDA_MIGRATION 1` for the
Tcl), `post_synth_checks.tcl` reports carry-dominated failing paths as
VRDA-G1 as well as VRDA-A2; the report keeps G1 (HIGH). Confirm the path
also exists in the UltraScale+ version with more slack.

## Before

```verilog
module ts_counter (
    input  wire        clk,
    input  wire        tick,
    output reg  [63:0] ts
);
    always @(posedge clk) if (tick) ts <= ts + 64'd1;
endmodule
```

## After

```verilog
module ts_counter (
    input  wire        clk,
    input  wire        tick,
    output reg  [63:0] ts
);
    reg [31:0] lo, hi;
    reg        wrap;
    always @(posedge clk) begin
        if (tick) lo <= lo + 32'd1;
        wrap <= tick && (lo == 32'hFFFF_FFFF);
        if (wrap) hi <= hi + 32'd1;
        ts <= {hi, lo};
    end
endmodule
```

The counter is split into two 32-bit halves with the carry registered.
The high half updates one cycle after the low half wraps, so `ts` can be
briefly inconsistent at the wrap; if readers need an atomic value, sample
both halves on a cycle when `wrap` is low.

## Validation

```tcl
set p [lindex [get_timing_paths -max_paths 1 -setup] 0]
puts "worst slack [get_property SLACK $p]; LOOKAHEAD8 on path: [llength [get_cells -quiet -of_objects $p -filter {REF_NAME == LOOKAHEAD8}]]"
report_design_analysis -logic_level_distribution
```

## References

- UG1273, *Versal Adaptive SoC Design Guide*: CLB primitives (carry chains)
- UG949, *UltraFast Design Methodology Guide*: Reducing logic levels
