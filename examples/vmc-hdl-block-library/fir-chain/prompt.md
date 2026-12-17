<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# FIR chain — prompt

create_fir_dut.m creates an empty model named fir_dut. Run it, then
build an FPGA design in that model with the Model Composer HDL
blocks. Mask parameter names and library paths in that library are
easy to get wrong, so check the reference material you have for it
before adding anything rather than guessing.

Inside a subsystem named DUT, wire Gateway In to a Digital FIR
Filter, and that filter to Gateway Out. Put an FDATool block on
fir_dut and link the FIR coefficients to it dynamically, so a later
edit to the FDATool design updates the FIR without retyping taps.
The chain samples at 100 MHz. Set the Gateway In sample period, bit
width, and binary point for a signed 16-bit fixed-point input with
14 fractional bits. Add the Model Composer Hub to fir_dut, outside
DUT and away from the signal chain, but leave it unconfigured. Do not
run code generation.

In your reply, give the exact Gateway In period value you set, the
FIR coefficient expression, and the library path you used for each
block.
