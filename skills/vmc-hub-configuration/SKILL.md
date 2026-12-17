---
name: vmc-hub-configuration
description: >-
  Configure the Vitis Model Composer Hub block, which stores settings in two separate places - the Hub API (vmchub_set_param/vmchub_get_param) and the block mask (set_param/get_param). Use when setting SelectHardware (device target), FPGAClockPeriod, SimulinkSystemPeriod, SelectSubsystem, or ExportType, when setting codegen parameters such as CompilationType, ExportTypeV2, SubsystemType, SubsystemName, BlockHierPath, or exportDesign, when choosing model-level vs subsystem-level scope, when refreshing the Hub after a design change, or when troubleshooting Hub parameter errors. The Hub block is mandatory for all VMC designs (HDL, HLS, AIE).
license: MIT
compatibility: Requires Vitis Model Composer 2026.1+ (2026.2 when MATLAB is R2026a) and Simulink Agentic Toolkit (SATK) 2026.11.a or later via the Agentic Toolkit Installer, with VMC loaded in MATLAB. addpath and satk_initialize are not required; if startup.m has them, ask the user to remove them (do not edit it). Depends on vmc-query-block-library, vmc-setup, vivado-simulate-rtl, vivado-ip-configurator, vitis-vss-simulation, vitis-system, and vitis-aie-simulation.
metadata:
  author: "Rob Graessle"
  version: "1.1.2"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Hub Configuration

The Vitis Model Composer Hub block is mandatory for every VMC design. It keeps its settings in **two separate stores**, and which one a parameter lives in decides how you set it:

- The **Hub API** — `vmchub_set_param` (four positional arguments) and `vmchub_get_param` (three). Holds the device target, clocking, and export type.
- The **block mask** — ordinary `set_param`/`get_param`. Holds the code-generation parameters.

The two stores do not mirror each other. A few names exist in both and can hold different values at the same time, so writing one does not update the other. Neither store is "the" configuration; a correct setup writes to both.

`set_param` does **not** silently fail. If a parameter is not on the mask it raises `VMC Hub block (mask) does not have a parameter named X`. Trust the error messages — they are specific and worth reading.

This skill applies VMC Hub settings through a mix of SATK tools and targeted `evaluate_matlab_code` escape hatches. Follow `building-simulink-models` for generic Simulink editing (especially `model_edit` for block placement and `open_system` so the user sees live edits). Use this skill for the Hub's dual-store APIs and the atomic configuration script below.

## Prerequisites

- The user's MATLAB session has Vitis Model Composer loaded (i.e., MATLAB was started in the user's normal VMC-aware shell — `xmcStart` and AIE/HDL/HLS paths are already on the MATLAB path).
- SATK is installed with the Agentic Toolkit Installer (SATK-2026.11.a or later, the minimum for every vmc-* skill). `addpath` and `satk_initialize` are not required; if `startup.m` has them, ask the user to remove them (do not edit the file). Older installs and the manual `setupAgenticToolkit("install")` path are not supported here; `vmc-setup` reports the SATK version.
- A model is open and contains a Hub block. Use `model_overview` (Simulink toolkit MCP tool) to confirm; the Hub typically appears as `<model>/Vitis Model Composer Hub`.

If `vmchub_set_param` is not on the path, the user's MATLAB session does not have VMC loaded. Have them exit MATLAB and restart it from the shell their daily VMC workflow uses. Do not call `xmcStart` yourself, and do not tell them to run `satk_initialize`.

## Model visibility

Before configuring the Hub, ensure the target design model is open in the Simulink Editor. Follow `building-simulink-models` (use `open_system`, not `load_system`, for design models). `hub_configure` opens the model itself; for hand-written Hub calls, call `open_system(modelName)` in the same eval block first. The library exemption still applies: use `load_system('XilinxModelComposer')` only for library introspection (see `vmc-query-block-library`), never for the user's design model.

## Adding a Hub block

The Hub block is available from three library locations (all are the same block):

| Library path | Use case |
|---|---|
| `XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub` | General purpose (recommended) |
| `XilinxModelComposer/AI Engine/Tools/Vitis Model Composer Hub` | AIE designs |
| `XilinxModelComposer/HDL/Tools/Vitis Model Composer Hub` | HDL designs |

