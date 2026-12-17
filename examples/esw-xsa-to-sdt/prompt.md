<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-xsa-to-sdt quick-start prompts

## Generate an SDT from a Vivado export

```
Use /esw-xsa-to-sdt for this request.
Generate a System Device Tree from ./design.xsa in ./sdt_output without a board DTS. Validate the output and tell me which directory to pass to gen-machine-conf.
```

## Find a board DTS for a ZCU102 XSA

```
Use /esw-xsa-to-sdt for this request.
Inspect ./system.xsa and show the available board DTS choices for my ZCU102 design. Use the XSA metadata to shortlist candidates. Wait for my selection before generating the SDT.
```

## Recover from a missing XSA

```
Use /esw-xsa-to-sdt to generate a System Device Tree from
./missing-design.xsa.
```
