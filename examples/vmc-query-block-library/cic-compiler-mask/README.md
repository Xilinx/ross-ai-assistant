<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# CIC Compiler mask parameters

There is no model and no input script. The agent reads the CIC Compiler entry in the loaded `XilinxModelComposer` library and reports its mask. It does not add the block to a design.

## Goal

Report the exact library path of the AXI-S CIC Compiler and list each mask parameter with its prompt. Keep a trailing space when the library block name has one.

## Skill used

- `vmc-query-block-library`

## External prerequisites

Not skills in this repository:

- Simulink Agentic Toolkit (SATK) 2026.06.12 or newer
- MATLAB started with Vitis Model Composer 2026.1 loaded
- SATK installed with the Agentic Toolkit Installer, SATK-2026.11.a or later. `addpath` and `satk_initialize` are not required; if `startup.m` has them, ask the user to remove them (do not edit the file).

SATK skill for a knowledge-graph index, when one is configured: `curating-library-kg`. This example still expects a live `Simulink.Mask.get` read of the library block.

## Run

Give the agent `prompt.md`. Do not create a model.

## What a passing run shows

The path is under `XilinxModelComposer/HDL/DSP/AXI-S/` and ends with the block name as stored, including a trailing space when that is the name. Parameters come from `Simulink.Mask.get`, as name and prompt pairs. An empty prompt is still a parameter. The reply does not split `MaskPromptString` on `|`.