Add the Hub with SATK's `model_edit` (see `building-simulink-models` for `type` + `ReferenceBlock` from `.satk/library-kg/` when configured). Example operations:

[{"op":"add_block","type":"Vitis Model Composer Hub","ReferenceBlock":"XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub","name":"Vitis Model Composer Hub","ref":"hub1"}]

Then configure it with `hub_configure` (next sections).

## The 4-argument API

Both arg orderings are easy to swap, so use named identifiers in MATLAB and check before each call.

```matlab
% Set:  vmchub_set_param(hubBlockPath, scopePath, parameterName, value)
% Get:  value = vmchub_get_param(hubBlockPath, scopePath, parameterName)
```

| Argument | What it is |
|---|---|
| `hubBlockPath` | Full Simulink path to the Hub block, e.g. `'MyModel/Vitis Model Composer Hub'`. |
| `scopePath` | Where the parameter applies — either the model name (`'MyModel'`) or the codegen subsystem path (`'MyModel/CodeGenSubsystem'`). Each parameter accepts only one of the two; see the scope table. |
| `parameterName` | One of the Group 1 parameter names below. Group 2 parameters are not valid here. |
| `value` | String or numeric. Most parameters take strings (including numeric values like `'10'`). |

The first two arguments are both Simulink paths. Confusing them is the most common error. When constructing a call, name the variables `hubBlock` and `scope` and pass them in that order.

## Hub parameters

### Group 1 — Hub API only (`vmchub_set_param`)

Not present on the mask. `set_param` on these raises `does not have a parameter named X`.

| Parameter | Meaning | Scope | Default | Typical value |
|---|---|---|---|---|
| `SelectHardware` | Device / board / platform target | model | empty | `'xcvu9p-flga2104-2-i'`, `'VEK280'` — see SelectHardware section |
| `SelectSubsystem` | Code-gen targets a specific subsystem | model | `false` | `0` or `1` |
| `FPGAClockPeriod` | FPGA clock period in nanoseconds | **subsystem** | `10` | `'10'` (= 100 MHz) |
| `SimulinkSystemPeriod` | Simulink system period in seconds | **subsystem** | `1` | `'1/100e6'` |
| `Refresh` | Re-identify the codegen subsystem after a design edit | model | n/a | `1` — see Refreshing below |
| `IPHwDescLang` | HDL output language | unverified | — | `'Verilog'` / `'VHDL'` — see caveat |

> **`IPHwDescLang` is unverified.** UG1483 documents it, but it was rejected with `Specified parameter does not exist for the given subsystem` at both model and subsystem scope in every configuration tested on 2026.1. If you need it, set it through the Hub GUI and report what works.

### Group 2 — Block mask only (`set_param`)

The code-generation parameters. These have **no Hub API equivalent** — `vmchub_set_param` rejects them at every scope, so `set_param` is the only route.

| Parameter | Meaning | Observed default | Typical value |
|---|---|---|---|
| `CompilationType` | Compilation flow | `'HDLCompilation'` | `'HDLCompilation'`, `'VitisCompilation'` |
| `ExportTypeV2` | Export variant | `'IP Catalog'` | `'IP Catalog'`, `'GenXO'` |
| `SubsystemType` | Role of the target subsystem | empty | `'DUTNode'` |
| `SubsystemName` | Name of the target subsystem | empty | `'DUT'` |
| `BlockHierPath` | Full path to the target subsystem | empty | `[modelName '/DUT']` |
| `exportDesign` | Run export as part of generation | `'off'` | `'on'` / `'off'` |

### Group 3 — Present in both stores

| Parameter | Meaning | Typical value |
|---|---|---|
| `ExportType` | Export format | `'IP Catalog'`, `'Vitis Subsystem'`, `'AI Engines'`, `'HDL Netlist'` |

`ExportType` exists in the Hub API (subsystem scope) *and* on the mask, and the two are independent — setting one leaves the other unchanged, so the Hub and `get_param` can report different export types simultaneously. Which store `vmcGenerate` reads has not been established. `hub_configure` sets the Hub API copy. A mask-side `set_param` of `ExportType` is a separate write and does not update the Hub API value.

