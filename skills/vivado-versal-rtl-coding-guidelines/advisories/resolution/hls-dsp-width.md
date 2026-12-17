<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-D10: HLS DSP58 intrinsic called with operands wider than the ports

**Severity:** MEDIUM | **Category:** DSP inference | **Detected by:** `scan_rtl.py` rule `d10_hls_dsp_width`

## Root Cause

The `hls::dsp58` intrinsics in `hls_dsp_builtins.h` map straight onto the
DSP58 ports: the multiplier takes A and D up to 27 bits and B up to 24 bits.
An operand declared wider than its port is truncated to the port width
without an error, so C simulation (which may use the full value) and the
hardware disagree.

## Detection

The scanner reads `ap_int` / `ap_uint` declarations and flags intrinsic calls
(`mul_add`, `add_mul_add`, ...) where an argument is wider than the port it
lands on. Confirm the value range can actually exceed the port width.

## Before

```cpp
#include <ap_int.h>
#include "hls_dsp_builtins.h"
using namespace hls::dsp58;

ap_int<58> mac_wide(ap_int<32> a, ap_int<24> b, ap_int<58> c) {
    return mul_add(a, b, c);
}
```

## After

```cpp
#include <ap_int.h>
#include "hls_dsp_builtins.h"
using namespace hls::dsp58;

ap_int<58> mac_fit(ap_int<27> a, ap_int<24> b, ap_int<58> c) {
    return mul_add(a, b, c);
}
```

If the full width is needed, split the operand and combine partial products,
or use plain C++ multiplication and let HLS build a wider multiplier.

## Validation

Run C/RTL co-simulation with operands at the port limits, then check the
synthesized RTL in Vivado:

```tcl
set dsps [get_cells -hier -quiet -filter {REF_NAME == DSP58}]
puts "DSP58 cells: [llength $dsps]"
foreach dsp $dsps {
    puts "$dsp A width used: [llength [get_nets -quiet -of_objects [get_pins -quiet $dsp/A[*]]]]"
}
```

## References

- UG1399, *Vitis High-Level Synthesis User Guide*: using DSP intrinsics
- AM004, *Versal Adaptive SoC DSP Engine Architecture Manual*: A, B, C, and D ports
