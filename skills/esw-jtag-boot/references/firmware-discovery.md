<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Discover component firmware for an APU JTAG load

Search only the user-supplied directory, its canonical target and existing adjacent
extracted directories. If the supplied file is absent but its parent directory exists,
check that directory for companions. If the parent is also absent, stop searching
and explain the checks the user can run. Ask for the actual deploy path if they
want inspection. Resolve aliases; do not extract or rename raw partitions.

For ZynqMP locate PMU firmware (`*pmufw*.elf` or `pmu-firmware*.elf`), A53 FSBL
(`*fsbl*.elf`), U-Boot and TF-A. These patterns include Vitis outputs such as
`zynqmp_pmufw.elf` and `zynqmp_fsbl.elf`. For Zynq-7000 use the same FSBL pattern
to find its ARM32 FSBL, including `zynq_fsbl.elf`, and locate its U-Boot.
Confirm each candidate belongs to the board build. Prefer canonical targets of
standard aliases. For ZynqMP, prefer `devicetree/cortexa53-linux.dtb` for a separate
Linux DTB when present. Otherwise identify a unique appropriate DTB.

Check existence, readability, nonempty files and ELF architecture with standard
shell commands (`readlink -e`, `file -L`, `readelf -h -l`). For Zynq-7000, require
`readelf -A` to report `Tag_CPU_arch_profile: Application` for both FSBL and U-Boot.
The Application profile also covers other CPUs, so confirm the artifacts were built
for the board's Cortex-A9. If the profile is missing or differs, ask for a confirmed
Cortex-A9 build with the required attributes before loading. An ARM ELF32 header
alone cannot distinguish Cortex-A9 from Cortex-R5, which reports `Realtime`.
Do not routinely read BIF, manifests or ESW source, or require hash matching.

## When candidates are ambiguous

Deduplicate symlinks before treating candidates as distinct. Do not substitute
nodtb and complete U-Boot variants blindly. Consult available metadata only when
it resolves an actual ambiguity or compatibility concern; otherwise ask for the
missing component identity. Missing BIF or manifest is not itself a blocker.

## When the BIF is missing

No BIF is required. ZynqMP ELF load addresses and entry points come from the ELFs.
The ZynqMP helper defaults the separate DTB address to `0x100000`; honor an explicit
user override. No R5 core selection is needed for this APU-only flow. Versal complete
images contain their own partition loading information. Zynq-7000 uses the same `0x100000` default for an optional separate DTB,
with an explicit address override, and finds FSBL completion from the FSBL symbol table.

Continue with the relevant family helper once required files are resolved. Do not
request paths already found, or build/fetch firmware merely to inspect existing files.
