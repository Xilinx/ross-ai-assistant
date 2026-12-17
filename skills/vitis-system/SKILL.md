---
name: vitis-system
description: Compose a Vitis system, headless with `vitis -s` (default) or optionally in the Vitis IDE. V++ link AIE + HLS components into a fixed XSA/VMA/VSS (the integration step), then package the binary containers into a deployable image (BOOT.BIN, XCLBIN, or a PetaLinux SD-card image) (the system step). Use when the user asks to create an integration project or system project, list or inspect existing integration or system projects, V++ link kernels to the AI Engine, wire AIE + HLS components together, or package binary containers into a deployable image. Not for embedded platform components, standalone/FreeRTOS/Linux apps, or boot images without accelerator kernels.
license: MIT
compatibility: Headless by default - `vitis -s` from any shell, agent or CI job on Linux, with a Vitis 2026.1+ install; full hw / Vivado-impl builds run headless. Windows `vitis.bat -s` is unverified; linking or building an AIE project needs aietools, which the Windows install lacks, so link/build/package on Linux. Optionally in the Vitis IDE on 2026.2+, where the `runVitisPython` tool (not shipped in 2026.1) and its connected `client` can be used instead.
allowed-tools: runVitisPython shellExecute getFileContent writeFileContent
metadata:
  stage: beta
  version: "1.2.3"
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis system

One skill for composing a system from already-built components. The two steps are the
same lifecycle — **link, then package** — so route to the step the user asks for and load
only that reference.

| Step | Trigger | Produces | Reference |
| --- | --- | --- | --- |
| **Integration (link)** | "create an integration project", "V++ link AIE + HLS", "wire kernels to the AI Engine" | fixed `XSA` / `VMA` / `VSS` | [`references/integration.md`](references/integration.md) |
| **System (package)** | "create a system project", "package the binary containers", "produce an SD-card image / BOOT.BIN / XCLBIN" | deployable image | [`references/system.md`](references/system.md) |

Every step runs headless by default: a Python script run with `vitis -s` (Linux `vitis`, Windows
`vitis.bat`). The Vitis IDE is optional; see *In the Vitis IDE*.

## Shared conventions (apply to both steps)

- **Run the Vitis Python API headless with `vitis -s` (default).** Put the calls in a script file and run it
  with the `vitis` launcher from the install. This works from any shell, agent or CI job on Linux, with no
  IDE (Windows `vitis.bat -s` is unverified; link, build and package need `aietools`, which the Windows
  install lacks).

  | OS | Command |
  | --- | --- |
  | Linux | `<install>/bin/vitis -s create_integration.py` |
  | Windows | `<install>\bin\vitis.bat -s create_integration.py` |

  `<install>` is the Vitis folder that holds `bin/vitis` and `settings64.sh` (Windows: `bin\vitis.bat`,
  `settings64.bat`). The full-path launcher sets up its own environment, so no settings script is needed.
  Every script has the same frame, and the recipes in [`integration.md`](references/integration.md) and
  [`system.md`](references/system.md) are complete scripts in this frame:

  ```python
  import vitis
  client = vitis.create_client()
  client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing Vitis workspace
  # ... the calls from the recipe ...
  vitis.dispose()                              # for the server this script spawned
  ```

  - **Output.** The script's `print(...)` output goes to the terminal. Print what you need to read back (the
    build return code, the artifact path). Output and log locations: [`headless.md`](references/headless.md).
  - **Paths and script names.** Use `/` or raw strings for paths in scripts. Name scripts `create_*.py` or
    `build_*.py`, never after a Python module such as `platform.py`. Details:
    [`headless.md`](references/headless.md).
  - Invocation details, `vitis -i`, workspace setup, logs and exit codes:
    [`references/headless.md`](references/headless.md).
- **A Vitis install is required.** If there is no Vitis install (and no IDE tool, see below), **stop and
  report that Vitis is required** — never fall back to hand-written Makefiles/CMake or other scripts as a
  substitute.
- **Docs (optional).** If a URL-based AMD documentation MCP is reachable, use it to decode an error or
  warning, or to look up a device/BIF/AIE/API detail the references don't cover. Prefer the bundled
  references for the common cases.
- **Headless `vitis -s` startup check — verify the artifact, not the exit code.** The Linux launcher runs a
  startup check: it first writes a 100 MB test file to `$HOME` (or to `$XILINX_VITIS_DATA_DIR` if set). If
  that write fails, it prints a "minimum disk space" message and **exits 0 without running your script**.
  Workaround: `export XILINX_VITIS_DATA_DIR=<dir with space>`. After each step confirm the expected
  artifact (XSA/VSS/image) exists before continuing — don't trust the exit code alone.
- **Finding Vitis.** To locate `vitis` (Windows: `vitis.bat`), try in order: `$XILINX_VITIS` / `which vitis`
  (cmd: `%XILINX_VITIS%` / `where vitis.bat`; PowerShell: `$env:XILINX_VITIS` / `Get-Command vitis.bat`), a
  matching Vivado install, then the standard layout `<root>/<ver>/Vitis/bin/vitis` (Windows:
  `bin\vitis.bat`). Only ask the user if none resolve. **Validate** the found `vitis` runs and report its
  version before use. Be **shell-agnostic**: don't assume Bash — invoke the shell explicitly (e.g.
  `bash -c "…"` on Linux, `powershell -Command "…"` on Windows) rather than Bash-only syntax/redirection (C
  shell will otherwise break discovery).
- **Compose-only by default.** Assemble the project; run the V++ link (`proj.build()`) or the
  build+package only when the user explicitly asks.
