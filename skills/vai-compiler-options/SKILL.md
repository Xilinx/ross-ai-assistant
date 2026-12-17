---
name: vai-compiler-options
description: Iteratively improve the VAIML compilation configuration for an ONNX model.
  Analyzes the model and the flag catalog, proposes a non-default vitisai_config.json,
  compiles it, validates NPU offload (and board inference time when available), and
  loops until the user's stop condition is met. Use when the user wants to tune compiler
  flags, improve NPU offloading, or reduce inference time for a model. Formerly named
  vai-flag-configuration.
allowed-tools: Bash, Read, Grep, Glob, Write, Edit, Agent
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires the Vitis AI 6.4+ Python environment (Python 3.12 for Vitis
  AI 6.4).; requires skills vai-compiler-options-template, vai-fe-args, vai-perf-analysis,
  vai-value-range-narrowing
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Compiler-Options Skill

## Description

Improves a model's VAIML configuration in a loop: **(1) propose flags -> (2)
compile -> (3) validate**, repeating until the user's stop condition is met or
no further improvement is possible. This skill owns the interview, the Vitis
AI knowledge (the product profile, the documentation, the devices and the
board), the run's inputs and the final report. The loop itself belongs to the
`vai-compiler-options-template` skill: its CLIs `select_flags.py` and
`run_iteration.py` choose the flags, compile, measure, record every iteration
and decide when to stop.

## Rules

These rules hold for the whole run, in either mode; the other sections of
this SKILL.md give the details.

The first group holds the rules that runs have broken most often; read
it first, and again after a context compaction.

### Never break these

- **A failed or declined change counts as tried.** Never retry a failed
  compile or propose its changes again, and never offer a declined change
  again.
- **The user's flags.** Every flag the user's config sets stays as the user
  set it until the run unlocks the user-set flags (a record with
  `"unlocks_user_flags": true`). Never drop, reset, or silently omit a
  user-provided value otherwise; only an analysis setting, a required value or
  a protected value replaces one, and the report says so.
- **Exclusions.** A flag the user leaves out during the run goes into the next
  proposal's call as `--exclude <flag>=<reason>`, with the user's reason;
  never edit the settings file, and never change an excluded flag. Say who
  left each flag out, the user or you: a flag that you or the relevance policy
  held back is not the user's exclusion.
- **The model stays as given.** Never reduce or prune the original ONNX to a
  compileable sub-network. Never quantize the model or create a custom op:
  name `vai-quantization-guide` or `vai-custom-op`, which the user may start
  separately, and never start them yourself. A general custom op's
  `op_config` YAML comes from the user; never author one or substitute
  another file.

### All other rules

- **Interview first.** Settle the objectives, mode and stop metrics for this
  run before Phase 0 or any compile; do not assume them from earlier
  conversation.
- **Phase 0 is a gate.** Never start `run_iteration.py`, or any compile but
  the board pre-flight's, before the Pre-Compilation Analysis report has been
  shown to the user.
- **The board.** The only board commands allowed are `scripts/run_on_board.py`
  next to this skill, with the options its `--help` lists, and a runner or
  command the user named. Never write, assemble or adapt a board runner, a
  board-side script, a serial-console script, or a login or credential probe
  yourself, and never reuse scripts found on the boardhost. For a latency
  goal, only begin iterating once a board run succeeds; never start or mark an
  iteration 0 "complete" for a latency goal you cannot measure this run.
- **The objectives.** The objectives the user selected, in priority order,
  decide the best iteration (`Ledger.best(objectives)`); never reorder them.
  Push-to-CPU is a latency means, not an objective.
- **Up to three flags per iteration.** The loop never changes more than three
  flags at once, in either mode, and an iteration that changes `tp_size`,
  `optimize_level` or `preferred_data_storage` changes no other flag.
- **Only the public surface.** Propose no flag outside the public catalog, and
  give each proposal its citation and rationale; a proposal without them is
  incomplete. Never enable an accuracy-trading (`needs-consent`) flag on the
  user's behalf in autonomous mode.
- **The mode.** In human-in-the-loop mode, present each proposal and wait for
  approval before compiling. In fully autonomous mode, show it and go on
  without asking.
- **Stop.** Repeat until `should_stop` is true, and quote the recorded
  `reasons`; do not judge by eye whether an iteration improved. A failed
  iteration never stops the run by itself. In human-in-the-loop mode, also
  stop when the user says so.
- **The loop's tools.** Give every call of a run the same inputs, and never
  edit a ledger by hand.
- **The run notes.** Keep `<run_dir>/run_notes.md` as SKILL.md's *Run notes*
  says: read it, these rules first, before each proposal and after a context
  compaction, and add to its log after every iteration and every decision.

## Parse Arguments

This skill expects arguments in this form:

```
--model <onnx> [--t <activate>] [--device <ep-device-id>] [--vitisai-config <json>] [--board] [--work-dir <dir>] [--spill-workdir <dir>]
```

- `--model <path>`: **(MANDATORY)** ONNX model to optimize.
- `--t <path>`: **(OPTIONAL)** product virtualenv activate script. Omit when running
  inside the **official Vitis AI Docker image** or another pre-provisioned install
  where `flexml`, `onnxruntime`, and `dlanalyzer` already import. Do NOT search the
  filesystem for an activate script when `--t` is absent.
- `--device <value>`: **(OPTIONAL, no default)** target for `vaiml_config.device`
  when generating a config. If omitted, take `device` from `--vitisai-config` or
  ask the user — never assume `stx` or any other part. Use the full part ID from
  the **Supported Devices for Compilation** table in the public Vitis AI docs
  (values like `ve2-xc2ve3858`, `ve2-xc2ve3558`, …). Pass a name the user
  typed only when `ProductProfile.resolve_device(device)` returns one of those
  IDs. The published profile does not map nicknames, so an unresolved name
  means you ask for the full ID. VAIP may normalize or override the value for
  the active product context — echo back what the compile actually used.
- `--vitisai-config <path>`: **(OPTIONAL)** starting `vitisai_config.json`. When
  given, **load it and treat every flag already set there as fixed** at first:
  the loop carries them into every iteration and adds or tweaks only other
  flags. Only when the run stalls do these user-set flags become open for
  overwrite, and only with values that the catalog or the public documentation
  offers; a flag without such a value stays as the user set it. A value that
  `vai-fe-args` requires, and the analysis setting `keep_outputs: true`,
  replace a different user value from the first compile on, and the final
  report says so. Never drop, reset, or silently omit
  a user-provided value otherwise. The file must include top-level `target` and
  `targets`; a file containing only `passes` is incomplete and makes VAIP
  target discovery fail. When omitted, the loop starts from the complete
  baseline config shown below.
- `--board`: **(OPTIONAL)** a board run is available; enables the inference-time
  objective.
- `--work-dir <path>`: **(OPTIONAL, default: ./flag_opt_work)** where the run's
  inputs and outputs are stored. The first run writes there directly; a
  different run in the same work dir writes to its next `run-NNN/` directory.
- `--spill-workdir <path>`: **(OPTIONAL)** an existing compile output dir that
  already contains a `DetailedSpillingAnalysis.csv`. The run reads the spills
  from it when its own compiles leave no spill report.

Skill directory: the directory containing this SKILL.md (referred to as
`<skill_dir>`).

The loop's CLIs (`run_settings.py`, `select_flags.py`, `run_iteration.py`,
`final_report.py`) and
the helper scripts this skill runs (`flag_catalog.py`, `compile_probe.py`,
`offload_gap.py`, `model_ops.py`, `spill_check.py`, `ai_analyzer_timing.py`,
`normalize_timer_json.py`, `ledger.py`) ship in the `vai-compiler-options-template`
skill. Before running any snippet below, set `VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS`
to the scripts directory of that skill. It is installed in the same `skills/`
directory as this skill, so the variable is `<skills>/vai-compiler-options-template/scripts`,
where `<skills>` is the directory that contains `<skill_dir>`. Set it in every
shell command that uses it; a variable set in one tool call is gone in the
next. Its SKILL.md describes the loop in the sections *Inputs*, *The loop*,
*Choosing flags*, *Compile and measure*, *Stop* and *Outputs*; read them
before the first call.

This skill's own `scripts/vai_profile.py` is the Vitis AI product profile: the
EP configuration doc, the vaiml_config fields worth a compile, the relevance
policy, where the flag catalog lives, the VAIML summary and partition names and
how to run a complete compile. Load it once and pass it to the helpers:

```python
import os, sys
sys.path.insert(0, os.environ["VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS"])
from flag_catalog import load_catalog
from product_profile import load_profile
PROFILE = load_profile("<skill_dir>/scripts/vai_profile.py")
```

## Environment Setup Convention

Wherever a bash snippet shows `<ENV_SETUP>`: if `--t <path>` was given, replace
it with `source <path> 2>/dev/null &&`; otherwise omit the token. Never
auto-detect an activate script.

## Transparency: cite sources and explain choices (ALWAYS)

Every recommendation, proposal, or decision you present MUST include both:

