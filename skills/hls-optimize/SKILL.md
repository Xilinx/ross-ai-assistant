---
name: hls-optimize
description: Iteratively optimize the HLS kernel against a given criteria (e.g. minimize latency, reduce DSP usage, maximize throughput) by applying and measuring pragma and algorithmic changes.
license: MIT
argument-hint: <optimization-criteria>
compatibility: "Requires Vitis HLS 2026.1+ and the following skills: hls-run-flow, hls-synth-report, hls-cosim-report, and hls-impl-report."
metadata:
  stage: beta
  author: "Alexandre Isoard"
  version: "1.0.4"
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Skill: hls-optimize

Iteratively modify the kernel to improve performance against an optimization criteria, using the other skills to measure progress and recording each attempt in `OPTIMIZED.md`.

**Optimization criteria**: $ARGUMENTS

Examples:
- `/hls-optimize minimize latency`
- `/hls-optimize minimize DSP usage while meeting timing`
- `/hls-optimize maximize throughput (minimize II)`
- `/hls-optimize reduce LUT count below 5000`

## Init component

**MANDATORY**: Before any optimization work, read and execute `./reference/init-component.md`, which makes sure the component has a `vitis-comp.json`.

## Optimization record and version control

All bookkeeping lives in `OPTIMIZED.md`, in the component directory (the directory that contains `vitis-comp.json`). It is the record of the project: where it started, every attempt, and what was learned, so that a later session, or a sub-agent refreshing its memory, can continue from it. Its format is defined in Step 6.
Read it at the start of each session to avoid repeating experiments, and when updating it, ensure that each row has enough detail to re-apply the change.

## Philosophy

**One idea at a time.** Each attempt changes exactly one thing — one pragma, one algorithmic transformation, one loop restructuring. Never combine independent changes in a single attempt. You cannot attribute cause if multiple things changed simultaneously.

**Investigate before moving on.** After each synthesis, read the reports thoroughly. Do not just check whether latency went up or down — understand *why*. Read the loop table: II (`Interval`), `Issue Type`, latency, and the estimated clock. Look for warnings in the log. If something unexpected happened, dig into it before proceeding.

**Use all available tools.** Use the `hls-component-basic-info` skill for the component layout, and the `hls-synth-report` skill for the synthesis report, the pragma report, and the filtered synthesis log. Use the synthesis log to check how each pragma was applied, and the inferred directives (Step 5d) to see what HLS added on its own. Verify that the change had the expected effect, not just that the numbers moved.

**Experimental changes are valid.** A change that tests a hypothesis about the tool's behavior, without expecting to improve the metric, is a valid attempt. Record what you expected and what actually happened.

**Do not rush to run cosim or impl.** Use csim+csynth as the inner loop; escalate as described in Step 7.

**Verify Vitis environment.** 

```bash
which vitis-run
```

If not found, check whether `XILINX_VITIS` is set; if not, ask the user for their Vitis install directory. Then source its settings file:

```bash
source "$XILINX_VITIS/settings64.sh"
```

Do not proceed until `vitis-run` is on PATH.

## Step 0: Establish baseline and get HLS design data

### 0a. Establish a baseline

Before making any change, ensure you have a measured baseline to compare against. The baseline consists of:

1. **cosim latency** (cycles) from cosimulation report
2. **post-route clock period** (ns) from the `Post-Route` row of the Place & Route Timing Summary in the `hls-impl-report` skill's `implementationReportContent`
3. **true latency** = cycles × period
4. **resource utilization** (LUT, FF, DSP, BRAM, URAM) from the Place & Route Resource Summary in the `hls-impl-report` skill's `implementationReportContent`

There are two clocks. The **estimated clock** from csynth (top-module `Slack` in the loop table, `HLS 200-871` / `HLS 200-886` warnings in the log) can be very inaccurate: use it only as an early warning. The **post-route clock period** from impl is the real one, and the only one used for true latency and to judge the final design. A bad estimated clock is not a problem if place and route meets a good clock. A huge one, however, warns that the cycle gain may be lost after place and route, and that impl may take very long or fail while Vivado tries to meet the target.

All four flows must have run successfully on the unmodified kernel (see 0c).

### 0b. Get HLS design reports and data

