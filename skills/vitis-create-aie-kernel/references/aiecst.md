<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Create Kernel AIECST

This reference describes how to create the file for kernel floorplan constraints

## Workflow Steps

1. Create Default Constraints

## Create Default Constraints

Use the filename `KERNEL_app.aiecst` for the kernel floorplan constraints.

Use the following template for the kernel floorplan constraints:
```
{
}
```

The empty file lets the tools place every kernel. To pin a kernel, add its hierarchical instance name
(`<top-level instance>.<graph instance>.<kernel>`, for example `INSTANCE.dut.kk` with the app template and
the graph template) and a tile:

```
{
  "NodeConstraints": {
    "INSTANCE.dut.kk": {
      "tile": { "column": 20, "row": 3 }
    }
  }
}
```

Notes:
* Pin a kernel only when the user asks for it or a cascade/floorplan needs it. Pick a column and row inside the device array.
* The constraint is applied by the hw compile. Check `Work/aie/<column>_<row>/` exists (checked: `20_3` for the example).
* To keep other kernels off a tile, set `runtime<ratio>(k) = 1.0` in the graph (`multi-kernel-graph.md`).
