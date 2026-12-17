---
name: vmc-query-block-library
description: >-
  Dynamically introspect the Vitis Model Composer library (XilinxModelComposer). Use when the static vmc-aie-block-library / vmc-hdl-block-library reference is insufficient: to list a library block's mask parameters before adding it, find a block's exact library path by keyword (including trailing-space DSP IP names such as 'DDS Compiler 6.0 '), check which blocks exist at the installed VMC version, or classify AIE/HDL/HLS blocks by library path.
license: MIT
compatibility: Requires Vitis Model Composer 2026.1+ (2026.2 when MATLAB is R2026a) and Simulink Agentic Toolkit (SATK) 2026.11.a or later via the Agentic Toolkit Installer, with VMC loaded in MATLAB. addpath and satk_initialize are not required; if startup.m has them, ask the user to remove them (do not edit it). Depends on vmc-hdl-block-library, vmc-aie-block-library, vmc-hub-configuration, and vmc-setup.
metadata:
  author: "Rob Graessle"
  version: "1.1.3"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Query Block Library

This skill is for runtime introspection of `XilinxModelComposer` through `evaluate_matlab_code`. It does not edit the user's design model. For static hierarchy and common-block reference, use `vmc-aie-block-library` or `vmc-hdl-block-library` first. For placing blocks in a model, use `building-simulink-models` (`model_edit`). Drop down to this skill when:

- You need a library block's mask parameters *before* adding it to a model. (`model_query_params` works on instances in a model, not library entries.)
- The static reference doesn't list the block, or the user is on a different VMC release.
- You hit a name lookup miss and suspect a trailing-space gotcha (see below).

If `XilinxModelComposer` isn't loaded, `load_system('XilinxModelComposer')` first. Loading triggers some GUI-init warnings on certain blocks (e.g., FIR Compiler) — those are benign.

## Relationship to the SATK library knowledge graph

If the project has SATK's custom-library feature configured for `XilinxModelComposer` (a generated `.satk/library-kg/` index, produced via the `curating-library-kg` skill), prefer that index for block discovery and exact naming — it captures the trailing-space AXI-S names and is pinned to the user's installed VMC version. This skill's dynamic `find_system` introspection is the fallback: when no KG is configured, when the KG omits a block, or for one-off mask-parameter probing that the KG doesn't cover.

This skill never replaces the Library Setup gate. When `.satk/library-kg/` exists, prefer it for discovery and exact naming; use this skill for mask-parameter probing (`get_param` on library paths) and version-specific queries the KG does not cover.

## Query the library with the script

One call returns a JSON verdict with the exact library path (trailing space preserved; `path_literal` wraps it in brackets so the space is visible) and, for `params`, each mask parameter with its prompt, type and default, correctly paired through `Simulink.Mask.get`.

```matlab
addpath('<SKILL_DIR>/scripts');     % <SKILL_DIR> is the "Base directory for this skill" shown when the skill loaded
query_block('params', 'CIC Compiler')     % mask parameters of one block (name or exact library path)
query_block('find',   'fft')              % every library block whose name matches the keyword
query_block('exists', 'XilinxModelComposer/HDL/DSP/AXI-S/DDS Compiler 6.0')   % exact-path check
query_block('version')                    % installed Model Composer release
```

Run it exactly as written. `<SKILL_DIR>` is the "Base directory for this skill" path printed when this skill loaded, and the script is in its `scripts/` folder. Do not Glob, `ls` or Read to confirm the script exists, and do not read its source; a wrong path shows up as a MATLAB error.

Add `'Deep', true` to also search sublibraries and masked internals (slower). Read the JSON, not the raw MATLAB output:

| Field | Use |
|---|---|
| `verdict` | `FOUND`, `AMBIGUOUS` (several blocks match; pick one and rerun `params` with its exact path), `NOT_FOUND`, or `ERROR` |
| `results` | Blocks with `path`, `family`, `mask_type`, `trailing_space`; `params` adds `parameters` (name, prompt, type, default) |
| `first_failure` | The cause, verbatim. Fix that one thing |
| `next` | What to do next |
| `answer` | A draft of the final summary. Reuse its facts |

Use `results[].path` exactly as given with `add_block` / `model_edit`; do not `strtrim` it. Do not run `model_query_params` on a library path. The script loads the library once per call; the manual versions of these queries are in `references/manual-queries.md`.

## Trailing-space gotcha (DSP IP blocks)

