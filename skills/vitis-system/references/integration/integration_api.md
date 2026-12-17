<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Integration Project API Reference (Vitis Unified)

Contents:

- [What an integration project is](#what-an-integration-project-is)
- [client.create_integration_project(...)](#clientcreate_integration_project)
- [client.create_container_options(...)](#clientcreate_container_options)
- [Template one-shot](#template-one-shot)
- [Component creation helpers](#component-creation-helpers)
- [Build & inspect](#build--inspect)
- [Targets](#targets)
- [Output artifact](#output-artifact)

Ground-truth for `client.create_integration_project()` and the helpers this skill relies on. Sourced from
`$XILINX_VITIS/cli/vitis/cli_client.py`, `project.py`, and the shipped examples
under `cli/examples/accelerated/`.

## What an integration project is

An **integration project** runs the **V++ link**: it combines AIE + HLS (and
optional user `.xo`, AIE archives, VSS) components against an extensible platform
/ hardware design and produces a **fixed XSA / VMA / VSS**. On disk it is
described by a JSON config plus the connectivity `.cfg`(s); the Python API
generates and populates these — drive everything through the API, not by
hand-editing the JSON.

**Both creation paths write `vitis-sys.json`** (there is no `vitis-int.json`). An integration project is identified by `"applicationFlow": "VITIS_INT_FLOW"` in
`vitis-sys.json` (`project_type` `VITIS_INT_FLOW` in `proj.report()`).

| Creation path | Skill mode |
|---------------|-----------|
| `create_integration_project(...)` (pure integration project) | Mode B (compose) |
| `create_system_and_integration_project(...)` (template one-shot) | Mode A (template) |

Mode A's template one-shot also scaffolds secondary system projects + host components
alongside the integration project. Either way the linked output is the same fixed
XSA/VMA/VSS and you locate it by its extension.

This is the link step. Packaging into deployable images (BOOT.BIN/XCLBIN, or a PetaLinux SD image)
is the system step (`references/system.md`).

## `client.create_integration_project(...)`

```python
proj = client.create_integration_project(
    name,                        # required: project name
    build_output_type='XSA',     # 'XSA' | 'VMA' | 'VSS'
    container_options={},        # from client.create_container_options(...)
)
```
Returns the integration project object. Build with `proj.build(target=...)`.

## `client.create_container_options(...)`

```python
container_options = client.create_container_options(
    container_name,              # container name: always pass it (required on 2026.1; None on 2026.2)
    hw_design='',                # XSA/VMA: the platform .xpfm (full path; targets hw_emu + hw) or a platform .xsa. VSS output: leave EMPTY (the part comes from the AIE component)
    kernels=None,                # HLS component names to link
    user_xo_kernels=None,        # prebuilt .xo files
    aie_component=None,          # AIE component names to link
    user_aie_archives=None,      # prebuilt libadf.a archives
    cfg_files=None,              # connectivity/link cfg files
    user_vss_path=None,          # list of .vss paths; a str breaks the build
)
```
Returns a dict with the supplied keys only (plus `hw_design`); use `.get()` for the rest — reading
a key you did not pass raises `KeyError`.

`hw_design` decides the valid targets: the platform `.xpfm` gives `hw_emu` and `hw`;
`<platform>/hw/hw.xsa` allows target `hw` only (`build('hw_emu')` raises `ValueError`);
`<platform>/hw_emu/hw_emu.xsa` allows target `hw_emu` only. A bare platform name is stored under the
project dir and the build fails with "No platform found".

> **Know which cfg file the link reads.** A relative name (`cfg_files=['system.cfg']`) is `<proj>/system.cfg`
> (scaffolded with build settings, ending in `[advanced]` with no `[connectivity]`, if it doesn't exist). An
> absolute path is **copied** to `<proj>/hw_link/<name>` (Vitis adds a header and the `nk` lines) and the link
> reads that copy, not your original — edit `hw_link/<name>`. See [`connectivity-cfg.md`](connectivity-cfg.md).

## Template one-shot

```python
tmpl = "installed_examples/aie_system_examples/aie_sys_design"   # an id from get_templates(type='ACCL_APP', platforms=[xpfm])
client.create_system_and_integration_project(
    name, platform=xpfm, template=tmpl, packaging_mode='EDF',   # match the platform flow; 2026.2+ (2026.1: omit, PetaLinux)
    embedded_component_paths={'sysroot': ...})                  # optional: only when building/packaging
proj = client.get_sys_project(name)
```
List the valid templates with `client.get_templates(type='ACCL_APP', platforms=[xpfm])` and pass the id it
returns as `template=` — a short name (`vadd`) passed as `template=` fails with NOT_FOUND. Pick by board: `aie_sys_design` is vck190 only;
`aie-ml_sys_design` is vek280 / vek385 (vek386 is listed on 2026.2 only); `aie_dfx_design` is for
the vck190 DFX platforms (`vck190_base_dfx`, `xilinx_vck190_base_dfx_*`; 2026.1 ships only
`xilinx_vck190_base_dfx_202610_1`); `vrk160_base` and `kv260_base` have no AIE system template (only
`installed_examples/vadd` and `empty_accelerated_application`).
`create_system_and_integration_project` creates the integration project **plus**
secondary system projects (one per supported target) that consume the XSA; for the sysroot see
[Linux package inputs](../system/packaging.md#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image).

## Component creation helpers

```python
# AIE (part- or platform-based)
aie = client.create_aie_component(name='aie_test', platform=xpfm)   # from a template: add template='installed_aie_examples/simple'
aie.import_files(from_loc=src_dir, files=[...]); aie.update_top_level_file(top_level_file='graph.cpp')

# HLS kernel
hls = client.create_hls_component(name='mm2s')
hls.import_files(from_loc=src_dir, files=['mm2s.cpp'], dest_dir_in_cmp='src')
cfg = client.get_config_file('<ws>/mm2s/hls_config.cfg')
cfg.add_lines('hls', ['syn.file=./src/mm2s.cpp'])
cfg.add_lines('hls', ['syn.top=mm2s'])
# DO NOT add flow_target=vitis — create_hls_component already wrote it. Re-adding it makes a
# duplicate ini entry that HLS rejects and the kernel build fails.
# Set part to the EXTENSIBLE PLATFORM's silicon (xilinx_vck190_base_202620_1 -> xcvc1902-...):
cfg.set_value('', key='part', value='xcvc1902-vsva2197-2MP-e-S')
```

`set_value` replaces every earlier line of the key. For a repeated key (several `stream_connect=` lines),
use `add_values`; it appends one `key=value` line per value, keeps the existing ones, and does not dedupe:

```python
cfg = client.get_config_file('<proj>/system.cfg')
cfg.add_values(section='connectivity', key='stream_connect',
               values=['mm2s_1.s:ai_engine_0.mygraph_in', 'ai_engine_0.mygraph_out:s2mm_1.s'])
# [connectivity] now ends with:
#   stream_connect=mm2s_1.s:ai_engine_0.mygraph_in
#   stream_connect=ai_engine_0.mygraph_out:s2mm_1.s
```

`values` must be a list. A section that doesn't exist is created and `section=''` writes a top-level key,
but an empty `key` writes a malformed `=value` line. `cfg.set_values(section, key, values)` replaces
all earlier lines of the key with the list; `cfg.add_lines(section, ['k=v', ...])` appends raw lines.

To drop a cfg registered on a container, call `proj.remove_cfg_files(['system.cfg'], 'binary_container_1')`; it
unregisters only (see [`system_project_api.md`](../system/system_project_api.md#compose-the-project)).

## Build & inspect

- `proj.build(target='hw' | 'hw_emu', ...)` — runs the V++ link. Returns an int exit code
  (0 = success, 1 = failure). `build()` validates the target against the project's `supported_targets`
  and raises on an invalid one (`build_output_type='VSS'` → `'hw'` only; `'hw_emu'` raises
  `ValueError`).
- `proj.report()` — prints the project summary incl. valid targets.
- `client.get_sys_project(name)`, `client.list_sys_projects()`,
  `client.clone_sys_project(name, new_name)` (the clone cannot set `packaging_mode`; recreate the project to change it).
- `client.get_templates(type='ACCL_APP', platforms=[xpfm])` — the ACCL_APP templates valid for the platform
  (board rules above): `aie_sys_design`, `aie-ml_sys_design`, `aie_dfx_design`, `vadd`, `empty_accelerated_application`.
- `proj.get_artifacts()` exists on 2026.2 only; do not rely on it in recipes — glob for the artifact.

## Targets

**VSS-output projects (`build_output_type='VSS'`): `hw` only** — no `hw_emu`. A project that consumes a `.vss`
(`user_vss_path`) builds `hw_emu` too.

| Target | What v++ link does | Output | Time |
|--------|--------------------|--------|------|
| `hw_emu` (default only when `hw_design` is the `.xpfm` or a `hw_emu` xsa) | build the emulation model (RTL/SystemC, aiesim, QEMU) | emulation fixed XSA | minutes |
| `hw` | full Vivado synth + place-and-route + PDI | implemented fixed XSA | tens of min → hours |

## Output artifact

The linked output (fixed `*.xsa` / `*.vma` / `*.vss`) lands under
`<workspace>/<name>/` (build/export subtree). Glob for the extension
matching `build_output_type` and report the path. Resource utilization is read
from the real v++ link report (`*link_summary*` / `*system_estimate*`) when
present — never estimated.
