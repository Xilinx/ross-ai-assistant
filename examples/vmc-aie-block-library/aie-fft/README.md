<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# AI Engine FFT on an empty model

`input/create_aie_chain.m` creates an empty model named `aie_chain`. The agent adds a Buffer IO FFT and configures it. This drop does not include an SSR reconfiguration skill. Leave `ssr` at 1.

## Goal

Add `XilinxModelComposer/AI Engine/DSP/Buffer IO/FFT` and configure a 512-point `cint16` transform that saturates instead of wrapping.

## Skill used

- `vmc-aie-block-library`

## External prerequisites

Not skills in this repository:

- Simulink Agentic Toolkit (SATK) 2026.06.12 or newer
- MATLAB started with Vitis Model Composer 2026.1 loaded
- SATK installed with the Agentic Toolkit Installer, SATK-2026.11.a or later. `addpath` and `satk_initialize` are not required; if `startup.m` has them, ask the user to remove them (do not edit the file).

SATK skill the agent may follow for block placement: `building-simulink-models`.

## Run

From an empty directory:

```matlab
run('input/create_aie_chain.m')
```

Then give the agent `prompt.md`. Do not commit `aie_chain.slx`.

## What a passing run shows

On the FFT block, in this order: `input_window_size` `512`, then `point_size` `512`, then `shift_val` `9` and `sat_mode` `1-Asymmetric`. Data type `cint16`.
