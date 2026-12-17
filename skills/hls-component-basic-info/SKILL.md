---
name: hls-component-basic-info
description: 'Get Vitis HLS component basic informations for a given HLS component. The basic informations includes component name, source files, testbench files, include paths and top function'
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

# hls-component-basic-info

This skill collects **Vitis HLS component basic** information from an HLS component directory.

## Inputs

- `component_location` (string, required) — absolute path to the Vitis HLS component directory (the folder containing `vitis-comp.json`, or `hls_config.cfg` if there is no `vitis-comp.json`). If the user does not specify it:
  - If inside Vitis Unified IDE: Call the `getActiveComponentLocation` tool to get the component_location. It returns the active component of any type (HLS, AIE, application). If it returns nothing, or the returned component is not an HLS component (`componentType` in its `vitis-comp.json` is not `HLS`), request the user to provide component_location.
  - If outside Vitis Unified IDE: Request the user to provide component_location.

## Output

- `stdout`: JSON (pretty-printed)
  - Top-level: a JSON object.
  - The JSON object includes:
    - `component_name` (str of component name)
    - `source_files` (list of source file path)
    - `testbench_files` (list of testbench file path)
    - `include_paths` (list of include path)
    - `top_function` (str of top function)
- The exit code is 0 even if no HLS component is found. Check stdout instead:
  - Empty stdout (stderr `Error: No Vitis HLS component found at ...`): component_location has neither `vitis-comp.json` nor `hls_config.cfg` directly inside, or the `componentType` in its `vitis-comp.json` is not `HLS`. Report it and ask the user to confirm the HLS component_location.
  - Empty `top_function`: the HLS component has no top function set.

## How to invoke

Must `cd` into `./hls-scripts/` first.

```bash
cd ./hls-scripts
./run.sh <component_location>
```