1. **The source material, when available** -- a source the user can actually
   open. For flags, this is `FlagSpec.path` from `flag_catalog.py`, which
   resolves to whatever exists in the current installation: the shipped
   public flag catalog anchor (`fe-args.html#fe-flag-<name>`). For validation, cite
   the SDK timing JSON from `ai_analyzer_timing.py` and the
   extract from the `vai-perf-analysis` skill (which reads the AI Analyzer MCP
   server — never raw timer JSON or on-disk operator_metrics);
   for spilling, the `DetailedSpillingAnalysis.csv` path; for the offload gap,
   the `*.chained_kernel.tosa.mlir` path. For the result of another skill
   (`vai-fe-args`, `vai-perf-analysis`), cite that skill by name.
2. **The rationale for the AI's choice** -- why this flag or iteration, in
   plain language, grounded in the cited source (e.g. the flag's `description`,
   the offload/latency numbers, the spill driver).

If no source material exists for a claim, say so explicitly ("no source
available; this is a heuristic") rather than presenting it as authoritative. A
proposal without a citation and a reason is INCOMPLETE -- do not present it.

> **Cite only what the user can open.** Prefer, in order: the public Vitis AI
> documentation below; `fe-args.html#fe-flag-<name>` via `FlagSpec.path`; files
> in the user's own work/compile directory; and the scripts of this skill and of
> `vai-compiler-options-template`.

### Authoritative documentation sources (cite these first)

For any `vaiml_config` / EP-config option, cite the **AMD Vitis AI EP
Configuration File** doc -- it is the authoritative public source for types,
supported values, and defaults -- with the specific anchor:

- Base URL:
  <https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-config-file.html>
- `optimize_level` (1/2/3; default 2; O3 builds on a better `tp_size` of an earlier
  iteration, never in the same one; **never propose O1**
  for latency/QoR — it disables L1/L2 chaining and is slower than O2/O3 by
  design; a user-set O1 stays protected until the run unlocks user-set flags):
  `#optimize-level`
- `dp_size` (data parallelism; 1-6 on `ve2-xc2ve3558`, 1-9 on `ve2-xc2ve3858`;
  default 1): `#dp-size`
- `tp_size` (tensor parallelism; 0-6 / 0-9; default 0 = auto, resolves to 6 on
  `ve2-xc2ve3858`): `#tp-size`
- `threshold_gops_percent` (0-100; **default 2**; EP `#threshold-gops-percent`):
  VAIP drops partitions whose GOPs share is below this percent. Relative GOPs
  can help rank compute-heavy operators, but **they are not a proxy for
  relative E2E latency**. With the default 2%, the extremes below are uncommon;
  they show up more often at 5–10%+.
- `keep_outputs` (bool; default false in the EP doc; **always true** in this
  skill: the loop sets it in every iteration, over a user's `false`, because it
  reads the retained vaiml dir's MLIR/spilling/partition artifacts):
  `#keep-outputs`
- `preferred_data_storage` (`auto` | `vectorized` | `unvectorized`; default
  `auto`): `#preferred-data-storage` — prefer **vectorized** for conv and stencil
  reductors (MaxPool, AveragePool, GlobalAveragePool); **unvectorized** for
  GEMM/MatMul-heavy graphs
- `device` (mandatory; EP doc string, e.g. `ve2-xc2ve3858` for XC2VE3858):
  `#device` — full list in
  [Supported Devices for Compilation](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/compiling.html#supported-devices-for-compilation)

When you propose one of these, cite the doc anchor AND state the value + default
from it.

## Board timing via the AI Analyzer SDK (never raw timer JSON)

All inference-time numbers come from the **AI Analyzer SDK**, not from hand-parsed
`record_timer_*.json`, `board_run.log` medians, or on-disk `operator_metrics`
exports. Raw files lie (schema-2.0 list timers read empty), double-count (summing
the timing dataframe), or inflate E2E (`run.py` perf_counter vs board VAIP).

**Primary script** (ships with `vai-compiler-options-template`).
`run_iteration.py` times every board run of an `e2e_latency` or `npu_latency` run
this way, on the
settings' `board.timing_dir`, and writes `iteration_<i>/sdk_timing.json`. Run
it yourself in the board pre-flight, to prove that the board run leaves timing
the SDK can read:

```bash
MPLBACKEND=Agg python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/ai_analyzer_timing.py" \
  <board_work_dir> --product-profile <skill_dir>/scripts/vai_profile.py \
  -o <board_work_dir>/sdk_timing.json
```

`measure()` / the CLI returns:

| Field | Meaning |
|---|---|
| `board_e2e_ms` | **Primary latency**: the SDK `Inference N` row (host + device), emitted only when `sdk_status` is `OK` |
| `board_e2e_usec` | The same E2E in microseconds (`board_e2e_ms * 1000`); the loop records it as the iteration's latency |
| `npu_layer_ms` + `pm_load_ms` | Device timeline (kernels + program loads) |
| `npu_inference_ms` | Estimated NPU device time for the full input batch across all dispatches. Recorded as `npu_inference_usec` and used for `npu_latency`. Unavailable when the SDK rows do not establish dispatch coverage |
| `npu_device_total_ms` | `npu_layer_ms` + `pm_load_ms` for the dispatches shown on the SDK device timeline. Recorded as `npu_time_usec` for diagnostics, never used for ranking |
| `cpu_only_ms` | **E2E − `npu_device_total_ms`**. This residual includes unreported device work when the frame omits dispatches; do not read it as host time in that case |
| `cpu_host_rows` | Top CPU-timeline SDK rows — use before mapping an op-type flag |
| `partition_median_ms`, `board_ms` | Cross-checks only (VAIP partition timers, `board.log` VART line) |

The cross-checks are **expected to disagree** with `board_e2e_ms`, and a lower
number there is not a reason to prefer it: `partition_median_ms` and the EP-side
`vaiml_par_*` row time the partition call, not the inference, so both exclude the
host pre/post work that `Inference N` includes.

One inference consumes the whole input batch. A dispatch may process only
part of that batch, with multiple replicas running in parallel. For example,
when a batch of 48 is split across eight dispatches of six items each, the
NPU objective uses the time for all eight dispatches, without dividing by
48. When the device timeline shows one dispatch, `npu_inference_ms` is that
dispatch's time times the dispatch count, so it is an estimate: it assumes
equal dispatches and does not model a shorter last one. The figure is
absent, and a run that ranks on `npu_latency` stops with
`latency-not-measurable`, when the host timeline has no `Kernel Execution`
rows on the `CPU` timeline or any device row has a non-finite time; the
loop never falls back to `npu_device_total_ms`, which cannot tell one
dispatch from the whole batch. If whole-batch NPU time is a small fraction of `board_e2e_ms`, consult
`cpu_host_rows` to see which host work dominates.

**Bottleneck op types** (NPU vs host phases): invoke the `vai-perf-analysis`
skill on the same directory. It reads the AI Analyzer MCP server
(`get_npu_time_summary`, `get_performance_summary`, `get_operator_metrics`,
`get_total_execution_time`, `get_timing_dataframe`). Read the operator metrics
from that result — **do not open perf JSON already on disk without going through
the MCP server**.

Five traps the SDK frame punishes (`metrics_from_frame` in `ai_analyzer_timing.py`
handles all five):

1. Do not sum the timing dataframe (total + breakdown → ~N× inflation).
2. Do not parse `record_timer_*.json` by hand — use the SDK (+ `normalize_timer_json`
   when `record_timer_subgraph_cpu_ts.json` is a schema list).
3. Strip trailing spaces on `Name` (`"Inference 1 "`).
4. Mean per `inference_id`, not grand-total ÷ layer count.
5. Split `PM Load N` out of kernel time.

Pass the original full board work directory to `ai_analyzer_timing.py`; in
the loop, the settings' `board.timing_dir` names each iteration's own board
work directory. Do not hand-reconstruct a timing directory. The script reads
the selected timer session's `context_init[].subgraph_path`, keeps that
compile cache, and builds a
lightweight SDK-readable shadow when needed. The shadow uses a real directory tree
whose payloads are file symlinks, not a symlink to the cache directory as a whole:
`dlanalyzer` discovers reports with a non-following recursive walk, so files
below directory symlinks are invisible and `get_timing_dataframe_batch` returns
`Failed to get reports`.

To check which compile cache the timings came from, for example that an
iteration was not timed on the timers of another one, read `timer_session` in
`sdk_timing.json`: the schema of the selected session, the `subgraph_path`
entries it names, and the `cache_dirs` among them inside the timing directory.
A `subgraph_path` with no matching `cache_dirs` entry points outside that
directory, or its cache directory is missing, or it is not a partition cache
(its name does not start with the partition prefix); check the path itself to
tell which. Do not open the timer file to learn this.

Treat `sdk_status != "OK"` as a timing failure to diagnose. In particular, do
not promote `partition_median_ms`, raw VAIP timer medians, or `board.log` timing to
the primary SDK result when report discovery fails; fix the input layout and
rerun this script.

## Public configuration surface (the only flags this skill explores)

The shipped `fe-args.html` (the public flag catalog under `docs/`) is the
authoritative catalog. It lists every public frontend flag and the
vaiml_config fields below. **The loop proposes no flag outside this surface,
and neither may a finding you write.** The `vai-compiler-options-template` skill's
*Choosing flags* gives the relevance policy and the evidence each proposal
needs.

### Config key aliases (logs and older configs)

When reading compiler logs or an existing `vitisai_config.json`, treat these
pairs as the same option:

| Preferred key (write in new configs) | Alias (still valid) |
|---|---|
| `fe_args` | `fe_experiment` |
| `group_args` | `experiments` |

A log line may say `fe_experiment args:` even when the JSON used `fe_args`.
The loop names a frontend flag `fe_args:<name>` whichever key the config uses.

### vaiml_config fields

| Field | Default | Role | Exploration |
|---|---|---|---|
| `device` | *(required — no skill default)* | Target part; EP doc ID or `--device` / existing config | Never — set once at startup |
| `keep_outputs` | false (EP doc) | Retain compile artifacts | Never — **always true**, replacing a user's `false` |
| `optimize_level` | 2 | O3 for aggressive latency after tp/dp tuning | Yes: 3 only, for the latency goals (`npu_latency`, `e2e_latency`). **Never** propose O1 — no L1/L2 chain opts, debug-oriented, strictly slower than O2/O3; a user-set O1 stays protected until unlock. **Always alone**, like `tp_size`, so never in the same iteration as `preferred_data_storage` |
| `threshold_gops_percent` | 2 | VAIP GOPs filter for partitions; not an E2E-latency proxy | **No auto-sweep.** Seed `0` via findings only when an Offload-goal extreme below has evidence. Do not invent 10 or 5 |
| `dp_size` | 1 | Data parallelism (throughput) | Only as a finding with a cited reason (range depends on the device) |
| `tp_size` | 0 (auto) | Tensor parallelism (per-request latency) | Yes, for the latency goals: 5, 7, 4, 8, 3, 9, 2, 1 on ve2-xc2ve3858 (auto is 6); 6 down to 1 elsewhere. **Always alone**: an iteration that changes `tp_size` changes no other flag of its base, so that a latency change is due to `tp_size` only. **Swept to the end**: latency is not monotonic in `tp_size`, so the no-improvement limit waits until every value is tried, or until 6 values in a row did not become the new best |
| `preferred_data_storage` | auto | Data layout: **vectorized** for conv/pool CNNs | Yes: `vectorized`, then `unvectorized`, for the latency goals, and as a finding when conv or pool ops dominate. **Always alone**, like `tp_size`, so never in the same iteration as `optimize_level` |

The values in the last column are the levers of `scripts/vai_profile.py`,
which the loop tries for the goal on its own.

Also set `enable_f32_to_bf16_conversion` when mixed-precision island analysis
(from `vai-fe-args`) requires it — it is not a frontend (`fe_args`) flag; it
goes into the findings as `required`.

### Baseline `vitisai_config.json`

The public [AMD Vitis AI EP configuration
reference](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-config-file.html)
requires both the pass definitions and the top-level target graph. Every
iteration config must have top-level `target` and `targets`; a passes-only
file is incomplete. The `targets[].pass` list names the entries in `passes` in
execution order.

The loop writes each iteration's config to
`<run_dir>/iteration_<i>/vitisai_config.json` and compiles with that directory
as its current directory. With `--vitisai-config <path>`, iteration 0 is a copy
of that complete config, with its target graph and settings kept, and later
iterations apply only their changes to it. Without one, iteration 0 is the
profile's `baseline_config(device)`, which writes this shape.

Minimal baseline for `ve2-xc2ve3858`:

```json
{
  "passes": [
    {
      "name": "init",
      "plugin": "vaip-pass_init"
    },
    {
      "name": "vaiml_partition",
      "plugin": "vaip-pass_vaiml_partition",
      "vaiml_config": {
        "device": "ve2-xc2ve3858",
        "keep_outputs": true
      }
    }
  ],
  "target": "VAIML",
  "targets": [
    {
      "name": "VAIML",
      "pass": ["init", "vaiml_partition"]
    }
  ]
}
```

For **frontend (`fe_args`) flags**, read the shipped `fe-args.html` public catalog.
Each flag's description, defaults, and optional **`use_case`** routing token live
there (YAML `use_case` → catalog `data-use-case` / **Use case** metadata).
Cite `fe-args.html#fe-flag-<name>` via `FlagSpec.path` for mechanism
details — do not duplicate descriptions from memory.

When you write the findings (Phase 0, Step B), map the user's goal and the
model's evidence to a use case, then list flags with:

```python
flags_for_use_case("<token>", load_catalog(profile=PROFILE))
```

where `<token>` is one of `push-to-cpu`, `offloading`, `accuracy`, or
`coverage`. Read each returned flag's catalog entry before writing it as a
finding. Only flags with `public: true` in their YAML appear in `fe-args.html`
and therefore in `load_catalog(profile=PROFILE)`; if a flag is missing from the
catalog, say it is not on the public surface yet — do not write it as a
finding.

### Use-case routing (from the catalog)

| Use case | When to consider |
|---|---|
| **push-to-cpu** | `e2e_latency` goal, when small tensors / edge ops cost more at the NPU boundary than they gain; *conflicts* with `offload` and `npu_latency` |
| **offloading** | Close NPU gaps: quantize/dequant edges, conv→gemm rewrites |
| **accuracy** | Flags that can affect numerical accuracy, including trade-offs between accuracy and performance |
| **coverage** | Flags whose catalog descriptions identify coverage constraints |

**Push-to-CPU is a latency means, not an objective:** offload percentage
and inference time are different goals. An op on the NPU still pays for the
partition boundary and data conversion around it, so moving a specific small
or edge op whose boundary cost exceeds its NPU gain back to the CPU can lower
`board_e2e_ms`. Propose a `push-to-cpu` flag only for the `e2e_latency` goal, with
graph or timing evidence for that op, and keep it only if the measured latency
improves. It lowers offload by construction, so these flags carry
`goal_conflicts` with `offload` in this skill's `scripts/vai_profile.py` and
are dropped when `offload` is a selected objective. They also conflict with
`npu_latency`: an op moved to the CPU lowers the NPU time only because the
NPU does less of the model.

## Startup Interview (ask BEFORE the loop)

**Always settle this interview first -- even when the skill is invoked explicitly
(`/vai-compiler-options`) part-way through a conversation.** Do not assume
goals/mode from *earlier* conversation; the objectives, mode, and stop metrics
must be settled for this run before Phase 0 or any compile.

### First, read the answers the user already gave you

Settled is not the same as asked. The invocation itself is an answer: treat
anything stated in it as decided, and ask only about what is genuinely missing.
Re-asking a question the user just answered is a bug, not diligence. For
example:

> `/vai-compiler-options Generate for the model /my/dir/awesome.onnx, targeting`
> `ve2-xc2ve3858, use a temporary dir. I don't want to have quantization. The`
> `target should be full offloading.`

resolves the model, `--device ve2-xc2ve3858`, the work dir and an `offload`
objective with a 100% target — leaving only mode (autonomous vs
human-in-the-loop) and the remaining stop metrics to ask about. Give the run
settings' `device` as the full EP device string (`ve2-xc2ve3858`). If
`ProductProfile.resolve_device` does not return a full part ID, ask for one.
If neither `--device` nor `--vitisai-config` supplies
a device, **ask** — do not default.

Do this in three steps:

1. **Resolve** every setting you can from the invocation and its flags: model,
   `--device`, `--board`, `--vitisai-config`, `--work-dir`, objectives, target
   offload, mode, stop metrics.
2. **Echo back** the resolved settings in one short block, marked as taken from
   the request, so a misreading is visible before any compile starts.
3. **Ask only the unresolved ones**, using AskUserQuestion.

**The goal is confirmed first, in every session.** At the start of every
session, that is each invocation of this skill, also one that resumes a run
or a flow in the work dir, confirm the goal with the user before anything
else: ask the *Objective(s)* question below even when the request gives the
goal, and offer the goal read from the request, else the default, as the
recommended option. Never take the goal from an earlier run: the objectives
of a `run_settings.json`, summary or report in the work dir, or of the run
whose `best/` config you start from, are no answer. In autonomous mode, do
not ask: use the default goal unless the user's own words in the request ask
for another (*Reading the goal from the request* below). The rounds of one
session keep that goal; nothing asks again between them.

Only the *earlier conversation* is off-limits as a source; the invocation is
not. If the invocation is ambiguous rather than silent (e.g. "make it fast"
without `--board`, or an offload target when the stated objectives leave out
offload), treat it as unresolved and ask. For such an offload target, offer
to add `offload` as an objective or to drop the target.

If the request asks to quantize the model or to create a custom op, tell the
user that this skill does not do that and name the entry point they can start
separately (`vai-quantization-guide` to quantize, `vai-custom-op` for a custom
op); never start it yourself, in either mode. Then continue the flag run on
the model as given.

For any question that remains, ask the user, using AskUserQuestion, in this
order:

1. **Objective(s)** (state expectations). Offer the default first, as the
   recommended option, and ask whether the user wants another goal instead:
   - *Maximize NPU offload, then minimize NPU inference time* (default,
     recommended) -- objectives `["offload", "npu_latency"]`: the most
     offloaded config wins, and among configs that offload alike, the one with
     the lowest NPU time (the device time of the board run, without the
     host part). The NPU time needs `--board`; without one the default is
     `["offload"]`.
   - *Minimize end-to-end inference time (host + NPU)* -- offered ONLY when
     `--board` is set: `["offload", "e2e_latency"]` to keep offload first, or
     `["e2e_latency"]` for the end-to-end time alone. The host part of this time
     varies from one board run to the next.
   - *Improve NPU offloading only* -- `["offload"]`: maximize offloaded ops /
     minimize CPU fallback.
   - *Compile successfully* -- `["compile"]`: the default config is expected
     to compile; use this as the baseline.
   The selected objectives, in priority order, drive `Ledger.best(objectives)`
   with tokens `compile`, `offload`, `npu_latency`, `e2e_latency` (`latency`
   is still accepted as a deprecated alias of `e2e_latency`). Offloads within
   0.05 percentage points, and times within 2%, rank as equal, so the next
   objective decides between them (see the template's *Ranking*).
   **Reading the goal from the request.** With `--board`, a request that only
   asks for speed ("faster", "lower inference time", "speed it up") asks for
   the default. Only explicit wording such as "end-to-end", "wall-clock" or
   "including host, pre- or post-processing" asks for `e2e_latency`. When nobody
   can answer the interview (an unattended run), use the default unless the
   request explicitly asks for the end-to-end time. Prompt hints such as
   "offload is in scope", "raising offload is fine when it lowers inference
   time" or "minimise on-board inference time" are not objectives: keep the
   default. For any other goal, write the user's own words that ask for it
   into `objectives_request` in the answers; `run_settings.py` refuses another
   goal without them, and `e2e_latency` without end-to-end wording, and the
   summary records them. The goal is fixed for the run: settings with other
   objectives are another run, in its own `run-NNN/` directory.
   **Board pre-flight for `e2e_latency` and `npu_latency`:** both times can only
   be measured by running the model on a board. Before iterating, establish
   that a board run actually works:
   - The board run needs a compiled model. Compile the user's model once for
     it with `compile_probe.py --mode compile` (command under *Compile depth
     and output types*), with `--cache-dir` in a directory of its own outside
     the work dir, such as `<work-dir>-preflight/`. This one compile only
     proves the board command: it is the single exception to the Phase 0
     gate, it is not an iteration, and the loop never reads it.
   - Use the bundled `scripts/run_on_board.py` with the options its `--help`
     lists. If the user supplied a board command or script for this run, use
     theirs instead. Preserve runner options supplied by the user or the
     calling system; do not infer them from the target device. If the board
     is directly reachable over SSH, the bundled runner can take its address
     as `--boardhost`.
   - Before iteration 0, run the board command directly once against the
     fully compiled model, using actual paths, to verify it works. This
     pre-flight does not count as an iteration.
   - Never write, assemble or adapt a board runner, a board-side script, a
     serial-console script, or a login or credential probe yourself. Never drive
     `zboard`, `xsdb`, a serial console or board power directly, and never reuse
     scripts found on the boardhost.
   - If the runner is missing or the pre-flight board run fails:
     - in human-in-the-loop mode, ask the user how they run inference on their
       board (their own runner or command) and the details it needs;
     - in autonomous mode, stop before iteration 0.
     Either way, write a blocked report with what you tried and the exact
     error. Tell the user they can provide their own board command or script.
     Offer the compile or offload objective, which is measurable on the host.
   - Only begin iterating once a board run succeeds. Never start or mark an
     iteration 0 "complete" for a latency goal you cannot measure this run.
   - Save the successful command and its options in `board.command`, using
     placeholders so the loop reuses it with each iteration's paths (see
     *Write the run settings*). Set `board.user_runner` to `true` only for a
     runner or command the user supplied. Prove the timing
     with `ai_analyzer_timing.py` on the directory where that run left its
     timer files (*Board timing*), and note where that directory lies
     relative to the directory the command ran in: `board.timing_dir` names
     the same place in each iteration, never the pre-flight's directory.
2. **Mode**:
   - *Fully autonomous exploration* -- iterate without stopping for approval.
   - *Human-in-the-loop* -- present each proposed flag set and wait for approval
     before compiling.
3. **Stop metrics** (suggest defaults, let the user confirm/edit). Offer the
   offload target only when `offload` is one of the objectives; otherwise ask
   only for the other stop metrics. A reached offload target stops the run
   before a later time objective is improved, so with the default goal
   suggest no offload target (`targets` `{}`) unless the user wants one:
   - NPU offload >= target %, OR
   - N iterations with no improvement (default N = 2), OR
   - at most M iterations (default: no limit), OR
   - no untried `public: true` flags remain, OR
   - user says stop.
4. **Compile depth** (ask unless the user already chose):
   - *Fast — partition-mlir* — the normal compile, stopped after partitioning
     (no AIE binary; default). Use when the question is CpuBecause, unsupported
     ops, or the partition split. Each iteration runs `compile_probe.py
     --product-profile <skill_dir>/scripts/vai_profile.py --mode capability`
     (full command under *Compile depth and output types*). If that compile
     fails, the script runs a full compile and sets `fallback` in
     `compile_probe.json`.
   - *Complete — full compile* — ORT VitisAI compile through AIE (`--mode
     compile`). Required before board timing, spilling CSV, and final offload
     proof.

Default: **fast**. The workflow explores at partition-mlir depth and switches
to complete before a board latency result or a final offload number; a fast
run confirms its best config with one complete compile at the end (see *Run
the loop*). Fast mode does not prove an AIE compile.

**A model with a dynamic input is always complete.** The fast probe cannot
read one: it rejects every op whose operand or result has a dimension that is
not static, a dynamic batch for example, as a "non-static shape". So it
estimates an offload near the share of the weights alone and cannot tell flag
sets apart or see that the starting configuration already meets the target. A
complete compile goes through the VitisAI execution provider, which resolves a
dynamic batch dimension to 1. Other dynamic dimensions, a sequence length for
example, have not been checked: the fast probe cannot serve them either, so
this run still compiles in full, and if the provider cannot resolve one the
run ends at iteration 0 with `compile-failed` instead of reporting a probe
estimate that is not true.

Check the model's inputs before asking this question (`has_dynamic_inputs` in
the template skill's `model_ops.py` does); when one is not fully static, do not
offer fast, tell the user that this run compiles in full and why, and answer
`full`.

### Write the run settings

When the interview is settled, write its answers with `run_settings.py new`.
It writes the settings file into the work dir in the schema of the
`vai-compiler-options-template` skill (its SKILL.md, *Inputs*), makes the paths
absolute, resolves the device, keeps `targets` only with an `offload`
objective, sets `compile_depth` to `full` with an `e2e_latency` or
`npu_latency` objective, keeps `board` as answered, sets `compile_depth` to
`full` for a model with a dynamic input (see *Compile depth*), picks a free file
name, checks it as `check` does, and prints `{"settings", "findings"}`: the
settings file to pass on every call, and the name to write Phase 0's findings
to. Exit code 3 lists every problem and writes nothing: fix the answers and
call again.

```bash
<ENV_SETUP> python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_settings.py" new \
  --work-dir <work-dir> --answers '<answers>' \
  --product-profile <skill_dir>/scripts/vai_profile.py
```

`<answers>` is a JSON object: `model`; `device`; `objectives` in priority
order; `targets` `{"offload": <target>}`; `stop` with `max_no_improvement`
and `max_iterations` (`null` for no limit); `mode` `autonomous` or `hitl`;
`compile_depth` `capability` (fast) or `full` (complete); `board`, the board
command whenever `--board` is set, also for a goal that measures no time, so
the settings say a board was available, else `null`; and
`spill_workdir` when `--spill-workdir` was given. Optional: list
`vai-value-range-narrowing` in `auto_run_handoffs` only when the user
consents in advance to that template hand-off (default: omit it); put its
answers under `handoff_inputs` when listed in autonomous mode.

- **Fix, not another file.** Until the first `select_flags.py` call without
  `--report-only` writes `run_identity.json`, no run has started from the
  file, so fix a problem in place: the same call with `--replace
  <settings>`, which refuses a file a run started from. A second file can
  make the run fail to start: a run that starts in the work dir itself is
  refused when the work dir already holds a different `run_settings.json`.
- **The board**, with an `e2e_latency` or `npu_latency` objective, is
  `{"command": [...], "timing_dir": "..."}`, plus `"user_runner": true` for a
  runner the user supplied, from the board pre-flight. The
  loop runs the command after each full compile, as an argument list without
  a shell, with the iteration's directory as its current directory:
  - Write the files of the iteration as the placeholders `{iteration_dir}`,
    `{model}`, `{cache_dir}` (its compile cache) and `{config}` (its
    `vitisai_config.json`), which the loop fills in with absolute paths.
  - Keep the program and options that worked in pre-flight. For the bundled
    runner, start with `python3` and the absolute path of
    `<skill_dir>/scripts/run_on_board.py`. For a command or script the user
    supplied, keep its invocation as tested and set `"user_runner": true`.
    A bare program name is looked up on PATH; a relative program path with
    a separator (`./run_board.sh`) resolves against the settings file's
    directory. Apart from placeholders, every argument after the first
    stays as written, so give any other path absolutely.
  - `timing_dir` names the directory where each iteration's board run leaves
    its `record_timer_*.json` files, through a placeholder: `{iteration_dir}`
    when the runner writes them into the directory it runs in, as
    `run_on_board.py` does by default (its project path `-p` is the current
    directory), or a path under `{cache_dir}`. Never name the pre-flight's
    directory: every iteration would then read the same timing, the latency
    would never change, and the run would stop on stale numbers.

## Compile depth and output types

### Two modes this skill runs

Both modes also pass `--product-profile <skill_dir>/scripts/vai_profile.py` (full command
below).

| Mode | Command | Answers | Does NOT produce |
|---|---|---|---|
| **Fast (`capability`)** | `compile_probe.py --mode capability` | Whole-model NPU capability, CpuBecause / unsupported ops, partition GOP split, `get_capability_v5.json` when `keep_outputs` | AIE binary, board-runnable xclbin, spilling CSV |
| **Complete (`compile`)** | `compile_probe.py --mode compile` | Everything above plus per-partition AIE compile, `final-vaiml-pass-summary.txt`, spilling artifacts | Nothing — this is the validation compile |

#### How fast mode works

Fast mode is the same ONNX Runtime + `VitisAIExecutionProvider` compile as
`compile.py`, stopped after partitioning. It needs nothing beyond the
environment the complete compile already uses, and `--t` is usually omitted for
the same reason as in the other Vitis AI skills.

- **`compile_probe.py --mode capability`** writes a copy of the EP config next
  to it, with `output_type: partition-mlir` and `keep_outputs: true` set in the
  `vaiml_config` of the VAIML pass and the `device` as you wrote it, runs the
  complete compile on that copy, and removes the copy. The compile skips the AIE
  compile, so it is faster, and it goes through VAIP like the final compile.
- It reads the **model's** `get_capability_v5.json` from the cache. The compile
  also writes one under each `vaiml_par_*` partition directory; that one lists
  only what its own subgraph rejects, and the probe skips it.
- `compile_probe.json` records `flexml_lite.capability_api` as `partition-mlir`.
  `get_capability_v5_unsupported_with_reasons.json` is written beside
  `get_capability_v5.json` when `keep_outputs` is set.
- Read **`compile_probe.json`**: when fast mode succeeded,
  `flexml_lite.available` is `true` and there is **no** `fallback` key.
  `offload_estimate` is the probe's offload: `gops_pct`, the share of the
  model's GOPs (estimated from the ONNX shapes) outside the unsupported ops,
  and `ops_pct`, the share of operators. Call it an estimate: the complete
  compile also applies the GOPs threshold and may leave partitions on the CPU.

If that compile raises, the script sets `fallback` in `compile_probe.json`
(`capability-runtime-error`) and runs a **full ORT VitisAI compile** instead —
check that field; do not treat the iteration as a fast probe.

On the compile path the config's `device` is the EP device ID (`ve2-xc2ve3858`,
…) in both modes. After any compile, cite the `device` value that landed in the
iteration's `vitisai_config.json`.

`run_iteration.py` runs the probe for every iteration of the loop. To probe a
config by hand, outside the loop, write `compile_probe.json` beside it:

```bash
python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_probe.py" <model> \
  --product-profile <skill_dir>/scripts/vai_profile.py \
  --config <probe_dir>/vitisai_config.json \
  --mode capability --cache-dir <probe_dir>/<model_stem> \
  -o <probe_dir>/compile_probe.json
```

### FlexML `output_type` stages (when driving flexml-compile directly)

The complete compile runs `compile.py`, a helper script in this skill's
`scripts/` folder that `compile_probe.py` calls (not an entry point to
start), and always targets a **board-ready** compile (≈ `aie-exe`).
When the user drives **flexml-compile** / `flexml.compile()` directly instead,
`output_type` chooses how far down the pipeline to stop. Ordered roughly by depth:

| `output_type` | Stops after | Useful artifacts | Typical use |
|---|---|---|---|
| `tosa-mlir` | TOSA import/lowering | `*.tosa.mlir`, `unfused.viz.json` | Import/debug only |
| `frontend-mlir` / `mllib-kernel` / `incore-chaining` | FE fusion & chaining | `fused.viz.json`, `*.chained_kernel.tosa.mlir` | FE flags, CpuBecause — **same stage as get_capability** |
| `partition-mlir` | Fail-safe partitioner | `fs.fused.viz.json`, partition MLIR | Partition-cap debugging |
| `dse-mlir` | Tiling / DSE | `par.subgraph.dse.mlir`, `schedule.viz.json` | Tiling debugging |
| `aie-graph` / `aie-compiler` | Backend codegen | ADF / compiler IR | Backend-only issues |
| `aie-exe` | Full AIE binary | Runnable partition tree | **Complete compile** (default for validation) |

Do not quote a stage the run did not reach — read which files exist under
`cache/` and cite that path.

### Where a Vitis AI compile leaves its evidence

Translate every failed compile for the user as the `vai-compiler-options-template`
skill's *Reading failures for the user* says: `compile_probe.json` →
`failure_report`, its `user_message`, `actionable` and `evidence`, never a raw
log first. When the report needs backing, dig in this order:

| Signal | Where | Usability note |
|---|---|---|
| Top-level exception | ORT / compile.py stderr | Often vague ("Failed") — always dig deeper |
| `preliminary-vaiml-pass-summary.txt` | `<cache>/cache/` | **Best for threshold/partition story** — GOP % per `vaiml_par_*` |
| `final-vaiml-pass-summary.txt` | same | Offloaded vs supported GOPs; subgraphs below threshold count |
| `get_capability_v5.json` | under cache when `keep_outputs: true` | Unsupported op list at original ONNX names |
| `aie_unsupported_original_ops_with_reasons.json` | FE partition tree | Per-op reason strings — cite verbatim |
| `AIECompiler.log` / `aiecompiler-flexml.log` | under `vaiml_par_*` | Backend failures after silent CPU fallback |
| `compile_probe.log` tail | iteration dir | Last ERROR lines |

**Silent failure trap:** ORT can print "Compilation successful" while AIE errors
force CPU fallback. `compile_probe.py` runs `scan_errors()` from `compile.py` for
this reason — if `component_scan` evidence is non-empty, the compile **failed** for
loop purposes even when no exception was thrown. Likewise a missing
`final-vaiml-pass-summary.txt`, 0 offloaded ops, or a `vaiml_par_*` without
`external_buffer_id.json` each mark the probe failed. When some partitions
built, the failed probe still has `partial`: the pass summary's offload numbers
and `failed_partitions`, the partitions that fell back to the CPU.

## Phase 0 -- Pre-Compilation Analysis (HARD GATE before any compile)

This phase runs ONCE, after the run settings are written and before the loop,
and **must complete and be presented to the user before any compilation is
started** -- including the baseline compile. The one exception is the board
pre-flight's compile of a latency run (see *Board pre-flight*), which only
proves the board command and never becomes an iteration. Do the analysis (Step A), write
the findings (Step B), then present the consolidated results (Step C). **Do NOT
run `run_iteration.py` (or any compile), suggest a baseline compile, or enter
the loop until the Step C results have been shown to the user** (and, in
human-in-the-loop mode, acknowledged). Only after Step C do you suggest the next
step (starting the loop).

### Step A: Operator-type census (pre-compilation)

Analyze the ONNX model(s) that will be compiled so the first proposal is grounded
in the model's actual contents:

- Census operator types with `model_ops.op_type_counts(<model>)` (see
  `model_ops.py`). Report the op-type histogram (e.g. how many Conv,
  Gemm, MatMul, Softmax, ...).
- Match those op types to catalog flags with
  `model_ops.match_flags_to_ops(op_counts, load_catalog(profile=PROFILE))`. This
  returns `public: true` flags whose name/description target a present op type,
  each with a cited reason (the op type + the flag path). `select_flags.py`
  ranks the same matches among its candidates, so they need no finding.
- Inspect shapes/sizes **before any compile** with `model_ops.py`:
  `input_shapes(<model>)` (declared graph-input shapes),
  `output_shapes(<model>)` (per-tensor shapes via `onnx.shape_inference`), and
  `large_layers(<model>, min_elements=...)` (nodes whose inferred output tensor
  is large, biggest first). This gives structured shape data for latency-
  bottleneck reasoning without needing a compile.
- **Detect custom ops** with `model_ops.detect_custom_ops(<model>)` (any node in
  a non-standard operator domain). If any are found, every compiled
  `vitisai_config.json` MUST carry a `custom_ops` block in its `vaiml_config`,
  with an `op_config` entry per custom op, e.g.:

  ```json
  "custom_ops": {
    "com.amd.quark:TestDummyOp": { "op_config": "<path>/dummy_op.yaml" }
  }
  ```

  For the Quark quantization custom ops (`is_quant`: MX6 BFP QDQ,
  Extended[De]QuantizeLinear) the `op_config` YAML comes from the quantization
  flow and must be included or the model will not compile. For a general custom
  op, the user must supply its `op_config` YAML; authoring that support is out
  of scope for this skill, but the config must still reference it. Put the
  block into the starting config: into a copy of the user's `--vitisai-config`,
  or into the minimal baseline when the user gave none. Pass that file as
  `--config` on every call, with `--user-config <the user's file>`, or
  `--no-user-config` when the user gave none, so that only the user's own
  flags count as user-set.

  A relative `op_config` or `custom_ops_patterns` path resolves against the
  folder of the config that names it, and a custom-op file that does not exist
  stops the run with exit code 3. Any other file path in the config, such as a
  frontend flag that takes a file, must be absolute: it is not rebased, and the
  compile runs from the iteration folder.
- Present the op-type histogram, the shape summary (inputs + the largest layers),
  the matched flags (with source paths and reasons), and any detected custom ops
  per Transparency. If a model has an op type with no matching flag, say so; do
  not invent one.

### Step B: Write the findings

Write what you know about the model that the loop cannot find itself into the
findings file that `run_settings.py new` printed as `findings`, in the schema of the `vai-compiler-options-template`
skill's *Findings*: flag names as the loop reads them (`fe_args:<name>` for a
frontend flag, a vaiml_config field by its key), values of the flag's catalog
type, and for each entry a `source` the user can open and a one-line
`rationale`.

- **`required`**: the flags that `vai-fe-args`'s mixed-precision and topology
  analysis lists as required flags, such as `enable_f32_to_bf16_conversion`.
  The run sets them from iteration 0 on and never changes them.
- **`candidates`**: `vai-fe-args`'s other suggestions, and these Vitis AI
  heuristics, each only where its evidence holds:
  - **Host-side quantization**: a `QuantizeLinear` on a graph input whose scale
    is a power of two and whose zero_point is zero gives
    `fe_args:match-power-of-two-quant-kernel` = `true` (see *Host-side
    quantization*).
  - **Conv-dominated, for the latency goal**: `fe_args:prefer-conv-to-gemm-conversion`
    = `true`, cited via its catalog entry (`FlagSpec.path`).
  - **Conv or pool ops dominate** (MaxPool, AveragePool, GlobalAveragePool):
    `preferred_data_storage` = `"vectorized"`, citing `#preferred-data-storage`;
    leave `auto` for GEMM/MatMul-heavy graphs.
  - **`dp_size`**: the loop does not sweep it, because it serves throughput,
    not one request's latency; write a value only with a cited reason, such
    as the device's range under `#dp-size`. The loop sweeps `tp_size` over
    the device's range on its own, each value in an iteration that changes no
    other flag, and the no-improvement limit waits until every value is tried
    or 6 values in a row did not become the new best.
  - **`threshold_gops_percent`**: the loop does **not** sweep it. When an
    Offload-goal extreme has evidence (compile-probe
    `subgraphs_below_threshold`, a preliminary GOPs split of many tiny
    partitions, or board timing where a small-GOPs island dominates CPU
    E2E), seed **`0`** and cite `#threshold-gops-percent` (default 2). Do
    not seed 10 or 5. Never seed `max_num_partitions`: it is VAIP-only and
    off-catalog for this skill — if the partition cap still drops work after
    `threshold_gops_percent=0`, tell the user to raise it in their own
    `vaiml_config` / `vaip_config`.
  - **A user-set flag**: a value the public documentation gives for it. The
    loop tries it only once the run unlocks the user-set flags.

Write the file once: every call of the run reads the same findings.

### Step C: Present pre-compilation results, THEN suggest next steps (GATE)

Run the loop's report; it compiles and writes nothing:

```bash
<ENV_SETUP> python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/select_flags.py" \
  --run-settings <settings> \
  --product-profile <skill_dir>/scripts/vai_profile.py \
  [--config <config>] [--user-config <config> | --no-user-config] \
  --findings <findings> --report-only
```

Leave out `--config` when there is no starting config, and pass
`--user-config` or `--no-user-config` only when Phase 0 wrote the starting
config for custom ops. Whatever this call gets, every later call gets too.

Exit code 3 lists every problem with the inputs; fix them first. Exit code 0
prints the report and writes the same JSON to `<run_dir>/selection_report.json`
(the run is not claimed; do not redirect this report to `/tmp`). The report
holds `fixed_flags` (the flags of iteration 0 without a ranked candidate
value), `candidates` (ranked values with their tiers, reasons and catalog
paths), `excluded` (the flags the policy holds back, with why, unless already
listed as fixed), `clusters` (the candidates grouped by the model op they
name), `not_considered` (every other catalog flag, with why), `dropped_seeds`
(the findings it cannot use, with why), `custom_ops` and `user_flags`. A
candidate that needs consent also appears in `excluded` with the reason
consent is needed.

Each later iteration writes `iteration_<i>/report.txt`: the iteration's
report, then one `not considered: <flag> because <reason>` line per catalog
flag that iteration did not change. A flag on the run's exclusion list uses
the reason `explicitly excluded in config`; that line records the exclusion
and is not a selection reason.

Before any compilation, present a single consolidated **Pre-Compilation Analysis
report** to the user containing:

- the operator-type histogram (Step A) and the op-type -> flag matches, each with
  its cited source path and reason;
- the mixed-precision/topology findings (from `vai-fe-args`) and the findings
  file you wrote, with any dropped finding and why;
- iteration 0, the baseline: the starting config's flags, the flags the user
  set, and each user value that an analysis setting, a required value or a
  protected value replaces (`user_flags.replaced_at_start`);
- the candidates the loop will try first, with per-flag source + rationale;
- the model's op count (`op_type_counts`, under `evidence`) and the
  `clusters`: per op keyword, its op types with their node counts and the
  flags that name it. Clusters overlap: a flag that names several op
  keywords sits in each of their clusters, and a cluster's `also_in` lists
  each such flag with the other clusters' keywords; show those next to the
  flag. In human-in-the-loop mode, ask whether the run should leave out any
  cluster, and wait for the answer before the run starts; its flags then go
  into the settings' `excluded_flags`, each with the reason. Say that
  leaving out a cluster removes its flags from every cluster, so another
  cluster can lose flags, or all of them. The settings file may still be
  fixed in place: run the report again. In fully autonomous mode do not ask:
  the run starts without waiting for an answer, and `excluded_flags` is part
  of the run's identity, so changing it after iteration 0 starts another run.
  Say instead that the user can leave flags out at any time once the run has
  started, with `--exclude` (step 1).

**This report is a gate.** Only AFTER it has been shown to the user do you
suggest the next step, e.g.:

> "Pre-compilation analysis complete (above). Next I can start the loop: its
> first compile is the baseline (the starting config, unchanged), and every
> later iteration tries up to three of the candidates above. Shall I start?"

- In **human-in-the-loop** mode: wait for the user's choice before compiling.
- In **fully autonomous** mode: still print the report first, then state that
  you are starting the loop and why, and proceed.

Never start `run_iteration.py` before this report has been produced.

## Run notes

A run lasts hours, longer than your context holds. Keep its rules and your
decisions in `<run_dir>/run_notes.md`, with the template's `run_notes.py`.

- **Create the notes before iteration 0.** Right after the first
  `select_flags.py` call without `--report-only`, which prints the `run_dir`,
  run `run_notes.py init` before iteration 0 compiles. It copies the *Rules*
  section of this SKILL.md into the notes, above an empty run log:

  ```bash
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" init <run_dir> \
    --rules-from <skill_dir>/SKILL.md
  ```

  Then add the settings the interview settled as a `settings` entry: the
  objectives in priority order, the mode, the stop metrics, the compile depth
  and the board command.
- **On a resumed run**, when the first call of a session prints
  `"resumed": true`, run the same `init`: it keeps the run log as it is and
  brings only the Rules up to date. Read the notes in `run_notes.md` before
  you tell the user about the run or propose anything.
- **Re-read the notes, Rules first,** before each proposal (step 1 of *Run the loop*), and again
  after a context compaction or whenever you are unsure what the run decided.
- **Add to the log** with `run_notes.py add` after every iteration and every
  decision, in plain language, with what happened and why:

  ```bash
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" add <run_dir> \
    "<what and why>" --kind <kind> [--iteration <i>] [--by user|agent]
  ```

  Kinds: `proposal` (its changes and why); `result` (whether it compiled, its
  metrics, the best so far); `failure` (which changes failed, and that they
  count as tried); `exclusion` (the flag and the reason, with `--by user` when
  the user left it out and `--by agent` when you held it back); `decision` (a
  user's answer, an unlock, a stop); `deviation` (a workaround or a step that
  differs from this skill, and why); `settings`; `note`.
- The notes hold what you must not forget; the ledger and the summary stay
  the record of the run. Do not edit the Rules section of the notes: `init`
  restores it from this SKILL.md.

## Run the loop

Enter the loop only after the Phase 0 gate (Step C). The loop is the
`vai-compiler-options-template` skill's (its SKILL.md: *The loop*, *Choosing
flags*, *Compile and measure*, *Stop* and *Outputs*); this section gives its
Vitis AI command lines. Pass every option the same way on every call:
`--run-settings`, `--product-profile <skill_dir>/scripts/vai_profile.py`, and
`--config <config>` and `--findings` exactly as in Step C, plus `--user-config`
or `--no-user-config` when Phase 0 wrote the starting config for custom ops.
When there is no starting config, leave `--config` out of every call.