> **`CompilationType` is an alias trap.** In the *Hub API* the name resolves to the same field as `ExportType` and inherits its vocabulary — reading it returns the current export type, and writing the mask-legal `'VitisCompilation'` fails with `Invalid setting for the parameter CompilationType`. On the *mask* the same name behaves normally. Always set `CompilationType` with `set_param`, never `vmchub_set_param`.

## SATK tool routing

| Task | Tool | Why |
|---|---|---|
| Add Hub block | `model_edit` | Structural placement; autolayout and undo (`building-simulink-models`) |
| Group 1 Hub API (`vmchub_set_param` / `vmchub_get_param`) | `evaluate_matlab_code` | Hub API is not available through `model_edit` |
| Atomic configuration recipe (mask + Hub API + readback + `save_system`) | `evaluate_matlab_code` running `scripts/hub_configure.m` | Order-sensitive; one call, JSON verdict |
| Confirm Hub presence / topology | `model_overview`, `model_read` | SATK inspection tools |

## Configure the Hub (one call)

Run the script. It does the whole order-sensitive recipe in one `evaluate_matlab_code` call and returns one JSON object:

```matlab
addpath('<SKILL_DIR>/scripts');      % <SKILL_DIR> is the "Base directory for this skill" shown when the skill loaded
hub_configure('MyModel', 'Device', 'xcvu9p-flga2104-2-i', 'Subsystem', 'DUT', 'FreqMHz', 100, 'ExportType', 'IP Catalog')
hub_configure('MyModel', 'Read', true)      % read the current configuration only
```

Run it exactly as written. `<SKILL_DIR>` is the "Base directory for this skill" path printed when this skill loaded, and the script is in its `scripts/` folder. Do not Glob, `ls` or Read to confirm the script exists, and do not read its source; a wrong path shows up as a MATLAB error.

It opens the model in the editor first, then writes in the only order that works: mask store (`SubsystemName`, `BlockHierPath`, `SubsystemType`); `SelectHardware` set and read back (device-only form tried if the full part is not kept); `SelectSubsystem` and `Refresh` at model scope; `FPGAClockPeriod`, `SimulinkSystemPeriod`, `ExportType` at subsystem scope; `save_system`. It never runs code generation.

Read the JSON, not the raw MATLAB output:

| Field | Use |
|---|---|
| `verdict` | `CONFIGURED`, `READ`, `FAILED` (a Hub or MATLAB error), or `PRECONDITION_FAILED` (nothing was written: VMC not loaded, no Hub block, no such subsystem, or no `Gateway In` in it) |
| `first_failure` | The MATLAB message verbatim plus the statement that raised it. Fix that one cause. Do not retry blindly |
| `executed` | The exact statements that ran, in order. When the user asks for the MATLAB you ran, paste these |
| `readback` | Values read back from the Hub API and the mask. `ExportType` is two independent stores |
| `next` | What to do next |
| `answer` | A draft of the final summary. Reuse its facts |

If `addpath` is impossible, the same recipe by hand is in `references/manual-recipes.md` (standard recipe, `SelectHardware` probing, reading configuration). The design must contain a code-generation region bounded by `Gateway In` / `Gateway Out`; for whole-model generation leave `SelectSubsystem` at `0` and use the mask parameters only (`FPGAClockPeriod`, `SimulinkSystemPeriod` and `ExportType` are then not reachable at model scope).

## Scope: model-level vs subsystem-level

`scope` (the second argument) is not interchangeable — each Hub API parameter accepts exactly one. Passing the wrong one raises `Specified parameter does not exist for the given subsystem`.

| Parameter | Required scope |
|---|---|
| `SelectHardware` | Model — also readable through a subsystem scope |
| `SelectSubsystem` | Model |
| `Refresh` | Model |
| `FPGAClockPeriod` | Subsystem |
| `SimulinkSystemPeriod` | Subsystem |
| `ExportType` | Subsystem |

Do **not** try model scope first and fall back. Only `SelectHardware`, `SelectSubsystem`, and `Refresh` work at model scope; the rest require the subsystem path in every configuration, including whole-model code generation. Guessing costs a `Refresh` cycle and an error each time.


## Refreshing after design changes

Editing the design invalidates the Hub's cached identification of the codegen subsystem. Every subsequent subsystem-scoped read or write then fails with:

