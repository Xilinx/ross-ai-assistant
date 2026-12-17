<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-runqemu examples

Use [`esw-runqemu`](../../skills/esw-runqemu/SKILL.md).

## Boot an EDF image in QEMU

### Prerequisites

An EDF build or SDK shell with `runqemu`, a board-machine `./deploy/BOOT-versal.qemuboot.conf` with its companion files, and a compatible uncompressed `./deploy/edf-image.rootfs.wic`. Substitute the actual artifact paths. For Versal SD boot, `wic` and `mdir` are needed to validate partition 1.

### How to Run

Paste the request in [prompt.md](prompt.md#boot-an-edf-image-in-qemu) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent checks the artifact pair and boots with snapshot mode so guest writes are temporary. A successful run includes the observed login prompt.

## Check Versal SD-boot artifacts before launching QEMU

### Prerequisites

An EDF build or SDK shell with `runqemu`, `wic`, and `mdir`, plus an existing board `qemuboot.conf`, its companion files, and an uncompressed WIC. Replace `<QEMUBOOT_CONF>` and `<ROOTFS_WIC>` with your paths.

### How to Run

Paste the request in [prompt.md](prompt.md#check-versal-sd-boot-artifacts-before-launching-qemu) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent reports whether the pair matches, checks the SD transport suffix and image size, and shows the proposed command or gives the reason validation stopped.
