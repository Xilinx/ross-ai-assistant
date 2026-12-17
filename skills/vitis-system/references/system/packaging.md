<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Packaging Reference — deployable images, `hw_emu` vs `hw`

Contents:

- [hw_emu vs hw (the core split)](#hw_emu-vs-hw-the-core-split)
- [Packaging modes](#packaging-modes)
- [Fixed-XSA platform: PetaLinux boot files (hw SD image)](#fixed-xsa-platform-petalinux-boot-files-hw-sd-image)
- [Fixed-XSA platform from an AIE design: supply libadf.a](#fixed-xsa-platform-from-an-aie-design-supply-libadfa)
- [BMA metadata (--package.bma)](#bma-metadata---packagebma)
- [Linux package inputs (sysroot; optional rootfs and kernel image)](#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image)
- [Boundary with standalone bootgen](#boundary-with-standalone-bootgen)
- [Deploying a hw image (handoff to the on-board debug/flash flow)](#deploying-a-hw-image-handoff-to-the-on-board-debugflash-flow)

The system project's **package** step turns the built hardware + host app into a
deployable image. This is the main deliverable of the system step.

## `hw_emu` vs `hw` (the core split)

Building and *running* are separate concerns — and building the `hw` image does
**not** require a board (Vivado implementation + `v++ --package` run headlessly).

| | `hw_emu` (emulation) | `hw` (hardware) |
|--|----------------------|-----------------|
| `proj.build(target=…, build_comps=True)` | emulation model | full Vivado synth/place-route + package |
| Output | `launch_hw_emu.sh`, emulation `.xclbin`, emu boot dir | EDF: `BOOT.bin`, `bootgen.bif`, `<container>.bif`, `<container>.pdi`, `<container>.dtb` in `package/package/`, plus `<container>.xclbin` in `package/`. PetaLinux adds `sd_card/`, and `sd_card.img` only with a rootfs |
| Build time | minutes | tens of minutes → hours |
| Board needed to BUILD | no | **no** (headless impl + package) |
| Run / verify | on this host under QEMU | on the physical board only |
| success criterion | package built | deployable image exists (non-trivial) |
| Deploy | n/a (runs here) | write to SD / boot on board → the on-board debug/flash flow |

**So:** `hw_emu` = build-and-run here; `hw` = build-image here, deploy-on-board via
the on-board debug/flash flow. The skill never claims a `hw` design "ran" on this host (no board) — it reports
the produced image + how to deploy it.

## Packaging modes

- **`EDF`** (default) — the standard Vitis embedded packaging. It assembles `BOOT.bin` plus the
  pdi/dtb/xclbin (bootgen runs through `v++ -p`) and emits no SD image, wic or img: `sd_card/` and
  `sd_card.img` are PetaLinux-only.
- **`PetaLinux`** — packaging driven by a PetaLinux project/output. A PetaLinux `sd_card.img` needs
  a rootfs (`root_fs`); without one the package fails with 82-10337.

Set with `create_sys_project(..., packaging_mode='EDF'|'PetaLinux')`. It **must match the
platform's flow** — an EDF/Yocto platform (e.g. `vck190_base`) needs `'EDF'`; a PetaLinux platform
(e.g. `xilinx_vck190_base_202620_1`) needs `'PetaLinux'`. A mismatch fails packaging.

### How the user selects EDF vs PetaLinux

| User says | Set |
|---|---|
| EDF / Yocto / embedded-accel SD flow | `packaging_mode='EDF'` |
| PetaLinux flow / "package with PetaLinux" | `packaging_mode='PetaLinux'` |
| (nothing) + a shipped platform in the vck190 table ([SKILL.md](../../SKILL.md#resolve-the-platform-by-exact-name-never-a-bare-substring)) | the table row for that exact name |
| (nothing) + a custom `.xpfm` (e.g. an `*_e2e` export from the embedded platform flow) | **Ask** — do NOT assume `'EDF'` just because it's the API default |

**Verify after compose:** `"packagingMode"` in `<project>/vitis-sys.json` must match intent
(`PACKAGING_MODE_EDF` / `PACKAGING_MODE_PETALINUX`). A mismatch packages the wrong image layout —
fix `packaging_mode` at create time (recreate the project; `clone_sys_project` cannot set `packaging_mode`, the clone is `PACKAGING_MODE_UNSPECIFIED`), don't silently repackage.

### EDF vs PetaLinux — `v++` package and `--package.generate_sdcard`

Vitis generates the package command from **`packaging_mode` at project create**. Do **not** add
`generate_sdcard` to `package.cfg` for a normal `.xpfm`-platform `proj.build()` flow. **Exception:**
a fixed-`.xsa` platform — see "Fixed-XSA platform" below.

| `packagingMode` in `vitis-sys.json` | Typical generated command | `--package.generate_sdcard` |
|-------------------------------------|---------------------------|-----------------------------|
| `PACKAGING_MODE_PETALINUX` | `v++ --platform … --package …` | **Present** in `<project>/package/CMakeLists.txt` |
| `PACKAGING_MODE_EDF` | `v++ -p -s -f <linked.xsa> …` | **Absent** (intentional) |

The `v++ --platform … --package` / `generate_sdcard` row applies when the project's platform is an
**`.xpfm`**. If `"platform"` in `vitis-sys.json` is a **fixed `.xsa`** (secondary system projects
from a Mode A template, or a system created from an integration output), Vitis generates
`v++ -p -s -f <fixed>.xsa …` **without** `--package.generate_sdcard` even for
`PACKAGING_MODE_PETALINUX` — see "Fixed-XSA platform" below.

The Python API defaults `packaging_mode='EDF'`. User wording such as *PetaLinux flow* does **not**
change that — you must pass `packaging_mode='PetaLinux'` on
`create_sys_project` / `create_system_and_integration_project`.

**When the user asks for PetaLinux:**

1. Pass `packaging_mode='PetaLinux'` at create.
2. Confirm `vitis-sys.json` shows `PACKAGING_MODE_PETALINUX`.
3. If the project's platform is an `.xpfm`, confirm `<project>/package/CMakeLists.txt` contains
   `--package.generate_sdcard` (fixed-`.xsa` platform: the generated package step does not add it — use the "Fixed-XSA
   platform" section instead). If (2) or (3) fails, **stop** before `proj.build()` and recreate
   with the correct mode — for an `.xpfm` platform, do not patch `package.cfg` to add
   `generate_sdcard`.

This skill pins **no** PetaLinux release; it needs a Vitis 2026.1+ install; see "Linux package inputs" for the sysroot
(and the rootfs a PetaLinux `sd_card.img` needs). Document what the user provided, not a guessed version.

## Fixed-XSA platform: PetaLinux boot files (`hw` SD image)

When `vitis-sys.json` `"platform"` is a **fixed `.xsa`** (`…/hw_link/binary_container_1.xsa`) there is
no platform `sw/boot` for v++ to fall back on. In the PetaLinux flow v++ accepts either an `.xpfm` or a
fixed `.xsa` after `-f`; with a fixed `.xsa` the boot files below are needed (EDF needs none of them).
Without `bl31_elf` / `uboot` / `dtb` the `BOOT.BIN` is PDI-only (~0.45 MB on 2026.2, no
U-Boot/bl31) and `sd_card/` has no `system.dtb`; with them `BOOT.BIN` is ~2 MB on 2026.2 (bl31 + U-Boot) and
`system.dtb` is included. This holds for both `--target hw` and `--target hw_emu` with `generate_sdcard`.

For a PetaLinux SD image (**`hw` or `hw_emu`**) from a fixed-XSA project, add under `[package]` in
`package/package.cfg` (same mechanism as `bma` below), taking the files from the extensible
platform's boot dir:

```ini
[package]
bl31_elf=<platform>/sw/boot/bl31.elf
uboot=<platform>/sw/boot/u-boot.elf
dtb=<platform>/sw/boot/system.dtb
generate_sdcard=true
```

- **Not needed** when the platform is an `.xpfm` (it ships these; they are then optional overrides), and
  not needed for the EDF flow. **Needed for both `hw` and `hw_emu`** with a fixed `.xsa`.
- v++ prints `82-12058` (options deprecated in 2026.2); they still work — not an error.
- The generated package step does not add `--package.generate_sdcard` for a fixed-XSA project. Use
  `generate_sdcard=true` in `package.cfg` as above — the `USER_PACKAGE_OPTIONS` CMake variable is
  **not** used in the `-f <fixed>.xsa` command, so don't rely on it.
- Verify: `sd_card/` contains `system.dtb`, `BOOT.BIN` is the larger (~MB) image, and
  `sd_card.img` exists.
- Host: `generate_sdcard` needs `parted` on `PATH` (`/usr/sbin` on RHEL) — a missing `parted` is a
  host-env failure, not a design error.

## Fixed-XSA platform from an AIE design: supply `libadf.a`

A fixed `.xsa` linked from a design with an AIE graph carries an `AIE_METADATA` section, and
`v++ -p` needs the AIE archive again at package time. A system project whose platform is that
fixed `.xsa` and which holds only the host does **not** pass it (the generated `_AIE_ARCHIVES`
is empty), so packaging fails:

```
ERROR: [v++ 82-3880] Input file '.../link.xclbin' contains AIE_METADATA section, which requires either an AIE Compiler archive file directly, or a VSS file containing an AIE Compiler archive.
```

Fix: add the archive as a **top-level** `input_files=` line (above `[package]`; it is a v++
common option, not a `[package]` key) in `<proj>/package/package.cfg`, then build as usual:

```ini
temp_dir=package.build
save-temps=1
input_files=<workspace>/<aie_component>/build/hw/libadf.a

[package]
out_dir=./package
defer_aie_run=true      # when the host starts the graph; see below
```

- `defer_aie_run=true` (`--package.defer_aie_run`): the host application enables the AIE cores. Without it,
  v++ adds CDO commands that enable the cores at PDI load: a `.bif` in the package output directory then
  names `aie.cdo.enable.bin`, in its comment block of the CDOs merged into `aie.merged.cdo.bin`. Set it for
  both `hw` and `hw_emu` when the host starts the graph itself (it calls `xrt::graph::run`), as the template
  hosts do: with the cores also enabled at PDI load, the host can stall in `graph::end()` with no error.
  Leave it out only when the graph should start at boot and the host never runs it. Packaging succeeds
  either way, so a clean package does not show which one is right.
- A `.vss` works as well as `libadf.a`: `input_files=<workspace>/<vss_project>/build/hw/hw_link/<container>_vss/<vss_name>.vss`
  passes packaging too (a VSS consumer's fixed `.xsa`; see "Consume a VSS" in
  [`../integration/connectivity-cfg.md`](../integration/connectivity-cfg.md#consume-a-vss)).
- Host-only system project: create the host on the platform `.xpfm`, as
  `create_app_component(platform="<path>/vck190_base.xpfm", domain="xrt")` (`create_app_component` with the fixed `.xsa` as `platform`,
  with or without `domain`, fails with `Invalid Template  'empty_application' selected for Domain ''`, two spaces after `Template`; match on `'empty_application' selected for Domain`). `create_sys_project(platform=<fixed .xsa>,
  template=client.get_template(type="ACCL_APP", name="empty_accelerated_application", platforms=[<fixed .xsa>]))`
  accepts the fixed `.xsa`. The sysroot rules are in [Linux package inputs](#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image).
- For `hw_emu` this yields `package/launch_hw_emu.sh`, `container.xclbin` and `container.pdi`.
- Don't `proj.add_component(<aie_component>)` on the fixed-XSA project: it adds an empty
  `hw_link`, the build prints "Nothing to be done" and returns rc 0 with **no** package outputs.
  `add_container` is rejected (no `hw_link`). `USER_PACKAGE_OPTIONS` is not used by this command.
- The secondary system projects a Mode A template creates already pass `libadf.a`; this applies
  to a system project you create yourself on a fixed `.xsa`.

## BMA metadata (`--package.bma`)

`v++ --package` accepts **`--package.bma <path>`** (2026.2). There is **no** `embedded_component_paths`
key for BMA — only `sysroot`, `kernel_image`, `root_fs`, `sysroot_toolchain`, `use_sysroot_toolchain`.

**Where it comes from:** in EDF packaging (`packaging_mode='EDF'`), `v++ --package` builds `BOOT.BIN`
and the device tree from a boot metadata archive, `metadata.bma`. On 2026.2 most EDF base platforms
(e.g. `vck190_base`; not `kv260_base`) carry it at the root of their platform XSA; some user-exported
platforms ship it next to the extensible hardware under the platform export tree.

PetaLinux packaging (`packaging_mode='PetaLinux'`, e.g. the `xilinx_*` platforms, which carry no BMA)
doesn't need one: `BOOT.BIN` comes from the platform's `sw/boot` files, or the `[package]` boot files
for a fixed `.xsa` (see "Fixed-XSA platform: PetaLinux boot files"). It can still print `82-12111`
(no device tree generated) and write `BOOT.BIN`; that doesn't mean the platform is broken, so skip the
check below.

For EDF packaging, check where the BMA is, in this order:

1. The link XSA that packaging consumes, `build/<target>/hw_link/<container>.xsa`:
   `unzip -l <link>.xsa | grep metadata.bma`. The link can carry the platform's BMA through; if it is
   listed, `--package.bma` is not needed.
2. The platform XSA: `unzip -l <platform>.xsa | grep metadata.bma`. If only the platform XSA has it,
   extract it with `unzip -p <platform>.xsa metadata.bma > metadata.bma` and pass it (below).
3. Neither has one: the EDF platform was exported without a BMA. Pass one with `bma=` if the platform's
   export tree or its creator provides one; otherwise the platform has to be re-exported with a
   `metadata.bma` imported into its Vivado project (UG1701, "Extensible XSA"). Without a BMA, EDF
   packaging writes the PDI and `.xclbin` but no `BOOT.BIN`.

When no BMA reaches EDF packaging, `v++ -p` exits 0 with `82-12111` / `82-12113` and writes no `BOOT.BIN`,
so check for `BOOT.BIN` rather than trusting the exit code. Pass a BMA with `--package.bma <file>` or the
`[package] bma=` entry below (2026.2; 2026.1 has no `--package.bma`). To pass it (or when the user asks to
pass BMA metadata), add it to the system project's package config:

1. Ensure `package/package.cfg` exists (from the template or the project dir).
2. Under a `[package]` section, add the path (absolute, or relative to the cfg file):

   ```ini
   [package]
   bma=/path/to/metadata.bma
   ```

3. No registration needed: `package/package.cfg` is already listed in `vitis-sys.json`
   (`configFiles: ["package/package.cfg"]`). Don't call `proj.add_cfg_files(name='PACKAGE', ...)`;
   it is rejected with `NOT_FOUND`.
4. Package / `proj.build(...)` so v++ is invoked with `--config …/package/package.cfg`.

**Confirm it was used:** check the **v++ package command line** in the build log for `--config` pointing
at your `package.cfg`. v++ **may not log `bma` by name** even when the cfg is honored — the practical
check is the cfg on the command line + a `BOOT.BIN` written with no `82-12113`; on-board boot is the
ultimate validation.

## Linux package inputs (sysroot; optional rootfs and kernel image)

A Linux host component needs a **sysroot** (an aarch64 Versal Linux sysroot with XRT) for both `hw_emu`
and `hw`. EDF needs only the sysroot, and only to build the host component
(the integration link to a fixed XSA needs none). `root_fs` and `kernel_image` are optional extras:
each adds a `rootfs=` or `kernel_image=` line to `package.cfg`. Baremetal/standalone accelerated apps
may not need a sysroot. **These are user inputs — ask the user for the sysroot path when they ask to build or package (not at create); the skill ships no
default location and must not hardcode, guess a device-family directory, scan the filesystem to find
it, or substitute the install's bundled toolchain sysroot:**

- **`sysroot`** — for EDF, from the EDF Application SDK (`.../sysroots/cortexa72-cortexa53-amd-linux`);
  a full PetaLinux/Yocto sysroot has a top-level `/lib`, the same as the host application's Linux
  sysroot. Validate top-level `/lib` on whatever the user gives you.
- **`root_fs`** — optional; the root filesystem image (needed for a PetaLinux `sd_card.img`).
- **`kernel_image`** — optional; the kernel `Image`.

Pass them through `embedded_component_paths` using only the API keys `sysroot`, `root_fs`,
`kernel_image` (a `rootfs` key raises `ValueError`); the sysroot toolchain keys are `sysroot_toolchain`
and `use_sysroot_toolchain`. A Mode A template (`create_system_and_integration_project`) takes the same
three keys. The integration project has no `package/`; the `<name>_sys_hw` and `<name>_sys_hw_emu` system projects
it creates record a given `root_fs` / `kernel_image` in their `package/package.cfg` (`rootfs=`,
`kernel_image=`).
`create_sys_project`'s `embedded_component_paths` is 2026.2+; on 2026.1 set the sysroot on the
host component, `HostComponent.set_sysroot(path)`, i.e. `client.get_component(name="<host app>").set_sysroot(path)`.
The 2026.1 build error says "Use client.set_sysroot() API", but the client has no `set_sysroot`.

The shipped `edge_use_case_1.py` reads these from `IDE_VERSAL_SYSROOT`,
`IDE_VERSAL_ROOT_FS`, `IDE_VERSAL_KERNEL_IMAGE` (env-var **names**, not paths to assume).

Without a sysroot, `create_sys_project` **succeeds** but the host component is flagged "Sysroot is missing.
Provide sysroot" and build/package cannot complete: this is a missing input, not a skill defect. Say so
and stop: don't fabricate a sysroot. Offer to link with `build_container(target, container_name=...)`
(links without packaging) or ask for a valid sysroot, and
document the package path rather than producing it.

## Boundary with standalone bootgen

Don't double-package. This skill's package step is the acceleration/system path — it
*internally* runs bootgen against the platform's packaging metadata to build `BOOT.bin` (EDF); the
SD image is PetaLinux-only and needs a rootfs. Standalone bootgen is the IDE-agnostic
tool for explicit BIF/component boot images (embedded, non-acceleration). Use
the system-project package for a deployable package; use standalone bootgen when you have the components and want
a boot image directly.

## Deploying a `hw` image (handoff to the on-board debug/flash flow)

- PetaLinux flow, `sd_card.img`: `sudo dd if=sd_card.img of=/dev/sdX bs=1M status=progress` → insert + power on.
- EDF flow: `v++ -p` makes no SD image; the EDF/Yocto build provides the `.wic` SD image. To add the files `v++ -p`
  generated to it, use Yocto `wic cp` (`wic rm` removes a file). Or copy `BOOT.bin` + your own `Image` + rootfs to the
  SD boot/root partitions per the platform's layout.
- EDF flow (`BOOT.BIN`, pdi, dtb, xclbin): load and run once over JTAG, without writing flash, with `esw-jtag-boot`. To write flash, use `esw-program-flash` with the EDF flash image (`edf-<qspi|ospi>-...bin`) from the EDF build; the v++ package above does not include it.
- Or hand the image to the on-board debug/flash flow for scripted on-board flash/boot.