Most of VMC's DSP wrappers around Vivado IP have a **trailing space** in their library block name, under both `HDL/DSP/AXI-S` and `HDL/DSP/Non AXI-S`. Both the set and the IP version numbers vary by VMC release, so enumerate dynamically (see below) rather than trusting a fixed list. Treat the trailing space as part of the block's library path when calling `add_block` / `model_edit.add_block`. The IP version numbers move between releases, so verify the exact path against the loaded library rather than typing one from memory:

```matlab
candidate = 'XilinxModelComposer/HDL/DSP/AXI-S/DDS Compiler 6.0 ';   % note trailing space
load_system('XilinxModelComposer');
paths  = find_system('XilinxModelComposer', 'SearchDepth', inf, 'Type', 'Block');
exists = any(strcmp(paths, candidate));
```

Compare full paths with `strcmp`, and do **not** `strtrim` the candidate — the trailing space is part of the real name, so trimming makes an existing block look missing. For the same reason, `find_system`'s `'Name'` filter needs the bare block name *including* its trailing space (`'DDS Compiler 6.0 '`), never a full library path; passing a path to `'Name'` matches nothing.

**The convention is not universal — do not tell the user it is.** Two documented exceptions on 2026.1:

- The same IP can appear both with and without the trailing space: `HDL/DSP/AXI-S/FIR Compiler <version> ` (trailing space) and `HDL/SSR/DSP/AXI-S/Vector FIR/FIR Compiler <version>` (none).
- The four Versal blocks sit in the same `HDL/DSP/AXI-S` sublibrary and have **no** trailing space: `Versal RF FFT`, `Versal RF Channelizer`, `Versal RF Data Converter`, `Versal LDPC Decoder`. So a user searching that folder cannot assume the rule applies to whatever they are reaching for.

Enumerate rather than assuming the convention holds everywhere.

To enumerate all current trailing-space paths in this VMC install:

```matlab
paths = find_system('XilinxModelComposer', 'SearchDepth', inf, 'Type', 'Block');
trailing = paths(endsWith(paths, ' '));
```

`find_system` on the library returns only the top-level linked blocks (283 on 2026.1). Add `'FollowLinks','on','LookUnderMasks','all'` to descend into sublibraries and masked internals (1099), at a noticeable cost in time.

## Classifying blocks

Classify a block by its **library path**: `XilinxModelComposer/HDL/...` is HDL and `XilinxModelComposer/AI Engine/...` is AIE. `query_block` reports this as `family`. `MaskType` does not identify the family. AIE blocks carry plain names such as `FFT`, `Mixer` or `Bitonic Sort`, or none, and only some HDL blocks end in `Block`.

`MaskType` is useful for two things:

| MaskType | Meaning |
|---|---|
| `<IP Name> <Version> Block` (for example `DDS Compiler 6.0 Block`) | Vivado IP wrapper; its library path has the trailing space |
| `Vitis Model Composer Hub` | The Hub block |

To find the Hub block:

```matlab
hubBlocks = find_system('XilinxModelComposer', 'SearchDepth', inf, ...
    'MaskType', 'Vitis Model Composer Hub');
```

## Version-agnostic queries

The `vmc-aie-block-library` and `vmc-hdl-block-library` skills are pinned to VMC 2026.1 documentation. To answer questions about the user's actual installed VMC version, prefer dynamic introspection:

```matlab
% Model Composer release on this MATLAB session
rel = xmcGetProductVersion();    % -> '2026.1'
```

`xmcGetProductVersion` ships as a mex under `Model_Composer/lib/` and is the reliable route.

**Do not use `ver('XilinxModelComposer')`** — it returns a 0×1 struct. `ver` only reports toolboxes that register a `Contents.m` under a matching directory name, and Model Composer does not, so the call yields nothing and looks like "VMC is not installed" rather than failing outright. There is also no `xmcVersion` function; do not guess at that name.

If `xmcGetProductVersion` is unavailable, read the install's own version file rather than parsing a path:

```matlab
verFile = fullfile(fileparts(fileparts(fileparts(which('xmcGetProductVersion')))), 'data', 'version.dat');
disp(fileread(verFile));    % 'default: 2026.1' / 'vitis: 2026.1'
```

Inferring the release from the install path (`fileparts(which('XilinxModelComposer'))`) works on a stock layout but breaks on a relocated or symlinked install, so treat it as a last resort.

If a static-reference path doesn't resolve via `find_system`, the library may have reorganized — re-query with a keyword search before reporting "block not found."

## Next

Use a resolved path with `vmc-hdl-block-library` or `vmc-aie-block-library`. Hub parameters are `vmc-hub-configuration`. Session setup is `vmc-setup`.