1. **Propose** the next iteration:

   ```bash
   <ENV_SETUP> python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/select_flags.py" \
     --run-settings <settings> \
     --product-profile <skill_dir>/scripts/vai_profile.py \
     [--config <config>] [--user-config <config> | --no-user-config] \
     --findings <findings>
   ```

   It prints the path of the proposal (`proposal`) and the `run_dir`. Exit code
   4 ends the loop: with status `exhausted` nothing is left to propose, and
   with status `stopped` the run had stopped already, for its `stop_reasons`.
   Go to step 6, which confirms a fast run's best, then to the Final Report.
   On the first call of a session, `"resumed": true` means a run that an
   earlier session started: tell the user how many iterations it has and
   ask whether to continue it, or to start fresh in another work dir.

   When the user asks to drop flags during the run ("stop trying the
   convtranspose flags"), add `--exclude <flag>=<reason>` for each of them to
   the next proposal's call; never edit the settings file. From that
   proposal on no proposal changes them, and the proposal lists them as
   `excluded_during_run`. An exclusion only stops new proposals: it does
   not unset a flag that the proposal's `base_iteration` already sets (from
   the best so far, the starting config, or a user-set, protected or
   required value), so that value stays in every later compile and in the
   delivered best. When the user excludes such a flag, tell them so.
   `--exclude` takes the catalog's canonical names, as proposals list them.
   When that call exits 3, nothing was recorded and the run is as it was:
   settle the names with the user and call again.
