<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-yocto-source-setup examples

Use [`esw-yocto-source-setup`](../../skills/esw-yocto-source-setup/SKILL.md).

## Initialize an existing EDF checkout

### Prerequisites

A Linux host, the EDF host dependencies, and an existing checkout at `./yocto` containing `edf-init-build-env`.

### How to Run

Paste the request in [prompt.md](prompt.md#initialize-an-existing-edf-checkout) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent reports the checkout, initializer, and resolved build directory. Both commands resolve in the same shell that will run later Yocto steps.

## Fetch and initialize an EDF release

### Prerequisites

A Linux build host with EDF host dependencies, the `repo` tool, and access to the AMD Yocto manifest repositories.

### How to Run

Paste the request in [prompt.md](prompt.md#fetch-and-initialize-an-edf-release) into your agent. Run from the directory containing the inputs or substitute their absolute paths.

### Expected Behavior

The agent reports the resolved manifest, release branch, checkout, and build directory. If the requested branch is unavailable, it reports the available branches and asks which one to use.
