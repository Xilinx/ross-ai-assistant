---
name: esw-yocto-build
description: Run AMD EDF (Embedded Development Framework) Yocto/BitBake builds and inspect or modify resulting WIC images, covering explicit target and MACHINE selection, the common-machine rootfs versus board-machine boot-artifact split, multiconfig targets, DISTRO overrides, long-running detached builds, WIC contents, and failure triage. Use when the user asks to build, bitbake, or rebuild an EDF image, packagegroup-boot-artifacts, boot.bin, OSPI/QSPI image, SDK or container target; inspect or modify a .wic/.wic.xz image; check what EDF targets are available; diagnose a failed EDF build; or assess EDF/Yocto build-host readiness without launching tasks, including CPU, RAM, swap, disk space and inodes for TMPDIR, DL_DIR, SSTATE_DIR and /tmp, or BB_DISKMON_DIRS thresholds. Requires an already sourced Yocto environment; use $esw-yocto-source-setup when it is not active, and $esw-gen-machine-conf to create a machine that does not exist yet. Also use for OpenBMC image builds after selecting the native machine template.
metadata:
  version: "1.1.1"
  stage: beta
allowed-tools: Read, Bash, Write
license: MIT
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

Run BitBake against an initialized Yocto build directory. Do not fetch sources, source the
environment, or generate machine configuration here.

## OpenBMC image builds