2. **Approve.** In **human-in-the-loop** mode, show the proposal's `changes` as
   a table (flag, source path, default -> value, rationale), each
   `consent_required` entry with its trade-off, and ask, using
   AskUserQuestion: run it; run it without some of its changes (move each one
   from `changes` to `declined` in the proposal file; never delete it, as a
   declined change counts as tried and is not offered again); or stop and
   report. When the user declines every change, the iteration compiles
   nothing and is recorded with the failure `declined`. Iteration 0, the baseline, has no
   changes: ask to start. In **fully autonomous** mode, show the table and go
   on without asking. The loop never changes more than three flags at once, in
   either mode.
3. **Compile** in a SUB-AGENT, or in the background, as the
   `vai-compiler-options-template` skill's *The loop* describes: output to a
   file, one foreground call with a timeout that covers 8 hours (16 hours
   with a board), and no end of the turn while it runs; stop it only with SIGINT, or on POSIX with SIGTERM. A SIGKILL leaves the compile running, and so does a
   SIGTERM on Windows. The sub-agent gets only the prompt, not your shell:
   get the prompt from `compile_prompt.py`, with this loop's options and
   `--proposal`, plus `--env-setup "source <path> 2>/dev/null"` when
   `--t <path>` was given, and send it unchanged with the Agent tool
   (subagent_type="general-purpose"):

   ```bash
   <ENV_SETUP> python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_prompt.py" \
     --run-settings <settings> \
     --product-profile <skill_dir>/scripts/vai_profile.py \
     --proposal <run_dir>/iteration_<i>/proposal.json \
     [--config <config>] [--user-config <config> | --no-user-config] \
     --findings <findings> [--env-setup "source <path> 2>/dev/null"]
   ```

   Before running an iteration again, as when the sub-agent returns without
   the JSON or a session resumes, call `run_iteration.py --status` with the
   same options and `--index <i>` (or `--confirm-best` for step 6) in place
   of `--proposal`. It writes nothing. `running`: the first call still
   compiles, so wait for it as the prompt does. `done`: read the iteration
   from its `result` file. `not-started`: run it. A call that overlaps
   another one refuses with exit 3, naming the iteration's lock
   `.iteration_<i>.lock`; that exit 3 never ends the run.

