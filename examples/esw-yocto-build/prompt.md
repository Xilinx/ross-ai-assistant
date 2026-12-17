<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-yocto-build quick-start prompts

## Build an EDF Linux root filesystem

```
Use /esw-yocto-build for this request.
Build edf-linux-disk-image with MACHINE=amd-cortexa78-common in my initialized EDF build directory. Verify the machine and target before building. Report the deploy directory and rootfs image path. If BitBake fails, give me the failing task and a specific recovery action.
```

## Diagnose a boot-artifact machine mismatch

```
Use /esw-yocto-build for this request.
I tried to build packagegroup-boot-artifacts with MACHINE=amd-cortexa72-common and it failed. Inspect the active recipe and its machine compatibility. Tell me which board-machine metadata I should look for and how to check the corrected pairing with a dry run. Do not start a build or change local.conf.
```

## Check a VEK385 boot-artifact build

```
Use /esw-yocto-build to dry-run packagegroup-boot-artifacts for
MACHINE=versal-2ve-2vm-vek385-revb-sdt-seg. Show the resolved recipes
and flag compatibility problems before I start the build.
```
