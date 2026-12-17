<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create System Project

Contents:

- [Preconditions](#preconditions)
- [Long builds: full hw runs detached](#long-builds-full-hw-runs-detached)
- [Pick the design path FIRST — full-system template one-shot vs hand-compose](#pick-the-design-path-first--full-system-template-one-shot-vs-hand-compose)
- [Workflow (create/compose; build+package when prompted)](#workflow-createcompose-buildpackage-when-prompted)
- [Custom / user-built platforms (not in the vck190 table)](#custom--user-built-platforms-not-in-the-vck190-table)
- [The recipe (compose; build+package when prompted)](#the-recipe-compose-buildpackage-when-prompted)
- [Chaining](#chaining)
- [Reporting to the user (keep it brief)](#reporting-to-the-user-keep-it-brief)

This is the **package step**: it assembles binary **containers**
(AIE + HLS kernels) plus an optional **PS/host app** against an extensible platform and runs
the Vitis **package** step to emit a **deployable image**. The `v++ --link` into a fixed XSA
is the integration step (`references/integration.md`); standalone bootgen is a separate boot-image step.

The scripts below run headless with `vitis -s` (the default). The script frame, the optional IDE mode and
the platform-resolution rule are in [`../SKILL.md`](../SKILL.md); running a script, workspaces, logs and
exit codes are in [`headless.md`](headless.md). A full `hw` image build is long: see *Long builds* below.

## Preconditions

- An **extensible platform** (or hardware `.xsa`) — a shipped base platform from
  `$XILINX_VITIS/base_platforms`. Resolve live via `client.add_platform_repos(...)` then an
  **anchored, exact-name** match (see
  [Resolve the platform by exact name](../SKILL.md#resolve-the-platform-by-exact-name-never-a-bare-substring) in `SKILL.md`).
- The **components to package** (referenced by name, must already exist): AIE
  component(s) (built beforehand), HLS `.xo` (built by the HLS component) or the linked `.xsa` (from the integration step),
  and/or a host app. A shipped template (e.g. `installed_examples/vadd`, passed as the `template=` argument) brings its own components.
- To build/package a **Linux host**: a sysroot (see
  [Linux package inputs](system/packaging.md#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image)).

## Long builds: full `hw` runs detached

A full **`hw`** build is Vivado implementation + package (**tens of minutes → hours**). A shell tool's time
limit can kill it, so:

- **`hw_emu`** (default) → runs after the compose as the next script (`build_system.py`), which re-fetches the
  project by name; add the build lines to the compose script only when the user asks to build and package in
  one go.
- **`hw`** (deployable `BOOT.BIN` + xclbin) → run it as its own `vitis -s` script, started detached with its
  output in a log, then poll the log and check for the image (see
  [`headless.md`](headless.md#long-builds-full-hw-runs-detached)). Compose in an earlier script and re-fetch
  the project by name.

## Pick the design path FIRST — full-system template one-shot vs hand-compose

Before composing containers by hand, decide — getting this wrong makes you hand-build a stack a
single call already produces:

- **Full AIE(-ML) + PL + PS system design → PREFER the template one-shot.** If the user asks for a
  **complete system design** (AIE/AIE-ML + PL kernels + PS/host together) and a shipped `ACCL_APP`
  template matches (`installed_examples/aie_system_examples/aie_sys_design`, `aie-ml_sys_design`, `installed_examples/vadd`, …), do **not** hand-compose:
  use its
  **`client.create_system_and_integration_project(name, platform=xpfm, template=tmpl,
  [embedded_component_paths={'sysroot': ...},] packaging_mode=...)`** one-shot (`packaging_mode`: see the Inputs table; sysroot only when building/packaging). It creates the AIE + HLS + host components **and** the
  integration + per-target system projects in a single call, correctly wired. **Discover templates
  first:** `client.get_templates(type="ACCL_APP", platforms=[xpfm])` returns the valid template ids for
  the platform; pass the id it returns as `template=` — a short name such as `vadd` passed as `template=` fails with NOT_FOUND. Pick by board:
  `aie_sys_design` is vck190 only; `aie-ml_sys_design` is vek280 / vek385 (vek386 is listed on 2026.2 only).
- **Hand-compose (the recipe below) only when** you are packaging an **already-produced**
  component/kernel set (e.g. a built HLS component's `.xo`, or a linked `.xsa` from the integration step), or a
  custom mix no template covers.

> **Red flag — STOP:** about to `create_sys_project` + `add_container` + `add_component` for each
> piece of a standard AIE-ML + PL + PS design **without** first running
> `client.get_templates(type="ACCL_APP", platforms=[xpfm])` to check for a one-shot template. Check it first.

## Workflow (create/compose; build+package when prompted)

```
- [ ] 1. Parse request -> name, platform, containers[{name,components}], ps_app, build_target, packaging flow (EDF vs PetaLinux); note whether the user asked to BUILD. Map *PetaLinux flow* / *package with PetaLinux* -> packaging_mode='PetaLinux' (never rely on the API default when the user said PetaLinux).
- [ ] 1a. If the request is a full AIE(-ML)+PL+PS system design: get_templates(type="ACCL_APP", platforms=[xpfm]) and PREFER the create_system_and_integration_project one-shot (see "Pick the design path FIRST")
- [ ] 2. Ensure components exist + BUILT — if missing, produce them first through references/integration.md (which creates a missing AIE component from the shipped `simple` example, `client.create_aie_component(name="aie_test", platform=xpfm, template="installed_aie_examples/simple")`), approval-gated; if created-but-unbuilt, offer to build it (ask + approve); don't improvise
- [ ] 3. CREATE + compose: create_sys_project(..., packaging_mode=...) [or the template one-shot; `packaging_mode` per the Inputs table] -> add_container -> add_component -> import_files + add_cfg_files. Report it (composed, unbuilt).
- [ ] 3b. VERIFY packaging mode: echo packagingMode from vitis-sys.json; if the user asked PetaLinux and JSON is EDF, STOP and recreate the project with packaging_mode='PetaLinux' (`clone_sys_project` cannot set it). Then, for PetaLinux: if the project platform is an .xpfm, grep <project>/package/CMakeLists.txt for --package.generate_sdcard — if missing, STOP; if the platform is a fixed .xsa, the generated package step does not add generate_sdcard — add the boot files and generate_sdcard=true per "Fixed-XSA platform" (see system/packaging.md).
- [ ] 3c. If the platform is a fixed .xsa linked from an AIE design and the project has no AIE component, add a top-level input_files=<libadf.a> (or the .vss) to package/package.cfg before building, or v++ -p fails with 82-3880; and, when the host starts the graph (xrt::graph run), add defer_aie_run=true under [package] (see "Fixed-XSA platform from an AIE design" in system/packaging.md).
- [ ] 4. BUILD + PACKAGE only when asked (target hw_emu; hw as a detached run, see [headless.md, Long builds](headless.md#long-builds-full-hw-runs-detached)) -> VERIFY the package artifact -> report.
- [ ] 5. Hand off to the on-board debug/flash flow for hw.
```

**Create/compose only unless asked to build.** On a "create"/"compose" request, compose the
project and **stop — do not build/package**. When the user asks to build (a separate follow-up)
or to create *and* build in one go, run the full component+link build with
`proj.build(target="hw_emu", build_comps=True, build_package=False)` — the emulation package
(`launch_hw_emu.sh` + emu `.xclbin`) comes out of that build. **Do not pass `build_package=True`**
(`hw` or `hw_emu`) on a project that has not been linked. In an EDF project it builds only the package step
and fails with v++ 60-1258 / 60-587 / 60-702 (*"No valid platform … hw_link/<n>.xsa"*). In a PetaLinux project it
runs the link target first, which fails with *"No rule to make target …/<n>.xo"* when the kernels are not built.
On 2026.1 with `build_comps=True` and no sysroot set, the first failure is *"Sysroot is required to build the
application"*. Run the component + link build first, confirm `build/<target>/hw_link/<container>.xsa` exists,
then package.

**`nk=` lines live in the scaffolded link cfg.** Adding a component to a container writes its `nk=` line into
`hw_link/<container>-link.cfg`; a `system.cfg` registered with `add_cfg_files` carries only the `[connectivity]`
`stream_connect=` and `sp=` lines. A repeated `nk=` fails the link with v++ 60-696 (*"Compute Unit with name
'<cu>' already exists"*) and `proj.build` returns 1.

**Pick one link path per kernel set.** Either link in an integration project
([`integration.md`](integration.md)) and package its fixed `.xsa` in a system project (package only), or add
the kernels to a system project on the `.xpfm`, whose build runs its own link. Don't do both for the same kernels,
and run one `hw` link at a time.

> **Downstream needs the PACKAGE.** A composed-but-unbuilt project has no image; the on-board
> debug/flash flow consumes the package, so build/package before deploying (or offer to build first).

**If the name already exists:** work in the existing workspace, **no `--clean`** — do not delete an existing
project. Pick a new `name`, rebuild the existing one
(`client.get_sys_project(name=...)` → `.build(...)`), or ask the user whether to remove it.

> **Building/packaging a Linux host needs a sysroot — ASK the user for it at build/package time**, not at create
> (create succeeds without one). What to ask for, how to validate it and what happens without it: [Linux package inputs](system/packaging.md#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image).

### Inputs

| Parameter | Required | Notes |
|-----------|----------|-------|
| `name` | Y | project name |
| `platform` | Y | full extensible `.xpfm` path (a bare name is stored as a relative path and the build fails with "No platform found") |
| `containers` | Y | binary containers + assigned AIE/HLS component names |
| `ps_app` | N | PS/host application component name |
| `build_target` | N (`hw_emu`) | `hw_emu` in the script; `hw` runs detached (*Long builds* above) |
| `packaging_mode` | Y (implicit) | `'EDF'` or `'PetaLinux'` on `create_sys_project`, and on `create_system_and_integration_project` for 2026.2+ only: on 2026.1 omit it there, the one-shot always gives PetaLinux, so for an EDF platform hand-compose with `create_sys_project(..., packaging_mode='EDF')`. **Must match the platform's packaging flow** — see [`system/packaging.md`](system/packaging.md). User phrases: *"EDF flow"*, *"Yocto/EDF packaging"*, *"PetaLinux flow"*, *"package with PetaLinux"*. If unstated, infer from the resolved `.xpfm` (the flow table in `SKILL.md` + custom-platform rules in `packaging.md`); **echo `packagingMode` from `vitis-sys.json` after compose** so a wrong default is visible. |
| sysroot | N (needed to build/package a Linux host) | `embedded_component_paths={'sysroot': ...}`; see [Linux package inputs](system/packaging.md#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image) |
| BMA metadata (`.bma`) | N | **Not** an `embedded_component_paths` key — pass via `package/package.cfg` (`bma=…` under `[package]`) when needed; see [`system/packaging.md`](system/packaging.md). |

See [`system/system_project_api.md`](system/system_project_api.md)
(full `create_sys_project` signature, compose/build/package methods, `add_precompiled_kernel`,
targets, output artifacts) and
[`system/packaging.md`](system/packaging.md)
(hw_emu vs hw split, Linux package inputs).

## Custom / user-built platforms (not in the vck190 table)

The flow table is in [`SKILL.md`](../SKILL.md#resolve-the-platform-by-exact-name-never-a-bare-substring).
A custom extensible `.xpfm` (e.g. an `*_e2e` platform exported from the embedded platform flow) is
not in it, so its flow can't be looked up there; ask the user if they haven't said, and see
[`system/packaging.md`](system/packaging.md) for the `packaging_mode` steps. One rule that is
specific to shipped platforms:

- A shipped **PetaLinux** base platform (a `xilinx_*_base_*` name, not the EDF `vck190_base`) → `packaging_mode='PetaLinux'`.

## The recipe (compose; build+package when prompted)

Two scripts: compose (the default) and build (only when asked). To compose and build in one go, put the build
lines after the compose lines in one script, between the same setup and teardown.

`create_system.py`:

```python
import os
import vitis

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing workspace (headless.md)

# RESOLVE the extensible platform by its EXACT name (see "Resolve the platform by exact name" in SKILL.md).
# find_platform_in_repos(name) is a REGEX with firstMatch=True, so a bare substring
# ("vck190_base" / "xilinx_vck190_base_202") silently grabs a sibling on a DIFFERENT flow.
client.add_platform_repos("/path/to/base_platforms")
plat = "vck190_base"                                   # the platform the user named, verbatim
repo = os.path.realpath("/path/to/base_platforms")     # the repo the user named
try:
    found = client.find_platforms_in_repos(rf"(^|/){plat}(\.xpfm)?$")
except Exception as e:                                 # zero matches raises "No platforms found matching ..."
    raise SystemExit(f"Platform '{plat}' not found: {e}")
hits = sorted({os.path.realpath(h) for h in found if os.path.realpath(h).startswith(repo + os.sep)})
if len(hits) != 1:                                     # not exactly 1 after realpath dedupe + repo filter -> STOP, list, ask
    raise SystemExit(f"Platform '{plat}' not uniquely resolved: {hits}")
xpfm = hits[0]
print("PLATFORM", xpfm)                                # echo so a wrong pick is visible

# CREATE + compose (default). Components (aie_test/mm2s/s2mm/host_app) must already exist in the workspace.
# packaging_mode MUST match the resolved platform flow (see "Resolve..." in SKILL.md + custom-platform rules).
# Linux hw sysroot: see system/packaging.md "Linux package inputs" (2026.1 differs).
pack_mode = "EDF"                                      # or "PetaLinux" — from the prompt / platform table / ask
proj = client.create_sys_project(
    name="vadd_system", platform=xpfm, packaging_mode=pack_mode,
    template=client.get_template(type="ACCL_APP", name="empty_accelerated_application", platforms=[xpfm]))
# add_container FIRST, then add_component(..., container_name=[...]): an AIE component added without a
# container leaves the container's libadf path empty and cannot be reassigned later (ALREADY_EXISTS) — recreate the project.
proj.add_container(name="binary_container_1")
proj.add_component(name="aie_test", container_name=["binary_container_1"])
proj.add_component(name="mm2s", container_name=["binary_container_1"])
proj.add_component(name="s2mm", container_name=["binary_container_1"])
proj.add_component(name="host_app")                       # PS/host app (no container); needs a sysroot to build. Omit if the system has no host app
# add_cfg_files only registers a name: a missing file is not reported here and fails the build
# ("No rule to make target ... system.cfg"). Put the file in the project first.
# This system.cfg carries only [connectivity] stream_connect= and sp= lines (no nk=; see the nk= rule above).
# integration.md differs: there you append to the scaffold.
# sp= memory tags must be "Bus SP Tag" values from `platforminfo -p <platform.xpfm>` (an unlisted tag, such as an
# assumed DDR, fails the link with CFGEN 83-2287); see integration/connectivity-cfg.md "Memory mapping".
proj.import_files(from_loc="/…/dir_with_system_cfg", files=["system.cfg"])
proj.add_cfg_files(name="binary_container_1", cfg_files=["system.cfg"])
print("SYS_COMPOSED (unbuilt)", proj)

# VERIFY the packaging mode resolved as intended (a wrong EDF/PetaLinux default is otherwise silent).
import json
with open(os.path.join(client.get_workspace(), "vadd_system", "vitis-sys.json")) as f:
    print("PACKAGING_MODE", json.load(f).get("packagingMode"))

# INGEST a precompiled .xo (built by an HLS component), if handing off by path:
# proj.add_precompiled_kernel(xo_file_path="/…/vadd_int_v1_vadd/vadd/vadd.xo", containers=["binary_container_1"])

vitis.dispose()                                           # for the server this script spawned
```

`build_system.py`:

```python
# BUILD + PACKAGE — only when the user asks; leave build_package False (rule above).
# Full component + link build; it emits the emulation package (launch_hw_emu.sh + emu .xclbin). hw -> detached run.
import glob, os, sys
import vitis

client = vitis.create_client()
client.set_workspace("/path/to/workspace")                # the workspace the compose script used
proj = client.get_sys_project(name="vadd_system")         # re-fetch by name (each run is a fresh process)
target = "hw_emu"
rc = proj.build(target=target, build_comps=True, build_package=False)

# VERIFY: the package artifact exists and is non-trivial.
ws = client.get_workspace()
pkg = glob.glob(os.path.join(ws, "vadd_system", "build", target, "package", "**"), recursive=True)
want = ("launch_hw_emu.sh",) if target == "hw_emu" else ("boot.bin",)    # an .xclbin alone is not the hw boot image; v++ -p can exit 0 without BOOT.BIN
img = [p for p in pkg if p.lower().endswith(want)]        # PetaLinux hw adds sd_card/ (sd_card.img only with a rootfs)
ok = rc == 0 and bool(img)
print("BUILD_RC", rc, "IMAGE", img[:3], "PACKAGED", ok)
# Project.get_artifacts() exists on 2026.2 only: do not use it in recipes; glob as above.

vitis.dispose()
sys.exit(0 if ok else 1)                                  # exit non-zero on a failed build
```

Report package contents from the real emitted tree — never invent partition/size numbers.
`hw_emu` success = the emulation package is produced (no `BOOT.BIN` required); `hw` success = `BOOT.BIN`
produced (v++ can exit 0 without it; the log then shows `82-12113`) (on-board boot is out of scope → the
on-board debug/flash flow).

## Chaining

One hop in `AIE → integration → system → target`. Full contract:
[`chaining.md`](chaining.md).
This skill's edges:

- **Upstream:** consumes linked kernels **by name** (same workspace) from the integration (link) step, or a
  built HLS component's `.xo` **by path** (`add_precompiled_kernel`). If the linked kernels are missing, produce
  them with the integration flow (`references/integration.md`, which creates a missing AIE
  component from the shipped `simple` example, `template="installed_aie_examples/simple"`) (ask + approve); if the `.xo` is
  missing, build the HLS component that produces it (ask + approve); if a component/project is only
  created-but-unbuilt, **offer to build it (ask + approve)** — don't improvise — then continue.
- **Produces:** a deployable package (EDF: `BOOT.BIN` / `.pdi` / `.dtb` / `.xclbin`; `hw_emu`: `launch_hw_emu.sh` +
  emu `.xclbin`; PetaLinux adds `sd_card/`) under `<workspace>/<name>/build/<target>/…/package/` — **only after build+package**;
  a composed-but-unbuilt project has no image yet.
- **Downstream:** the on-board debug/flash flow, which programs the board with
  its own debug/flash tools (xsdb / program_flash; no `client`/REPL there), so hand off the **image PATH** (or the package dir), not a live object.
- **Boundary with standalone bootgen:** don't double-package — this skill's package step is the
  system/acceleration path; standalone bootgen produces explicit BIF/component boot images.

## Reporting to the user (keep it brief)

One-line status + a compact table; no narration of tool steps, no log echoes.

```
✅ System project <name> composed (not built)              # after CREATE/compose only
✅ System project <name> built and packaged successfully   # after build+package

| Property | Value |
|----------|-------|
| Name | <name> |
| Platform | <platform> |
| Containers | <containers> |
| Build target | <hw_emu / hw> |
| Packaged | <yes/no — yes only after build> |
| Image / package | <path — only after build> |
| Build status | Not built  /  SUCCESS ✅ |
```

Follow-up: after compose, "Build + package now?"; after a build, report the package artifact
path. On failure: one line + `rc` (the int `proj.build()` returns) + the log path.
