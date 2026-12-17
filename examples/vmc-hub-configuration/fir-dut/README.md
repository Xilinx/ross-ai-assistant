<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# FIR DUT Hub configuration

A minimal HDL chain in `fir_dut`: a `DUT` subsystem with Gateway In, a Digital FIR Filter, and Gateway Out, plus an unconfigured Vitis Model Composer Hub. The agent configures the Hub. It does not generate a bitstream.

## Goal

Configure the Hub for part `xcvu9p-flga2104-2-i`, a 100 MHz clock (`FPGAClockPeriod` `10` ns), and `ExportType` `IP Catalog`, targeting subsystem `fir_dut/DUT`.

## Skills used

- `vmc-hub-configuration` — mask target, then Hub API, with `Refresh` before subsystem-scoped parameters
- `vmc-hdl-block-library` — Gateway In `period` is `1/100e6` seconds, coherent with that clock

## External prerequisites

These are not skills in this repository:

- Simulink Agentic Toolkit (SATK) 2026.06.12 or newer, already installed
- MATLAB started with Vitis Model Composer 2026.1 loaded
- SATK installed with the Agentic Toolkit Installer, SATK-2026.11.a or later. `addpath` and `satk_initialize` are not required; if `startup.m` has them, ask the user to remove them (do not edit the file).

SATK skills the agent may follow while editing the model: `building-simulink-models`, `configuring-block-policy`.

## Run

From an empty directory, with VMC on the MATLAB path:

```matlab
run('input/create_fir_dut.m')
```

Then give the agent `prompt.md`. The script saves `fir_dut.slx` in the current directory. Do not commit that file.

## What a passing run shows

In order, in one `evaluate_matlab_code` call after `open_system('fir_dut')`:

1. Mask `SubsystemName` `DUT`, `BlockHierPath` `fir_dut/DUT`, `SubsystemType` `DUTNode`
2. `vmchub_set_param` `SelectHardware` to `xcvu9p-flga2104-2-i`, then `vmchub_get_param` readback of the same string
3. `SelectSubsystem` `1`, then `Refresh` `1` at model scope
4. Subsystem scope: `FPGAClockPeriod` `10`, `SimulinkSystemPeriod` `1/100e6`, `ExportType` `IP Catalog`
