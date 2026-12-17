<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-gen-machine-conf quick-start prompts

## Generate Yocto machine metadata from an SDT

```
Use /esw-gen-machine-conf for this request.
Generate Yocto machine metadata from ./sdt_output. Use no board template. Report the generated machine configuration path and exact MACHINE value.
```

## Generate machine metadata from a released SDT archive

```
Use /esw-gen-machine-conf for this request.
Generate Yocto machine metadata from <SDT_ARCHIVE_URL> without a board template. Pass the original archive URL directly to gen-machine-conf. Report the generated machine configuration, its MACHINE value, and the recorded SDT_URI and checksum.
```

## Package flat PL firmware for EDF

```
Use /esw-gen-machine-conf to generate an EDF Yocto firmware application
recipe for my flat PL design using ./design.pdi and ./design.dtbo.
Show the recipe path and where the firmware will be installed.
```
