<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-yocto-source-setup quick-start prompts

## Initialize an existing EDF checkout

```
Use /esw-yocto-source-setup for this request.
Initialize my existing EDF checkout at ./yocto with ./build as the build directory. Verify that BUILDDIR is set and that bitbake and gen-machine-conf are available in the initialized shell.
```

## Fetch and initialize an EDF release

```
Use /esw-yocto-source-setup for this request.
Fetch AMD EDF Yocto release 2026.1 into ./yocto-2026.1 using the default EDF manifest. Verify the release branch before syncing, initialize ./build-2026.1, and report the active meta-xilinx layers and whether bitbake and gen-machine-conf are available.
```