**MANDATORY**: Get all report data through these skills. **DO NOT** read `.rpt` or log files directly: the skills find the right files and filter the logs.

- `hls-synth-report` skill: get the synthesis report and log content.
  - Returns `synthesisReportContent`, `synthesisPragmaReportContent`, and `synthesisLogContent`
- `hls-cosim-report` skill: get the cosimulation report content and dataflow process/channel content.
  - Returns `coSimulationReportContent` and `dataflowProcessAndChannelContent`
- `hls-impl-report` skill： get the implementation report content.
  - Returns `implementationReportContent`

### 0c. Run HLS flows if reports are missing or stale

If a report is missing or stale, run the corresponding flow with the `hls-run-flow` skill.
Before running csim flow, you must check 'csim.profile_tripcount=1' in .cfg file. If it is not set, update the trip count. When you find it changes the trip count, you must run all flows (csim, csynth, cosim, impl) to get the updated reports before recording the baseline.

### 0d. Record the baseline

On the unmodified kernel, before starting optimization iterations, create `OPTIMIZED.md` (Step 6) with the baseline as attempt 0: a table row with all its numbers, and a section describing the original design and its bottlenecks. If `OPTIMIZED.md` already exists from a previous session, read it, and continue its numbering instead.

## Step 1: Analyze the kernel

You must call `hls-component-basic-info` skill to get the basic component info, including `component_name`, `source_files`, `testbench_files`, `include_paths`, `top_function`. Read this information along with the `synthesisReportContent` and `synthesisLogContent` to analyze the kernel and identify bottlenecks.

- **High II on inner loops** → memory port bottleneck or long recurrence chain. In the loop table, `Interval` is the achieved II; `Issue Type` = `II` (with `Violation Type`, e.g. `Resource Limitation`) marks a loop that missed the `II=` of its pragma. A `PIPELINE` without `II=`, or a loop HLS pipelines on its own, has no target, so its `Issue Type` stays `-` even when `Interval` > 1.
- **Large iteration latency on unpipelined loops** → missing pipeline pragma, or loop not eligible for pipelining (contains a sub-loop that cannot be fully unrolled, e.g. an inner loop with a variable bound). A variable bound alone does not prevent pipelining.
- **Low resource utilization** → opportunity to trade area for performance (unrolling, partitioning).
- **High resource utilization** → risk of fit; verify after every change.
- **Sequential outer loop containing pipelined inner loop** → inner pipeline restarts on every iteration, dominant latency term.
- **Negative `Slack` on the top module** → the estimated clock misses the target; see Step 5b.

For each II violation, read its warnings in `synthesisLogContent` (e.g. `HLS 200-448`, `HLS 200-880`): they name the array, its RAM core and the conflicting operations. If the cause is not clear, the `hls-ii-diagnose` skill classifies it.

## Step 2: Form a hypothesis

Before touching any code, write down:

1. **What you will change** (exact pragma or code transformation)
2. **What you expect to happen** in the `synthesisReportContent` (loop II, latency, resources)
3. **What would confirm the hypothesis** (e.g. "II drops from 5 to 2 because we have 2 memory ports now")
4. **What would falsify it** (e.g. "II stays at 5 despite partition → the bottleneck is the FMA recurrence, not memory")

## Step 3: Choose one optimization technique

Pick one technique per attempt. See the full technique catalogue below.

### Pragma-only changes (lowest risk, try first)

