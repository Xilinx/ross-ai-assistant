---
name: hls-dataflow-infos
description: 'Get Vitis HLS dataflow process/channel informations for a given HLS component.'
license: MIT
compatibility: "Requires Vitis 2026.1+ and Python 3.9+ (if the default python3 is older, the helper script uses the Python bundled with Vitis)."
metadata:
  stage: beta
  author: "Alex Li"
  version: "1.0.2"
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# hls-dataflow-infos

This skill collects **Vitis HLS dataflow** information (processes + channels) from an HLS component directory.

Requires C synthesis of the component: on a component without C-synthesis output the script prints `[]` with exit 0, the same as for a design without a DATAFLOW region. Run C synthesis first (for example with `/hls-run-flow`). The `cosim_*`, `fifo_empty`, `fifo_full` and `cosim_max_depth` fields stay `N/A` until C/RTL co-simulation has run (UG1702 also asks for `cosim.enable_dataflow_profiling=true` and at least two calls of the top function; with one call `cosim_avg_ii`, `cosim_max_ii` and `cosim_min_ii` stay `N/A`).

It is implemented by calling the script:

- [run.sh](./hls-scripts/run.sh)

That script:
- takes exactly **one argument**: `<component_location>`, a folder that contains `vitis-comp.json` or `hls_config.cfg`. Otherwise (no argument, more than one argument, a wrong path, or an IDE workspace folder instead of the component folder) it prints a usage message on stderr and exits with code 2. Then fix the component_location; do not report that the design has no dataflow region.
- prints a JSON array describing all detected dataflow modules, including per-process and per-channel fields

## Inputs

- `component_location` (string, required) — absolute path to the Vitis HLS component directory (the folder containing `vitis-comp.json`, or `hls_config.cfg` at its top level).
  - If the user specifies a component_location: use the user-specified component_location.
  - If the user does not specify component_location:
    - If inside Vitis Unified IDE: Call the `getActiveComponentLocation` tool to get the component_location.
    - If outside Vitis Unified IDE: Request the user to provide component_location.

## Output

- `stdout`: JSON (pretty-printed)
  - Top-level: a JSON array; each element corresponds to one dataflow module.

## How to invoke

Must `cd` into `./hls-scripts/` first.

```bash
cd ./hls-scripts
./run.sh <component_location>
```