```text
Unable to identify the subsystem because the Simulink design has been modified.
To refresh the Hub block, run the below command:
vmchub_set_param('<model>/Vitis Model Composer Hub', '<model>', 'Refresh', 1)
```

Refresh at model scope (`vmchub_set_param(hubBlock, modelName, 'Refresh', 1)`), then continue. `hub_configure` does this for you.

Refresh after any structural edit — adding, deleting, or rewiring blocks — and before reading back subsystem-scoped parameters. It preserves values already written through the Hub API, so it is safe to call liberally; a redundant refresh is much cheaper than diagnosing the error. Model-scope parameters (`SelectHardware`, `SelectSubsystem`) are unaffected by the stale cache.

## Reading current configuration

`hub_configure('<model>', 'Read', true)` refreshes, then reads each parameter at the scope it requires and returns them in `readback`. By hand, see `references/manual-recipes.md`.

## Errors and fixes

**`Undefined function 'vmchub_set_param'`** — the MATLAB session does not have VMC loaded. Ask the user to restart MATLAB from their VMC-aware shell. Do not attempt to call `xmcStart` yourself, and do not tell them to run `satk_initialize`.

**SelectHardware readback differs from request** — invalid format. `hub_configure` already probes the device-only form; otherwise see `references/manual-recipes.md`, or confirm the exact device string from UG1483 / the user's project documentation.

**`VMC Hub block (mask) does not have a parameter named X`** — raised by `set_param`/`get_param` for a Group 1 parameter. It lives in the Hub API, not on the mask. Use `vmchub_set_param`.

**`Specified parameter does not exist for the given subsystem`** — three possible causes, in the order worth checking:

1. **Stale cache.** The design was modified since the Hub last resolved its target. Run `vmchub_set_param(hubBlock, modelName, 'Refresh', 1)` and retry. This is the most common cause and the easiest to miss.
2. **Wrong scope.** `FPGAClockPeriod`, `SimulinkSystemPeriod`, and `ExportType` need the subsystem path; `SelectHardware`, `SelectSubsystem`, and `Refresh` need the model name. See the scope table.
3. **Group 2 parameter.** `CompilationType`, `ExportTypeV2`, `SubsystemType`, `SubsystemName`, `BlockHierPath`, and `exportDesign` are mask-only and will never resolve through the Hub API at any scope. Use `set_param`.

If none apply, the design may have no synthesizable region for the Hub to target — confirm it contains a subsystem bounded by `Gateway In` / `Gateway Out`.

**`Invalid setting for the parameter X`** — the value is not in that store's vocabulary for that parameter. Most often `CompilationType` through the Hub API, where the name aliases `ExportType` and rejects `'VitisCompilation'`; set it with `set_param` instead.

**A value set through one API is not visible in the other** — expected, not a bug. The mask and the Hub API are separate stores. `ExportType` in particular holds independent values in each.

## Locking Hub settings (SATK block policy)

SATK's `configuring-block-policy` skill can mark `protectedParams` on a block in `.satk/block-policy.json` so the agent won't change critical values after they're configured.

**Caveat — coverage differs by store.** Block policy is enforced on the `model_edit` / `set_param` path, so it can plausibly protect the Group 2 mask parameters. Group 1 parameters (`SelectHardware`, `FPGAClockPeriod`, and the rest) are written through `vmchub_set_param`, a separate API that a `protectedParams` entry may *not* intercept. For those, the authoritative protection is still the set-then-readback verification that `hub_configure` performs. Confirm coverage against the installed SATK version before depending on it either way.

## Next

Query a block with `vmc-query-block-library` before trusting a static mask table. Session setup is `vmc-setup`. HDL library paths are `vmc-hdl-block-library`. AI Engine library paths are `vmc-aie-block-library`. After `hub_configure` reads back, HDL netlist handoff is `vivado-simulate-rtl` and IP Catalog handoff is `vivado-ip-configurator`. Vitis subsystem handoff is `vitis-vss-simulation` and `vitis-system`. AI Engine simulation handoff is `vitis-aie-simulation`.

## References

- [Vitis Model Composer User Guide (UG1483)](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide)
- [Hub Block Documentation](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide/Vitis-Model-Composer-Hub-Block)