4. **Explain** the iteration from what it printed and its `result.json`:
   - After every iteration, in either mode, show the user the `report` it
     printed as it is: the flags the iteration changed, the best iteration
     so far and the table of every iteration. It shows a run going the wrong
     way before the next compile starts. The same text is in
     `<run_dir>/iteration_<i>/report.txt`.
   - On a failed compile (`compiled: false`), translate `failure_report` (see
     *Where a Vitis AI compile leaves its evidence*) before the next proposal.
     Do not retry it: its flags count as tried. With a `partial` on the
     record, also say what reached the NPU and which `failed_partitions`
     fell back to the CPU.
   - In an `e2e_latency` or `npu_latency` run, report the timing in
     `sdk_timing.json` (see *Board
     timing*), and use the `vai-perf-analysis` skill on the board work
     directory for the bottleneck op types.
   - After an iteration that tried `fe_args:match-power-of-two-quant-kernel`,
     prove that the arm did something (*Host-side quantization*).
   - With `"unlocks_user_flags": true`, the run stalled and did not stop: tell
     the user that the flags of their config are now open for overwrite, and
     that the next proposals try other values for them.
   - When `run_dir` is a `run-NNN/` directory, tell the user that the work dir
     held a different run, and read every output from that directory.
   - When the iteration printed `handoff_due`, follow the template SKILL.md
     section *Hand-offs the template offers* **before** step 6 (confirm the
     best): ask the user's consent in human-in-the-loop mode (in unattended
     mode only if the interview put it in `auto_run_handoffs`); on consent
     run the skill. Before any ONNX rewrite apply, ask separately whether
     rewriting the model is acceptable (guarantees and hand-off consent are
     not enough; HSI alone does not need that ask). Then start the next run
     as that section says; declined, failed or not installed, go on with
     step 5 and 6 exactly as without it.
