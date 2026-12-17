<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-jtag-boot quick-start prompts

## Prepare a VCK190 JTAG boot command

```
Use /esw-jtag-boot for this request.
Prepare the XSDB command to load ./boot.bin, a complete VCK190 boot PDI, over JTAG through lab.example.invalid:3121. Leave the cable identity as a placeholder. Do not connect to hardware or execute the command.
```

## Review a failed Versal JTAG boot log

```
Use /esw-jtag-boot for this request.
Review ./jtag-boot.log from my Versal JTAG boot attempt. Identify the first failure, distinguish the PDI load result from evidence that Linux booted, and suggest the next diagnostic step. Use the saved log only.
```
