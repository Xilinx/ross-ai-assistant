<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create Embedded Application

**Contents**

- [Running the code](#running-the-code)
- [Preconditions](#preconditions)
- [Workflow (create; build when prompted)](#workflow-create-build-when-prompted)
- [The recipe (create → optional sysroot/import; build when prompted)](#the-recipe-create--optional-sysrootimport-build-when-prompted)
- [Chaining](#chaining)
- [Reporting to the user (keep it brief)](#reporting-to-the-user-keep-it-brief)
- [Operating on an existing app — direct method calls](#operating-on-an-existing-app--direct-method-calls)
- [Notes](#notes)

This file ships **knowledge, not a program**: which calls to make, how the platform's domains decide
the app OS, how Linux sysroots work, and how to verify a real ELF was produced. The calls are Vitis Python
API calls. They run headless with `vitis -s` on Linux and Windows (the default, and the form of every recipe
below), or in the Vitis IDE.

## Running the code

Each recipe below is a **complete script**: setup, the calls, teardown. Save it to a file (for example
`create_app.py`; for the script-name rule, see [`headless.md`](headless.md)) and run it with
`<install>/bin/vitis -s create_app.py` (Windows: `<install>\bin\vitis.bat -s create_app.py`).

- `<install>`, workspace setup, logs, exit codes and paths inside scripts: [`headless.md`](headless.md).
- **Always `print(...)`** anything you need to read back. Keep prints concise and don't dump full build
  logs.
- Each run is a fresh process. Python variables don't persist between runs, so a later script fetches the
  component by name: `client.get_component(name=...)`.
- In the IDE, the same calls run without the setup and teardown lines; see *In the Vitis IDE* in
  [`SKILL.md`](../SKILL.md). Set the IDE call's timeout (`timeoutSeconds`) on `app.build()`: the default is
  short, a build can exceed it, and the build is then interrupted mid-compile and no `.elf` is produced.

## Preconditions

- A **BUILT** platform `.xpfm` (export `.buildstatus == SUCCESS`, compiled BSP present) —
  "created" is not enough; an app on a created-but-unbuilt platform links against absent
  artifacts. If the platform is **missing or only created-but-unbuilt**, **offer to build it
  (ask + approve) then continue** — do not dead-end (see *Chaining*). **Exception:** when the
  same request asks to create the platform and then the app, and asks for no build, create the
  app on the just-created platform without stopping, report both as created (not built), and
  offer the build afterwards.
- **Platform in another workspace?** A platform created in the *current* workspace resolves
  automatically; one from another workspace (or a shipped/custom location) must first be
  registered — `client.add_platform_repos('<platform workspace>/<plat>/export')` — then passed
  by its `.xpfm` path (or resolved via `client.find_platform_in_repos(r'(^|/)<plat>(\.xpfm)?$')`), or the
  create can't find it. Register the original `export/` dir; don't copy a built platform.

## Workflow (create; build when prompted)

```
- [ ] 1. Parse request -> name, platform, os, template, domain, sysroot, sources; note whether the user asked to BUILD
- [ ] 2. Resolve the platform (a BUILT .xpfm). If missing OR created-but-unbuilt, offer to build it
         (ask + approve; load the platform flow references/platform.md) — don't hand-author a platform — then continue.
         If the same request asked to create the platform and then the app (no build), create the app on it
         without stopping; offer the build afterwards.
- [ ] 2.4 Baremetal template (standalone/FreeRTOS)? Read the platform's `vitis-comp.json`
         `configuration.flow` BEFORE step 3; EMBEDDED_ACCEL is rejected on 2026.2 (see below).
- [ ] 2.5 If the template needs a BSP library (e.g. lwip_echo_server -> lwip220), check the domain's
         libs and offer to add it + rebuild the platform (ask + approve) BEFORE step 3 — see below.
- [ ] 3. CREATE the app (create_app_component). Report it (created, unbuilt). If `export/<plat>/hw/*.xsa` is
         missing, build the platform once first and report it built (see the incomplete-export gotcha).
- [ ] 4. BUILD only when asked: app.build() -> VERIFY rc 0 AND the ELF -> report.
```

**Create only unless asked to build.** On a "create"/"make" request, create the app and
**stop — do not build**. Run `app.build()` only when the user asks to build (a separate
follow-up) or asks to create *and* build in one go. When importing user sources, import them
**before** any build.

> **Downstream needs a BUILT `.elf`.** A created-but-unbuilt app has no `.elf`, so the boot image has
> nothing to package. Offer to build an unbuilt app (ask + approve) before using it — never silently.

**If the name already exists:** the workspace may be live (an open IDE holds it), **no `--clean`** — do not
delete a component from a running session. Pick a new `name`, build/extend the existing one
(`client.get_component(name=...)`), or ask the user to remove it (in the IDE, if one is open). Do not
overwrite.

### The platform's domains decide the app OS (not `os` alone)

An app lands on one of the **platform's domains**, so `os` only "takes" if the platform
actually **has** a domain for that OS. Asking for `os="standalone"` on a **Linux-only**
platform yields a **Linux** app (and needs a sysroot), because there is no standalone
domain. Detect this and **warn `OS MISMATCH` and stop — do not modify the platform.** Tell the
user the platform has no `<os>` domain and offer two fixes: (a) target a platform that already
has that domain, or (b) add one with `platform.add_domain(...)` and rebuild — **only on explicit
approval**, noting it permanently changes a possibly shared platform. **Never add a domain or
rebuild silently, and never report "success" on a mismatch.** Key sysroot handling off the
*resolved* OS, and pass `domain=` explicitly when the platform has **multiple** domains.

### Embedded Accel platforms reject baremetal templates (2026.2)

A platform built from any **extensible** XSA (a board's base-platform XSA such as
`<board>_base/hw/hw.xsa`, or a user's Vivado export written as an extensible platform; check
`"expandablePlatform"` in the XSA's `xsa.json`) has the **Embedded Accel** flow; on **2026.2** its
domains reject standalone/FreeRTOS app templates. **Read the resolved flow first** (the platform's
`vitis-comp.json` `configuration.flow`), and if it is Embedded Accel and the user wants a baremetal
app, **don't offer a platform build** — a baremetal app needs a plain embedded platform: the board
shortcut, the shipped fixed XSA, or, for custom hardware, a fixed XSA from the user's Vivado project
(`write_hw_platform -fixed`); see [`platform.md`](platform.md). (2026.1 accepts it.)

### Templates that need a BSP library (e.g. `lwip_echo_server`)

Some templates require a BSP library in the **platform domain** — e.g. `lwip_echo_server` /
`freertos_lwip_echo_server` need `lwip220`; FAT/SD tests need `xilffs`. The app will not link if the
domain lacks it. **Before creating such an app, check the domain's libraries**
(`platform.get_domain(d).get_libs()`); if the needed library is missing, **offer to add it and
rebuild the platform (ask + approve)** — see [`platform.md`](platform.md)
§ *Configure the domain (post-create)* — then create/build the app. Don't silently create an app
that won't link.

### Inputs

| Parameter | Required | Notes |
|-----------|----------|-------|
| `name` | Y | application component name |
| `platform` | Y | the platform's built **`.xpfm` path** (portable — resolves on 2026.1 & 2026.2); a bare workspace-component **name string** fails, and a `Platform` object works on **2026.2 only** — see the gotcha |
| `domain` | N (Y if multi-domain) | which platform domain the app targets |
| `os` | N (from domain) | standalone / linux / freertos — only "takes" if the platform has that domain |
| `template` | N (per-OS default — see *Picking the template*; always pass explicitly) | e.g. `hello_world`, `memory_tests`, `lwip_echo_server`, `linux_hello_world`, `empty_application` |
| `cpu` | N | domain/core selection |
| `sysroot` | N (Linux) | **full** PetaLinux/Yocto sysroot (top-level `/lib`) — see below |
| source import | N | `app.import_files(from_loc=.., files=[..], dest_dir_in_cmp="src")` |
| `app_config KEY=VALUE` | N | `app.set_app_config(key, values)` build settings (repeatable) |
| `target` | N (hw) | `hw` or `x86sim` |

See [`app/app_api.md`](app/app_api.md) for the full `create_app_component(...)`
signature, app methods, the template list, and build-setting keys.

### Picking the template

**Always pass `template=` explicitly** — the API's own default for an embedded app is
`empty_application` (no `main()`, won't link until sources are added), *not* `hello_world`.
Choose per the resolved domain OS:

| Domain OS | Default | Empty (user sources) | Typical others |
|-----------|---------|----------------------|----------------|
| standalone | `hello_world` | `empty_application` | `memory_tests`, `peripheral_tests`, `lwip_echo_server`, `dhrystone` |
| freertos | `freertos_hello_world` | `empty_application` | `freertos_lwip_echo_server`, … |
| linux | `linux_hello_world` | `linux_empty_application` | — |

1. If the user named a template (or picked one from the offered list), use it.
2. If the request mentions the user's own sources, use the **Empty** template and offer to
   import the files (`app.import_files(...)`).
3. Otherwise use the **Default** for the resolved domain OS and mark it `(default)` in the
   report alongside the main alternatives, so the user can switch cheaply.

## The recipe (create → optional sysroot/import; build when prompted)

Two scripts: create (the default) and build (only when asked). To create and build in one go, put the build
lines after the create lines in one script (with both scripts' imports), between the same setup and teardown.

`create_app.py`:

```python
import vitis, glob

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing workspace (headless.md)

# CREATE (default). Pass the platform's BUILT .xpfm PATH — the only form that resolves on both
# 2026.1 and 2026.2 (see the gotcha after this block). A bare workspace-name string is
# os.path.abspath()'d and fails; a Platform object works on 2026.2 only.
# vck190_linux_multi, hello_app and the domain are EXAMPLE values: use the user's platform, name and template.
# To continue from the platform.md example, change `plat`, the domain ("standalone_cortexa78_0") and template ("hello_world").
ws = client.get_workspace()
plat = "vck190_linux_multi"
xpfm = f"{ws}/{plat}/export/{plat}/{plat}.xpfm"

# The .xpfm is a stub even when the export is complete, so check the exported hardware instead.
# No hw/*.xsa = incomplete export: build the platform once first (see the second gotcha).
built = False
if not glob.glob(f"{ws}/{plat}/export/{plat}/hw/*.xsa"):
    built = True
    print("PLATFORM_EXPORT_INCOMPLETE, build rc", client.get_component(name=plat).build())
    if not glob.glob(f"{ws}/{plat}/export/{plat}/hw/*.xsa"):
        raise SystemExit("PLATFORM_EXPORT_STILL_INCOMPLETE: see the incomplete-export gotcha")
app = client.create_app_component(
    name="hello_app",
    platform=xpfm,
    domain="linux_psv_cortexa72",               # required only if the platform has >1 domain
    template="linux_hello_world")
print("APP_CREATED (unbuilt)", app, "PLATFORM_BUILT", built)

# LINUX ONLY: a FULL PetaLinux/Yocto sysroot; don't substitute the bundled toolchain sysroot.
# app.set_sysroot("/…/sysroots/cortexa72-cortexa53-amd-linux")

# OPTIONAL: user sources instead of the template's — import BEFORE building.
# app.import_files(from_loc="/src", files=["main.c"], dest_dir_in_cmp="src")

vitis.dispose()                              # for the server this script spawned
```

> **Gotcha — pass the platform as its built `.xpfm` PATH, not a bare name string.**
> `create_app_component()` runs a non-env-var platform string through `os.path.abspath()`, so a
> bare workspace-component name like `vck190_platform` becomes `<cwd>/vck190_platform` → *"Platform
> '...' does not exist in the repository."* (2026.1 and 2026.2).
> - **`.xpfm` path** (absolute or relative) → works on both. A `.xpfm` from another workspace also
>   needs `client.add_platform_repos('<its export dir>')` first.
> - **`Platform` object** (`client.get_component("<name>")`) → works on **2026.2 only**; on 2026.1
>   it fails with `'Platform' object has no attribute 'startswith'`.
>
> `client.list_components()` (a list of dicts with `name` and `location`, plus `type` on 2026.2) is the
> source of truth for what exists (`get_component()` can return a stale object after a delete).

> **Gotcha — a platform with an incomplete export can't be used, even with the right `.xpfm` path.**
> If `export/<plat>/hw/*.xsa` is missing (the `.xpfm` is a stub either way, so its presence proves
> nothing), `create_app_component()` fails with *"Platform '...xpfm' does not exist in the
> repository."* `add_platform_repos`, `find_platform_in_repos` and a rescan don't repair it. Check for
> the xsa before the create and, if it is missing, run `client.get_component(name="<plat>").build()`
> once (it regenerates `export/`), as the recipe does; if a create already failed this way, build once
> and retry the create once. If `export/<plat>/hw/*.xsa` is **still missing after that build** (judge by
> the files, not the build's status) there is nothing to rebuild from: if this run created the platform,
> delete it (`client.delete_component(name="<plat>")`), re-create it once with the same arguments, then
> create the app. A platform that already existed is never deleted: report the failure and ask the
> user. If the re-create still fails, report the failure. Say in the report what was done to complete
> the export, even if no build was requested: "platform built to complete its export" after the build,
> or "platform re-created to complete its export" after a delete and re-create (it is also built if the
> build ran).

`build_app.py` — only when the user asks to build:

```python
import vitis, os, glob

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # the workspace that holds the app

# BUILD — target defaults to hw for embedded apps.
app = client.get_component(name="hello_app")
rc = app.build()      # int: 0 = ok, 1 = failed; a compile error does NOT raise (a bad `target` raises ValueError)

# VERIFY: locate the largest *.elf under the component build tree.
build_dir = os.path.join(client.get_workspace(), "hello_app", "build")
elfs = glob.glob(os.path.join(build_dir, "**", "*.elf"), recursive=True)
elf = max(elfs, key=os.path.getsize) if elfs else None
print("BUILD_RC", rc, "ELF", elf, "EXISTS", bool(elf) and os.path.isfile(elf))

vitis.dispose()
```

**Trust the evidence, not the absence of an error:** the build succeeded only if `rc` is 0
**and** an `.elf` was produced; a stale `.elf` from an earlier build survives a failed one.
`app.build()` itself writes `build/.buildstatus` (`hw=SUCCESS`); after a failed build 2026.1 writes
`hw=ERROR` but 2026.2 leaves the previous `hw=SUCCESS`, so do not use that file as the verdict. On an
unbuilt platform `app.build()` prints "does not have valid artifacts" and returns 1. Standalone apps
build via `empyro build_app`; Linux apps via the bundled cmake (`tps/lnx64/cmake-4.0.1`).

### Sysroot (Linux)

A Linux app cross-compiles against a sysroot. Use a **full PetaLinux/Yocto sysroot** (e.g.
`$PLATFORM_REPO_PATHS/sw/.../sysroots/cortexa72-cortexa53-amd-linux/`). `set_sysroot` only
checks that `/lib`, `/usr/lib` and `/usr/include` exist, so being accepted does not make a
sysroot usable. The GCC toolchain sysroot bundled with the install may have only `usr/lib`;
`set_sysroot` rejects it without a top-level `lib` (`'... does not contain a /lib'`) and accepts
it with one. If the user has no full sysroot, say so — don't substitute the bundled one.

## Chaining

Contract with the other steps: [`chaining.md`](chaining.md). Needs a **BUILT `.xpfm`** (if missing or
created-but-unbuilt, offer to build it — ask + approve — rather than improvising a platform).
Produces `<workspace>/<app>/build/<app>.elf` **only after a build**; a created-only app has no `.elf`
yet. The boot-image step takes the `.elf` **path**, not the live `app`; build (or offer to build)
before packaging.

## Reporting to the user (keep it brief)

One-line status + a compact table; report the **actual state**. No narration, no log echoes.

```
✅ App <name> created (not built)        # after CREATE only
✅ App <name> built successfully         # after BUILD

| Property | Value |
|----------|-------|
| Name | <name> |
| Platform | <platform> |
| OS | <os> |
| Domain | <domain> |
| Template | <template> |
| ELF | <path — only after a successful build> |
| Build status | Not built  /  SUCCESS ✅ |
```

Follow-up: after create, "Build it now?"; after build, "Package a boot image next?". On build
failure: one line + the rc and where the log is (`<workspace>/<name>/build/build.log`).

## Operating on an existing app — direct method calls

Inside a script, between setup and teardown, fetch with `client.get_component(name=...)` (in the IDE, a
variable from an earlier call works too), then:

| Task | Call |
|------|------|
| Build it | `app.build()` (check rc and the `.elf`) |
| Set the Linux sysroot | `app.set_sysroot("<full sysroot>")` |
| Import sources | `app.import_files(from_loc=.., files=[..], dest_dir_in_cmp="src")` |
| Build setting | `app.set_app_config("USER_COMPILE_...", "<value>")` |

## Notes

- **Session code belongs to the script.** A headless script carries `create_client`, `set_workspace` and
  `dispose()` (see [`headless.md`](headless.md)). In the IDE the session is provided, so none of that is
  written. A script takes no CLI flags and returns no result JSON: print what you need.
- **Reproducibility is automatic.** The server journals every mutating call
  (`workspace_journal.py`), however the calls are run.
