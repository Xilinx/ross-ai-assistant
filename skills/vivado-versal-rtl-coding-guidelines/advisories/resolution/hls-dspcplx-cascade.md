<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-C5: HLS DSPCPLX intrinsics chained without the cascade class

**Severity:** MEDIUM | **Category:** DSPCPLX cascade | **Detected by:** `scan_rtl.py` rule `c5_hls_cplx_no_cascade`

## Root Cause

When one `hls::dspcplx` multiply-add result is passed straight into the next
`mul_add` as a plain value, the HLS scheduler is free to insert registers
between the calls. Those registers sit where the DSPCPLX PCOUT-to-PCIN
cascade would be, so the chain is built through fabric. The `cascade<>`
class tells the scheduler the result is a cascade output and keeps the
register placement the DSPCPLX cascade needs.

## Detection

The scanner flags files that use `hls::dspcplx` intrinsics, feed one call's
result into a later `mul_add`, and never use `cascade<`. Confirm the calls
form one accumulation chain.

## Before

```cpp
#include <ap_int.h>
#include <complex>
#include "hls_dsp_builtins.h"

typedef std::complex<ap_int<18>> cin_t;
typedef std::complex<ap_int<58>> cacc_t;

cacc_t cfir3(cin_t x0, cin_t x1, cin_t x2, cin_t h0, cin_t h1, cin_t h2) {
#pragma HLS PIPELINE II=1
    cacc_t p0 = hls::dspcplx::mul(x0, h0);
    cacc_t p1 = hls::dspcplx::mul_add(x1, h1, p0);
    cacc_t p2 = hls::dspcplx::mul_add(x2, h2, p1);
    return p2;
}
```

## After

```cpp
#include <ap_int.h>
#include <complex>
#include "hls_dsp_builtins.h"

typedef std::complex<ap_int<18>> cin_t;
typedef std::complex<ap_int<58>> cacc_t;

cacc_t cfir3(cin_t x0, cin_t x1, cin_t x2, cin_t h0, cin_t h1, cin_t h2) {
#pragma HLS PIPELINE II=1
    hls::dspcplx::cascade<> c0 = hls::dspcplx::mul(x0, h0);
    hls::dspcplx::cascade<> c1 = hls::dspcplx::mul_add(x1, h1, c0);
    return hls::dspcplx::mul_add(x2, h2, c1);
}
```

Use the exact `cascade<>` template arguments and return types documented for
your Vitis HLS release in UG1399.

## Validation

After C synthesis and export, check the cascade in the Vivado netlist:

```tcl
foreach c [get_cells -hier -quiet -filter {REF_NAME == DSPCPLX}] {
    puts "$c PCIN_RE connected: [expr {[llength [get_nets -quiet -of_objects [get_pins -quiet $c/PCIN_RE[*]]]] > 0}]"
}
```

## References

- UG1399, *Vitis High-Level Synthesis User Guide*: DSP complex intrinsics
- UG1399, *Vitis High-Level Synthesis User Guide*: DSP cascading
