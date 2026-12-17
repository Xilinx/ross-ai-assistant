<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# System Project API Reference (Vitis Unified)

Contents:

- [What a system project is](#what-a-system-project-is)
- [client.create_sys_project(...)](#clientcreate_sys_project)
- [Compose the project](#compose-the-project)
- [Build + package](#build--package)
- [Targets — see packaging.md for the full hw_emu vs hw split](#targets--see-packagingmd-for-the-full-hw_emu-vs-hw-split)
- [Output artifacts](#output-artifacts)
- [Worked example (edge_use_case_1.py idiom)](#worked-example-edge_use_case_1py-idiom)

Ground-truth for `client.create_sys_project()` and the build/package flow this
skill relies on. Sourced from
`$XILINX_VITIS/cli/vitis/cli_client.py`, `project.py`, and the shipped examples
under `cli/examples/accelerated/` (`system_project.py`, `edge_use_case_1.py`).

## What a system project is

A **system project** is the umbrella that combines a hardware design — a binary
**container** of AIE + HLS kernels (or a shipped template) — with an optional
**PS/host application**, then runs the Vitis **package** step to emit a deployable
package (EDF: `BOOT.bin` + pdi/dtb + `.xclbin`; PetaLinux adds `sd_card/`).

- The integration (link) step = `v++ --link` → fixed XSA.
- **The system step = the package step** → deployable image.
- Standalone boot-image generation (bootgen/BIF, low-level embedded) is a separate, lower-level flow — not this package step.

## `client.create_sys_project(...)`

```python
proj = client.create_sys_project(
    name,                        # required: 3-100 alphanumeric characters (`_` and `-` allowed)
    platform,                    # required: full extensible platform .xpfm path (a bare name fails "No platform found")
    template=None,               # default: empty_accelerated_application
    build_output_type='XSA',     # 'XSA' | 'VMA'
    packaging_mode='EDF',        # 'EDF' | 'PetaLinux'
    embedded_component_paths={}, # 2026.2+; 2026.1: see packaging.md "Linux package inputs"
                                 # {'sysroot':..,'root_fs':..,'kernel_image':..,
                                 #  'sysroot_toolchain':..,'use_sysroot_toolchain':..}
)
```
Returns the system project object.

**`packaging_mode`** (`'EDF'` default | `'PetaLinux'`) must match the resolved platform's flow —
see [`packaging.md`](packaging.md) (selection table + custom-platform rules). **BMA metadata** is
**not** an `embedded_component_paths` key: pass it via `package/package.cfg` → `[package]` `bma=…`
(see [`packaging.md`](packaging.md)).

## Compose the project

```python
proj.add_container(name='binary_container_1')                       # a binary container
proj.add_component(name='mm2s', container_name=['binary_container_1'])  # assign a kernel
proj.add_component(name='aie_test', container_name=['binary_container_1'])
proj.add_component(name='host_app')                                 # PS/host app (no container)
proj.import_files(from_loc='/path/to/dir_with_system_cfg', files=['system.cfg'])  # put the file in the project first
proj.add_cfg_files(name='binary_container_1', cfg_files=['system.cfg'])  # connectivity
# packaging options: edit package/package.cfg on disk (already registered by default);
# add_cfg_files(name='PACKAGE'|'package') is rejected with NOT_FOUND
proj.add_precompiled_kernel(xo_file_path='./k.xo', containers=['binary_container_1'])
```

Call `add_container` first, then `add_component(name, container_name=[...])`. An AIE component added
without a container leaves the container's libadf path empty: no `ai_engine_0` reaches the link and
nothing reports it. A second `add_component` for the same name fails with ALREADY_EXISTS, so a wrong
assignment cannot be changed later: recreate the project.

`add_cfg_files` only registers a name: it does not create or copy the file. A missing file is not
reported there and fails the build ("No rule to make target ... system.cfg"), so `import_files` the cfg
into the project first.

`add_container` registers the generated `hw_link/<container>-link.cfg` on the container. It holds only build
settings (`debug`, `save-temps`, `temp_dir`/`report_dir`/`log_dir`, `[advanced] misc=solution_name`), and
`add_cfg_files` adds yours next to it: the link reads both. To link without the generated one, unregister it,
then import and register yours:

```python
proj.remove_cfg_files(cfg_files=['hw_link/binary_container_1-link.cfg'], name='binary_container_1')   # both required
proj.import_files(from_loc='/path/to/dir_with_system_cfg', files=['system.cfg'])
proj.add_cfg_files(name='binary_container_1', cfg_files=['system.cfg'])
```

`remove_cfg_files` only unregisters: the file stays on disk (`proj.remove_files([...])` deletes it).
The name must equal the registered string (`proj.report()` lists each container's `cfg_files`):
`binary_container_1-link.cfg` without `hw_link/`, a `./`-prefixed name or an absolute path matches nothing,
and so does a name that isn't registered, with no error. It raises for a non-list `cfg_files`, an unknown
container (NOT_FOUND) or `'PACKAGE'`.
To change lines inside a registered cfg, see `add_values` in
[`integration_api.md`](../integration/integration_api.md#component-creation-helpers).

Components referenced by name (`aie_test`, `mm2s`, `host_app`) are expected to
**already exist** in the workspace and be built — create the AIE component with
`client.create_aie_component(name="aie_test", platform=xpfm, template="installed_aie_examples/simple")`
(2026.1 resolves the short name `simple` to a different example, so use the full id), link kernels with the integration
step; the host application component must already exist, and if it is missing, state exactly what
is needed (name, platform, sysroot) and let the calling agent produce it (approval-gated chaining). A shipped
template (`installed_examples/vadd`) brings its own components, so no pre-creation is needed.
A shipped template is the `template=` argument of `create_sys_project`, not a flag.

## Build + package

```python
proj.build(target=None, comp_name=None, build_package=False, build_comps=True, container_name=None)
# build_comps: build dependent components if not built yet. Returns an int exit code (0 = success).
# Leave build_package=False: it links and packages (see system.md, build step).
```
- `proj.report()` prints the summary + valid targets; `proj.clean(target=...)`.
- Lifecycle: `client.get_sys_project(name)`, `list_sys_projects()`,
  `clone_sys_project()`, `delete_sys_project()`. `clone_sys_project` cannot set `packaging_mode`:
  the clone is `PACKAGING_MODE_UNSPECIFIED`.
- Templates (ACCL_APP): `aie_sys_design`, `aie-ml_sys_design`, `aie_dfx_design`, `vadd`,
  `empty_accelerated_application`. List the valid ids for your board with
  `client.get_templates(type='ACCL_APP', platforms=[xpfm])`; take the id from that list and pass it as `template=`. A short name passed as
  `template=` (e.g. `vadd`) fails with NOT_FOUND; `get_template` matches names loosely and can return a different
  template, so don't use it to turn a short name into an id.
  Pick by board: `aie_sys_design` is vck190 only; `aie-ml_sys_design` is vek280 / vek385 (vek386 is listed on
  2026.2 only); `aie_dfx_design` is for the vck190 DFX platforms (`vck190_base_dfx`, `xilinx_vck190_base_dfx_*`;
  2026.1 ships only `xilinx_vck190_base_dfx_202610_1`); `vrk160_base` and `kv260_base` have no AIE system template
  (only `installed_examples/vadd` and `empty_accelerated_application`).

## Targets — see `packaging.md` for the full hw_emu vs hw split

| Target | Build | Package output | Runs where |
|--------|-------|----------------|-----------|
| `hw_emu` (default) | emulation model (mins) | emulation package (`launch_hw_emu.sh`, emu `.xclbin`) | this host (QEMU), no board |
| `hw` | Vivado impl (tens of min → hours) | EDF: `BOOT.bin` + pdi/dtb + `.xclbin`; PetaLinux adds `sd_card/` (`sd_card.img` needs a rootfs) | the board (build here, boot via the on-board debug/flash flow) |

## Output artifacts

Under `<workspace>/<name>/build/<target>/…` (and a `package/` subtree):
EDF: `package/package/BOOT.bin` (with `<container>.pdi`, `<container>.dtb`), `package/<container>.xclbin`; `launch_hw_emu.sh` (emu).
PetaLinux adds `sd_card/BOOT.BIN`, and `sd_card.img` with a rootfs. Glob for these yourself and report the best match + the
package dir (case-insensitive: `BOOT.bin` vs `BOOT.BIN`). Report package contents from the real emitted tree — never invent partition/size numbers.

## Worked example (edge_use_case_1.py idiom)

```python
client.set_workspace(path=ws); client.add_platform_repos(platforms_dir)   # headless: see ../headless.md "Workspace setup" (non-empty dir without _ide/ needs update_workspace)
# resolve the platform per SKILL.md "Resolve the platform by exact name" (plural lookup, realpath dedupe, repo filter, STOP unless 1 hit)
xpfm = '/path/to/base_platforms/vck190_base/vck190_base.xpfm'   # the resolved .xpfm
proj = client.create_sys_project(name='sys_proj', platform=xpfm,
                                 template=client.get_template('accl_app','empty_accelerated_application', platforms=[xpfm]))
# add AIE + HLS components (created separately) to a container, add a host app, then:
proj.add_container('binary_container_1')
proj.add_component('mm2s', container_name=['binary_container_1'])
proj.add_component('host_app')
proj.import_files(from_loc='/path/to/dir_with_system_cfg', files=['system.cfg'])   # the file must exist in the project
proj.add_cfg_files(name='binary_container_1', cfg_files=['system.cfg'])
proj.build(target='hw_emu', build_comps=True, build_package=False)   # hw_emu: full link+package (see system.md, build step)
```
