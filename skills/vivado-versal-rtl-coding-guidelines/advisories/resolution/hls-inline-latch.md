<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S7: HLS function with conditional outputs and no INLINE or PIPELINE

**Severity:** MEDIUM | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s7_hls_latch_function`

## Root Cause

A small HLS sub-function that is not inlined becomes its own RTL module.
If it writes an output argument only inside an `if` with no `else`, the
module must hold the old output value on the other path; as a standalone
combinational module that can become a latch, and C simulation (where the
caller's variable simply keeps its value) does not show the problem.
Inlining the function into its caller, or assigning the output on every
path, removes the latch.

## Detection

The scanner flags non-top HLS functions that write a non-const reference
or pointer argument only under an `if` without `else`, and have no INLINE,
PIPELINE or INTERFACE pragma. Testbench files (with `main`) are skipped.

## Before

```cpp
#include <ap_int.h>

static void clip_pixel(ap_uint<12> in, ap_uint<12> limit, ap_uint<12> &out) {
    if (in > limit) {
        out = limit;
    }
}

void pixel_top(ap_uint<12> pix, ap_uint<12> &pix_out) {
#pragma HLS INTERFACE mode=ap_ctrl_none port=return
    pix_out = pix;
    clip_pixel(pix, 4000, pix_out);
}
```

## After

```cpp
#include <ap_int.h>

static void clip_pixel(ap_uint<12> in, ap_uint<12> limit, ap_uint<12> &out) {
#pragma HLS INLINE
    if (in > limit) {
        out = limit;
    }
}

void pixel_top(ap_uint<12> pix, ap_uint<12> &pix_out) {
#pragma HLS INTERFACE mode=ap_ctrl_none port=return
    pix_out = pix;
    clip_pixel(pix, 4000, pix_out);
}
```

Alternatively give `out` a value on every path (`else { out = in; }`).

## Validation

After export, check the netlist for latches:

```tcl
puts "Latches: [llength [get_cells -hier -quiet -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]]"
```

The Vitis HLS synthesis report should no longer list `clip_pixel` as a
separate module.

## References

- UG1399, *Vitis High-Level Synthesis User Guide*: INLINE pragma
