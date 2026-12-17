---
name: vitis-embedded
description: Create embedded hardware platforms and applications in Vitis and package bootable images (BOOT.BIN / PDI via Bootgen and BIF), headless with `vitis -s` (default) or optionally in the Vitis IDE. Use when the user asks to create an embedded platform for a board (e.g. vck190, vmk180, zcu102, zc702, VEK385; Versal, ZynqMP, Zynq), create or build a standalone, FreeRTOS or Linux app on a platform, author a BIF, generate a boot image, BOOT.BIN or PDI, or list the existing platform and app components. Also use for an existing XSA or XPFM, or BSP/domain setup. Not for annotating a live Vivado block design for acceleration.
license: MIT
compatibility: Headless by default - `vitis -s` from any shell, agent or CI job on Linux or Windows, with a Vitis 2024.2+ install (Bootgen for boot images). Optionally in the Vitis IDE, where the `runVitisPython` tool and its connected `client` can be used instead.
allowed-tools: runVitisPython shellExecute getFileContent writeFileContent
metadata:
  stage: beta
  version: "1.2.1"
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis embedded

One skill for the embedded software lifecycle the user actually runs. The three
steps chain — platform feeds app, app (+ platform artifacts) feed the boot image —
but each has its own trigger, so route to the step the user asks for and load only
that reference. Every step runs headless by default: a Python script run with `vitis -s` (Linux `vitis`,
Windows `vitis.bat`), or Bootgen from a shell. The Vitis IDE is optional; see *In the Vitis IDE*.

| Step | Trigger | Produces | Reference |
| --- | --- | --- | --- |
| **Platform** | "create an embedded platform", from an XSA (+ domains) | `.xpfm` | [`references/platform.md`](references/platform.md) |
| **Application** | "create a standalone/FreeRTOS/Linux app" on a built platform | `.elf` | [`references/app.md`](references/app.md) |
| **Boot image** | "create a boot image / BOOT.BIN / PDI" — author a BIF (run Bootgen only when asked to build) | `BOOT.BIN` / `.pdi` | [`references/boot-image.md`](references/boot-image.md) |

> **Listing components is read-only and needs no step.** For "list the platforms / applications in this workspace",
> call `client.list_components()` (and `client.get_component(name=...)` for one) in a `vitis -s` script, and
> report the real result — an empty list in a fresh workspace is a valid answer, never invent entries. A
> complete script is in [`references/boot-image.md`](references/boot-image.md#list-components-and-find-the-app-elf).

> **"Produces" is the *built* artifact.** Each step is **create-only by default** — create emits
> the component/BIF; the `.xpfm` / `.elf` / `BOOT.BIN` appears only after an explicit build (a
> created app has no `.elf` yet, a created platform only a stub `.xpfm`).

## Shared conventions (apply to every step)

- **Run the Vitis Python API headless with `vitis -s` (default).** Put the calls in a script file and run it
  with the `vitis` launcher from the install. This works from any shell, agent or CI job, on Linux and
  Windows, with no IDE.

  | OS | Command |
  | --- | --- |
  | Linux | `<install>/bin/vitis -s build_platform.py` |
  | Windows | `<install>\bin\vitis.bat -s build_platform.py` |

  `<install>` is the Vitis folder that holds `bin/vitis` and `settings64.sh` (Windows: `bin\vitis.bat`,
  `settings64.bat`). The full-path launcher sets up its own environment, so no settings script is needed.
  Every script has the same frame, and the recipes in
  [`platform.md`](references/platform.md), [`app.md`](references/app.md) and
  [`boot-image.md`](references/boot-image.md) are complete scripts in this frame:

  ```python
  import vitis
  client = vitis.create_client()
  client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing Vitis workspace
  # ... the calls from the recipe ...
  vitis.dispose()                              # for the server this script spawned
  ```

  - **Output.** The script's `print(...)` output goes to the terminal. Print what you need to read back (the
    build return code, the artifact path). Components are created as `<workspace>/<name>/`. Output and log
    locations: [`headless.md`](references/headless.md).
  - **Paths and script names.** Use `/` or raw strings for paths in scripts. Name scripts `build_*.py`, never
    after a Python module such as `platform.py`. Details: [`headless.md`](references/headless.md).
  - **Example names.** The recipes use different example names (platform, app, board). Use your own names
    consistently across the scripts you run.
  - Invocation details, `vitis -i`, workspace setup, logs and exit codes:
    [`references/headless.md`](references/headless.md).
