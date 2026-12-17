<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# 100 MHz FIR chain

`input/create_fir_dut.m` creates an empty model named `fir_dut`. The agent builds an HDL chain inside a `DUT` subsystem, links the FIR coefficients to an FDATool block, and places a Hub without configuring it. Hub configuration is the `vmc-hub-configuration` example.

This is the design the `tests/vmc-hdl-block-library/smoke` suite runs. Its input is a copy of `input/create_fir_dut.m`; update that copy when this script changes. The `tests/vmc-hdl-block-library/fdatool-placement` suite keeps a second copy and runs the same design without telling the agent where the FDATool goes.

## Goal

In `fir_dut/DUT`, connect Gateway In to a Digital FIR Filter, and that filter to Gateway Out. Set Gateway In `period` to `1/100e6` seconds, `n_bits` `16`, `bin_pt` `14`, signed. Link the FIR coefficients to an FDATool block on `fir_dut`. Place a Vitis Model Composer Hub on `fir_dut`, outside `DUT`.

## Skill used

- `vmc-hdl-block-library`

## External prerequisites

Not skills in this repository:

- Simulink Agentic Toolkit (SATK) 2026.06.12 or newer
- MATLAB started with Vitis Model Composer 2026.1 loaded
- SATK installed with the Agentic Toolkit Installer, SATK-2026.11.a or later. `addpath` and `satk_initialize` are not required; if `startup.m` has them, ask the user to remove them (do not edit the file).

SATK skill the agent may follow for block placement: `building-simulink-models`.

## Run

From an empty directory, copy `input/create_fir_dut.m` there and give the agent `prompt.md`. The agent runs the script itself. Do not commit `fir_dut.slx`.

## What a passing run shows

Gateway In `period` is `1/100e6` seconds, with `n_bits` `16`, `bin_pt` `14`, and signed arithmetic. The blocks inside `DUT` are connected Gateway In, then Digital FIR Filter, then Gateway Out. The FIR `coefficientvector` is `xlfda_numerator([bdroot, '/FDATool'])`, linked to `fir_dut/FDATool`. `fir_dut/Vitis Model Composer Hub` is present, outside `DUT`, and unconfigured. No code generation.
