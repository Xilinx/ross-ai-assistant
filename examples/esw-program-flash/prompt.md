<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-program-flash quick-start prompts

## Prepare a ZCU104 QSPI programming command

```
Use /esw-program-flash for this request.
Prepare a command to program and verify ./edf-qspi-zynqmp-zcu104.bin on a ZCU104 using ./fsbl.elf from the same build. Use lab.example.invalid:3121 and leave the cable identity as a placeholder. Explain the flash options and flag any board settings I need to confirm. Do not connect or write flash.
```

## Prepare a VEK280 OSPI programming command

```
Use /esw-program-flash for this request.
Prepare the command to program and verify ./edf-ospi-versal-vek280.bin on a VEK280 using ./init.pdi from the same design. Explain the flash options and mark target settings I need to confirm. Do not connect to the board or program flash.
```
