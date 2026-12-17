---
name: vitis-aie
description: Create and build a Vitis AI Engine (AIE) component/graph, headless with `vitis -s` (default) or optionally in the Vitis IDE. Use whenever the user asks to create or build an AIE / AI Engine component, kernel, or graph (from a shipped example or the user's own sources); a missing IDE tool is never a reason to decline - run headless. Create-only by default; the build (`comp.build(target=x86sim|hw)`) runs only when the user asks. Running the simulators (`x86simulator` / `aiesimulator`) is out of scope for this skill.
license: MIT
compatibility: Headless by default - `vitis -s` from any shell, agent or CI job with a Vitis 2026.1+ install. Optionally in the Vitis IDE (2026.2+), where the `runVitisPython` tool and its connected `client` can be used instead; 2026.1 does not ship the tool. Windows `vitis.bat -s` is unverified; the AIE build needs aietools, which the Windows install lacks, so build on Linux.
allowed-tools: runVitisPython shellExecute getFileContent writeFileContent
metadata:
  stage: beta
  version: "1.2.1"
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create AIE Component (headless `vitis -s`, or the Vitis IDE)

Headless is the default way to run this skill: put the Vitis Python API calls in a script file and run it
with `vitis -s`, from any shell, agent or CI job, with no IDE. Nothing else is needed to start: the script
creates its own client and workspace. The Vitis IDE is optional; see *In the Vitis IDE*.

## Run the recipes headless with `vitis -s`

Put the calls in a script file and run it with the `vitis` launcher from the install:

| OS | Command |
| --- | --- |
| Linux | `<install>/bin/vitis -s create_aie.py` |
| Windows | `<install>\bin\vitis.bat -s create_aie.py` (unverified; no `aietools`, so build on Linux) |

`<install>` is the Vitis folder that holds `bin/vitis` and `settings64.sh` (Windows: `bin\vitis.bat`,
`settings64.bat`). The full-path launcher sets up its own environment, so no settings script is needed.
Every script has the same frame, and the recipes below are scripts in this frame:

```python
import vitis
client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing Vitis workspace
# ... the calls from the recipe ...
vitis.dispose()                              # for the server this script spawned
```

- **Finding Vitis.** To locate `vitis` (Windows: `vitis.bat`), try in order: `$XILINX_VITIS` / `which vitis`
  (cmd: `%XILINX_VITIS%` / `where vitis.bat`; PowerShell: `$env:XILINX_VITIS` / `Get-Command vitis.bat`),
  a matching Vivado install, then the standard layouts: `<root>/<ver>/Vitis/bin/vitis` (2025.1 and later)
  with `bin\vitis.bat` on Windows. Only ask the user if none resolve. **Validate** the found `vitis` runs and
  report its version before use. Be **shell-agnostic**: don't assume Bash — invoke the shell explicitly (e.g.
  `bash -c "…"` on Linux, `powershell -Command "…"` on Windows) rather than Bash-only syntax/redirection (C
  shell will otherwise break discovery).
- **Inside the script**, resolve `$XILINX_VITIS` and discover examples in the same `vitis -s` run
  (`os.environ["XILINX_VITIS"]`, `glob`, `client.get_templates("AIE")`), not with separate shell probes. If a
  probe fails transiently, retry it once; don't treat it as a setup failure or restart the flow.
- **Output.** The script's `print(...)` output goes to the terminal. Print what you need to read back (the
  build return code, the `libadf.a` path).
- **Paths and script names.** Use `/` or raw strings for paths in scripts. Name scripts `create_aie.py`,
  `build_aie.py`, never after a Python module such as `platform.py`. Details, workspace setup, logs, exit
  codes and a fallback that runs the bundled Python directly: [`references/headless.md`](references/headless.md).

**A Vitis install is required.** If there is no Vitis install for `vitis -s` (and no IDE tool, see below),
stop and report that Vitis is required — never substitute hand-written Makefiles/CMake or hand-rolled
`aiecompiler`/`v++` scripts for a build.

