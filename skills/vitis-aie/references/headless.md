<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Running `vitis-aie` headless

**Contents**

- [Run a script with `vitis -s`](#run-a-script-with-vitis--s)
- [Fallback: run the bundled Python directly](#fallback-run-the-bundled-python-directly)
- [Script file, or a Linux heredoc shortcut](#script-file-or-a-linux-heredoc-shortcut)
- [`vitis -s` or `vitis -i`](#use-vitis--s-never-vitis--i-for-automation)
- [Discovery inside the session](#locate-the-cli-and-discover-examples-inside-the-session--not-with-standalone-shell-probes)
- [Workspace setup](#workspace-setup-headless)
- [Output, logs and exit codes](#output-logs-and-exit-codes)
- [Continuity across runs](#continuity-across-runs)
- [Quick reference](#quick-reference)
- [What this does not cover](#what-this-does-not-cover)

Headless is the default way to run the `SKILL.md` recipe: a script file and `vitis -s`, from any shell, agent
or CI job, with no IDE. Every recipe is a complete script, session wrapper included.

## Run a script with `vitis -s`

| OS | Command |
| --- | --- |
| Linux | `<install>/bin/vitis -s create_aie.py` |
| Windows | `<install>\bin\vitis.bat -s create_aie.py` |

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
  exits 1. Use `create_aie.py`, `build_aie.py` and the like.
- Keep scripts out of a folder that holds files named like those modules. A stray `platform.py` in the
  current folder breaks `vitis.create_client()` with `module 'platform' has no attribute 'system'`.
- Keep the script path free of spaces. Both launchers split it again, and on Windows `vitis.bat` also strips
  quotes. On Windows an argument `-s` that you pass to the script is dropped as well.
- The AI Engine build (`comp.build(...)`) runs `aiecompiler` from the install's `aietools` folder. The Windows
  install has no `aietools` folder, so run the build on Linux. Creating the component on Windows is unverified.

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
"$XILINX_VITIS/tps/lnx64/python-3.x/bin/python" "create_aie.py"
```

Windows (cmd):

```bat
set "XILINX_VITIS=<install>"
call "%XILINX_VITIS%\cli\examples\customer_python_utils\setup_vitis_env.bat"
"%XILINX_VITIS%\tps\win64\python-3.x\python.exe" "create_aie.py"
```

The script has the same frame as for `vitis -s`. Keep the script-naming rule above: a script named like a
Python module can shadow it.

## Script file, or a Linux heredoc shortcut

The main form is a script file, run with `vitis -s <file>`. It is the same on both systems, and you can
re-run and read the file later. Every recipe in this skill is written that way.

On a Linux shell only, you can skip the file and read the script from stdin. This shortcut uses bash syntax
and `/dev/stdin`, so it does not work on Windows. The wrapper below creates, builds and verifies in one run:

```bash
<install>/bin/vitis -s /dev/stdin <<'PY'
import vitis, os, sys
client = vitis.create_client()               # spawn a headless server (or attach: create_client(port=N))
client.set_workspace("/path/to/workspace")   # new/empty dir or existing Vitis workspace — see "Workspace setup" below
# ---- the SAME recipe this skill teaches ----
comp = client.create_aie_component(name="my_aie", part="xcvc1902-vsva2197-2MP-e-S", template="installed_aie_examples/simple")
target = "x86sim"                            # "x86sim" (functional) or "hw" (aiesim)
rc = comp.build(target=target)
libadf = os.path.join(client.get_workspace(), "my_aie", "build", target, "libadf.a")   # build/<target>/libadf.a
ok = rc == 0 and os.path.isfile(libadf)
print("BUILD_RC", rc, "LIBADF", libadf, "OK", ok)
vitis.dispose()                              # only for a spawned session; never for an attached IDE server
sys.exit(0 if ok else 1)                     # so the shell sees a failed build
PY
```

**Trust the evidence:** the build succeeded only if `rc` is 0 **and** `libadf.a` exists.

## Use `vitis -s`, never `vitis -i`, for automation

| Mode | What it is | Use it when |
|------|-----------|-------------|
| `vitis -s <script>` | runs a Python script and **exits cleanly** | **agents / batch / CI** |
| `vitis -i` | interactive IPython REPL | **a human at a real terminal only** |

`vitis -i` needs a TTY: an agent's one-shot shell hits EOF (runs nothing), and piped stdin runs each dedented
continuation (`else:`, a statement after a nested block) as a new cell, which fails with a `SyntaxError`.
Use `vitis -s`.

## Locate the CLI and discover examples **inside** the session — not with standalone shell probes

Once you can launch `vitis`, resolve `$XILINX_VITIS` and the example list inside the one `vitis -s` Python
session (`os.environ`, `glob`), not as separate shell commands (each extra shell call can fail transiently).

```python
import os, glob
xv = os.environ.get("XILINX_VITIS", "")          # the vitis binary self-configures this
templates = sorted("installed_aie_examples/" + os.path.basename(p) for p in   # or client.get_templates("AIE") once a client exists
                   glob.glob(os.path.join(xv, "installed_examples", "aie_examples", "*"))
                   if os.path.isdir(p))
print("XILINX_VITIS", xv, "TEMPLATES", templates)
```

Write paths inside a script with forward slashes, a raw string or `os.path.join`. In a normal string a
backslash such as `\U` or `\x` starts an escape sequence and breaks the script.

## Workspace setup (headless)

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
- Print the facts you need (`print("BUILD_RC", rc)`) and read them back. `build()` returns an int (0 = ok,
  1 = failed) and does not raise on a compile error, so the return code and `libadf.a` decide, not the
  absence of an error.
- Components are created as `<workspace>/<name>/`. Build output and logs are in
  `<workspace>/<name>/build/<target>/`: `libadf.a`, `build.log`, `AIECompiler.log` and `Work/`.
- On Linux, `vitis -s` exits with the status of the script: a normal end gives 0, `sys.exit(3)` gives 3, and an
  uncaught exception gives 1. On Windows, `vitis.bat` runs `python.exe` for `-s`, so the code is expected to
  follow; confirm it before you rely on it in CI.
- Don't trust the exit code alone. The Linux startup check can end the run with exit 0 and no script
  output (see *Startup check* in [`SKILL.md`](../SKILL.md)). Confirm that the expected `libadf.a` exists.
- The `hw` build can take many minutes. A shell tool's time limit can kill it, and then no artifact is
  produced. Give the call enough time, or start the run detached with its output redirected to a log. Then
  poll the log and check for the artifact. With stdout in a file Python buffers `print()`: use
  `print(..., flush=True)` to see script output early, and poll the logs under `build/<target>/` for progress.

## Continuity across runs

Each `vitis -s` run is a fresh process — Python locals don't persist. Carry state by
**component name / on-disk path**, not a live object, or run create → build → verify in one script:

```python
comp = client.get_component(name="my_aie")   # re-fetch by name in the next script
```

This line goes between setup and teardown, like the recipe calls.

## Quick reference

| | Linux | Windows |
|--|-------|---------|
| Run a script | `<install>/bin/vitis -s file.py` | `<install>\bin\vitis.bat -s file.py` |
| Settings script (optional) | `source <install>/settings64.sh` | cmd: `<install>\settings64.bat`; PowerShell: `$env:PATH = "<install>\bin;$env:PATH"` |
| Script on stdin | heredoc shortcut above | not available; use a script file |
| Keep the output | `> run.log 2>&1` | cmd `> run.log 2>&1`; PowerShell `*> run.log` |
| Paths in scripts | forward slashes, raw strings or `os.path.join` | same |
| Session | `create_client()` + `set_workspace()` (see "Workspace setup") + `dispose()` | same |
| Cross-run state | by component name / `libadf.a` path | same |

## What this does NOT cover

This is the **execution model** only (how to run the recipe headless). For the artifact contract
(inputs/outputs), see [`chaining.md`](chaining.md). `SKILL.md` holds the recipe; this file only
changes how it is invoked.
