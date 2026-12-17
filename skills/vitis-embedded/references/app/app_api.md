<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Application API Reference

**Contents**

- [`create_app_component(...)`](#create_app_component)
- [Application object methods](#application-object-methods)
- [Embedded app templates (EMBD_APP)](#embedded-app-templates-embd_app)
- [Common build-setting keys (`set_app_config`)](#common-build-setting-keys-set_app_config)
- [Sysroot (Linux)](#sysroot-linux)
- [Worked example (from `cli/examples/embedded/platform_uc1.py`)](#worked-example-from-cliexamplesembeddedplatform_uc1py)
- [Expected output](#expected-output)

Ground-truth details for `client.create_app_component()` and the app build flow
the app step relies on (Vitis Unified, 2026.x).

> **Source:** `$XILINX_VITIS/cli/api_docs/build/html/vitis.html` (the official
> Vitis Python API reference).
>
> **Full API surface — introspect for the long tail.** This file documents the
> common application operations, not every method. The app object is
> `vitis.component.HostComponent`, whose MRO is `HostComponent` → **`BuildSettings`** →
> **`Component`** — so its real surface is the union of all three classes. For anything not listed here, introspect the live object instead of
> guessing:
>
> ```python
> import inspect
> print([m for m in dir(app) if not m.startswith('_') and callable(getattr(app, m))])   # callable methods only
> print(inspect.signature(app.build)); print(inspect.getdoc(app.build))
> ```
>
> or open `vitis.html` → `vitis.component.HostComponent` /
> `vitis.component.Component` / `vitis.component.BuildSettings`.

## `create_app_component(...)`

```python
client.create_app_component(
    name,                    # required: app component name
    platform,                # required: the built .xpfm path (a bare name fails; a Platform object works on 2026.2 only)
    domain=None,             # required when the platform has multiple domains
    cpu=None,                # used when no platform is provided
    os=None,                 # used when no platform is provided
    template=None,           # EMBD_APP template (e.g. 'hello_world')
    sysroot_toolchain=None,  # sysroot toolchain path for host component
    use_sysroot_toolchain=None,
    # 2026.2 only: library_name=None, library_example_name=None, driver_name=None, driver_example_name=None
)
```

Returns a `HostComponent` (application) object.

## Application object methods

The app object is a `HostComponent`. Its methods come from three classes:

**`HostComponent` (build + sysroot):**
- `app.build(target=None)` — compile. For embedded apps the default target is
  **`hw`**. Returns an `int` (0 = success, 1 = failure) and does **not** raise on a compile
  error; it raises `ValueError` only for an invalid `target`. Check the return value and the `.elf`.
- `app.clean(target=None)` — clean build outputs.
- `app.generate_build_files()` — generate the build files (e.g. CMake) without
  building. On a **Linux** app it regenerates `<app>/UserConfig.cmake`, discarding earlier
  `set_app_config` calls and manual edits (re-apply them afterwards); a standalone app's
  `src/UserConfig.cmake` is not reset.
- `app.get_ld_script(path=None)` — returns an `Ldfile` object for the linker script (standalone:
  `src/lscript.ld`); `path=` selects the file the object points to and **writes nothing**. A Linux
  app has no linker script, so the no-argument call raises.
- `app.get_artifacts()` (2026.2 only) — `{'ELF': [<paths>]}`.
- `app.set_sysroot(sysroot)` / `app.get_sysroot()` — set / read the Linux
  cross-compile sysroot.
- `app.update_sysroot_toolchain(sysroot_toolchain)` /
  `app.use_sysroot_toolchain(use_sysroot_toolchain)` — manage the sysroot toolchain.

**`Component` (base — files + report):**
- `app.import_files(from_loc, files=None, files_to_exclude=None, dest_dir_in_cmp=None, is_skip_copy_sources=False)`
  — import source files (whole dir if `files` omitted).
- `app.remove_files(files)` — remove files from the component.
- `app.report()` — print the component summary (no `.elf` path; the ELF is `<ws>/<app>/build/<app>.elf`).

**`BuildSettings` (build config; sits between `HostComponent` and `Component`):**
- `app.set_app_config(key, values)` / `get_app_config(key=None)` /
  `append_app_config(key, values)` / `remove_app_config(key, values)` —
  build settings (compiler flags, includes, C++ standard).
- `app.get_config_info(key)` — describe a build-config key.

**Client-level (session) helpers:**
- `client.get_templates('EMBD_APP')` — returns the exact template names (37 on 2026.2, 35 on 2026.1),
  not in alphabetical order; use it to pick a name.
- `client.get_template('EMBD_APP', '<pattern>')` — **not an exact-name lookup.** `<pattern>` is a
  regex and the first match in `get_templates()` order is returned: `'hello_world'` returns
  `freertos_hello_world`, and `'lwip_echo_server'` returns `freertos_lwip_echo_server`. Anchor the
  pattern (`'^hello_world$'` → `hello_world`) and check that the returned name is the baremetal vs
  FreeRTOS template you intended.
- `client.get_component(name)` / `list_components()` (list of dicts: `name`, `location`, plus `type` on 2026.2) / `delete_component(name)` /
  `clone_component(name, new_name)` — manage existing components.
- `client.create_static_library_component(name, platform, domain=None, template=None)`
  / `create_dynamic_library_component(name, domain)` — create library components
  an app can link against.
- `client.export_projects(...)` / `import_projects(...)` — move components between
  workspaces.

## Embedded app templates (EMBD_APP)

Baremetal / standalone:
`hello_world`, `empty_application`, `dhrystone`, `memory_tests`,
`peripheral_tests`, `lwip_echo_server`, `lwip_tcp_perf_client`,
`lwip_tcp_perf_server`, `lwip_udp_perf_client`, `lwip_udp_perf_server`,
`libmetal_echo_demo`, `openamp_echo_test`, `openamp_matrix_multiply`,
`openamp_rpc_demo`, `srec_bootloader`, `srec_spi_bootloader`.

FreeRTOS:
`freertos_hello_world`, `freertos_lwip_echo_server`,
`freertos_lwip_tcp_perf_client/server`, `freertos_lwip_udp_perf_client/server`.

Linux:
`linux_hello_world`, `linux_empty_application`.

Firmware/boot (special; partial list): `zynq_fsbl`, `zynqmp_fsbl`, `zynqmp_pmufw`,
`versal_plm`, `versal_psmfw`, `zynq_dram_test`, `zynqmp_dram_test`, `asufw`, `ddr_self_refresh`,
`img_rcvry`, `rsa_auth_app`; 2026.2 also has `vid_voltage_monitor` and `image-selector`.

## Common build-setting keys (`set_app_config`)

- `USER_COMPILE_WARNINGS_AS_ERRORS` — pass the **flag text** (`'-Werror'`), not `TRUE`/`FALSE`.
  On 2026.2 the value is pasted onto the compiler command line, so `'TRUE'`/`'FALSE'` fail every
  source file with "TRUE: linker input file not found". All 15 `boolean`-typed keys
  (e.g. `USER_COMPILE_WARNINGS_ALL`, `USER_COMPILE_VERBOSE`) store the value text verbatim in
  `UserConfig.cmake`, and `get_config_info` reports them as `boolean`, which is misleading. To turn
  `USER_COMPILE_WARNINGS_AS_ERRORS` off, set `''`.
- `USER_COMPILE_DEBUG_LEVEL` (e.g. `-g1`)
- `USER_LINK_LIBRARIES` — extra libraries, names without `-l` (multi-value). The default link has no
  libm, so e.g. `sqrtf`/`sinf` fail with "undefined reference" until
  `app.set_app_config('USER_LINK_LIBRARIES', 'm')` (adds `-lm`); rebuild after setting it.
- `USER_COMPILE_OPTIMIZATION_LEVEL` — `-O0` by default (`-O0`/`-O1`/`-O2`/`-O3`/`-Os`).
- `USER_INCLUDE_DIRECTORIES`
- `USER_CMAKE_CXX_STANDARD` — on 2026.2 standalone apps `set_app_config` can return `True` while
  `get_app_config` raises "not a valid key" and the key never lands in `src/UserConfig.cmake`;
  read `UserConfig.cmake` after setting it to confirm.

## Sysroot (Linux)

A Linux app cross-compiles against a sysroot. **Use a full PetaLinux/Yocto sysroot**, e.g.
`$PLATFORM_REPO_PATHS/sw/versal/xilinx-versal/sysroots/cortexa72-cortexa53-amd-linux/`.
`set_sysroot` only checks that a top-level `/lib`, `/usr/lib` and `/usr/include` exist, so being
accepted does not make a sysroot usable.

The GCC toolchain sysroot bundled with the install
(`$XILINX_VITIS/gnu/aarch64/lin/aarch64-linux/cortexa72-cortexa53-amd-linux`) may have
only `usr/lib`: `set_sysroot` **rejects** it without a top-level `lib`
(`'... does not contain a /lib'`) and accepts it with one. Either way, if the user has no full
sysroot, say so — don't substitute the bundled one.

## Worked example (from `cli/examples/embedded/platform_uc1.py`)

```python
platform_xpfm = client.find_platform_in_repos(r'(^|/)platform_test(\.xpfm)?$')   # one str path; whole name
app = client.create_app_component(name='app1', platform=platform_xpfm, domain='linux_a53')
app.set_sysroot(sysroot_dir)
app.import_files(from_loc=src_dir, files=['helloworld.c'], dest_dir_in_cmp='src')
app.build()      # target defaults to hw for embedded apps
```

## Expected output

A compiled `.elf` under the component build tree, e.g.
`<workspace>/<app_name>/build/<app_name>.elf` (exact path varies by release;
the driver locates the largest `*.elf` under the component).
