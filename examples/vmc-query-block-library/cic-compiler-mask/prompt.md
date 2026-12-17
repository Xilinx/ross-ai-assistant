<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# CIC Compiler mask — prompt

Before I add the AXI-S CIC Compiler block to a model, what parameters does it take? I do not want to guess names and get `set_param` errors.

Use the loaded XilinxModelComposer library. Report the exact library path under `XilinxModelComposer/HDL/DSP/AXI-S/`. If the block name has a trailing space, keep it. List each mask parameter as a name and prompt pair from `Simulink.Mask.get`. Do not split `MaskPromptString` on `|`. Do not add the block to a model. Do not create a model.