5. **Decide.** Repeat from step 1 until `should_stop` is true, then state the
   `reasons` that fired with the metrics behind them, from the record's
   `stop_check`. Do not re-derive "did this improve?" by eye. In
   human-in-the-loop mode, also stop when the user says so: then no stop rule
   fired, `final_stop_check.reasons` is empty, and the Final Report says that
   the user stopped the run.
6. **Confirm a fast run's best.** When the best iteration is a capability
   probe (`compile_depth: capability`), compile its config once at full depth
   before the Final Report: send the prompt that `compile_prompt.py` prints
   with `--confirm-best` in place of `--proposal` unchanged, as in step 3.
   Skip this step when the best iteration is the baseline (iteration 0) and
   it stopped the run on `target-reached`: the baseline already meets the goal,
   so no further compile runs. Then say in the Final Report that its estimate
   was not confirmed at full depth.

   Usually this iteration ends the run. Its record repeats the stop decision
   it confirms, so it prints `should_stop` true with the same `reasons`, and
   the summary's `final_stop_check` keeps them; go to the Final Report, which
   takes the stop reasons from `final_stop_check`. One exception: when the
   run stopped on `target-reached` because the fast estimate reached the
   target, and the complete compile misses it, the stop rules decide again
   without that estimate. When it prints `should_stop` false, the run goes on
   from the confirmed iteration at complete depth (the settings'
   `compile_depth` no longer applies): return to step 1 and loop until
   `should_stop` is true again. `--confirm-best` follows a stop rule, also the
   `no-untried-flags` of an `--exclude` that left nothing to propose (step 1
   then ends with exit code 4 and status `exhausted`: confirm as usual).
   When the user stopped the loop before a rule fired, it exits 3 and
   compiles nothing, and the Final Report gives the best config as a
   capability probe that no complete compile confirmed. When the confirming compile fails, the
   summary's status is `confirm-failed` and `best/` holds no config: report
   the probe's config from the summary's `confirmation` as one that passed
   only the frontend check, with the failure of the complete compile.

