<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# EDF build troubleshooting

- [Environment faults](#environment-faults)
- [Host toolchain faults](#host-toolchain-faults)
- [Configuration faults](#configuration-faults)
- [Fetch and mirror faults](#fetch-and-mirror-faults)
- [Resource faults](#resource-faults)
- [WIC modification faults](#wic-modification-faults)
- [Reading a failure](#reading-a-failure)

## Environment faults

**`bitbake: command not found` / `BUILDDIR` unset.** The environment was sourced in a child
shell, so it did not survive into this one. Source the initializer and run the build in the
*same* shell invocation. See `$esw-yocto-source-setup`.

**Build fails in native tasks with unexpected `PATH` or Python errors.** Check whether
Vitis/Vivado `settings64.sh` was sourced in the build shell. The wrapper hard-fails on
`XILINX_VITIS`/`XILINX_VIVADO` for this reason. Use a separate shell for `sdtgen`
(`$esw-xsa-to-sdt`) and a clean one for BitBake.

**A background build stops after the calling tool returns.** A plain `&` job can be killed
if the calling tool terminates its process group or session. Launch builds through the
wrapper as described in "Launch builds with the wrapper" in [SKILL.md](../SKILL.md).
It detaches the build and prints the tmux session
or PID and the log path to poll.

## Host toolchain faults

**`internal compiler error: Illegal instruction` in a `-native` recipe.** The *host* compiler
crashed; the target toolchain is not involved. Causes are a compiler built for a newer
microarchitecture than the host CPU supports, or a genuinely buggy install. Confirm in seconds
with a trivial file rather than re-running the recipe:

```bash
printf '#include <float.h>\ndouble f(void){return DBL_MAX;}\n' > /tmp/t.c
<suspect-gcc> -O2 -c /tmp/t.c -o /tmp/t.o     # ICE here proves the compiler, not the recipe
```

Query the effective `TMPDIR` and `HOSTTOOLS_DIR` for the main configuration and each
enabled multiconfig. Set `yocto_hosttools` to the evaluated directory for the configuration
being checked; do not substitute the shell's `TMPDIR` or assume `$BUILDDIR/tmp`.

Run the probe against the compiler on `PATH` before the first build and against every existing
host-tools tree. Multiconfigs have independent trees and can retain a bad compiler after the
main tree is repaired:

```bash
for h in "<main HOSTTOOLS_DIR>" "<multiconfig HOSTTOOLS_DIR>"; do
    test -d "$h" || continue
    ls -l "$h"/{gcc,g++,cpp}
    if [[ -e "$h/gcc-ar" || -L "$h/gcc-ar" ]]; then
        ls -l "$h/gcc-ar"
    fi
    printf '#include <float.h>\ndouble f(void){return DBL_MAX;}\n' |
        "$h/gcc" -x c - -O2 -c -o /tmp/gcc-probe.o
done
```

OpenEmbedded reuses existing host-tool symlinks after `PATH` changes. Compare the
links above with `command -v gcc` to identify a stale compiler.

Repoint the stale entries, then verify with the single failing recipe before restarting the
whole build:

```bash
ln -sf /usr/bin/gcc "${yocto_hosttools}/gcc"      # also g++ and cpp, plus gcc-ar if its entry exists
# Repeat for each affected evaluated HOSTTOOLS_DIR.
bitbake -c compile <failing-native-recipe>
```

Repoint only the compiler entries. The remaining `hosttools` links (coreutils, binutils) are
unrelated and swapping them wholesale risks new mismatches. Note these symlinks are
regenerated from `PATH` if `tmp/` is ever removed, so a wipe reintroduces the fault unless
`PATH` is corrected first.

**`relocation R_X86_64_32 ... can not be used when making a PIE object` after a compiler fix.**
Objects from the previous compiler can have different PIE defaults (`--enable-default-pie`).
After approval, `bitbake -c cleansstate <recipe>` clears the affected recipe. Other
`-native` recipes built with the old compiler can fail the same way. If only the first
native recipes have run and no target packages exist, fix the compiler and consider
rebuilding with fresh `tmp/` and `sstate-cache/`. Report the elapsed build time and get
approval before discarding them. See [Guardrails](../SKILL.md#guardrails).

Order matters when wiping: fix `PATH` **before** deleting `tmp/`, because OE regenerates
`tmp/hosttools` from `PATH` on the next build and will otherwise re-link the broken compiler.
Verify through the link itself afterwards, not through `PATH`:

```bash
printf '#include <float.h>\ndouble f(void){return DBL_MAX;}\n' |
    "${yocto_hosttools}/g++" -O2 -x c++ -c -o /dev/null -
```

## Configuration faults

**`ERROR: Nothing PROVIDES '<target>'`.** Either the recipe is not in a configured layer, or
the target is being built against the wrong machine class. Check the two-machine split in
[targets.md](targets.md): `xilinx-bootbin` against a common machine, or
`edf-linux-disk-image` against a board machine, both misfire. Check recipe availability in the initialized build shell with
`bitbake-layers show-recipes <target>`.

**`MACHINE=<name> is invalid` (OpenEmbedded) or `no conf/machine/<name>.conf found` (wrapper).**
Check the machine name and look for `conf/machine/<name>.conf` under `$BUILDDIR` and in the
configured layers. Generate a custom machine with `$esw-gen-machine-conf`, or select a machine
available in the configured layers.

**A machine name resolves to the wrong file.** `$BUILDDIR/conf/machine` precedes layers in
`BBPATH`, so a generated machine shadows a BSP machine of the same name. This is usually
intended when building from your own SDT, but confirm which file is in play — the wrapper
prints the first matching `machine conf` it finds, checking `$BUILDDIR/conf/machine` first.
Use `bitbake-layers show-layers` to verify that a matching layer is configured.

**Image builds but omits `boot.bin`.** Check whether it was built for a common machine.
See [The two-machine model](targets.md#the-two-machine-model) for the board build.

**`COMPATIBLE_MACHINE` errors.** The recipe is restricted to a SoC family or architecture the
current machine does not match. Check the recipe's `COMPATIBLE_MACHINE:<override>` lines
against the machine's `SOC_FAMILY`/`MACHINEOVERRIDES`.

## Fetch and mirror faults

The EDF `local.conf` template enables `own-mirrors` and points `SOURCE_MIRROR_URL`
and `SSTATE_MIRRORS` to HTTPS download and sstate locations under
`https://edf.amd.com/sswreleases/amd-edf/`. A site can configure shared paths instead.

**Every fetch is slow, or sstate is never reused.** Verify that the mirror URLs are
reachable from the build host. For `file://` mirrors, check that the path is mounted
and readable.

**Upstream fetch failures with mirrors present.** `own-mirrors` adds the source mirror to
`PREMIRRORS`. On a premirror miss, BitBake normally tries the recipe's `SRC_URI`.
Check `log.do_fetch` and report the upstream error. If `BB_FETCH_PREMIRRORONLY` is set,
report the missing premirror artifact instead. Keep the mirror configuration in place.

## Resource faults

Use the [Yocto Project system requirements](https://docs.yoctoproject.org/ref-manual/system-requirements.html)
for the checkout's Yocto release as general host sizing guidance. EDF resource use varies by
target, layers, and cache state. Size CPU and RAM together with `BB_NUMBER_THREADS` and
`PARALLEL_MAKE`. Reduce parallelism if the host or scheduler allocation has limited memory.

A cold full image build can take hours and needs space for downloads, sstate, and work files.
A warm build can reuse matching shared-state objects and avoid much of the compilation. The
first `gen-machine-conf` run may also build native tools before generating the machine config.
Use timings from the same target, release, host allocation, and cache state when estimating
a build. Before starting, check that the build host can reach any configured source and
sstate mirrors. A source-mirror miss can require upstream network access, and missing sstate
can turn a warm build into a rebuild. See [Fetch and mirror faults](#fetch-and-mirror-faults).

**`No space left on device`, or `BB_DISKMON_DIRS` halts the build.** EDF `local.conf` installs
`HALT` monitors at 100M on `TMPDIR`, `DL_DIR`, `SSTATE_DIR` and 10M on `/tmp`. A full image
build consumes tens of GB in the evaluated `TMPDIR`. The wrapper's `--min-free` gate
(default 50 GB) checks `BUILDDIR`; separately check free space on `TMPDIR`, `DL_DIR`, and
`SSTATE_DIR` when they use other filesystems. The monitors also watch `/tmp`.

**Out-of-memory during compile/link.** Reduce parallelism for the invocation without editing
`local.conf`, for example:

```bash
BB_NUMBER_THREADS=8 PARALLEL_MAKE="-j8" MACHINE=<machine> bitbake <target>
```

## WIC modification faults

- **`wic.WicError: Can't find executable 'mdir'`.** See the native mtools setup in [Inspect or modify WIC images](../SKILL.md#inspect-or-modify-wic-images).
- **An AMD Account `.wic.xz` URL hangs at zero bytes or returns HTML.** See the download checks in [Inspect or modify WIC images](../SKILL.md#inspect-or-modify-wic-images).
- **The image has two FAT partitions and `boot.bin` placement is unclear.** See the partition and copy-back checks in [Inspect or modify WIC images](../SKILL.md#inspect-or-modify-wic-images).
- **The rootfs and boot artifacts have different timestamps or build IDs.** See the artifact checks in [Inspect or modify WIC images](../SKILL.md#inspect-or-modify-wic-images).
- **Decompression or recompression runs out of space.** See the free-space checks in [Inspect or modify WIC images](../SKILL.md#inspect-or-modify-wic-images).

## Reading a failure

BitBake prints the failing task and its logfile path:

```
ERROR: <recipe>-<version> do_<task>: Execution of '<script>' failed
ERROR: Logfile of failure stored in: .../temp/log.do_<task>.<pid>
```

Read that `log.do_*` file — the console output is a summary and usually omits the real cause.
`ERROR: Task (...) failed with exit code '1'` alone is never enough to diagnose.

Useful follow-ups, none of which mutate the build:

```bash
bitbake -e <recipe> | grep -E '^(MACHINE|DISTRO|SOC_FAMILY)='   # resolved variables
bitbake-layers show-layers                                       # configured layers
bitbake-layers show-recipes <target>                             # which layer provides it
bitbake -g <target>                                              # dependency graph
```

Follow the [Guardrails](../SKILL.md#guardrails) for `tmp/work`, layer patches, and approval
before running `cleansstate` or `cleanall` or deleting `tmp/`. Re-run the least destructive
task necessary.

## TMPDIR on NFS

OE's sanity checker rejects NFS-backed `TMPDIR`; resolve this before starting a
build rather than disabling the checker or disk monitors.

1. Query `bitbake-getvar --value TMPDIR` (or the release's equivalent) in the
   initialized Yocto shell. Use `findmnt -T <path>` on that path or its nearest
   existing parent. Do not infer it from `$BUILDDIR/tmp` or the shell's `TMPDIR`.
2. Preserve valid local storage. If the query fails, inspect the active configuration
   before retrying. For `nfs`/`nfs4`, stop preparation; keep the sanity checker enabled.
   Sources and build configuration may remain on NFS.
3. Agree on writable local storage unique to this user/build, with enough free space.
   Prefer persistent scratch; use `/tmp` only after checking its cleanup policy,
   filesystem and capacity.
4. With existing or new authorization, set `TMPDIR = "<local-path>"` in
   `$BUILDDIR/conf/local.conf`, preserving unrelated settings and resolving existing
   assignments. For a session-only setting, use the release's supported passthrough
   mechanism; `export TMPDIR` alone may be overridden and must be reapplied later.
5. Preserve the old work tree; do not delete or copy generated state. Relocation may
   rebuild native tools. Re-query `TMPDIR`, verify its filesystem and free space,
   and report the path and configuration change before retrying authorized work.

Repeat the path and filesystem checks for every enabled multiconfig. Re-query
`HOSTTOOLS_DIR` and `DEPLOY_DIR_IMAGE` after relocation, and probe the compiler in
each evaluated host-tools tree before retrying the previously requested build.
Report the effective paths, filesystem and authorized configuration changes.
