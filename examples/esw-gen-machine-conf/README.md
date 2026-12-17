<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-gen-machine-conf examples

Use [`esw-gen-machine-conf`](../../skills/esw-gen-machine-conf/SKILL.md).

## Generate Yocto machine metadata from an SDT

### Prerequisites

An initialized EDF build shell with `gen-machine-conf`, local BitBake `TMPDIR` storage, and `./sdt_output` from the matching design. Use an absolute SDT path if the initialized shell starts in the build directory.

### How to Run

Paste the request in [prompt.md](prompt.md#generate-yocto-machine-metadata-from-an-sdt) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent validates the SDT, generates machine metadata, and reports the `.conf` path and `MACHINE` value for a downstream build.

## Generate machine metadata from a released SDT archive

### Prerequisites

An initialized EDF build shell with `gen-machine-conf`, a local BitBake `TMPDIR`, and a reachable URL for a released SDT archive. Replace `<SDT_ARCHIVE_URL>` before running.

### How to Run

Paste the request in [prompt.md](prompt.md#generate-machine-metadata-from-a-released-sdt-archive) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent uses the BitBake fetcher through `gen-machine-conf`, then reports the generated machine and the source URI and checksum recorded in its configuration.

## Package flat PL firmware for EDF

### Prerequisites

An initialized EDF checkout and the matching PDI and compiled overlay DTBO for one flat PL design. Substitute the actual paths if needed.

### How to Run

Follow the request in [`prompt.md`](prompt.md#package-flat-pl-firmware-for-edf).

### Expected Behavior

The agent identifies the matching PDI and DTBO and reports the generated recipe and firmware installation paths.