| Technique | Pragma | Effect | When to use |
|---|---|---|---|
| Acknowledge II | `#pragma HLS PIPELINE II=<N>` | Prioritize II over satisfying timing pressure | II violation in csynth report (to acknowledge the real achievable II) |
| Loop unroll (partial) | `#pragma HLS UNROLL factor=<N>` | Replicates loop body N times, reduces trip count by N | Inner loop with known trip count divisible by N |
| Loop unroll (full) | `#pragma HLS UNROLL` | Fully unrolls loop; all iterations in parallel | Short loops (≤ 16 iterations), sufficient resources, constant loop trip count |
| Array partition (cyclic) | `#pragma HLS ARRAY_PARTITION variable=<x> cyclic factor=<N> dim=<D>` | Creates N memory banks; N parallel accesses per cycle | Memory port II bottleneck |
| Array partition (complete) | `#pragma HLS ARRAY_PARTITION variable=<x> complete dim=<D>` | Splits dimension D into individual elements; registers only (no BRAM) for a 1-D array or `dim=0` | Small arrays only |
| Array partition (block) | `#pragma HLS ARRAY_PARTITION variable=<x> block factor=<N> dim=<D>` | Splits into N contiguous blocks | When access pattern is block-sequential |
| Loop flatten | `#pragma HLS LOOP_FLATTEN` | Merges nested loops into a single loop counter | Nested loops with loop-invariant bounds |
| Dataflow | `#pragma HLS DATAFLOW` | Task-level pipelining between functions or loops | Sequential stages that can overlap, non-innerloop pipelining |
| Expression balance | `#pragma HLS EXPRESSION_BALANCE` | Integer expressions are balanced by default (`off` disables it); float/double expressions are balanced only with the global `syn.compile.unsafe_math_optimizations=1` in the config file (applies to the whole design; reorders operations, changes rounding) | Float reductions in the critical path where reassociation is acceptable (set the option) |

### Algorithmic changes (higher risk, higher reward)

| Technique | Effect | When to use |
|---|---|---|
| Loop reordering | Changes memory access pattern; may improve spatial locality or expose better reuse | Poor memory reuse in inner loop; can turn random access into sequential |
| Tiling / blocking | Reuses on-chip data, reduces off-chip bandwidth, make buffer size constant | Memory bandwidth bound, variable size data to chunk into fixed size buffer |
| Local buffer | Stage data into local arrays to decouple memory access from compute | Repeated accesses to same memory region |
| Scalarization | Store data into individual scalars to allow arbitrary accesses and additional simplifications | Repeated accesses to the same memory element; can allow infinite access per cycle |
| Loop fusion | Merge two loop body into the same loop to reduce storage and allow for pipelining | Two consecutive loops with identical loop trip count working on the same buffers |
| Loop fission | Split the loop body into two separate loop to create independent processes in dataflow context | Loop body working on independent arrays/streams causing stall or complex control |
| Replace `float` with `ap_fixed<W,I>` | Shorter pipeline, fewer DSPs, faster clock | Fixed-point arithmetic acceptable for the application |
| Replace division with reciprocal multiply | Eliminates expensive divider | Division inside a loop by constant divisor |

### HLS library usage

```cpp
#include <ap_int.h>              // ap_int<N>, ap_uint<N> — arbitrary-width integers
#include <ap_fixed.h>            // ap_fixed<W,I> — fixed-point arithmetic
#include <ap_float.h>            // ap_float<W,E> — floating-point arithmetic with custom precision
#include <hls_math.h>            // hls::sqrt, hls::exp, etc. — HLS-optimized math
#include <hls_vector.h>          // hls::vector<T,N> — SIMD-style vectorized types
#include <hls_array_partition.h> // hls::array_partition<T,N,K> (local arrays); hls::gather/scatter<T,K> on arrays partitioned cyclic factor=K
#include <hls_stream.h>          // hls::stream<T> — FIFO communication between tasks
#include <hls_burst_maxi.h>      // hls::burst_maxi — high-performance M-AXI burst
```

## Step 4: Implement the change

Use `./template.md` to launch a sub-agent for each attempt. Fill in all bracketed fields before launching. The template tells the sub-agent to make only the described change, run csim and csynth, investigate, and report back without reverting.

## Step 5: Investigate the result thoroughly

After `run csynth`, call the `hls-synth-report` skill and investigate systematically. `synthesisLogContent` keeps all warnings, but only the INFO messages about array partitioning, unrolling, flattening and II violations: check pipelining and dataflow in the loop table of `synthesisReportContent` instead.

### 5a. Check for ignored-pragma warnings

Do this first: if a pragma was not applied, the csynth result reflects the unmodified schedule.

```bash
echo "$synthesisLogContent" | grep -iE "warning|ignored|cannot|unable"
```

Also check the `Ignored Pragmas` list in `synthesisPragmaReportContent` (it can list a pragma on an inlined function that was in fact applied: confirm with the loop table).