- **A Vitis install is required.** If there is no Vitis install (and no IDE tool, see below), **stop and
  report that Vitis is required** — never fall back to hand-written Makefiles/CMake or other scripts as a
  substitute (the real build shells out to Vitis's own tooling; a hand-rolled build is not valid).
- **Docs (optional).** If an AMD documentation MCP is available in the session, use it to decode
  an error or warning or to look up a device/BIF/AIE/API detail the references don't cover;
  prefer the bundled references for the common cases.
- **Headless `vitis -s` startup check — verify the artifact, not the exit code.** The Linux launcher runs a
  startup check: it first writes a 100 MB test file to `$HOME` (or to `$XILINX_VITIS_DATA_DIR` if set). If
  that write fails, it prints a "minimum disk space" message and **exits 0 without running your script**.
  Workaround: `export XILINX_VITIS_DATA_DIR=<dir with space>`. After each headless step confirm the expected
  artifact exists (`.xpfm` / `.elf` / image) before continuing — don't trust the exit code alone.
- **Finding Vitis.** To locate `vitis` (Windows: `vitis.bat`), try in order: `$XILINX_VITIS` / `which vitis`
  (cmd: `%XILINX_VITIS%` / `where vitis.bat`; PowerShell: `$env:XILINX_VITIS` / `Get-Command vitis.bat`), a
  matching Vivado install, then the standard layouts: `<root>/<ver>/Vitis/bin/vitis` (2025.1 and later) and
  `<root>/Vitis/<ver>/bin/vitis` (2024.2), with `bin\vitis.bat` on Windows. Only ask the user if none
  resolve. **Validate** the found `vitis` runs and report its version before use. Be **shell-agnostic**:
  don't assume Bash — invoke the shell explicitly (e.g. `bash -c "…"` on Linux, `powershell -Command "…"` on
  Windows) rather than Bash-only syntax/redirection (C shell will otherwise break discovery).
- **Create-only by default.** Emit the component/BIF; run the build/package
  (`platform.build()`, `app.build()`, Bootgen) only when the user explicitly asks.
- **Bootgen `-arch` depends on the platform.** Take it from the per-arch table in
  [`references/boot-image/bootgen.md`](references/boot-image/bootgen.md#bootgen-cli-per-arch); don't guess it.
- **Resolve platforms by exact name.** A platform built in this workspace is at
  `<ws>/<plat>/export/<plat>/<plat>.xpfm`: pass that path. Otherwise never pass a bare substring — a
  name like `vck190_base` can silently resolve to the wrong flow (EDF vs PetaLinux), and
  `client.find_platform_in_repos(...)` returns one path even when several platforms match (which one
  wins differs by release). Match the whole name: `r'(^|/)<plat>(\.xpfm)?$'`. The pattern is tried on
  full `.xpfm` paths, then on repo directory and file names, so an anchored bare name or the
  `/<plat>/<plat>.xpfm` form misses some layouts. Echo the resolved
  platform + flow before continuing, and keep `packaging_mode` matched to that flow.
- **Report only real artifacts.** Read back the produced `.xpfm` / `.elf` / `BOOT.BIN` from
  disk; never invent paths or values. **`create` runs an automatic quick build that writes a
  stub `.xpfm`, so its presence alone does not mean the platform is built** — confirm a real
  build via the export build-status marker (see `references/platform.md`), not file existence.
- **Never generate security material.** Do not create, derive, or substitute signing/encryption
  keys, `.nky`, or certificates on your own. If the user asks for an authenticated/encrypted
  image but supplies no keys, leave the key paths as stand-ins and stop at the BIF; generate
  keys only when the user explicitly asks for *development* keys. (The documented ZynqMP
  simple-mode `.nky` auto-generation shortcut is the one exception.)

## In the Vitis IDE (optional)

The `runVitisPython` tool exists in the 2026.2 IDE. The 2026.1 IDE has neither `runVitisPython` nor
`shellExecute`, so use headless there.

If the tool is in your tool set, you may run the same calls through it instead of a script. It runs
in a dedicated agent console and returns the captured stdout and stderr. It executes against a `client` that
is already connected to the IDE's open workspace, with `vitis`, `xsdb` and `hsi` already imported. Send the
recipe body without the frame: do **not** `import vitis`, `vitis.create_client(...)`,
`client.set_workspace(...)` or `vitis.dispose()`. The tool rejects or ignores that boilerplate, and it would
conflict with the live session. State persists across calls (a `platform = ...` in one call is usable by
`platform.build()` in the next), and created components show up live in the Components panel.

- **Workspace.** With the IDE open, the tool uses its open workspace. A headless script must use
  another folder, or attach (see *Workspace setup and locks* in [`headless.md`](references/headless.md)).
- Mutating calls (create, delete, build) prompt the user for confirmation. That is expected; don't route
  around it.
- Output is truncated (~20k chars, head and tail). Keep prints concise and don't dump build logs.
- The value of the last top-level expression is printed back (like the Python prompt); `print(...)`
  anything else you need to read back.
- **Timeouts.** `runVitisPython` waits at most `timeoutSeconds` (default **180 s**; omit it only for short
  calls). This is a single total-time limit, not an idle timer: when it expires the call is interrupted and the
  session restarts, even if the build is still printing. Set `timeoutSeconds` explicitly on
  `platform.build()` / `app.build()`. 1800–3600 s is a reasonable range (advice, not an enforced ceiling). A
  too-small value interrupts the build mid-way and leaves no `.xpfm` / `.elf`.
- A missing `runVitisPython` is never a failure. If it is absent, or a call errors with "tool not found", run
  the same calls headless. Never decline or say the skill only works inside the IDE.

## Chaining

This skill's three steps chain internally: platform → app → boot image. It produces `.xpfm` /
`.elf` / `BOOT.BIN`/`.pdi`. See [`references/chaining.md`](references/chaining.md) for the
artifact contract (inputs/outputs). On-target download / bring-up / debug is a separate runtime
and is out of scope here.
