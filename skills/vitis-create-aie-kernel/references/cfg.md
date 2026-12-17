<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Create Kernel CFG

This reference describes how to create the compiler config file for a kernel

## Workflow Steps

1. Create Config File

## Create Config File

The config file should be named `aie.cfg`.

Use the following template for the config file:
```
[aie]
kernel-linting=true
xlopt=1
verbose=true
pl-freq=625
Xmapper=BufferOptLevel9
#stacksize=2048
#Xchess="main:backend.mist2.maxfoldk=500"
```

Notes on the template:
* `pl-freq` must be at most half the part's AI Engine clock. 625 suits the 1.25 GHz parts in `SKILL.md` step 1
  (`-2MP`). On 1 GHz grades (for example `xcvc1902-vsva2197-1LP-e-S`) the maximum is 500: the compile passes with
  `[aiecompiler 77-4472]` and `77-4249` warnings and keeps the unsupported frequency. Lower `pl-freq` to 500 for those parts.
* `xlopt=2` is deprecated in 2026.1. The compiler falls back to `xlopt=0` with a warning. Keep `xlopt=1`.
