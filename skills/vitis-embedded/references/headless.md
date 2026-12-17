<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Running Vitis scripts headless (Linux and Windows)

**Contents**

- [Run a script with `vitis -s`](#run-a-script-with-vitis--s)
- [Fallback: run the bundled Python directly](#fallback-run-the-bundled-python-directly)
- [Script file, or a Linux heredoc shortcut](#script-file-or-a-linux-heredoc-shortcut)
- [`vitis -s` or `vitis -i`](#vitis--s-or-vitis--i)
- [Paths in scripts](#paths-in-scripts)
- [Workspace setup and locks](#workspace-setup-and-locks)
- [Output, logs and exit codes](#output-logs-and-exit-codes)
- [Passing the platform to the app step](#passing-the-platform-to-the-app-step)
- [Continuity across runs](#continuity-across-runs)
- [Environment notes](#environment-notes)
- [Quick reference](#quick-reference)

Headless is the default way to run this skill's Vitis API calls: a script file and `vitis -s`, from any
shell, agent or CI job, on Linux and Windows, with no IDE. The complete scripts are in
[`platform.md`](platform.md) (create and build a platform), [`app.md`](app.md) (create and build an app) and
[`boot-image.md`](boot-image.md) (list components, find the ELF). This file covers how to run them. The
boot-image step runs `bootgen` directly and needs no wrapper.

## Run a script with `vitis -s`

| OS | Command |
| --- | --- |
| Linux | `<install>/bin/vitis -s build_platform.py` |
| Windows | `<install>\bin\vitis.bat -s build_platform.py` |

- `<install>` is the Vitis folder that holds `bin/vitis` and `settings64.sh` (Windows: `bin\vitis.bat`,
  `settings64.bat`). To find it, see *Finding Vitis*
  in [`SKILL.md`](../SKILL.md).
- `-s` (`--source`) is the Batch Mode option: it executes the script and exits (UG1702, Launch Options).
- The full-path launcher sets up its own environment. There is no `source settings64.sh` step. If you want a
  configured shell anyway, run `source <install>/settings64.sh` (Linux) or, in cmd, `<install>\settings64.bat`
  (Windows). In PowerShell the `.bat` changes nothing, so use `$env:PATH = "<install>\bin;$env:PATH"`.
- `-s` runs the Python that ships with Vitis, with the Vitis packages on its path. `import vitis` works
  without pip or a virtual environment. Arguments after the script file are passed to the script.
- Don't give the script the name of a Python module that Vitis preloads (for example `platform.py`, `os.py`
  or `json.py`; the list is `<install>/cli/vitis/_predefined_classes.txt`). The launcher prints an error and
  exits 1. Use `build_platform.py`, `build_app.py` and the like.
- Keep scripts out of a folder that holds files named like those modules. A stray `platform.py` in the
  current folder breaks `vitis.create_client()` with `module 'platform' has no attribute 'system'`.
- Keep the script path free of spaces. Both launchers split it again, and on Windows `vitis.bat` also strips
  quotes. On Windows an argument `-s` that you pass to the script is dropped as well.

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
"$XILINX_VITIS/tps/lnx64/python-3.x/bin/python" "build_platform.py"
```

Windows (cmd):

```bat
set "XILINX_VITIS=<install>"
call "%XILINX_VITIS%\cli\examples\customer_python_utils\setup_vitis_env.bat"
"%XILINX_VITIS%\tps\win64\python-3.x\python.exe" "build_platform.py"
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
for c in client.list_components():
    print(c["name"], "->", c["location"])
vitis.dispose()
PY
```

## `vitis -s` or `vitis -i`

| Mode | What it is | Use it when |
|------|-----------|-------------|
| `vitis -s <script>` | runs a Python script and **exits cleanly** | **agents / batch / CI** |
| `vitis -i` | interactive IPython REPL | **a human at a real terminal only** |

`vitis -i` needs a TTY: an agent's one-shot shell hits EOF (runs nothing). With piped stdin it runs a
single-level block (a plain `for`), but every dedented continuation (`else:`, a statement after a nested
block) runs as a new cell and fails with a `SyntaxError`. Use `vitis -s`.

## Paths in scripts

Write paths inside a script with forward slashes, a raw string or `os.path.join`. In a normal string a
backslash such as `\U` or `\x` starts an escape sequence and breaks the script.

```python
import os                                       # for os.path.join
client.set_workspace("C:/work/ws")              # forward slashes work on Windows
client.set_workspace(r"C:\work\ws")             # raw string: the backslashes stay as written
xpfm = os.path.join(client.get_workspace(), "my_plat", "export", "my_plat", "my_plat.xpfm")
```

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
workspace: use another folder, or attach to the IDE's server with `vitis.create_client(port=N)` (see
[`platform_api.md`](platform/platform_api.md) for `port`). When attached, skip `client.set_workspace(...)`
(use `client.get_workspace()`) and skip `vitis.dispose()`: both would act on the IDE's own session. Call
`vitis.dispose()` only for a server the script spawned.

## Output, logs and exit codes

- The script's `print(...)` output and Vitis's own messages go to the terminal. To keep them, redirect:
  `> run.log 2>&1` in bash and cmd, `*> run.log` in PowerShell.
- Print the facts you need (`print("BUILD_RC", rc)`) and read them back. `build()` returns an int (0 = ok,
  1 = failed) and does not raise on a compile error, so the return code and the artifact decide, not the
  absence of an error.
- Components are created as `<workspace>/<name>/`. A platform's export is in `<workspace>/<name>/export/<name>/`
  and its logs are in `<workspace>/<name>/logs` (for example `logs/<domain>_build.log`). An app has no `logs`
  folder: its build output is in `<workspace>/<name>/build/` and its log is `build/build.log`.
- On Linux, `vitis -s` exits with the status of the script: a normal end gives 0, `sys.exit(3)` gives 3, and an
  uncaught exception gives 1. On Windows, `vitis.bat` runs `python.exe` for `-s`, so the code is expected to
  follow; confirm it before you rely on it in CI.
- Don't trust the exit code alone. The Linux startup check can end the run with exit 0 and no script
  output (see *Headless `vitis -s` startup check* in [`SKILL.md`](../SKILL.md)). Confirm that the expected
  `.xpfm` / `.elf` exists.
- Platform and app builds can take many minutes. A shell tool's time limit can kill the build, and then no
  artifact is produced. Give the call enough time, or start the run detached with its output redirected to a
  log. Then poll the log and check for the artifact.

## Passing the platform to the app step

Pass the absolute built `.xpfm` path — a bare name resolves against the launch cwd and fails (see
[`app.md`](app.md), "Gotcha"). For a shipped base platform, register the repository, then resolve by
**whole exact name** (a bare substring can grab the wrong flow, and several matches return just one path).
List what the install ships with `ls $XILINX_VITIS/base_platforms` (or `ls <install>/base_platforms`; Windows:
`dir <install>\base_platforms`):

```python
client.add_platform_repos("/path/to/base_platforms")
xpfm = client.find_platform_in_repos(r"(^|/)xilinx_vck190_base_202620_1(\.xpfm)?$")   # the 2026.2 name; no match raises
```

Run this inside a script, between setup and teardown.

## Continuity across runs

Each `vitis -s` run is a fresh process — Python locals don't persist. Carry state by **component
name / on-disk path**, not a live object (`client.list_components()` returns a list of dicts with
`name` and `location`, plus `type` on 2026.2, and is the source of truth), or run create → build → verify in
one script:

```python
platform = client.get_component(name="zcu102_plat")   # re-fetch by name in the next script
xpfm = os.path.join(client.get_workspace(), "zcu102_plat", "export", "zcu102_plat", "zcu102_plat.xpfm")
app = client.get_component(name="hello_app")
```

These lines also go between setup and teardown (add `import os`). The exported `.xpfm` path is what the app
step consumes; the app's `.elf` path is what the boot-image step consumes.

## Environment notes

On Linux, `platform.build()` and Linux app builds run through the **bundled** `tps/lnx64/cmake-4.0.1`, and
standalone app builds through `empyro build_app` — not the system `cmake` — so the `GLIBCXX_...' not found`
failure that hits AIE / `v++ --link` builds does **not** apply here. Build with no `LD_PRELOAD`.

## Quick reference

| | Linux | Windows |
|--|-------|---------|
| Run a script | `<install>/bin/vitis -s file.py` | `<install>\bin\vitis.bat -s file.py` |
| Settings script (optional) | `source <install>/settings64.sh` | cmd: `<install>\settings64.bat`; PowerShell: `$env:PATH = "<install>\bin;$env:PATH"` |
| Script on stdin | heredoc shortcut above | not available; use a script file |
| Keep the output | `> run.log 2>&1` | cmd `> run.log 2>&1`; PowerShell `*> run.log` |
| Paths in scripts | forward slashes, raw strings or `os.path.join` | same |
| Session | `create_client()` + `set_workspace()` (see "Workspace setup and locks") + `dispose()` | same |
| Cross-run state | by component name / `.xpfm` / `.elf` path | same |
| Platform for an app | **full `.xpfm` path** (bare name fails; a `Platform` object works on 2026.2 only) | same |
| `libstdc++` preload | **not needed** | n/a |