**Startup check — verify the artifact, not the exit code.** The Linux launcher runs a startup check: it first
writes a 100 MB test file to `$HOME` (or to `$XILINX_VITIS_DATA_DIR` if set). If that write fails, it prints a
"minimum disk space" message and **exits 0 without running your script**. Workaround:
`export XILINX_VITIS_DATA_DIR=<dir with space>`. Confirm the expected artifact (`libadf.a`) exists before
continuing — don't trust the exit code alone.

> **Docs on tap (optional).** If a URL-based AMD documentation MCP is reachable, query it to
> decode an error/warning, debug unexpected behavior, or look up a device/BIF/AIE/API detail
> this skill's references don't cover. Prefer the bundled references
> for the common cases; reach for the doc MCP on errors and the long tail.

## Preconditions

- A Vitis install and a workspace folder: the script's `create_client()` / `set_workspace()` provide the
  session (see [`references/headless.md`](references/headless.md), "Workspace setup").
- Sourced Vitis environment (the full-path launcher sets it up) so `aiecompiler` is on `PATH` for the build.
- A **target with an AI Engine**: a device **part** for standalone AIE (e.g. vck190
  `xcvc1902-vsva2197-2MP-e-S`), or an **AIE-capable extensible base platform** `.xpfm` for
  integration. Board-shortcut / embedded platforms do **not** expose the AI Engine.

## Running long builds

