<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create Embedded Platform

**Contents**

- [Running the code](#running-the-code)
- [Workflow](#workflow)
- [The recipe (create; build when prompted)](#the-recipe-create-build-when-prompted)
- [Reporting to the user (keep it brief)](#reporting-to-the-user-keep-it-brief)
- [Operating on an existing platform — direct method calls](#operating-on-an-existing-platform--direct-method-calls)
- [Chaining](#chaining)
- [References](#references)
- [Notes](#notes)

This file ships **knowledge, not a program**: which calls to make, how to pick the CPU, and how to know
the build actually succeeded. The calls are Vitis Python API calls. They run headless with `vitis -s` on
Linux and Windows (the default, and the form of every recipe below), or in the Vitis IDE.

## Running the code

Each recipe below is a **complete script**: setup, the calls, teardown. Save it to a file (for example
`create_platform.py`; for the script-name rule, see [`headless.md`](headless.md)) and run it with
`<install>/bin/vitis -s create_platform.py` (Windows: `<install>\bin\vitis.bat -s create_platform.py`).

- `<install>`, workspace setup, logs, exit codes and paths inside scripts: [`headless.md`](headless.md).
- **Print what you need to read back** (the build rc, whether the `.xpfm` exists). Keep prints concise and
  don't dump full build logs: read a status or `.xpfm` check instead.
- Each run is a fresh process. Python variables don't persist between runs, so a later script fetches the
  component by name: `client.get_component(name=...)`.
- In the IDE, the same calls run without the setup and teardown lines; see *In the Vitis IDE* in
  [`SKILL.md`](../SKILL.md). Set the IDE call's timeout (`timeoutSeconds`) on `platform.build()`: the default
  is far too short for a platform build, and the build is interrupted mid-way and leaves an unbuilt `.xpfm`.

## Workflow

```
- [ ] 1. Parse request -> name, hw_design, os, cpu, domain(s), boot/DTB/DFX options; note whether the user asked to BUILD
- [ ] 2. RESOLVE cpu: catalog first (platform/board_catalog.md); else query live
- [ ] 3. CREATE (default): create_platform_component(...) -> report it (created, unbuilt)
- [ ] 4. BUILD only when asked: platform.build() -> VERIFY (rc == 0 AND build-status reports success) -> report
```

**Create only unless asked to build.** On a "create"/"make" request, create the component and
**stop — do not build**. Run `platform.build()` only when the user asks to build (a separate
follow-up) or asks to create *and* build in one go. Never create a **domain-less** platform —
always pass a resolved `cpu` + `domain_name`.

**If the name already exists:** the workspace may be live (an open IDE holds it) and there is **no
`--clean`** — do not try to delete a component out from under a running session. If
`create_platform_component` raises `ALREADY_EXISTS` (or a component dir with that name is present), either
**pick a new `name`**, or build/extend the existing one instead (`client.get_component(name=...)` →
`.build()` / `.add_domain(...)`), or ask the user to remove it (in the IDE, if one is open). Do not
overwrite.

### Inputs

| Parameter | Required | Notes |
|-----------|----------|-------|
| `name` | Y | platform component name |
| `hw_design` | Y | board shortcut (e.g. `vek385_revb`) or path to `.xsa`. Shortcuts are the `.xsa` names in `$XILINX_VITIS/data/embeddedsw/lib/fixed_hwplatforms/`; if one is rejected (`Invalid XSA path`), list that folder and use a name from it. `vek385` and `vek385_revb` are the same VEK385 board: use the one the install ships (`vek385` on 2025.2/2026.1, `vek385_revb` on 2026.2+) without asking |
| `os` | Y | `standalone` / `linux` / `freertos`. With neither `os` nor `cpu`, only the boot domain is created (ZynqMP: `zynqmp_fsbl`); with `cpu` but no `os`/`domain_name`, a standalone domain named `''` is created — always pass `os`, `cpu` and `domain_name` |
| `cpu` | N, but always pass it | **exact** core name (e.g. `cortexa78_0`, `psu_cortexa53_0`) |
| `domain_name` | N — always pass it | omitted together with `os`, the name is `''` |
| `generate_dtb` | N (linux→True) | device tree; required for Linux |
| `is_pmufw_req` | ZynqMP: pass `True` | builds the PMU firmware from source (`zynqmp_pmufw` boot domain). The default `False` creates no PMUFW, and only a generic prebuilt `sw/qemu/pmufw.elf` exists |
| `no_boot_bsp`, `fsbl_target`, `pmufw_Elf` | N | boot components (ZynqMP/Zynq) |
| `template`, `desc`, `architecture`, `compiler` | N | forwarded to the API |
| `advanced_options` (DTS), `emu_design`, `rp_info_args` (DFX) | N | see `platform/platform_api.md` |
| extra domains | N | `platform.add_domain(cpu=.., os=.., name=..)` after create |

**Ask — never guess — a missing board or name.** `name` and `hw_design` are required; if the
request gives no board shortcut or `.xsa` (or no name), ask for it and list the board shortcuts
from [`platform/board_catalog.md`](platform/board_catalog.md) (a custom `.xsa` path also works).
Do not default a board or XSA.

**Extensible XSA vs baremetal (2026.2).** A platform built from an extensible XSA (`xsa.json` inside
the `.xsa` has `"expandablePlatform": "true"`: a board's *base-platform* XSA such as
`<board>_base/hw/hw.xsa`, or a user's export from a Vivado project set up as an extensible platform)
resolves to the Embedded Accel flow, which on 2026.2 rejects standalone/FreeRTOS app templates. The
platform build succeeds without a warning; the app create fails. For baremetal apps, use the board
shortcut or the shipped fixed XSA
(`$XILINX_VITIS/data/embeddedsw/lib/fixed_hwplatforms/<board>.xsa`), both of which give the plain
embedded flow. For custom hardware, ask the user for a fixed XSA exported from the same Vivado
project (`write_hw_platform -fixed`); the extensible XSA stays the input for `v++`.

See [`platform/platform_api.md`](platform/platform_api.md) for the full
`create_platform_component(...)` signature, defaults, and every platform/domain method.

### Picking the CPU (catalog first, live fallback)

- **Board shortcut** → look up `cpu`/`os` in [`platform/board_catalog.md`](platform/board_catalog.md)
  and pass it verbatim — instant, no live query (e.g. vek385_revb standalone → `cortexa78_0`, linux
  → `cortexa78`; zcu102 → `psu_cortexa53_0`; vck190/vek280 → `psv_cortexa72_0`).
- **Custom `.xsa`** or a board not in the catalog → query live (a fragment: put it between setup and
  teardown of a script like the ones in *The recipe*):

```python
procs = client.get_processor_os_list(xsa="/path/to/design.xsa")   # xsa= needs a path to an existing .xsa file
print(procs)   # each OS with its processors; pick an app core: indexed (e.g. *_0) for standalone/freertos, cluster for linux
# 2026.2 returns an object: procs.os_processors[i].os / .cpuInstance. Later releases return a list of
# {'os': ..., 'processors': [...]} dicts, so print it rather than assume one shape.
```

- Always pass the user's explicit core **verbatim** if given (bare `cortexa78_N` on Versal Gen2,
  `psv_cortexa72_N` Gen1, `psu_…` ZynqMP — no invented prefixes like `psx_…`).

## The recipe (create; build when prompted)

Two scripts: create (the default) and build (only when asked). To create and build in one go, put the build
lines after the create lines in one script (with both scripts' imports), between the same setup and teardown.

`create_platform.py`:

```python
import vitis

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing workspace (headless.md)

# CREATE (default) — vek385_revb baremetal on cortexa78_0 (the 2026.2 name; 2025.2/2026.1 ship it as vek385).
# These are EXAMPLE values: use the board, cpu and name from the user's request.
platform = client.create_platform_component(
    name="vek385_plat", hw_design="vek385_revb", os="standalone",
    cpu="cortexa78_0", domain_name="standalone_cortexa78_0")
platform.report()              # created (unbuilt): prints name, location, XSA path, description, domain names

vitis.dispose()                # for the server this script spawned
```

`build_platform.py` — only when the user asks to build (a separate follow-up):

```python
import vitis, os

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # the workspace that holds the platform

# BUILD — can take many minutes (in the IDE, set a long timeoutSeconds).
platform = client.get_component(name="vek385_plat")
rc = platform.build()                    # int: 0 = ok, 1 = failed
status_file = os.path.join(client.get_workspace(), "vek385_plat", "export", ".buildstatus")
marker = open(status_file).read() if os.path.isfile(status_file) else ""   # holds export=SUCCESS after a real build
print("BUILD_RC", rc, "BUILD_SUCCESS", rc == 0 and "export=SUCCESS" in marker)

vitis.dispose()
```

**Trust the evidence, not the absence of an error:** `build()` returns an int and does not raise
on failure, and a **stub `.xpfm` already exists from create's quick build** — so success is
`rc == 0` **and** the build-status marker reporting success (`<workspace>/<name>/export/.buildstatus`
contains `export=SUCCESS`; it is in `export/`, not in `export/<name>/`), **not** `.xpfm` existence.
`platform.get_last_build_result()` reads the same marker, but exists only on 2026.2. `platform.report()` only
prints the name, location, XSA path, description and domain names (it returns `None`; use
`platform.list_domains()` for OS/processor) — it prints even for an unbuilt or failed-rebuild
platform, so it confirms *what* the platform is, **not** that it built. See [`platform/platform_api.md`](platform/platform_api.md) for the workspace layout.

## Reporting to the user (keep it brief)

One-line status + a compact property table; report the **actual state**. Do **not** narrate the
tool steps or echo build logs. Fill the table from the request, `platform.report()` and `platform.list_domains()`:

```
✅ Platform <name> created (not built)        # after CREATE only
✅ Platform <name> built successfully         # after BUILD

| Property | Value |
|----------|-------|
| Name | <name> |
| Board / Family | <hw_design> / <family> |
| OS | <os> |
| CPU | <cpu> |
| Domain | <domain> |
| Boot | <e.g. ZynqMP FSBL BSP, or Versal PLM> |
| Build status | Not built  /  SUCCESS ✅ |
| .xpfm | <path — present after create; a real build = build-status SUCCESS> |
```

Follow-up: after create, "Build it now?"; after build, offer the app step with the template
choice inline — e.g. "Create an app on it next? Options: `hello_world` (default) ·
`empty_application` (your own sources) · other template (`memory_tests`, `peripheral_tests`,
`lwip_echo_server`, …)" — using the per-OS defaults in [`app.md`](app.md) §*Picking the
template*. On build failure: one line with the rc and that the `.xpfm` is missing, and point at
`<workspace>/<name>/logs`.

## Operating on an existing platform — direct method calls

These are plain method calls on a component you fetch with `client.get_component(name=...)`, inside a
script between setup and teardown (in the IDE, a variable from an earlier call works too). Apply modify
ops **first**, then `build()` last so a single sequence composes (e.g. delete a domain and rebuild):

| Task | Call |
|------|------|
| Build it | `platform.build()` |
| Add a domain | `platform.add_domain(cpu=.., os=.., name=.., display_name=..)` |
| Delete a domain | `platform.delete_domain("<name>")` |
| Generate boot BSP | `platform.generate_boot_bsp(target_processor="<fsbl>")` (ZynqMP/Zynq only) |
| Remove boot BSP | `platform.remove_boot_bsp()` (ZynqMP/Zynq only) |
| Set custom FSBL / PMUFW | `platform.set_fsbl_elf(<path>)` / `platform.set_pmufw_elf(<path>)` |
| Retarget FSBL | `platform.retarget_fsbl(target_processor=.., domain_name=..)` |
| Add / remove a BSP library | `platform.get_domain(d).set_lib("xilffs")` / `.remove_lib("xilffs")` (then `build()`) |
| Change an OS / proc setting | `platform.get_domain(d).set_config("os", "<param>", "<value>")` (discover via `list_params`) |
| Custom Linux DTB | `platform.get_domain(d).set_dtb("<dtb>")` / `.recompile_dtb()` (Linux) |

**Boot-BSP is device-specific:** Versal (`psv_/psx_`, `cortexa78`) has **no** boot BSP (boots via
PLM) — `generate/remove_boot_bsp` error. ZynqMP/Zynq (`psu_`/`ps7_`) create the FSBL by default; ZynqMP creates
the PMUFW only with `is_pmufw_req=True` (see the Inputs table).

### Configure the domain (post-create): libraries, OS/proc settings, DTB

Libraries, OS/processor settings and the DTB are **post-create** operations on the domain object,
applied **before `platform.build()`** (they take effect when the BSP is generated). Method list and
return shapes: [`platform/platform_api.md`](platform/platform_api.md) (§ *Domain object methods*).
The fragment below goes inside a script like the ones above (between setup and teardown, after `platform` is
created or fetched):

```python
dom = platform.get_domain("standalone_cortexa78_0")   # the domain from the recipe; use your own name
# 1) DISCOVER, then apply — never assume names
print([l["name"] for l in dom.get_applicable_libs()])     # libraries you may add
dom.set_lib("xilffs"); dom.set_lib("lwip220")             # add BSP libraries
# 2) set an OS param by its FULL name (resolve via list_params; do NOT guess "stdout")
stdout_p = next(p["parameter_name"] for p in dom.list_params("os") if "stdout" in p["parameter_name"])
# the value must be one of possible_options (a full instance name; a bare "psv_sbsauart_N" is rejected)
opts = dom.get_config("os", stdout_p)["possible_options"]
dom.set_config("os", stdout_p, next(o for o in opts if "sbsauart" in o))   # route stdout to a UART the XSA offers
# 3) read back for the report (get_config returns a dict; read ["value"])
print("libs:", [l["name"] for l in dom.get_libs()], "| stdout:", dom.get_config("os", stdout_p)["value"])
# Linux DTB — these are ALTERNATIVES, not sequential:
#   * supply a prebuilt DTB:  dom.set_dtb("/path/system.dtb")
#   * OR rebuild from DTS:     dom.recompile_dtb()   # only after editing the device-tree sources
#   Do NOT call recompile_dtb() right after set_dtb — it regenerates the tree and overwrites the
#   DTB you just supplied.
# (No build here — rebuilding is a separate, explicitly-requested step; see below.)
```

**Validate names first.** Add only libraries returned by `get_applicable_libs()`, and set only
params/values from `list_params(...)` (respect `possible_options` and `permission`) — invalid names
raise.

**Rebuild is a separate, explicitly-requested step** (create-only default): the changes take effect at the
next `platform.build()`, and apps and the boot image built against the platform must be rebuilt after it.
An app template that needs a library the domain lacks (e.g. `lwip_echo_server`): see
[`app.md`](app.md) § *Templates that need a BSP library*.

## Chaining

Contract with the other steps: [`chaining.md`](chaining.md). Produces a `.xpfm` at
`<workspace>/<name>/export/<name>/<name>.xpfm` — built only if the user asked to build; otherwise
created-but-unbuilt. The app step needs a **built** platform (export `.buildstatus == SUCCESS`) and takes
its `.xpfm` path.

## References

- [`platform/platform_api.md`](platform/platform_api.md) — authoritative
  `create_platform_component(...)` signature, platform/domain methods, client helpers, worked
  examples, device-family cheat-sheet, and the built workspace layout (`.xpfm`).
- [`platform/board_catalog.md`](platform/board_catalog.md) — per-board CPU/OS catalog for
  the built-in board shortcuts, so you can pick `cpu`/`os` without a live query.

## Notes

- **Session code belongs to the script.** A headless script carries `create_client`, `set_workspace` and
  `dispose()` (see [`headless.md`](headless.md)). In the IDE the session is provided, so none of that is
  written. A script takes no CLI flags and returns no result JSON: print what you need.
- **Reproducibility is automatic.** The server journals every mutating API call
  (`workspace_journal.py`), however the calls are run — no need to emit an audit line.