| Message (ID) | Meaning |
|---|---|
| `Unable to satisfy pipeline directive for loop ...: contains subloop(s) that are not unrolled or flattened` (SCHED 204-61) | PIPELINE not applied: a sub-loop could not be fully unrolled (e.g. variable inner bound). Pipeline the inner loop instead, or give it a constant bound. |
| `Cannot unroll loop ... as it has a variable trip count` (HLS 214-187) | Full unroll not applied (also when it is implied by a PIPELINE on an outer loop). |
| `Ignored unsupported array_partition pragma` (HLS 214-253) | `dim` exceeds the array rank, or a function argument's array size does not match its call site. |
| II violation (HLS 200-448, HLS 200-880) | PIPELINE applied, but the II target was not met: see 5c. |
| `Estimated clock period ... exceeds the target` (HLS 200-871), `Cannot meet target clock period` (HLS 200-886) | The schedule misses the clock: see 5b. |

A partial `UNROLL factor=N` whose factor does not divide the trip count, and a `LOOP_FLATTEN` with a variable inner bound, are still applied (HLS 214-188, HLS 214-381).

If a pragma was ignored, fix the pragma or restructure the code and re-run before drawing any conclusions from the reports.

### 5b. Read the synthesis report

In the loop table of `synthesisReportContent`, for the loops of interest, check:
- Did II (`Interval`) change on the expected loop? On any other loop (unexpected side effect)?
- Did total latency change by the expected factor?
- Did resource usage change? By how much?
- Did the estimated clock change? It is only an early warning (see Step 0a), so ignore small changes. If it now exceeds the target by a wide margin (a negative `Slack` on the top module, `HLS 200-871` / `HLS 200-886` in `synthesisLogContent`), do not count the cycle gain as an improvement yet: it is likely to be lost after place and route, and only impl can tell (typical cause: a float accumulator revisited sooner than the add latency, chained into one cycle to honor `II=1`).

### 5c. Read the II violations

For a loop with `Issue Type` = `II`, read its II-violation warnings in `synthesisLogContent` (e.g. `HLS 200-448`, `HLS 200-880`): they name the array, its RAM core and the conflicting operations. If the cause is not clear, the `hls-ii-diagnose` skill classifies it.

### 5d. Read the inferred directives

First, find the inferred directives file within the component directory:

```bash
find $component -name "inferred_directives.ini" 2>/dev/null
```

Then read the file to check whether HLS auto-applied any directives you didn't expect. Array partitions, loop flattening, pipeline pragmas can be inferred automatically and can interact with your pragma.

### 5e. Verify that the transformation was applied

| Pragma | Where to look | Confirmation |
|---|---|---|
| `ARRAY_PARTITION` | `synthesisLogContent` | `Applying array_partition to 'buf': Cyclic partitioning with factor 4 on dimension 1.` (HLS 214-248) |
| `UNROLL` | `synthesisLogContent` | `Unrolling loop 'L' ... completely with a factor of N` (HLS 214-186) or `... partially with a factor of N` (HLS 214-188) |
| `LOOP_FLATTEN` | `synthesisLogContent`, loop table | `Flattening a loop nest with inner loop 'L_i' ... and outer loop 'L_o' ... successfully.` (HLS 200-2259); a single `L_o_L_i` row in the loop table |
| `PIPELINE` | loop table | `Pipelined` = `yes`, achieved II in `Interval` (`no` when the pragma was not applied, see 5a) |
| `DATAFLOW` | loop table | `dataflow` in the function's `Pipelined` column |

To list the transformations csynth reports:

```bash
echo "$synthesisLogContent" | grep -iE "applying|inferring|unrolling|flattening"
```

If the expected confirmation is missing, the pragma may have been ignored: cross-reference with 5a.

## Step 6: Record the result — MANDATORY after every attempt

**Do this before deciding whether to escalate, before reverting, and before starting the next attempt. Never skip this step, including for failed attempts.**

Update `OPTIMIZED.md` immediately after reading the csynth report, with the present attempt's data: do not wait until the end of the session. Record failed attempts as carefully as successful ones: the next session reads this file to avoid repeating experiments. Assume that only the original design and the final one are kept: the file must explain how to get from one to the other, and why.

The file has three parts, in this order:

1. **Summary table**, one row per attempt (attempt 0 is the baseline). Use `-` for a flow that was not run for that attempt; true latency needs both cosim and P&R.

   | Attempt | csynth latency (cycles) | cosim latency (cycles) | csynth est. clock (ns) | post-P&R clock (ns) | true latency (ns) | LUT | FF | DSP | BRAM | URAM | Comments |
   |---|---|---|---|---|---|---|---|---|---|---|---|

   Comments say what improved or degraded for that design (e.g. the II of the main loop, a new bottleneck, timing), and whether the attempt was kept or reverted.

2. **One section per attempt**, `### Attempt N: <title> (kept | reverted)`, self-contained:
   - **Change:** what was changed, in a few words, relative to the previous kept design. Include a snippet or a diff for anything important that is hard to describe (a restructured loop, a new pragma placement), so the change can be re-applied from this section alone.
   - **Purpose:** the hypothesis: what it was expected to improve, and why.
   - **Result:** what happened, and anything to improve or try next.

   The section for attempt 0 describes the original design and its bottlenecks.

3. **Lessons learned**: pitfalls met across all attempts (a pragma HLS ignored, a misleading report, a flow that failed and how it was fixed, a constraint on the design). Add to it as you go, not only at the end.

**If the attempt improved the target metric or confirmed a useful hypothesis**, keep the code and continue from it.

**If the attempt did not help** (latency got worse or did not improve, or impl showed that the post-route clock lost the cycle gain), record it first, then undo your edit to return the kernel to the previous kept state. You made the edit, so revert it by editing the source back; do not use git to do it.

## Step 7: Decide whether to escalate

| csynth result | Action |
|---|---|
| Latency improved ≥ 10% OR II reduced on a dominant loop | Escalate: run cosimulation flow. If the estimated clock now exceeds the target by a wide margin, impl decides whether the gain is real; expect a long impl run that may fail to meet timing, and prefer a change that fixes the clock if one is apparent. |
| Latency unchanged, but hypothesis was confirmed (e.g. II matched expected value) | Valid data. Move on to the next hypothesis. |
| Latency got worse | Investigate why, then **record it (Step 6) before reverting**. The result may reveal a real constraint. |
| csim FAIL | Fix logic error or revert immediately. |

For `run cosim`: call `hls-cosim-report` skill to get `coSimulationReportContent` and `dataflowProcessAndChannelContent`. Compare cosim cycles to the csynth estimate: csynth is a static estimate; cosim measures the test data and can be higher (e.g. memory backpressure, stalls) or lower.

For `run impl`: only run when cosim confirms latency improvement. Call `hls-impl-report` skill and use the `Post-Route` period in `implementationReportContent` as the actual post-route clock period and compute true latency = cosim_cycles × period_ns.

## Step 8: Update skills with lessons learned

After each attempt — successful or not — update the relevant `SKILL.md` with findings that are general enough to apply to future kernels:

- If a technique had an unexpected interaction with HLS (e.g., auto-inferred flatten conflicted with your pipeline pragma), note it.
- If the II-violation warnings pointed to a root cause that wasn't obvious from the loop table, note the pattern.

## Cost model for the inner loop

| Step | Typical runtime | When to run |
|---|---|---|
| `run csim` | 30 s – 2 min | Always — correctness gate |
| `run csynth` | 1–2 min for small kernels (includes IP packaging; longer for large designs) | Always — the main investigation tool |
| `run cosim` | 30 s – 5 min | Per Step 7 |
| `run impl` | 1 – 30 min | Per Step 7 |

## Stopping criteria

Stop iterating when any of the following is true:
- The optimization criteria is met.
- Three consecutive attempts produced no improvement, and no new hypothesis remains to test.
- Resource utilization is approaching device limits (> 60% of any constrained resource) and further improvement requires more resources.
- The improvement per attempt has diminished to < 5% of baseline.

When stopping criteria are met, make sure `OPTIMIZED.md` is complete (every attempt in the table and in its own section, the final design's numbers, the lessons learned), then summarize the lessons learned.

**In interactive mode**: ask the user if they want to update the relevant `SKILL.md` with the new insights. The update role is described in step 8 above.

**In non-interactive mode** (invoked via `claude --print`): skip the prompt — do NOT update any `SKILL.md`. Print the summary and exit.