- **Give the call enough time.** `x86sim` builds are fast; **`comp.build(target="hw")`** (the aiesim compile)
  is **long** — budget 1800–3600 s, started detached with its output in a log
  ([`references/headless.md`](references/headless.md#output-logs-and-exit-codes)).
- **Keep output concise.** Print only what you need; don't dump full build logs.

## Boundary — build with `comp.build`; simulation is out of scope

`comp.build(...)` is a **Vitis API call** → run it in a `vitis -s` script. It produces `libadf.a`.
**`x86sim`** is the functional build target (fast); **`hw`** is the cycle-accurate build target (**long**;
see *Running long builds*).

**Build only with `comp.build(...)`** — never with a hand-written Makefile/CMake or direct
`aiecompiler`/`v++` commands.

**Simulation (`x86simulator` / `aiesimulator`) is not part of this skill.** It creates and
builds the component (producing `libadf.a`); tell the user a simulation run is a separate step
after a build (`aiesimulator` needs a `hw` build).

**Not part of this skill:** writing kernel/graph code or aie.cfg contents, running simulators,
DRC/AIESim failure diagnosis, profiling/trace, board bring-up. Say so and ask for sources or a
shipped example.

## Workflow (create; build when prompted)

```
- [ ] 0. Locate Vitis (see *Finding Vitis*); every step below is a `vitis -s` script
- [ ] 1. Parse request -> name, part/platform, template or sources, build target; note whether the user asked to BUILD
- [ ] 2. CREATE the component (create_aie_component). Report it (created, unbuilt).
- [ ] 3. Import the user's sources (Mode B) and set the top-level file, if any.
- [ ] 4. BUILD only when asked, only via comp.build(target="x86sim" | "hw") -> VERIFY (rc == 0 AND libadf.a) -> report.
```

**Create only unless asked to build.** On a "create"/"make" request, create the component and
**stop — do not build**. Run `comp.build(...)` only when the user asks to build/compile (a
separate follow-up) or asks to create *and* build in one go. Import user sources **before** any
build.

> **Downstream needs a BUILT component.** A created-but-unbuilt AIE component has no `libadf.a`;
> the integration/link step needs one, so **offer to build an unbuilt component (ask +
> approve) before linking it** — never silently. If the request also asks for the link step, report the
> component as created (not built), offer the build, and name the link as the next step.

**Prefer a shipped example (Mode A first).** When the user asks for a "simple" / "example" /
unspecified AIE component, pass a **shipped example as
`template="installed_aie_examples/<name>"`** (Mode A; a bare `<name>` fails) — the component is
created complete (sources + `data/` + top), needs **no `import_files`**. Discover the ids with
`client.get_templates("AIE")` (e.g. `installed_aie_examples/simple`,
`installed_aie_examples/simple_chained`, …).

**Mode B imports the user's own sources** (kernel/graph/app files they supply): create with
`template="empty"`, then `import_files` + `update_top_level_file` (expected layout:
[`references/aie-build-sim.md`](references/aie-build-sim.md) "Add sources"). If the user has no
sources (e.g. "a matrix multiply AIE component"), don't hunt through `installed_examples` or
write kernels: say that writing kernel or graph code **is not part of this skill** and ask for
their sources or a shipped example.

**Never scavenge unrelated workspace sources for a "simple" component.** Create it from the
shipped example (`template="installed_aie_examples/simple"`) — do **not** import graph sources
from another component that merely happens to be in the workspace (e.g. a leftover
`aie_sys_design`). The same request must yield the same design regardless of workspace contents;
scavenging silently changes the graph (extra PLIOs → forces extra kernels downstream).

**For a component destined for integration, name its PLIOs.** The shipped `simple` example
creates PLIOs **unnamed** (`input_plio::create(plio_32_bits, "data/input.txt")`), so an
integration `stream_connect=` has no stable name to target. Either add explicit names in one
edit — `input_plio::create("DataIn1", plio_32_bits, "data/input.txt")` /
`output_plio::create("DataOut1", …)` — or read the compiler-generated name from the built graph
(`build/<target>/Work/`, e.g. `aie_control_xrt.cpp`) and use it verbatim. Match the PLIO count to the
kernels the link will connect (a `mm2s`+`s2mm` design wants exactly one input and one output).

**Mode B staging:** import straight from the user's source dir;
otherwise use one staging dir and `shutil.rmtree` / `rm -rf` it right after `import_files`
returns (it copies the sources into the component).

**If the name already exists:** **no `--clean`** — do not delete an existing component. Pick a new
`name`, build the existing one (`client.get_component(name=...)` → `.build(...)`), or ask the user whether
to remove it.

### Choosing an AIE target

An AIE component needs a target that **has an AI Engine** (Versal AI Core / AI Edge / Gen2, Premium VP2502/VP2802, RF).
Use a device **`part`** for standalone AIE (simplest, always works for create/compile);
use a **`platform`** only for an AIE-capable **extensible base** platform (integration).
Do **not** create an AIE component on a non-AIE target. A non-AIE **platform** (e.g.
`kv260_base`) is refused at create; a non-AIE **part** (Kria/ZynqMP) is **accepted** at
create but yields a component that only fails later at build; Versal parts without AI Engines
(e.g. VP1202/VM1802) are also accepted at create. So **check eligibility before
creating**: if the requested part/platform has no AI Engine (see the table below), don't
create or build — report the eligible targets and ask which to use.

**Eligible AIE targets** (base-platform names vary by release, and `create_aie_component` refuses
a platform without AI Engines):

| Board / family | Device part (for `part=`) | AIE-capable base platform(s) (name; `platform=` takes its `.xpfm` path) | AI Engine |
|---|---|---|---|
| vck190 — Versal AI Core Gen1 | `xcvc1902-vsva2197-2MP-e-S` | `vck190_base`, `vck190_base_dfx`, `xilinx_vck190_base_202620_1`, `xilinx_vck190_base_dfx_202620_1` | AIE1 |
| vek280 — Versal AI Edge Gen1 | `xcve2802-vsvh1760-2MP-e-S` | `vek280_base`, `xilinx_vek280_base_202620_1` | AIE-ML |
| vek385 — Versal AI Edge Gen2 | `xc2ve3858-ssva2112-2MP-e-S` | `vek385_base` | AIE-ML v2 |
| vrk160 — Versal RF | `xcvr1602-vsva2488-2MP-e-S-es1` | `vrk160_base` | AIE1 |
| kv260 — Kria/ZynqMP | ❌ no AI Engine | ❌ `kv260_base` is rejected | none |

`platform=` takes the full path of the platform's `.xpfm`, e.g.
`os.path.join(os.environ["XILINX_VITIS"], "base_platforms/vck190_base/vck190_base.xpfm")` for an installed
base platform. A bare name such as `vck190_base` fails with "The Platform '<...>/vck190_base' does not exist in the repository".

The `-es1` part needs `VITIS_ENABLE_BETA_DEVICES` (e.g. `"xcvr1602*"`) set in the environment Vitis
starts from (set it in the shell before `vitis -s`; in the IDE, restart the IDE with it); otherwise create
fails. The production part
`xcvr1602-vsva2488-2MP-e-S` needs no variable.

The table lists boards; other parts in the families above (e.g. Premium VP2502/VP2802) are
eligible too.

Confirm live before relying on it: in a script, `print([p for p in client.list_platforms()])` (and inspect
for the AIE-capable base platforms); what you pass to `platform=` is still the `.xpfm` path.

### Inputs

| Parameter | Required | Notes |
|-----------|----------|-------|
| `name` | Y | AIE component name |
| `part` **or** `platform` | Y (exactly one) | device part for standalone; AIE-capable `.xpfm` for integration |
| `template` | N (`empty`) | `empty` (default; `empty_aie_component` is equivalent) or `installed_aie_examples/<name>` |
| source import | N (Mode B) | `comp.import_files(...)` + `comp.update_top_level_file(...)` |

See [`references/aie-build-sim.md`](references/aie-build-sim.md)
(create/compile details and gotchas).

## The recipe (create → import; build when prompted)

Each block is a script in the frame above. Run it with `vitis -s <file>.py`. Each run is a fresh
process, so the build script re-fetches the component by name.

```python
# create_aie.py - CREATE (default, standalone part-based). Exactly one of part= / platform=.
import vitis
client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing Vitis workspace
comp = client.create_aie_component(
    name="my_aie", part="xcvc1902-vsva2197-2MP-e-S", template="installed_aie_examples/simple")
print("AIE_CREATED (unbuilt)", comp)

# MODE B (optional): create with template="empty" instead, then import the user's sources and set the top — BEFORE building.
# comp.import_files(from_loc="/src")   # no files=: copies the whole folder, subdirs kept
# comp.import_files(from_loc="/src", files=["my_aie.cpp","my_aie_graph.h","my_aie_app.cpp"],
#                   dest_dir_in_cmp="src")   # files= lands flat: in the component root, or dest_dir_in_cmp
# comp.import_files(from_loc="/src", files=["input.txt"], dest_dir_in_cmp="data")   # stimulus goes to data/
# comp.update_top_level_file(top_level_file="src/my_aie_app.cpp")
# top_level_file is relative to the component root and MUST be the path where the import put the
# file, so include the dir you imported into: with dest_dir_in_cmp="src", set it to "src/<top>.cpp".
# A wrong path either raises "Top level file '<...>' does not exist" at once, or is accepted and the
# build then returns 1 with "No rule to make target '<...>/<top>.cpp', needed by 'libadf.a'" in
# build/<target>/build.log. Either way, fix the path and re-run update_top_level_file.
vitis.dispose()
```

```python
# build_aie.py - BUILD, only when the user asks to build/compile, only via comp.build.
# target is "x86sim" (functional) or "hw" (aiesim). To create and build in one run, put the create calls
# above before this block in the same script; the component must have graph sources (an
# installed_aie_examples/<name> template, or Mode B after import_files). An `empty` component fails
# with "No graph file present for the build."
import os
import sys
import vitis
client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # the workspace that holds my_aie
comp = client.get_component(name="my_aie")
target = "x86sim"
rc = comp.build(target=target)

# VERIFY: build rc plus the libadf.a archive in build/<target>/.
libadf = os.path.join(client.get_workspace(), "my_aie", "build", target, "libadf.a")
ok = rc == 0 and os.path.isfile(libadf)
print("BUILD_RC", rc, "LIBADF", libadf, "OK", ok)
vitis.dispose()
sys.exit(0 if ok else 1)                     # exit non-zero on a failed build
```

**Trust the evidence:** the build succeeded only if `rc` is 0 **and** `libadf.a` was produced.
Outputs land in `<workspace>/<name>/build/<target>/`: `libadf.a`, `build.log`, `AIECompiler.log`
and `Work/`.
The build sets the work directory itself (`build/<target>/Work`). A `workdir` key in the `[aie]`
section of the component's cfg (including a swapped-in user aie.cfg) makes the build fail with
"Options '--work_dir' and 'aie.workdir' cannot be specified at the same time"; remove that key.

## Chaining

**Produces** an AIE component in the workspace, referenced **by name**; its `libadf.a`
exists **only after a build**. Hand off **by component name** (prefer
`client.get_component(name=...)` in the next script), not the live `comp` object.
See [`references/chaining.md`](references/chaining.md) for the artifact contract (inputs/outputs).

## Reporting to the user (keep it brief)

One-line status + a compact table; no narration of tool steps, no log echoes.

```
✅ AIE component <name> created (not built)        # after CREATE only
✅ AIE component <name> built successfully         # after BUILD

| Property | Value |
|----------|-------|
| Component | <name> |
| Target | <part or platform> |
| Template | <template> |
| Build target | <x86sim / hw> |
| libadf.a | <path — only after a build> |
| Build status | Not built  /  SUCCESS ✅ |
```

Follow-up: after create, "Build it (x86sim or hw)?"; after a build, report the component name
and `libadf.a` path. On failure: one line + the rc and the log path (`<workspace>/<name>/build/<target>/build.log`; compiler log `AIECompiler.log` in the same dir).

## In the Vitis IDE (optional)

The `runVitisPython` tool exists in the 2026.2 IDE. The 2026.1 IDE does not ship it, so use headless there.

If the tool is in your tool set, you may run the same calls through it instead of a script. It runs in a
dedicated agent console and returns the captured stdout/stderr. It executes against a `client` that is
already connected to the IDE's open workspace; `vitis` and `xsdb` are imported
(`hsi` is not: `import hsi` first). Send the recipe body without the frame: do **not** `import vitis`, `create_client`, `set_workspace`,
`getActiveComponentLocation` or `vitis.dispose()` (the tool refuses `dispose`). REPL state persists across
calls, and the created component appears live in the Components panel.

- **Workspace.** The tool uses the IDE's open workspace. A headless script that spawns its own server must
  use another folder (an open IDE holds the lock on its workspace), or attach with
  `vitis.create_client(port=N)`; when attached, skip `set_workspace` and `dispose`.
- **Every call prompts for confirmation** (Allow/Deny, with an "always allow" option), queries included —
  expected; don't route around it.
- **Output is truncated** (~20k, head+tail). If the last top-level statement is an expression, its `repr`
  is echoed (unless it is `None`); nothing else is echoed, so `print(...)` what you need.
- **Set `timeoutSeconds` per operation.** It is **one fixed wall-clock limit per call** (default **180s**;
  streaming output does not extend it). On expiry the call is interrupted and, if it doesn't stop within
  ~15s, the console restarts and **REPL state is lost**. Pass ~60 for quick queries, a few hundred for
  create/import, the *Running long builds* budget for **`comp.build(target="hw")`**. If a `hw` build may outlast the limit, run
  it headless with `vitis -s`.
- **IDE view may need a manual refresh.** If the user doesn't see the new component, tell them to click
  **Refresh** in the Component Explorer; no API repaints the panel, so don't claim one can.
  `client.get_component(name=...)` and the on-disk `libadf.a` are the source of truth.
- A missing `runVitisPython` is never a failure. If it is absent, or a call errors with "tool not found",
  run the same calls headless. Never decline or say the skill only works inside the IDE.