### Host-side quantization

The NPU op-type breakdown ranks only the work the NPU did, so it cannot show a
`QuantizeLinear` that the compiler left on the CPU. A model can therefore look
conv-dominated while the host spends longer quantizing the input than the whole
NPU partition takes, and every conv flag would be aimed at the wrong thing.

**The lever is `match-power-of-two-quant-kernel=1`.** Per its catalog entry it
matches the QuantizeLinear kernel for a BF16/F16 -> int8 quantize, which lets
the compiler place that quantize on the NPU while keeping the same float input
contract. It is in the public catalog (`public: true`); cite
`fe-args.html#fe-flag-match-power-of-two-quant-kernel` in the finding.

**Check its two preconditions before writing the finding.** The kernel matches
only a quantize whose **scale is a power of two** and whose **zero_point is
zero**. Both are readable off the `QuantizeLinear` initializers in the ONNX
graph, so verify them there first -- Quark symmetric-int8 models typically
satisfy both. If either fails the flag cannot fire, and saying so is more useful
than spending an iteration to discover it.

**Read its cost from two independent signals** once compiles have run, never
from GOP share or raw timer files:

- **SDK host timeline** — `ai_analyzer_timing.py` `cpu_host_rows`, or
  `get_operator_metrics` with `category: host_profiling`, especially
  `Input Quantization and Transformation` as a large share of inference;
- the offload gap — `gap_report.json`, or the compiler's own
  `<cache>/cache/graph_partition_trace.csv`, still lists a `QuantizeLinear` on
  an input edge. Its GOP share is negligible, which is exactly why this gets
  overlooked.

**Prove the arm actually did something.** An arm whose pattern matched nothing
is indistinguishable from the baseline, so confirm all three before crediting
the flag:

1. the compile resolved it -- the log shows `match-power-of-two-quant-kernel`
   as true, with no unknown-option warning naming it;
2. the quantize moved -- the partition trace places it in a partition instead of
   leaving it unsupported, and the offloaded-operator count rises;
3. the numerics did not move. The flag relocates the quantize rather than
   approximating it, so a changed output is a bug to report, not a trade-off to
   accept.

### Offload goal

The loop closes the offload gap, as the `vai-compiler-options-template` skill's
*Choosing flags* describes: from iteration 1 on it proposes the flags that name
an op the best compile left on the CPU.

`threshold_gops_percent` (`#threshold-gops-percent`; **default 2**) is **not**
an automatic lever. Relative GOPs can help identify computationally intense
operators, but **they are not a proxy for relative E2E latency**. Prefer
mapping a **minimum useful set** of partitions to NPU. In rare cases that can
conflict with minimising inference time if the whole model is faster on CPU.

Use the flag only in these extremes (more common at 5–10%+ than at default 2%):

