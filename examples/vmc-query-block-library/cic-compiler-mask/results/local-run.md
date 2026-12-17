<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Local CIC Compiler query

Date: 2026-10-15. MATLAB R2026a, VMC 2026.2, broker session `vmc-5dd94e84`. No model was created.

One library hit. The path has a trailing space:

```text
XilinxModelComposer/HDL/DSP/AXI-S/CIC Compiler 4.0 
```

`Simulink.Mask.get` returned 36 parameters. The first pairs:

```text
filter_type                Filter Type
number_of_stages           Number of Stages
differential_delay         Differential Delay
number_of_channels         Number of Channels
sample_rate_changes
fixed_or_initial_rate      Fixed or Initial Rate
minimum_rate               Minimum Rate
maximum_rate               Maximum Rate
```

`sample_rate_changes` has an empty prompt. Splitting `MaskPromptString` on `|` would drop it.
