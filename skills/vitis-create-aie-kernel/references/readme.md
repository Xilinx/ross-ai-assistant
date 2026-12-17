<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Create Kernel README

This reference describes the `README.md` that documents a generated kernel project.

## Workflow Steps

1. Create the README

## Create the README

Write `README.md` in the project directory. Fill every section from the files you wrote and the results you
measured. Do not copy numbers from a previous run, and write "not run" for a step you skipped.

Template:
```
# KERNEL

<One or two sentences: what the kernel computes.>

## Target
<Part, board and architecture (AIE or AIE-ML), tools version.>

## Ports
| Port | Direction | Type | Samples per iteration | Top-level |
|------|-----------|------|-----------------------|-----------|
| sig_i | in | stream int32 | 256 | plio `data/sig_i.txt` |

## Numeric contract
<Types, accumulator, shift, rounding, saturation, state across iterations.>

## Files
<One line per file: KERNEL.hpp, KERNEL.cpp, KERNEL_graph.h, KERNEL_app.cpp, KERNEL_app.aiecst, aie.cfg, Makefile, data/.>

## Build and run
<source <Vitis install>/settings64.sh>
make x86com x86sim      # x86 simulation, output in x86simulator_output/data/
make                    # hardware compile
make sim                # aiesimulator

## Results
<x86sim: pass or fail, maximum error against the golden model. Hardware compile: pass or fail or not run. Checklist result.>
```
