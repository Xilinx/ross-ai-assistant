<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Running Vitis scripts headless

Contents:

- [Run a script with `vitis -s`](#run-a-script-with-vitis--s)
- [Fallback: run the bundled Python directly](#fallback-run-the-bundled-python-directly)
- [Script file, or a Linux heredoc shortcut](#script-file-or-a-linux-heredoc-shortcut)
- [`vitis -s` or `vitis -i`](#vitis--s-or-vitis--i)
- [Paths in scripts](#paths-in-scripts)
- [Long builds: full `hw` runs detached](#long-builds-full-hw-runs-detached)
- [Workspace setup and locks](#workspace-setup-and-locks)
- [Output, logs and exit codes](#output-logs-and-exit-codes)
- [Continuity across runs](#continuity-across-runs)
- [Quick reference](#quick-reference)
- [What this does NOT cover](#what-this-does-not-cover)

Headless is the default way to run this skill's Vitis API calls: a script file and `vitis -s`, from any
shell, agent or CI job, with no IDE (link, build and package on Linux; see the `aietools` note below). The
complete scripts are in [`integration.md`](integration.md) (compose and link) and [`system.md`](system.md)
(compose, build and package). This file covers how to run them. The `create_integration_project(...)` /
`create_system_and_integration_project(...)` / `create_sys_project(...)` / `proj.build(...)` calls are the
same wherever they run.

## Run a script with `vitis -s`

| OS | Command |
| --- | --- |
| Linux | `<install>/bin/vitis -s create_integration.py` |
| Windows | `<install>\bin\vitis.bat -s create_integration.py` |

- `<install>` is the Vitis folder that holds `bin/vitis` and `settings64.sh` (Windows: `bin\vitis.bat`,
  `settings64.bat`). To find it, see *Finding Vitis* in [`SKILL.md`](../SKILL.md).
- `-s` (`--source`) is the Batch Mode option: it executes the script and exits (UG1702, Launch Options).
- The full-path launcher sets up its own environment. There is no `source settings64.sh` step. If you want a
  configured shell anyway, run `source <install>/settings64.sh` (Linux) or, in cmd, `<install>\settings64.bat`
  (Windows). In PowerShell the `.bat` changes nothing, so use `$env:PATH = "<install>\bin;$env:PATH"`.
- `-s` runs the Python that ships with Vitis, with the Vitis packages on its path. `import vitis` works
  without pip or a virtual environment. Arguments after the script file are passed to the script.
- Don't give the script the name of a Python module that Vitis preloads (for example `platform.py`, `os.py`
  or `json.py`; the list is `<install>/cli/vitis/_predefined_classes.txt`). The launcher prints an error and
  exits 1. Use `create_integration.py`, `build_system.py` and the like.
- Keep scripts out of a folder that holds files named like those modules. A stray `platform.py` in the
  current folder breaks `vitis.create_client()` with `module 'platform' has no attribute 'system'`.
- Keep the script path free of spaces. Both launchers split it again, and on Windows `vitis.bat` also strips
  quotes. On Windows an argument `-s` that you pass to the script is dropped as well.
- Linking or building a project with an AI Engine component runs `aiecompiler` from the install's `aietools`
  folder. The Windows install has no `aietools` folder, so run link, build and package on Linux. Composing on
  Windows is unverified.

The complete integration script is `create_integration.py` in [`integration.md`](integration.md); the same
frame wraps every recipe. The components it references (`aie_test`, `mm2s`, `s2mm`) must already exist in the
workspace.

## Fallback: run the bundled Python directly

If the launcher's argument handling gets in the way (for example spaces in paths), you can run the Python
that ships with Vitis yourself. UG1400, *Enabling the Vitis API to be used in a Python ENV*, describes it. This
is a fallback. The main form is `vitis -s <script>.py`. On Windows, treat this path as unverified.

Set `XILINX_VITIS` to `<install>`, run the environment script, then run your script with the bundled
`python-3.x` under `tps/`. The folder name carries the Python version and can differ between releases, so
check `tps/` for the exact name. The environment script needs `XILINX_VITIS`. On Linux it sets `PYTHONPATH`
and `LD_LIBRARY_PATH`; the bundled Python needs `LD_LIBRARY_PATH` to find `libpython` (without it: `error while
loading shared libraries: libpython3.13.so.1.0`). The Windows `.bat` sets only `PYTHONPATH`.

Linux:

```bash
export XILINX_VITIS="<install>"
source "$XILINX_VITIS/cli/examples/customer_python_utils/setup_vitis_env.sh"
"$XILINX_VITIS/tps/lnx64/python-3.x/bin/python" "create_integration.py"
```

Windows (cmd):

```bat
set "XILINX_VITIS=<install>"
call "%XILINX_VITIS%\cli\examples\customer_python_utils\setup_vitis_env.bat"
"%XILINX_VITIS%\tps\win64\python-3.x\python.exe" "create_integration.py"
```

The script has the same frame as for `vitis -s`. Keep the script-naming rule above: a script named like a
Python module can shadow it.

## Script file, or a Linux heredoc shortcut

The main form is a script file, run with `vitis -s <file>`. It is the same on both systems, and you can
re-run and read the file later. Every recipe in this skill is written that way.

On a Linux shell only, you can skip the file and read the script from stdin. This shortcut uses bash syntax
and `/dev/stdin`, so it does not work on Windows:

```bash
<install>/bin/vitis -s /dev/stdin <<'PY'
import vitis
client = vitis.create_client()
client.set_workspace("/path/to/workspace")
print(client.list_sys_projects())            # integration and system projects (empty in a fresh workspace)
vitis.dispose()
PY
```

## `vitis -s` or `vitis -i`

| Mode | What it is | Use it when |
|------|-----------|-------------|
| `vitis -s <script>` | runs a Python script and **exits cleanly** | **agents / batch / CI** |
| `vitis -i` | interactive IPython REPL | **a human at a real terminal only** |

`vitis -i` needs a TTY: an agent's one-shot shell hits EOF (runs nothing), and piped stdin runs each dedented
continuation (`else:`, a statement after a nested block) as a new cell, which fails with a `SyntaxError`.
Use `vitis -s`.

## Paths in scripts

Write paths inside a script with forward slashes, a raw string or `os.path.join`. In a normal string a
backslash such as `\U` or `\x` starts an escape sequence and breaks the script.

```python
import os                                       # for os.path.join
client.set_workspace("C:/work/ws")              # forward slashes work on Windows
client.set_workspace(r"C:\work\ws")             # raw string: the backslashes stay as written
cfg = os.path.join(client.get_workspace(), "aie_hls_int", "system.cfg")
```

## Long builds: full `hw` runs detached

A full **`hw`** build (`v++ --link` with Vivado synth + P&R, plus package; tens of min → hours) is where
headless matters. `hw_emu` (default) runs after the compose as the next script (`link_integration.py` /
`build_system.py`), which re-fetches the project by name; add the build lines to the compose script only when the
user asks to compose and link (or build and package) in one go. The `hw` build belongs in its own `vitis -s` run:

- A shell tool's time limit can kill a long build, and then no artifact is produced. Give the call enough
  time, or start the run detached with its output redirected to a log (`nohup <install>/bin/vitis -s
  build_hw.py > hw.log 2>&1 &` on Linux; on Windows (unverified) run it in its own console with the output
  redirected to a log), then poll the log and check for the artifact. With stdout in a
  file Python buffers `print()`, so the script's own prints reach the log only at exit unless you use
  `print(..., flush=True)`. For progress, poll the v++ logs under `build/<target>/`.
- An IDE call stops at its `timeoutSeconds`, so hand the `hw` build to `vitis -s` instead (see *In the Vitis
  IDE* in [`SKILL.md`](../SKILL.md)).
- Compose first, then build in a later script (re-fetch the project by name, see *Continuity across runs*),
  so a failed build never repeats the compose.

## Workspace setup and locks

`set_workspace(path)` is strict. It accepts only: a folder that doesn't exist, a truly empty folder,
or a folder that is already a Vitis workspace at the current version (`_ide/version.ini`). Check the
folder before the first call:

| Folder state | Call |
|---|---|
| Missing, empty, or already a current-version workspace (has `_ide/version.ini`) | `client.set_workspace(path)` |
| Has files but no `_ide/` (including a folder with only an empty subfolder) | Prefer a new or empty subfolder. Use `client.update_workspace(path)` **only after the user confirms** that folder. |
| `_ide/version.ini` from an older release | `set_workspace` fails with "…detected a workspace from version X. Use update_workspace API…". Ask the user, then `client.update_workspace(path)`. |

`update_workspace(path)` replaces `set_workspace(path)`; it also sets the workspace, so don't call
both. It leaves your files alone and initializes (or upgrades) `_ide/version.ini`.

If `set_workspace` fails with `Vitis IDE cannot recognize the workspace version … Click 'Update'`
(a GUI-worded message), treat it as the second row. Stop and ask; don't retry in a loop.

An open Vitis IDE holds the lock on its workspace. Don't point a script that spawns its own server at that
workspace: use another folder, or attach to the IDE's server with `vitis.create_client(port=N)`. When
attached, skip `client.set_workspace(...)` (use `client.get_workspace()`) and skip `vitis.dispose()`: both
would act on the IDE's own session. Call `vitis.dispose()` only for a server the script spawned.

## Output, logs and exit codes

- The script's `print(...)` output and Vitis's own messages go to the terminal. To keep them, redirect:
  `> run.log 2>&1` in bash and cmd, `*> run.log` in PowerShell.
- Print the facts you need (`print("BUILD_RC", rc)`) and read them back. `proj.build()` returns an int
  (0 = ok) and the artifact decides: confirm the XSA / VSS / image exists.
- Components and projects are created as `<workspace>/<name>/`. The link log is
  `<workspace>/<name>/build/<target>/build.log`; v++ logs are in
  `<workspace>/<name>/build/<target>/hw_link/<container>/logs/`.
- On Linux, `vitis -s` exits with the status of the script: a normal end gives 0, `sys.exit(3)` gives 3, and an
  uncaught exception gives 1. On Windows, `vitis.bat` runs `python.exe` for `-s`, so the code is expected to
  follow; confirm it before you rely on it in CI.
- Don't trust the exit code alone. The Linux startup check can end the run with exit 0 and no script
  output (see *Headless `vitis -s` startup check* in [`SKILL.md`](../SKILL.md)). Confirm that the expected
  artifact exists.

## Continuity across runs

Each `vitis -s` run is a fresh process — Python locals don't persist. Carry state by
**project/component name / on-disk path**, not a live object, or run compose → build → verify in
one script:

```python
proj = client.get_sys_project(name="aie_hls_int")   # re-fetch by name in the next script
```

This line goes between setup and teardown. Two things the recipes already prescribe still apply: resolve the
platform by **anchored exact name** in every script (see "Resolve the platform by exact name" in
[`SKILL.md`](../SKILL.md#resolve-the-platform-by-exact-name-never-a-bare-substring) —
`find_platform_in_repos` is a regex with `firstMatch=True`, so a bare substring silently grabs a
sibling on a different flow), and `packaging_mode` **must match the platform's flow** (EDF/Yocto
vs PetaLinux).

## Quick reference

| | Linux | Windows |
|--|-------|---------|
| Run a script | `<install>/bin/vitis -s file.py` | `<install>\bin\vitis.bat -s file.py` |
| Settings script (optional) | `source <install>/settings64.sh` | cmd: `<install>\settings64.bat`; PowerShell: `$env:PATH = "<install>\bin;$env:PATH"` |
| Script on stdin | heredoc shortcut above | not available; use a script file |
| Keep the output | `> run.log 2>&1` | cmd `> run.log 2>&1`; PowerShell `*> run.log` |
| Paths in scripts | forward slashes, raw strings or `os.path.join` | same |
| Session | `create_client()` + `set_workspace()` (see "Workspace setup and locks") + `dispose()` | same |
| Cross-run state | by project name / linked `.xsa` / package `BOOT.BIN` path | same |
| Platform ref | **anchored exact `.xpfm`** + `packaging_mode` matches flow | same |
| Long `hw` build | detached run with the output in a log | its own console with the output redirected to a log (unverified) |

## What this does NOT cover

This is the **execution model** only (how to run the recipes headless). The recipes themselves
are in [`integration.md`](integration.md) and [`system.md`](system.md); the artifact contract is
in [`chaining.md`](chaining.md).
