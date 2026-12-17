<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-yocto-build examples

Use [`esw-yocto-build`](../../skills/esw-yocto-build/SKILL.md).

## Build an EDF Linux root filesystem

### Prerequisites

A clean, initialized EDF build shell, enough disk space, and a checkout that provides `amd-cortexa78-common` and `edf-linux-disk-image`.

### How to Run

Paste the request in [prompt.md](prompt.md#build-an-edf-linux-root-filesystem) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

A successful build reports the rootfs artifact and deploy directory. For an emulation run, supply the matching board boot artifacts separately.

## Diagnose a boot-artifact machine mismatch

### Prerequisites

An initialized EDF build shell with `amd-cortexa72-common` and the `packagegroup-boot-artifacts` metadata available for inspection. A previous BitBake log helps if available.

### How to Run

Paste the request in [prompt.md](prompt.md#diagnose-a-boot-artifact-machine-mismatch) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent explains the mismatch using the active metadata, distinguishes the common rootfs machine from a board boot-artifact machine, and gives a recovery step that preserves the requested target.

## Check a VEK385 boot-artifact build

### Prerequisites

An initialized EDF checkout with the `versal-2ve-2vm-vek385-revb-sdt-seg` machine and `packagegroup-boot-artifacts` recipe.

### How to Run

Follow the request in [`prompt.md`](prompt.md#check-a-vek385-boot-artifact-build).

### Expected Behavior

The agent checks the active recipe and machine metadata, reports the resolved boot-artifact recipes, and runs the BitBake dry run.