1. **Many small partitions, high total offload if kept.** If each partition
   sits under the threshold, all can be dropped → the user sees ~0% offload;
   seeding `threshold_gops_percent=0` can jump offload high while the model
   stays multi-partition. If a VAIP partition cap still drops work after that,
   tell the user to raise `max_num_partitions` in their own config (off-catalog
   for this skill — do not seed it).
2. **One “low GOPs %” partition that becomes a CPU E2E bottleneck.** A slice
   under ~5% GOPs can still dominate wall time on CPU; seeding
   `threshold_gops_percent=0` keeps it on NPU and can cut E2E immediately.

**How the seeded path still raises offload.** Without a findings seed the loop
stops after the gap-flag bundle and its singles (`exhausted`). That is
intentional: a blind 10 → 5 → 0 sweep has hurt E2E on YOLO-family QoR tables
more often than it helped. When evidence of either extreme is present —
especially `compile_probe` reporting `subgraphs_below_threshold`, or an
offload run stuck below target with no remaining gap flags — seed
`threshold_gops_percent=0` in the findings (rewrite and resume the run if the
file was already written) so the next proposal can force those partitions onto
NPU. Do not seed 10 or 5.

## Final Report

When the loop stops (including on bail-out), report from the outputs in the run
dir the CLIs printed, and name that directory. `run_iteration.py` wrote the
summary, the best config and the gap report again after the last iteration, so
they are current; the `vai-compiler-options-template` skill's *Outputs* describes
each file.

Every run ends with the report on disk as `<run_dir>/final_report.md`, so it
outlives the session. `<run_dir>` is the `run_dir` of the loop that ran last:
the work dir, or its `run-NNN/` directory; the report covers that run and
names the other runs of the work dir. Write it in three steps:

1. Write the parts that need judgment and evidence, the citations and
   evidence of items 3, 4 and 6 below and anything else the user should
   keep, as Markdown into `<run_dir>/final_report_notes.md`.
2. Run
   `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/final_report.py" --run-dir <run_dir> --product-profile <skill_dir>/scripts/vai_profile.py --notes <run_dir>/final_report_notes.md`.
   It writes `final_report.md` from the summary, the ledger and the run
   settings: the goal and the user's words that asked for it, the iteration
   table (item 1), the `best/` config and, when the run's goal is not the
   default, the default goal's pick (*Best by offload, then NPU time (default
   goal)*) with their paths, metrics and flags (items 2 and 3), one
   ACHIEVED / PARTIALLY / NOT ACHIEVED line per objective (item 3), the stop
   reason from `final_stop_check` (item 4), the user's flags (item 5) and
   the excluded flags, each with who left it out and why: the run settings,
   the user during the run, or the product profile. The notes become its
   *Analysis* section. Exit code 3 names the file it could not read or
   write; fix that and run it again, as it rewrites the whole file.
3. Send the same content as the chat message, and end it with a line that
   names the file: `Final report: <run_dir>/final_report.md`.

The items below say what the report holds.

1. Print the iteration table,
   `ledger.load_ledger("<run_dir>/optimization_ledger.json").summary_table(objectives)`:
   its `delta` column is the primary objective's gain over the best before
   the iteration (a new best on NPU time alone shows about 0 there), `npu_delta` the NPU time's
   change against the first iteration with an NPU time, in percent, and an
   offload value marked `*` is a capability probe's estimate. The machine-readable run summary is
   `<run_dir>/optimization_summary.json`. It exists **even when no
   configuration compiled** (`status: compile-failed`, `best: null`), so a
   failed run still yields structured output of every attempt and its failure
   verdict for later re-evaluation or debugging. When that summary carries a
   `handoff` entry (template-offered value-range narrowing), state its
   outcome (`offered`, `declined`, `failed`, `not-installed`, `no-change`,
   `applied`) and whether a rewritten model, an HSI-only result
   (`use-hsi-json-file`), or both together were kept.
2. If a config compiled, report `<run_dir>/best/vitisai_config.json`: its flags
   + metrics, each flag cited to its source path with the rationale it was
   chosen (Transparency). On a `compile-failed` run there is no best config;
   when a stop rule ended it, the summary's `final_stop_check.reasons` start
   with `all-failed`. State the bail-out verdict (**compilation fails under all
   relevant flag combinations**) only when they hold `no-untried-flags`. With
   `no-improvement-limit` or `max-iterations`, say instead how many iterations
   failed and how many candidates were left (`final_stop_check.metrics`:
   `iterations`, `untried_candidates`). Either way, cite the failing
   iterations' verdicts from the summary. When `gap_report.json` has a
   `partial`, also state what that failed compile still offloaded and which
   `failed_partitions` fell back to the CPU: a partial result, never the best.
   Name each flag the user left out during the run, with the user's reason,
   from the summary's `excluded_during_run`.
3. **Evaluate whether each selected goal was achieved.** For every objective the
   user chose at startup, state ACHIEVED / PARTIALLY / NOT ACHIEVED with the
   concrete cited metric from the best iteration:
   - `offload` -> the NPU offload %. Cite the perf/partition source. When NOT
     ACHIEVED or PARTIALLY and CPU ops remain, report the residual gap from
     `gap_report.json` (`offload_gap.entries`, with the compiler's messages).
   - `e2e_latency` -> best `board_e2e_ms` from `sdk_timing.json` vs iteration-0
     baseline (absolute and %), plus dominant host/NPU row from the SDK extract.
     Cite `sdk_timing.json` and the perf-analysis run directory. Next to the
     `best/` pick, always name the summary's `default_goal_best`, the full
     compile the default goal ranks first (offload first, then whole-batch NPU
     time), and its `config` path. Do not call it the NPU-best iteration: a
     config with less offload can have a lower NPU time. When its `index` is not the `best` one, say so
     and give both iterations' whole-batch NPU time (`npu_inference_usec`) and
     E2E time (`board_inference_usec`): `best/` is ranked on E2E, whose host
     part varies from run to run, while NPU time leaves the host out. With
     `default_goal_best` null, say that no full compile measured
     whole-batch NPU time.
   - `npu_latency` -> best whole-batch NPU time (`npu_inference_ms` in
     `sdk_timing.json`, `npu_inference_usec` in the record) vs the iteration-0
     baseline (or the first iteration with this measurement). Give the
     absolute and percent change and the winner's offload. Report the
     objective as unavailable if no iteration has this measurement.
     Cite `sdk_timing.json` and
     the perf-analysis run directory. Give the end-to-end time of the same
     iteration too, marked as not ranked on.
   - `compile` -> whether a compiling config was found. Cite the compile log.
4. State why the loop stopped, citing the concrete stop metric and the ledger
   evidence. Both are recorded: the summary's `final_stop_check` holds the
   `reasons` and the metrics they fired on, and `summary_table()`'s `delta`
   column shows which iterations improved or regressed and by how much. Quote
   those rather than recomputing them. When `gap_report.json` lists CPU-resident
   ops, cite it and name `vai-quantization-guide` (to quantize the model) and
   `vai-custom-op` (to create a custom op) as entry points the user may start
   separately; this skill never starts them.
5. **The user's flags.** When the user's config set flags, say from the
   summary's `user_flags` which of them were replaced at the start and by what
   (`replaced_at_start`: an analysis setting such as `keep_outputs`, a
   required value or a protected value), which the best
   config changed, from what to what and in which iteration (`changed`), and
   which it kept, and why (`kept`). That `kept` is the outcome of the run; the
   `kept` of `select_flags.py --report-only` in Phase 0 listed only the flags
   without an alternative value.
6. **Spills**, from the `spills` of `gap_report.json`, citing its `source`:
   report the FM-driven layers (`fm_driven`) with their spill reason, and note
   that spatial tiling of the OFM may reduce L3 spill; report the layers that
   spill for another reason (`other`) separately. For `unclassified` layers,
   say that their FM-driven state is unknown, because the spill report lacks
   the reason column. With status `no-report`, say that no spill report was
   written: every loop compile sets `enable_cache_file_io_in_mem: "0"` (an
   analysis setting of the profile), but only a complete compile writes the
   report, so a fast run has none; `--spill-workdir` can name a compile output
   that has one. Label any estimate from
   `model_ops.estimate_fm_spill_candidates(<model>, PROFILE.l2_bytes_per_column)`
   (output feature maps beyond 512 KiB of L2 per column, from ONNX shapes
   alone) as a heuristic estimate, not a fact from the spilling report.
7. If the user asks why a particular flag was never tried, answer from
   `excluded_flags(catalog)` -- its `relevance` and cited `exclusion_reason` --
   from `select_flags.py --report-only`'s `dropped_seeds`, or from the graph
   evidence it lacked. "It was not in the candidate set" alone is not an
   answer.
8. Name the run notes, `<run_dir>/run_notes.md`, in one line.

## Non-goals

No functional/numeric correctness checking, no new compiler, no new perf
extractor, no environment variables, and no flag the catalog page does not
publish or the relevance policy marks `excluded`.
Because this skill does not check numerics, the accuracy-trading
flags are `needs-consent` rather than `proposable` -- never enable one on the
user's behalf in autonomous mode. Never reduce or prune the original ONNX to a
compileable sub-network to force a pass -- if nothing compiles, bail out and
report (see the bail-out under *Stop* in the `vai-compiler-options-template`
skill's SKILL.md).

Do not infer a cause the compiler did not state. `offload_gap` routes only the
`CpuBecause` messages that can be cited to the code emitting them; anything else
is `unclassified` and must be reported verbatim.