- **Resolve platforms/targets by anchored exact name.** Match the full `.xpfm` / target name,
  never a substring — a bare name can silently resolve to the wrong flow. Keep `packaging_mode`
  matched to the platform's flow (EDF vs PetaLinux). Echo the resolved target before continuing.
  See [Resolve the platform by exact name](#resolve-the-platform-by-exact-name-never-a-bare-substring).
- **Report only real artifacts.** Read back the produced XSA/VSS/image from disk; never invent
  paths or values.
- **Long builds run detached.** A full `hw` (Vivado impl) build takes tens of minutes to hours, and a shell
  tool's time limit can kill it. Start it detached with its output redirected to a log, then poll the log
  and check for the artifact. See [`headless.md`](references/headless.md#long-builds-full-hw-runs-detached).
- **A build that fails on a missing system library is a host problem, not the design.**
  `proj.build()` spawns `cmake` (the install's bundled cmake on 2026.2, the system `cmake` on 2026.1) and `v++`. A build that dies with e.g.
  *"version `GLIBCXX_3.4.32' not found"* (or a libstdc++ / binutils symbol error) **cannot be fixed from inside the script** (there
  is nothing to configure there). **Report the exact message and stop; do NOT hand-run
  `cmake`/`make` to route around it.**

## Resolve the platform by exact name (never a bare substring)

`find_platform_in_repos(name)` matches `name` as a **regex** and returns the **first** hit
(`firstMatch=True`). One board ships several platforms on **different flows** — on vck190:

| Platform | Flow |
|---|---|
| `vck190_base` | Embedded Accel (**EDF / Yocto**) |
| `vck190_base_dfx` | Embedded Accel (**EDF / Yocto**) |
| `xilinx_vck190_base_202620_1` | Embedded Accel (PetaLinux) |
| `xilinx_vck190_base_dfx_202620_1` | Embedded Accel (PetaLinux) |

Vitis 2026.1 has no `vck190_base_dfx`; its DFX platform `xilinx_vck190_base_dfx_202610_1` is PetaLinux.

A bare `find_platform_in_repos("vck190_base")` returns the first regex hit, a dfx platform (`vck190_base_dfx` on 2026.2,
`xilinx_vck190_base_dfx_202610_1` on 2026.1), and `"xilinx_vck190_base_202"` returns the non-dfx PetaLinux platform.
Neither is the EDF `vck190_base`, so:

1. Match the **exact name the user gave**, anchored: `find_platforms_in_repos(rf"(^|/){plat}(\.xpfm)?$")`. The call searches every registered repo (the install's `base_platforms`, `PLATFORM_REPO_PATHS`, `add_platform_repos`), so a second copy of a platform gives 2 hits. Take `os.path.realpath` of every hit and dedupe, then keep only the hits under `os.path.realpath(<the repo the user named>)`. Zero matches raises "No platforms found matching" — wrap the call in `try/except` and print the error.
2. **STOP unless exactly one platform remains** after the realpath dedupe and the repo filter: print the candidates (`.xpfm` paths / flow) and ask which; never silently pick one. This applies to an exact name the user gave.
   If they name only the board (e.g. "the vck190 extensible base platform"), **pick, don't ask**: the user's stated flow →
   that flow's non-dfx base platform; no flow stated → `vck190_base` (EDF), except the 2026.1 template one-shot (its project
   is always PetaLinux) → `xilinx_vck190_base_202610_1`. Echo the `.xpfm` and name the other-flow alternative in the report.
3. **Echo the resolved `.xpfm`**, and ensure `packaging_mode` matches the platform's flow (**EDF** vs **PetaLinux**) — a mismatch fails packaging.

## In the Vitis IDE (optional)

The `runVitisPython` tool exists in the 2026.2 IDE. The 2026.1 IDE does not ship it, so use headless there.

If the tool is in your tool set, you may run the same calls through it instead of a script. It runs in a
dedicated agent console and returns the captured stdout and stderr. It executes against a `client` that is
already connected to the IDE's open workspace; `vitis` and `xsdb` are imported
(`hsi` is not: `import hsi` before using `hsi.` names). Send the recipe body without the frame: do **not** `import
vitis`, `vitis.create_client(...)`, `client.set_workspace(...)`, `getActiveComponentLocation` or
`vitis.dispose()`. State persists across calls, and the project appears live in the IDE.

- **Workspace.** With the IDE open, the tool uses its open workspace. A headless script must use another
  folder, or attach (see *Workspace setup and locks* in [`headless.md`](references/headless.md)).
- Every call prompts the user for confirmation (queries too, not only create and build). That is expected.
- Output is truncated (~20k chars, head and tail). Keep prints concise and don't dump build logs.
- If the last top-level statement is an expression, its `repr` is echoed (unless it is `None`); nothing else
  is echoed, so `print(...)` what you need.
- **Timeouts.** The tool waits at most `timeoutSeconds` (default **180 s**). This is a fixed wall-clock
  limit that streaming output does not extend. On expiry the call is interrupted and, if it does not recover
  within 15 s, the console restarts (state lost). Set it per operation: quick queries about 60, create and
  compose a few hundred, a `hw_emu` `proj.build(...)` about 1800–3600 s. Run a full `hw` build headless.
- A missing `runVitisPython` is never a failure. If it is absent, or a call errors with "tool not found",
  run the same calls headless. Never decline or say the skill only works inside the IDE.

## Chaining

Consumes built AIE + HLS components (by name) and an extensible platform; produces a fixed
`.xsa` / `.vma` / `.vss` and a packaged image. See
[`references/chaining.md`](references/chaining.md) for the artifact contract (inputs/outputs).
Boot-image authoring via Bootgen (outside a system package) is out of scope for this skill.
