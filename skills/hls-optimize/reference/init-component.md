<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# init-component

Initialize the HLS component: ensure `vitis-comp.json` exists.

## Check the vitis-comp.json file exists

Check the `vitis-comp.json` file in the component directory. If it does not exist, you must create one before running HLS flow. You must use the following format to create the component folder and the `vitis-comp.json` file:

```
## folder structure:
hls_component/
├── vitis-comp.json

{
  "name": "hls_component",
  "type": "HLS",
  "configuration": {
    "componentType": "HLS",
    "configFiles": [
      "<hls_config.cfg relative path>"
    ],
    "work_dir": "<top function name, as in syn.top of the config file>"
  }
}
```
