<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Troubleshooting

- [Common failures](#common-failures)
- [TMPDIR on NFS](#tmpdir-on-nfs)
- [U-Boot DTB exceeds its early-memory allowance](#u-boot-dtb-exceeds-its-early-memory-allowance)

## Common failures

- `BUILDDIR` unset or command missing: return to `$esw-yocto-source-setup`; do not source a guessed
  checkout inside the parsing workflow.
- Required SDT files absent: regenerate the SDT with `$esw-xsa-to-sdt` or correct the supplied
  directory.
- `Unable to fetch <uri>`: the BitBake fetcher could not retrieve the archive/URL. Verify the
  URL resolves (HEAD request) and that the environment reaches the host; do not fall back to
  downloading and extracting by hand, which discards the reproducible `SDT_URI`.
- `Only System Device-tree directory is supported, given file <archive>`: the fetch/unpack path
  was skipped and the archive itself got validated, which happens when BitBake is unavailable in
  the sourced environment. Fix the environment rather than pre-extracting the archive.
- `XSA files are not supported`: the tool rejects `.xsa` in every form. Produce an SDT with
  `$esw-xsa-to-sdt` and pass that.
- Archive contains multiple SDT directories: see the `;S=<subdir>` selection
  in [SKILL.md](../SKILL.md).
- Unknown option: use the installed CLI help and wrapper argument order in
  [SKILL.md](../SKILL.md).
- Unsupported processor/device: align the XSA/SDT generator and Yocto layer branches, then
  regenerate the SDT before retrying.
- Existing output collision: preserve it and ask whether to choose another output/name or
  explicitly replace it.
- Generated machine is not visible to BitBake: check whether the generated
  `conf/machine` is under a directory on `BBPATH`. If it belongs to a layer,
  verify that layer is configured in `BBLAYERS`.
- Long silence after `Constructing ... recipe sysroot`: the first run builds
  `kconfig-frontends-native` and `esw-conf-native` through BitBake and can take 10-20 minutes.
  Run the wrapper detached with its output in a log file and poll it; do not treat the pause as
  a hang or restart the command.
- `ModuleNotFoundError: No module named 'yaml'`: use the PyYAML interpreter
  check in [SKILL.md](../SKILL.md).
- `[WARNING] pl.dtso not found ... Skipping pl overlay copy` after `-g full`: benign when the
  SDT's `pl.dtsi` holds an empty `amba_pl` node, i.e. the design has no PL peripherals. Confirm
  by reading `pl.dtsi` and report it as expected instead of re-running.
- `[ERROR] Zephyr linker assist failed` with `SRAM range ... resolved to 3 nodes` means the
  SDT exposes overlapping or duplicate R5 TCM nodes (for example `psv_r5_0_atcm@0` plus a
  CIPS-prefixed R5 ATCM at address zero), so the assist cannot choose a unique SRAM owner.
  Read `<output>/gen-machineconf.log` for the exact nodes. Do not hand-edit generated
  DTS files or silently drop the domain. Ask whether to use a Linux-only template and
  `xilinx-bootbin`, regenerate with an explicitly approved R5 bare-metal Kconfig choice plus
  `--force`, or stop for an upstream SDT/lopper fix. Replacing Zephyr with bare metal is a
  material platform change.
- Template appears ignored or the wrong hardware was used: read the wrapper's `Running:` line to
  see the exact argument order, then check `SDT_URI` in the generated machine conf. A template's
  `--hw-description` is only a default and is overridden by an explicit one.
- `A machine <name> was found in ... this may conflict`: the template's default machine name
  collides with a layer's machine conf. The generated copy under `${BUILDDIR}/conf/machine` takes
  precedence, but surface the collision and offer a unique `--machine-name`.
- `stdout-path` missing from the generated `chosen` node, or `bootargs` naming a console whose
  node is `status = "disabled"`: a template `CONFIG_YOCTO_BBMC_*_DTSI` custom DTSI disabled that
  peripheral and deleted its alias after the console selection was applied. For EDF Yocto, compare
  the `chosen` node across `<output>/work/*-serial-chosen.dtsi`, `<output>/work/*-serial.dts`,
  and the final domain DTS under the effective DTS output path. For domain-file
  runs, also check `*-yaml.dts` and `*-chosen.dts` under `<output>/work/` in EDF
  Yocto. PetaLinux 2026.2 places these domain intermediates directly under
  `<output>/`. When `--gen-pl-overlay` emits a `*-no-pl.dts`, check it under the
  effective DTS output path to find the stage that
  drops it; the custom DTSI is applied in the last step. Treat it as a reserved peripheral, not
  a tool bug - the BSP usually assigns that UART to a firmware/RTOS domain. Either keep the
  BSP's console or override `CONFIG_YOCTO_BBMC_*_DTSI` with an edited copy, and tell the user
  the two domains would then share one port.
- A config-only re-run produced no change: follow the Kconfig regeneration
  instructions in [SKILL.md](../SKILL.md).

## TMPDIR on NFS

An NFS-backed Yocto `TMPDIR` blocks the native-tool preparation used by
`gen-machine-conf`. A missing native sysroot or `mconf` after the NFS sanity error
may be a consequence; address the first error before diagnosing missing tools.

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

Report the evaluated path, filesystem and authorized configuration change, then
retry generation with the previously approved SDT, template, machine name, overrides
and PL options. Report the log, exit status and generated paths. Native-tool preparation
is part of generation and does not authorize an image build.

## U-Boot DTB exceeds its early-memory allowance

If downstream `xilinx-bootbin` fails in U-Boot's `init_sp_bss_offset_check` with
`u-boot.dtb is larger than 1 quarter of (CONFIG_SYS_INIT_SP_BSS_OFFSET - CONFIG_SYS_MALLOC_F_LEN)`,
inspect the compiled DTB size and both values in the failed U-Boot build's `.config`.
Successful DTS compilation alone does not check this U-Boot memory-layout limit.

For a segmented design with separate `*_boot.pdi` and `*_pld.pdi`, PL nodes
left in the base device tree can push the U-Boot DTB over its early-memory limit.
If the design loads PL separately, select the appropriate overlay mode as
described in [SKILL.md](../SKILL.md). On EDF releases that support `--force`,
use it before `parse-sdt` when regenerating with `--gen-pl-overlay <mode>`.
Verify the base DTS and generated PL overlay, then compare the rebuilt U-Boot
DTB against the existing memory limit.
