---
name: vai-perf-analysis
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: 'Analyze performance of VAIML compiled models from a board run, in one
  of three profiling modes: normal (NPU time, per-operator and per-node timing), enhanced
  (per-layer compute-bound vs I/O-bound verdict and per shim port bandwidth) and advanced
  (experimental; per-function cycles and stalls from an AIE event trace, e.g. for
  multi-phase TGs). Answers questions about model and custom op performance and bottlenecks.
  Use when analyzing timing and bottlenecks from a VAIML board run.'
allowed-tools: Bash, Read, Grep, Glob, Write, Edit, Agent
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Performance Analysis Skill

## Contents

- [Access command](#access-command)
- [Description](#description)
- [Arguments](#arguments)
- [Pre-requisites](#pre-requisites)
  - [Enhanced Profiling](#enhanced-profiling)
  - [Advanced Profiling](#advanced-profiling)
- [MCP Data Sources](#mcp-data-sources)
  - [Number of cycles/time spent on NPU Inference](#number-of-cyclestime-spent-on-npu-inference)
  - [Finding the biggest offenders](#finding-the-biggest-offenders)
  - [Enhanced Profiling - Compute-bound or I/O-bound](#enhanced-profiling---compute-bound-or-io-bound)
- [Analyzing the raw data](#analyzing-the-raw-data)
  - [Enhanced Profiling - Raw data](#enhanced-profiling---raw-data)
  - [Advanced Profiling - call tree and per-function timing](#advanced-profiling---call-tree-and-per-function-timing)
- [Fallback: no MCP server](#fallback-no-mcp-server)
- [Producing a report](#producing-a-report)

## Access command

This skill must always be accessed through another skill or the worker, never directly.
Allowed workers are `vai-custom-op-worker` and allowed Skills: `vai-custom-op`, `vai-custom-op-implementation`, `vai-custom-op-planner`, `vai-compiler-options`.

## Description

Analyze performance of VAIML compiled models from a board run. What can be answered
depends on the profiling mode the run was made with:

| Mode | Board run | What it gives | Where to read it |
|------|-----------|---------------|------------------|
| `normal` | Plain run, no profiling options | NPU time, per-operator and per-node timing | [MCP Data Sources](#mcp-data-sources) |
| `enhanced` | `"ai_analyzer_enhanced_profiling": ["control_instrumentation"]` | Per-layer compute-bound vs I/O-bound verdict, per shim port bandwidth | [Compute-bound or I/O-bound](#enhanced-profiling---compute-bound-or-io-bound), [Enhanced Profiling - Raw data](#enhanced-profiling---raw-data) |
| `advanced` (experimental) | `"ai_analyzer_enhanced_profiling": ["trace"]` | Per-function cycles and stalls on the traced cores (multi-phase TGs) | [Advanced Profiling](#advanced-profiling---call-tree-and-per-function-timing) |

Every mode still gives the `normal` timing; `enhanced` and `advanced` each add different
data, at the cost of extra setup and some run-time overhead, so take headline numbers from
a `normal` run. The `enhanced` and `advanced` modes need the board run set up as in
[Pre-requisites](#pre-requisites).

**Reading the data.** `normal` and `enhanced` data should be read through the AI Analyzer MCP
server when it is configured in the client. Tool names below are written bare
(`get_npu_time_summary`); in Claude Code they are `mcp__aianalyzer__<tool>` (e.g.
`mcp__aianalyzer__get_npu_time_summary`) when the server is registered under its own name,
`aianalyzer`. The server needs the optional `[mcp]` extra of the `aianalyzer` package.
First try to install it in the activated Ryzen AI / Vitis AI Python environment, where
`aianalyzer` is already installed:

```bash
python -m pip install "aianalyzer[mcp]"
```

If the package cannot be found, installation fails, or the current environment cannot
be modified, use [Fallback: no MCP server](#fallback-no-mcp-server) or the raw profiling
data instead. Do not repeatedly troubleshoot MCP installation. Otherwise, register
the server from that same environment:

```bash
claude mcp add aianalyzer --scope user -- <path_to>/aianalyzer-mcp
```

When MCP tools are not available, use the script described in
[Fallback: no MCP server](#fallback-no-mcp-server) instead or access the profiling raw data directly. Also
when MCP is available there might be a need to access the raw data in case the MCP response is incomplete.
`advanced` data never goes through MCP.

## Arguments

- `run_dir` (required): the directory with the artifacts of a board execution. This is
  required both to call the MCP tools and to invoke `ai_extract.py`.
- `--mode normal|enhanced|advanced` (default `normal`): the [profiling mode](#description)
  the run was made with, which decides the data to read. If the run lacks the data for the
  requested mode (e.g. `enhanced` on a run without instrumentation), say so and fall back to
  the `normal` analysis.
- `question` (optional): what to answer; without it, produce a [report](#producing-a-report).
- `--compare <run_dir2>` (optional): a second run to compare against.

## Pre-requisites

### Enhanced Profiling

Some methods like `get_compute_io_bound` needs an instrumented board run whose results
are post-processed with `vaiprofile` utility. Without those steps MCP might report errors such as `model_performance_cause.csv not found` and other tools might fail.

**Compilation must have happened with the instrumentation options** in the `vaiml_config` block of `vitisai_config.json`. The first takes effect at compile time, the second at run time; both are required.

```json
"ai_analyzer_enhanced_profiling": ["control_instrumentation"],
"profiling_runtime_config": {
  "control_instrumentation": {
    "aie_tile": "compute_io_bound",
    "interface_tile": "detailed_ddr_read_bandwidth:0"
  }
}
```

`interface_tile` is optional. It selects one shim (interface tile) DMA channel to count
in detail in every shim tile in use.

**Post-process the raw tracing data with `vaiprofile`** (from the product python environment), from the board run directory. The board run only leaves raw `dtrace_dump_*` files.

```bash
cd <run_dir>
vaiprofile-collect-data .
vaiprofile --generate-profile-report . vai_profile.zip
```

This writes `analyze_multiple_runs/merged_results/model_performance_*.csv`, which the tools need to get more detailed insights.

`vaiprofile-collect-data` moves the `record_timer_*.json` files into `vai_profile_data/`. Keep a copy of the file in its original location.

### Advanced Profiling

Compile and run with this option in the `vaiml_config` block of `vitisai_config.json`:

```json
"ai_analyzer_enhanced_profiling": ["trace"]
```

## MCP Data Sources

The MCP server has no name/operation filtering. Always fetch a single-inference timing table and filter the rows yourself on name or type.

### Number of cycles/time spent on NPU Inference

The number of cycles spent during AIE computation (without the host) is given by `average_npu_time_usec` from
`get_performance_summary`. This is the actual time the NPU spends executing the model per inference. Always report it first
and frame the rest of the analysis around it. In that same report, there is listing per operator that shows their
contribution to `average_npu_time_usec`. Each entry in the list has a category. Only look at category "npu"
unless if it is otherwise requested. Never report timings based on the whole execution (CPU + NPU) and keep yourself local to NPU timings.

Example:

```
get_performance_summary(folder=<run_dir>)
get_operator_metrics(folder=<run_dir>, category="npu")
```


> Important: Only look at the host side is explicitly asked for. The numbers are generally not real and might biased the users of this skill.

### Finding the biggest offenders

Per-node timing is **per inference**. Use `N = inference_count - 1` (the last inference).
The first inference carries warm-up overhead e.g. program-memory loads and cold caches and it is not
representative. If that index is rejected, fall back to `inference=0`.

```
get_single_timing_dataframe(folder=<run_dir>, timeline=<npu>, inference=<N>)
```

Sort the returned rows by `Execution Time.Cycles` descending and take the top N.
Convert to time with `clock_freq_mhz` from the summary.

**Do not aggregate across inferences.**

### Enhanced Profiling - Compute-bound or I/O-bound

This section gives deeper insights on where time is spent as an operator gets
executed. Without the information here it is only possible to say *how much* a layer costs,
but not whether that cost is arithmetic or data movement. That one simple fact decides which artifact to edit: a compute-bound layer needs kernel work, an I/O-bound layer needs tiling work.

```
get_compute_io_bound(folder=<run_dir>)
get_compute_io_bound(folder=<run_dir>)
```

> Note: If the run was not instrumented, `get_compute_io_bound` says so and names both required keys. Report that plainly and do not fall back to guessing boundness from timing data.

Point it at the top-level board run directory. It finds the report itself and
returns, per AIE layer:

| Field | Meaning |
|-------|---------|
| `layer_id` | AIE layer ID |
| `kernel` | Backend kernel name (e.g. `custom_ops::mul_kernel<bfloat16, ...>`) |
| `boundness` | `Compute` or `I/O` |
| `cause` | Readable reason, naming the level that stalls (e.g. `I/O bound due to WTS L2 -> L1 transfer`) |
| `core_stall_pct` | Core stalls as % of total NPU cycles |
| `layer_cycles` | Total ammoun of cycles spent in the layer |
| `compute_cycles` | Cycles the core spent computing |
| `core_stalls` | Cycles the core spent stalled (it can be for different reasons) |
| `memory_stalls` | Cycles stalled due to bank conflicts in L1 memory |
| `ifm_starvation` | Cycles the core waits for expected data to arrive in L1 on port 0 (IFM) |
| `wts_starvation` | Cycles the core waits for expected data to arrive in L1 on port 1 (WTS) |

In this MCP call, `IFM` means the first input port of an AIE compute core and `WTS` the second input port. For custom ops the concepts of IFM/WTS do not apply. Read them as the kernel's first and second input ports directly.

## Analyzing the raw data

### Enhanced Profiling - Raw data

One instrumented board run is enough as long as use the same process. All of its inferences go into a single `vai_profile.zip` and `vaiprofile --generate-profile-report` splits them back. The raw data is then placed in `analyze_multiple_runs/merged_results/` that holds `<model_name>.xlsx` and the same data as CSVs:

| Report | Content |
|--------|---------|
| `model_performance_summary.csv` | Share of inference time per bottleneck category |
| `model_performance_cause.csv` | Per layer: kernel, Compute or I/O, cause |
| `model_performance_gist.csv` | Per layer: the counters behind the verdict |
| `<model_name>.csv` | Raw telemetry: per shim column and DMA channel, bandwidth and running/starvation/backpressure cycles |

Verdict rules:
- A layer is `Compute` bound when the core computes for more than 80% of its cycles.
- Otherwise, it is I/O-bound on `IFM` (core DMA channel 0) or `WTS` (core DMA channel 1), whichever starves more while the core is stalled.

**For custom ops, read the channel data from the source instead of relying on the IFM/WTS categorization.** Custom ops have no
IFM/WTS metadata. Instead ,ap a port to a costum op input through the custom op's tiling (e.g. the L3 -> L2 channel each `set_l3_to_l2_transfer` uses). Use the per-inference files instead, which list ports as they are:

- `merged_results/AIELayerCycles_ctx_<c>_run_<r>_inf_<N>.json`, under
  `AIE.<uc>.Layers.<n>.bw_details`: one entry per active shim port (`col`, `row`, `channel`,
  `direction`) with `running_cycles`, `stall_cycles`, `read_bytes` and
  `peak_read_bandwidth(MB/s)` (bytes over running + stall cycles, i.e. while the port is active).
- the same layer's `compute_io_details`: core-side lock starvation and backpressure per core DMA
  channel (`lock_starvation_ch0/ch1_cycles`, ...).

Use the last inferences. Only ports that moved data during the layer are listed.

### Advanced Profiling - call tree and per-function timing

> **Experimental.** The tools do not fully support this flow yet (e.g. `vaiprofile -io`
> rejects the current trace file names) and captures can be cut off. Cross-check the
> results against `normal`/`enhanced` data before acting on them.

The event trace mode records every function call and stall on the traced cores, so it gives
timing per function inside a kernel. This suits multi-phase TGs: each phase is its own
function under `main`, so its cycles, call count and stalls, etc, come out separately.

Prefer one inference: `statistic.json` sums all inferences in the trace (the
`--ml-timeline` file does not select one); otherwise divide `Running Time` by their count.
The board leaves `aie_trace_gmio_*.txt` streams and `aie_event_runtime_config_*.json`; each
stream carries a different group of traced tiles (core or shim, listed in the config) and
streams for idle tiles are empty (1 byte). Decode all of them together.

**Decode** a run captured as in [Pre-requisites](#advanced-profiling), from the board run
directory, in the TA environment. `vaiprofile` writes the
layer timeline `AIELayerCycles_*.json`, then stops: its `-io` pipeline only accepts traces
named `aie_trace_ctx_*_strm_*.txt`, so `vaianalyze` is called directly on the streams:

```bash
cd <run_dir>
vaiprofile-collect-data .               # -> vai_profile.zip (vaiprofile's input); moves the files into vai_profile_data/
vaiprofile . vai_profile.zip -io || true # -> Create vai_profile_dir with vai_profile_dir/AIELayerCycles_*.json, etc, then exits with an error (expected)
aie-peano-elf-disassembly.py --work-dir <cache>/vaiml_par_0/0/aiecompiler/Work --output trace_work
cd vai_profile_dir
vaianalyze --trace "$(ls aie_trace_gmio_*.txt | paste -sd:)" \
  --trace-config aie_event_runtime_config_<n>.json --pkg-dir ../trace_work \
  --ml-timeline AIELayerCycles_ctx_0_run_0_inf_0.json --collect-data
```

This writes `vai_profile_dir/statistic.json`; if `vaianalyze` printed "Stopping further
processing", the trace was cut off and it only covers the decoded part. Per traced tile,
`DATA.<tile>.ALL.STATISTIC` lists one entry per function and state:

| Field | Meaning |
|-------|---------|
| `Name` / `DemangleName` | Function (mangled / readable) |
| `State` | `RUNNING`, a `*_STALL` state (lock, memory, stream, cascade, group core stall), or `port running` |
| `Running Time` | Total cycles in that state, over all calls |
| `Longest Time` / `Shortest Time` | Cycles of the longest / shortest single call |
| `First Execution Time` / `Last Execution Time` | Cycle of the first / last occurrence |
| `Percent` | `Running Time` over the tile's `Total Cycles` |

**Call tree.** The nesting comes from the link step, not the trace: each core's
`aiecompiler/Work/aie/<col>_<row>/Release/<col>_<row>.calltree` lists the static call tree
(`__start` -> `_main_init` -> `main` -> kernels/phases) with stack size per level. Join it
with `statistic.json` on the mangled name to get a timed call tree: cycles per phase,
how often each phase ran, and which phase owns the stalls.

# Fallback: no MCP server

Use this only when the AI Analyzer MCP tools are not available in the client. It works on
any board run, with or without enhanced profiling or trace data.
`<skill_dir>/scripts/ai_extract.py` reads the same report through the AI
Analyzer SDK (`dlanalyzer`), so it needs the Ryzen AI / Vitis AI Python
environment. If the user passed it, source it first;
otherwise assume the environment is already in place (e.g. the Vitis AI Docker
container) and do not search for an activate script.

```bash
bash -c '[source <activate_path> 2>/dev/null &&] python3 <skill_dir>/scripts/ai_extract.py <run_dir> [FLAGS] 2>/dev/null' | grep -v "^2026\|^Loaded ONNX\|^Error getting schema"
```

| Flags | Output | Replaces |
|-------|--------|----------|
| `--compact --human` | NPU Compute, inference time, per-type breakdown | Step 1 |
| `--top N --human` | Top N slowest nodes | Step 2 |
| `--query "PATTERN" --human` | Nodes matching a name/type regex | Step 3 |
| `--boundness --human` | Per-layer verdict, same fields as `get_compute_io_bound` | Compute-bound or I/O-bound |
| drop `--human` | JSON instead of text | -- |
| `-o FILE` | Also write JSON to FILE | -- |

Run `ai_extract.py --help` for the full flag list.

Caveats versus the MCP path:

- `--top` / `--query` rank over the whole report, which repeats every node once
  per inference; de-duplicate by node name before quoting a top-N or a share.
- `--boundness` runs the `vaiprofile` post-processing itself when the report is
  missing (see [Pre-requisites](#enhanced-profiling)), which moves the
  `record_timer_*.json` files; run the other modes first.


### Step 5: Answer the question

Using the extracted data, answer the user's question directly with exact
numbers and percentages. Ground every number in a tool result; say plainly when
the data does not answer the question.

# Producing a report

1. Lead with **NPU Compute** (`average_npu_time_usec`). This is the target and the first value in the summary.
3. Express custom-op and per-op costs as a percentage of NPU Compute, not of
   the host kernel window.
4. Report on the results on Enhanced Profiling and detailed tracing performing bottleneck analysis
