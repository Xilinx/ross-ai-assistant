<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M4: Same-address read and write on a true dual-port UltraRAM

**Severity:** HIGH | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m4_hls_uram_t2p`

## Root Cause

A true dual-port (T2P) UltraRAM supports only NO_CHANGE mode. When one port
writes an address while the other port reads the same address in the same
cycle, the C/RTL simulation model returns one value and the hardware another.
The mismatch typically appears only in hardware emulation or on the board.
A simple dual-port configuration (RAM_2P: one read port, one write port)
avoids the problem, or the design must guarantee the two ports never
address the same location in one cycle.

## Detection

The scanner flags `#pragma HLS bind_storage` (or the older `resource`
pragma) with `type=ram_t2p impl=uram`. Check whether both ports can address
the same location in the same cycle; if the algorithm already separates the
addresses (for example ping-pong halves), reject the candidate with that
reason.

## Before

```cpp
#include <ap_int.h>

void frame_store(ap_uint<12> waddr, ap_uint<12> raddr, ap_uint<64> din, bool we,
                 ap_uint<64> &dout) {
    static ap_uint<64> buf[4096];
#pragma HLS bind_storage variable=buf type=ram_t2p impl=uram
    if (we) buf[waddr] = din;
    dout = buf[raddr];
}
```

## After

```cpp
#include <ap_int.h>

void frame_store(ap_uint<12> waddr, ap_uint<12> raddr, ap_uint<64> din, bool we,
                 ap_uint<64> &dout) {
    static ap_uint<64> buf[4096];
#pragma HLS bind_storage variable=buf type=ram_2p impl=uram
    if (we) buf[waddr] = din;
    dout = buf[raddr];
}
```

## Validation

After export, check the memory configuration in the Vivado netlist:

```tcl
foreach u [get_cells -hier -quiet -filter {REF_NAME == URAM288E5}] {
    puts "$u WRITE_MODE_A=[get_property -quiet WRITE_MODE_A $u] WRITE_MODE_B=[get_property -quiet WRITE_MODE_B $u]"
}
```

Run C/RTL co-simulation (or hardware emulation) with a test that reads and
writes the same address in one cycle.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: UltraRAM inference capabilities
- UG1399, *Vitis High-Level Synthesis User Guide*: BIND_STORAGE pragma