Start in a shell initialized for the requested OpenBMC machine. If setup is
needed, follow [OpenBMC checkout setup](../esw-yocto-source-setup/SKILL.md#openbmc-checkout-setup).
Check that `BUILDDIR` is set and `bitbake` is on PATH. Verify the requested
machine and image recipe, run the storage and multiconfig preflight below,
and use the distro selected by the template. Build with
`MACHINE=<machine> bitbake <image-target>`, substituting the requested machine
and image target. Use the template's configuration notes and the shared
preflight and result checks in steps 7 and 9–10. For a build plan, pass `-n`
to BitBake. Report the evaluated `DEPLOY_DIR_IMAGE` and verify the generated
image files.

For example, `MACHINE=k24-bmc bitbake obmc-phosphor-image` uses the
`openbmc-phosphor` distro and the firmware multiconfigs from the K24 BMC template.

## EDF build instructions

1. Confirm the shell is initialized and clean:
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_edf_build.sh --env-check
   ```
   This checks `BUILDDIR`, `bitbake` on `PATH`, host compilers, free disk,
   readable BitBake configuration, and that `XILINX_VITIS`/`XILINX_VIVADO` are unset. **A Vitis/Vivado environment in the build shell is
   a hard failure, not a warning** — Vitis/Vivado settings change `PATH` and `PYTHONPATH` and can
   interfere with an OE build. Pass `-m <machine>` to check a specific machine and its paths. With no
   explicit machine, BitBake evaluates the active build configuration. Setup and build
   must happen in the same shell. Hand off to
   `$esw-yocto-source-setup` if `BUILDDIR` is unset.

2. Read the checkout's configuration notes before proposing machines or targets:
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_edf_build.sh --list-targets     # cats $BUILDDIR/conf/conf-notes.txt
   ```
   `conf-notes.txt` gives a non-exhaustive set of examples for the checkout. Before rejecting a
   machine, check for `conf/machine/<name>.conf` in the build configuration and configured
   layers. Check recipes with `bitbake-layers show-recipes <target>`.
   Do not rely on remembered target names. For `packagegroup-boot-artifacts`, inspect the
   active layers' recipe and appends and the evaluated metadata for the selected machine;
   see `${CLAUDE_SKILL_DIR}/references/targets.md#boot-artifact-targets`. The group's
   contents can vary with the machine and active layers.

3. **Obtain the machine from the user before starting any build.** Do not infer or select a
   machine from the board family, an earlier build, `local.conf`, or the target name. If the
   user did not explicitly name a machine, show the relevant choices from `conf-notes.txt`
   and ask which exact `MACHINE` to use. A recommendation is fine, but do not start until the
   user chooses. If the target/machine combination is unsupported, warn before starting and
   ask for confirmation. A `COMPATIBLE_MACHINE` mismatch can cause BitBake to skip the recipe
   and stop before running tasks. Some EDF images emit warnings, and other unsupported
   combinations can pass those checks and fail later.

4. **Establish which half of the build the user wants.** EDF splits a bootable system across
   two builds with two different `MACHINE` values:
   - a **common** machine (`amd-cortexa78-common`, ...) builds the portable rootfs
     (`edf-linux-disk-image`, `edf-platform-disk-image`);
   - a **board SDT** machine (`versal-2ve-2vm-vek385-revb-sdt-seg`, ...) builds boot artifacts
     (`packagegroup-boot-artifacts`, or individual targets such as `xilinx-bootbin`,
     `edf-ospi`, `edf-qspi`, `kria-qspi`, where supported).

   Build board-specific boot artifacts with the board machine.
   A request like "build an image for VEK385" is therefore ambiguous. State the split, say
   which half you are building and which target/machine pair that implies, and ask before
   assuming the user wants both. Read `${CLAUDE_SKILL_DIR}/references/targets.md` for the
   machine/target matrix and the common-machine-to-SoC-family mapping.

   A request for `packagegroup-boot-artifacts` selects the boot-artifact group. Preserve
   that target rather than substituting a fixed list of recipes or adding a rootfs build.
   Explain its resolved contents and check compatibility with the user's selected machine
   using the wrapper's `--dry-run` before the real build. For individual boot.bin or SPI
   image requests for physical boards, select the corresponding supported individual recipe.
   For QEMU flash image requests, follow the QEMU flash target selection in
   `${CLAUDE_SKILL_DIR}/references/targets.md` for the board machine.

5. Resolve `MACHINE` explicitly. Pass it in the environment of every BitBake invocation,
   for example `MACHINE=<machine> bitbake <target>`, rather than relying on `local.conf`,
   whose default is often still `qemuarm64`. Never edit `local.conf` to set `MACHINE`.
   The `-m` option of `${CLAUDE_SKILL_DIR}/scripts/run_edf_build.sh` implements this same per-invocation
   environment override and leaves the checkout usable for other machines.
   If the machine does not exist, stop and route to `$esw-gen-machine-conf`; do not substitute a
   similarly named BSP machine.

6. Take `DISTRO` from `conf-notes.txt` when the target needs one (e.g.
   `DISTRO=amd-edf-small` for `emb-plus-apu-image` on `emb-plus-ve2302-amr`) and pass it
   in the BitBake command environment.
   The wrapper's `-D` option implements this environment override. Otherwise leave the
   checkout default alone.

7. Preflight the selected build configuration.

   Before building, query effective `TMPDIR`, `HOSTTOOLS_DIR` and `DEPLOY_DIR_IMAGE`
   using the same `MACHINE` and any `DISTRO` override as the build. Query
   `BBMULTICONFIG` with those settings to discover the enabled configurations.
   Use `bitbake-getvar --value`
   for the main configuration. For each multiconfig, use
   `bitbake -e mc:<config>:<recipe>` with a recipe provided in that configuration
   (for example, `plm-firmware` for the VCK190 PMC), and read the three variable
   assignments from its output. Check the release's help before using any
   multiconfig options on `bitbake-getvar`. BitBake 2.18.0 in the VCK190 checkout
   rejects `bitbake-getvar -m`. Check `findmnt -T <TMPDIR>` or its nearest existing parent;
   the shell's `TMPDIR` is not proof. Preserve valid local storage and keep sanity
   checks enabled. On query failure or `nfs`/`nfs4`, stop and follow
   `${CLAUDE_SKILL_DIR}/references/troubleshooting.md#tmpdir-on-nfs`.

   Use a wrapper `--dry-run` to see the full host resource report before committing
   to a full EDF build. `--env-check` reports resources and checks the evaluated BitBake storage settings
   without running build tasks. The full report includes
   CPU threads, RAM, swap, and space and free inodes on `/tmp` and the main configuration's
   effective `TMPDIR`, `DL_DIR`, and `SSTATE_DIR`. Compare the results with the printed
   `BB_DISKMON_DIRS` thresholds and allow additional space for build growth. Check any
   separate multiconfig storage as well. The existing 50 GB free-space gate on the `TMPDIR` filesystem is configurable
   with `--min-free`. See [Host resources and build time](references/troubleshooting.md#resource-faults)
   for sizing, parallelism, and mirror guidance.

   The wrapper probes the compiler on `PATH`, the main configuration's evaluated
   `HOSTTOOLS_DIR`, and existing hosttools directories under sibling temporary
   directories named `<TMPDIR>-*`. For multiconfigs with other layouts, query
   each configuration and use the [host compiler checks](references/troubleshooting.md#host-toolchain-faults).

8. Launch builds with the wrapper. It starts a detached tmux session when available
   (`--detach` remains a compatibility alias):
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_edf_build.sh -m <machine> <target>
   tmux -L <printed-socket> attach -t <printed-session>
   tmux -L <printed-socket> capture-pane -p -S -2000 -t <printed-session>
   ```
   Each build starts a dedicated tmux server from the initialized Yocto shell. Pass
   `--tmux-session <name>` for a stable custom name. Report the printed attach and capture
   commands with their socket name. Use `Ctrl-b d` to detach. The session remains open after BitBake exits so the
   result can be inspected. Do not start a second BitBake against the same `$BUILDDIR`.

   If `tmux` is unavailable, the wrapper falls back automatically to detached
   `setsid`/`nohup`, prints the PID and log path, and remains usable without installing
   anything. Report that the live attach capability is unavailable in fallback mode.

   Run `--dry-run`, environment checks, and small queries in the foreground. The
   wrapper passes `-n` to BitBake, which resolves the task plan without running tasks.
   The wrapper still writes its log.

   For a multiconfig target generated alongside the machine, use BitBake's `mc:` prefix, e.g.
   `mc:<machine>-microblaze-pmc:<target>`; the machine conf's `BBMULTICONFIG` line lists the
   available multiconfigs.

9. For a detached build, monitor the log for `BitBake exit code:`. A zero exit code
   confirms success, and a nonzero exit code means the build failed. If the log
   stops advancing without an exit marker, check the printed tmux session or
   fallback PID and whether its BitBake process is still active. The tmux session
   can remain open after BitBake exits. If the process has exited, inspect the
   last log lines and report that the build result could not be verified.
   On success, report the evaluated `DEPLOY_DIR_IMAGE` and list the artifacts
   actually produced. The wrapper prints the main configuration’s evaluated
   deploy path. For a multiconfig target, use that configuration’s evaluated
   path from step 7. When both halves were built, report each machine’s deploy directory.
   For `packagegroup-boot-artifacts`, report the resolved group members and their actual
   deploy outputs. Check that the evaluated deploy directory exists before listing it.
   It can be absent before the first build. After a successful build, report an absent
   expected deploy directory as a missing output. Verify that requested firmware and
   image files exist and are nonempty, and resolve any symlinks to canonical paths. Identify missing outputs; the packagegroup itself is not a boot
   image, and its success does not prove that every possible boot or SPI format was produced.
   If the user requests hardware loading, hand off the matching board artifacts to
   `$esw-jtag-boot`; for writing QSPI/OSPI flash, use `$esw-program-flash`. Run these
   in a separate Vitis hardware shell. A completed build alone does not authorize
   programming a board or writing flash.

10. On failure, read the `log.do_<task>` file BitBake names, not just the console summary, then
   consult `${CLAUDE_SKILL_DIR}/references/troubleshooting.md`.

## Inspect or modify WIC images

Use Yocto's `wic` utility for partition tables and filesystem contents instead of mounting
the image. In this checkout `scripts/wic` may be absent or the `scripts/esdk-tools/wic`
symlink may be dangling. If a working `wic` is unavailable on PATH, check for it
in the image recipe's native sysroot and
put that sysroot's `usr/bin` first on `PATH` so its native Python launcher resolves.
If the sysroot lacks `wic`, use a matching SDK or prepare the native tool for the
checkout before inspecting the image:

```bash
ns="<evaluated RECIPE_SYSROOT_NATIVE for the image recipe>"
wic="$ns/usr/bin/wic"
PATH="$ns/usr/bin:$PATH" "$wic" ls image.wic --native-sysroot "$ns"
PATH="$ns/usr/bin:$PATH" "$wic" ls image.wic:1/ --native-sysroot "$ns"
```

`wic ls image.wic` needs only partition tools, but FAT directory and copy operations also
need `mdir`/`mcopy` from `mtools-native`. A sysroot may contain `wic` without those programs.
If `wic` reports `Can't find executable 'mdir'`, build the native tool in the clean Yocto
shell. Find `<evaluated COMPONENTS_DIR>/*/mtools-native/usr/bin` and select the
directory containing the matching `mdir` and `mcopy`. Prepend it for each FAT operation:

```bash
bitbake mtools-native
mtools="<matching mtools-native usr/bin directory>"
PATH="$mtools:$ns/usr/bin:$PATH" "$wic" ls image.wic:1/ --native-sysroot "$ns"
```

Use the matching Yocto-native mtools and keep using the selected native sysroot’s `wic`.

Query `RECIPE_SYSROOT_NATIVE` for the selected image recipe and `COMPONENTS_DIR` for the
native tools in the initialized shell. Verify those directories rather than guessing work
paths or assuming `$BUILDDIR/tmp`. Partition numbers are one-based. Run `wic ls image.wic` first, identify each filesystem
and label, and confirm the requested destination partition when the wording is ambiguous.
For standard EDF disk images, confirm the release's `.wks`: partition 1 (`esp`, `/efi`) holds
`boot.bin`, partition 2 (`storage`) is user storage, and partition 3 (`root`) is the rootfs.
Do not choose the empty storage partition just because it has more space.

Before combining the rootfs and boot artifacts, check `Release`, `Machine`, and
`Architecture` in the WIC's `edf-version.txt`. Compare the machine and architecture
with the board machine in `bootbin-version.txt`. EDF releases such as
`26.11+release-S11071327` and tools versions such as `2026.2` use different schemes.
The EDF revision suffix identifies the build. Check component source revisions and
hashes in `boot.bin.manifest.json` and take timestamps from the deploy filenames.
Verify the intended boot mode separately against the board build configuration.
A common-machine rootfs and its matching board boot binary normally have different
machine names. Timestamp differences alone do not establish incompatibility. Report differing builds or timestamps and distinguish artifact checks
from a successful board boot.

Before writing, create a working copy outside the deploy directory and `tmp/work`.
A deployed image can be hard-linked into `tmp/work`. For a `.wic.xz` input, use
`xz --robot -l` to check the uncompressed size and available space before extracting
to a separate working file.

For an uncompressed input, set `source_wic` to the timestamped image and run the
following from a writable directory outside the build output. Use the partition
number confirmed above. Set `wic_geometry=(--sector-size 4096)` for `.wic.ufs` images
and use that option on every inspection, copy, and verification command for those images.
If the native sysroot lacks mtools, set `mtools` to the matching directory found above.

```bash
source_wic="<path to the uncompressed timestamped image>"
partition=1
wic_geometry=() # Use (--sector-size 4096) for .wic.ufs
work_dir=$(mktemp -d ./wic-edit.XXXXXX) &&
    working_wic="$work_dir/${source_wic##*/}" &&
    cp -- "$source_wic" "$working_wic" &&
    PATH="${mtools:+$mtools:}$ns/usr/bin:$PATH" "$wic" cp boot.bin "$working_wic:$partition/" \
        "${wic_geometry[@]}" --native-sysroot "$ns"
```

After insertion, list the destination and copy the file back out from the working
image. Verify it with `cmp` and `sha256sum`. Compress the working copy with
`xz -T0 -k -f`, then run `xz -t` and use `xz --robot -l` to verify that its recorded
uncompressed size equals the modified WIC. Allow about twice the uncompressed size
when retaining the working WIC while writing a new compressed file. Report and retain
the working copy unless the user asks to remove it.

AMD Account form URLs (`account.amd.com/.../xef.html?filename=...`) may require an authenticated
browser/export-control session and can stall while returning zero bytes to command-line clients.
Use bounded connection and overall timeouts, then validate the payload with `file` and `xz -t`;
never treat HTML, a login response, or an empty partial file as the requested image. If login is
required, ask for a local downloaded path and check only shared artifact locations the user puts
in scope.

## Guardrails

- Never source Vitis/Vivado settings in the build shell; use a separate shell for `sdtgen`.
- Never modify `local.conf` to select `MACHINE`, `DISTRO`, parallelism, or other per-build
  settings. Pass those values in the BitBake command environment.
- Never modify files beneath `tmp/work`. They are generated build state, and changes there
  are non-reproducible and may be overwritten. On a recipe or compiler failure, stop and
  report the failing task and log. If a source fix is required, propose a persistent layer
  patch or `.bbappend` and obtain explicit approval before changing it.
- Do not modify `bblayers.conf` or any machine conf to make a build succeed without the
  user's approval. Report the needed change and its effect instead.
- Do not disable `own-mirrors`, `SSTATE_MIRRORS`, or the `BB_DISKMON_DIRS` guards to work
  around a failure; those mask a real environment problem.
- Do not start a build merely to validate configuration — use `--dry-run`.
- Do not run `cleansstate`, `cleanall`, or delete `tmp/` without approval; these discard
  hours of cached work.
- Report the first matching `machine conf` path the wrapper prints and verify its layer with
  `bitbake-layers show-layers` when the file is outside the build directory. A machine generated into
  `$BUILDDIR/conf/machine` shadows a same-named BSP machine, which is easy to miss.
- Treat shared mirror paths as external state: report when they are missing
  rather than silently building everything from source.

## Handoff

Report the exact `MACHINE`, `DISTRO`, target list, log path, and deploy directory for each
build. For booting or flashing the result, follow the handoff instructions after
a successful build.
