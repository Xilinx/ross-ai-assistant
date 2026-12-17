<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# vai-compiler-options

Skill that iterates propose-flags -> compile -> validate to improve
a model's VAIML configuration. It is its own entry point -- start it by name;
see `SKILL.md` for the procedure.

Formerly `vai-flag-configuration`. That name stays as a thin alias skill,
`aliases/vai-flag-configuration/SKILL.md` in this bundle, installed as
`skills/vai-flag-configuration/`; it forwards here with the same arguments.

## Layout
- `SKILL.md` -- the procedure.
- `scripts/vai_profile.py` -- the Vitis AI product profile the template helpers
  take: EP config doc, the vaiml_config fields worth a compile, relevance
  policy, flag catalog location, capability device mapping, the VAIML summary
  and partition names, and the complete compile through `scripts/compile.py`.
- `scripts/compile.py` and the scripts it imports -- the complete compile,
  installed from the custom-op section's scripts so that this skill does not
  need the `vai-custom-op-implementation` skill.

A run writes into its work dir (`--work-dir`, default `./flag_opt_work`):
- `run_settings.json` -- the interview's answers. A later run in the same work
  dir gets a new file, `run_settings-<n>.json`; no settings file is ever
  overwritten.
- `findings.json` (or `findings-<n>.json`, beside its settings file) -- the
  flags the run requires and the values worth trying, each with its source.
- The run's outputs: the ledger, `optimization_summary.json`,
  `best/vitisai_config.json`, `gap_report.json`, `run_notes.md` (the skill's
  rules and the agent's log of the run) and one `iteration_<i>/` per
  iteration. A different run in the same work dir writes them to the next
  `run-NNN/` directory instead, with a copy of its settings file.

## Helpers in `vai-compiler-options-template`
The helper scripts ship in the `scripts/` folder of the
`vai-compiler-options-template` skill, which installs next to this one:
- `run_settings.py`, `select_flags.py`, `run_iteration.py` -- the loop: check
  the run settings, propose each iteration's flags, then compile, measure,
  record and decide whether to stop. `gap_report.py` writes what the best
  iteration leaves undone.
- `flag_catalog.py` -- enumerates legal non-default flags (the profile's
  config fields + the ``fe_args`` frontend flags the public catalog page
  publishes) and applies the relevance policy: flags that trade accuracy or
  change the runtime contract need consent, and flags that fight the selected
  objective are tagged (never dropped) with a cited reason. Use
  `proposable(...)` for candidates and `excluded_flags(...)` to explain a
  held-back flag.
- `ledger.py` -- records iterations (change proposal + config + results
  + the termination metrics from `evaluate_stop`), prevents repeats, picks the
  best, and writes a self-describing `result.json` per iteration.
- `offload_gap.py` -- reads the `CpuBecause` subgraphs from a compile's
  `*.chained_kernel.tosa.mlir` to report which ops are still on the CPU and what
  the compiler said about each, routing only on citable markers. Turns "maximize
  offload" into "close this specific gap".
- `spill_check.py` -- flags FM-driven L3 spills (FM footprint > device L2,
  per column: STX, `ve2-xc2ve3858`, `ve2-xc2ve3558` = 512 KB) from `DetailedSpillingAnalysis.csv`.
- `model_ops.py` -- censuses ONNX operator types and matches them to
  catalog flags (op-type-aware seed proposal); also inspects shapes/sizes
  pre-compile (`input_shapes`, `output_shapes` via shape inference,
  `large_layers`) for latency-bottleneck reasoning.
- `ai_analyzer_timing.py` -- board E2E / NPU / CPU split via the AI
  Analyzer SDK (`get_timing_dataframe_batch`); never parse raw `record_timer_*.json`.
- `normalize_timer_json.py` -- repairs schema-2.0 list timer files so the SDK reads them.
- `compile_probe.py` -- one compile, fast (`--mode capability`) or complete
  (`--mode compile`), with a usable failure report.
- `run_notes.py` -- `run_notes.md`: copies `SKILL.md`'s `## Rules` section
  into the run's notes and appends the agent's log entries.

## Reused building blocks
Components are named, not linked: the harness resolves a skill or agent by its
name. Scripts of a sibling skill are addressed relative to this skill's
directory, where the skills are siblings:
- Flag analysis: `vai-fe-args` skill.
- Compilation: `compile.py` in this skill's `scripts/` folder.
- Validation: `vai-perf-analysis` skill for offload % and SDK-backed operator
  metrics; `ai_analyzer_timing.py` in `vai-compiler-options-template` for board timing.

## Hand-offs removed
This skill no longer hands work to `vai-quantization-guide` or `vai-custom-op`:
it tunes compiler flags for the model as given. When CPU-resident ops remain,
the final report cites `gap_report.json` and names both entry points; start
them yourself if you need quantization or a custom op. A follow-up re-adds the
hand-offs.

## Transparency
Every proposal/decision cites source material the user can actually open --
`FlagSpec.path` (the shipped `fe-args.html` public catalog anchor), the published
Vitis AI EP-configuration doc, `DetailedSpillingAnalysis.csv`, the
`*.chained_kernel.tosa.mlir`, or SDK timing JSON from `ai_analyzer_timing.py` /
the AI Analyzer MCP server -- and explains the rationale for the choice.

## Setup (clean virtual environment)

Use the Python environment provided with Vitis AI to run the full workflow.
Vitis AI 6.4 provides Python 3.12. The `skill_requirements.txt` file lists
`onnx`, which the `vai-compiler-options-template` helpers need.

To develop or run the unit tests from a compiler source tree, use a separate
Python 3.12 virtual environment. Install `requirements-dev.txt` (`pytest`,
`pyyaml`, `pandas`, `jsonschema`), which includes `skill_requirements.txt`:

```bash
cd <this skill's directory>   # the one containing SKILL.md
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

When finished: `deactivate`.

> Running the actual **compile** and **profiling** steps (each
> `run_iteration.py` call of the loop) requires the
> **Vitis AI product environment** — the official Docker image or an equivalent
> install where `flexml`, `onnxruntime` with the `VitisAIExecutionProvider`, and
> `dlanalyzer` are already importable. Supply them via `--t <activate>` when using
> a product virtualenv, or run inside the Vitis AI container with no `--t`.
> The Vitis AI Docker image provides `onnx` but **does not ship pytest**; it is
> not where you run this skill's unit tests.

## Running the tests (compiler source tree only)

The **delivered skill bundle does not ship pytest or the test suite** — only
`skill_requirements.txt` (`onnx`) is installed with the skill.
`requirements-dev.txt` (`pytest`, `pyyaml`, `pandas`, `jsonschema`) and the tests under
`python/test/flag_configuration/` live in the **vitis_flexml source tree** for
skill development and CI, not in the ai_utils install.

From a vitis_flexml checkout, create the dev venv above, then from the
**repository root**:

```bash
python -m pytest --confcutdir=python/test -o addopts="" \
  python/test/flag_configuration/ -v
```

The repository root's `pytest`/`conftest.py` config pulls in unrelated plugins
(e.g. torch, xdist). `--confcutdir=python/test` skips the root `conftest.py`
but still loads the one under `python/test/flag_configuration/`, which these
tests need, and `-o addopts=""` drops the root's options, so the tests run
standalone. Do not expect this command to work inside the Vitis AI Docker image
unless you pip-install `requirements-dev.txt` there yourself (normally unnecessary).
