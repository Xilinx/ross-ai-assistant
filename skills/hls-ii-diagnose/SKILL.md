---
name: hls-ii-diagnose
description: 'Diagnose the root cause of an II (initiation interval) violation in a synthesized Vitis HLS component, classify the bottleneck, and cite the supporting evidence — without modifying source or running flows.'
license: MIT
compatibility: Requires the hls-synth-report skill. The violation-record helper requires Python 3; the memory-port analysis also requires Vitis HLS 2026.2+.
argument-hint: <component_location> [loop-or-function-label]
metadata:
  stage: beta
  author: "Zayn He"
  version: "1.5.2"
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# hls-ii-diagnose

Diagnose **why** a pipelined loop or function did not reach its target II, classify the bottleneck into a known category, and cite the evidence. This skill produces a *diagnosis only* — the calling agent (e.g. `hls-optimize`) decides whether and how to fix it.

## When to use

Use after C synthesis (`csynth`) has completed, when a pipelined loop or function has an achieved II greater than 1 — either `II achieved` > `II target` when a target is set, or `II achieved` > 1 with no target set.

Also use it when a function or dataflow region has a larger `Interval` than expected and none of its own pipelined loops shows a violation. The limiter may then be a black-box module that HLS does not schedule, such as a generated IP (category (d)).

**Out of scope:** choosing/applying the fix (that is the caller's decision), running any flow, and designs whose II already meets target.

## Inputs

- `component_location` (string, required) — absolute path to the Vitis HLS component directory (the folder containing `vitis-comp.json`).
  - If the user does not specify it and you are inside the Vitis Unified IDE, call `getActiveComponentLocation`. Otherwise ask the user.
- `target_label` (string, optional) — a specific loop or function to focus on. If omitted, diagnose the loop/function with the worst `II achieved / II target` ratio.

## Prerequisite

The component must already be synthesized. This skill does **not** run flows. If the synthesis reports/log are missing or stale, ask the caller to run `hls-run-flow` first.

## Workflow

### Step 1 — Collect the evidence

The log and the `hls/` folder are in `<comp_dir>` = `<component_location>/<work_dir>`, where `<work_dir>` is `configuration.work_dir` in `<component_location>/vitis-comp.json`:
- `.` for a component built with `v++ -c --mode hls --work_dir` or from a Tcl script: the files are directly under `component_location`;
- the component name for a component created in the Vitis Unified IDE or with the Vitis Python API: the files are one folder down.

If there is no `vitis-comp.json`, use `.`.

1. **Report.** Invoke the `hls-synth-report` skill on `component_location` to obtain `synthesisReportContent`, `synthesisPragmaReportContent`, and `synthesisLogContent`. Use the report to find the loop/function with the worst II ratio if no `target_label` was given. Do not classify from the summary tables: their violation labels are coarse (e.g. "Memory Dependency" is also reported for recurrences that do not involve memory ports).
2. **Raw synthesis log.** The scheduler brackets each pipelined loop/function with two `INFO:` lines, `[SCHED 204-61] Pipelining loop '<label>'.` (or `Pipelining function '<label>'.`) and `[HLS 200-1470] Pipelining result : ...`. `hls-synth-report` filters `INFO:` lines out, so read the raw log:
   - `<comp_dir>/logs/hls_compile.log` — components built with `v++ -c --mode hls` (config-file flow), in the IDE or with the Python API.
   - `<comp_dir>/hls/hls.log` — components built from a Tcl script (`vitis-run --mode hls --tcl` with `open_component`). These have no `logs/` folder; `vitis-run` writes its own `logs/hls_run_tcl.log` where it was launched, which may not be next to the component.

   Use whichever exists. If only `hls/hls.log` exists, `synthesisLogContent` may read "Synthesis log file does not exist"; this is expected — read `hls/hls.log` directly instead of asking for a re-run.

   ```bash
   C=<component_location>
   WD=$(sed -n 's/.*"work_dir" *: *"\([^"]*\)".*/\1/p' "$C/vitis-comp.json" 2>/dev/null | head -1)
   D=$C/${WD:-.}    # <comp_dir>
   LOG=$D/logs/hls_compile.log
   [ -f "$LOG" ] || LOG=$D/hls/hls.log
   # result lines, to spot violations (Final II > Target II, or > 1 with no target):
   grep -E "Pipelining result" "$LOG"
   # the full block of the violating loop/function, from its SCHED 204-61 line to its result line:
   awk "/SCHED 204-61\] Pipelining (loop|function) '<target_label>'/{f=1} f; /Pipelining result/{f=0}" "$LOG"
   ```

   The block starts at the `SCHED 204-61` line. Other lines in the log also contain `Pipelining loop`, such as `[HLS 214-376] Pipelining loop< label> at <file>:<line> due to pipeline_loops threshold` for a loop pipelined automatically; they are printed before scheduling and are not part of the block. Read the whole block, not just the result line. Note the carried variable (scalar or array element), the distance/offset, the producer/consumer line numbers, and every warning in it.
3. **Schedule report.** `<comp_dir>/hls/.autopilot/db/<module>.verbose.sched.rpt`, where `<module>` is the loop/function's module name from the log messages (e.g. `test_Pipeline_encryption_cfb8_loop`). Each line shows an operation, the stages it spans (`[20/20]…[1/20]` = a 20-stage operation) and its delay. `.autopilot` is a hidden folder, so a plain file listing may not show it: open the report by this path instead of searching for it.

   ```
   ST_3 : Operation 72 [20/20] (1.18ns) ---> "%output_block = call i8 @process, ..." [cfb.hpp:442] ---> 'call' ...
   ```

4. **Violation records (when available).** For a failed dependence, resource or loop exit constraint, HLS stores one record per II that failed in the module's `.adb` file. Other causes leave no record (see the cross-check table in Step 2). Print the records with the helper in this skill's directory:

   ```bash
   <skill_dir>/hls-scripts/run.sh <component_location> [loop_label]
   ```

   Run it without looking for the `.adb` yourself: the helper finds the files, and they are in the hidden `.autopilot` folder, which a plain file listing may not show.

   Each record gives the type (`DEPENDENCE`, `RESOURCE`, `LOOP_EXIT_DEPENDENCE`), the II that failed, the iteration distance (`depDistance`), the port count (`numPorts`) and the two ops involved. The records are a cross-check, not a requirement: if the helper finds no `.adb`, prints no record, or cannot run (it needs Python 3), continue with the log.

### Step 2 — Triage: what limits the II

Decide from the messages in the block which kind of limiter you have, then go to the matching analysis.

| The block shows | What it means | Go to |
|---|---|---|
| `HLS 200-880` "Unable to enforce a carried dependence constraint (II = N, distance = D, offset = F) between … and …" | A carried dependence (recurrence) cannot be enforced at this II. Names the producer and consumer, the II, the distance and the offset; does not print the path. | Step 3 |
| `HLS 200-2199` "Potential resource conflict … on common resource X" between two accesses to the same **array**, usually with `HLS 200-2198` lines | Despite the wording, a failed recurrence: HLS prints it *instead of* 200-880 when both ends of the failing path access the same array. Not necessarily a port problem; does not show the II, distance or offset. | Step 3 |
| `HLS 200-2199` between two **FIFO** reads (or two FIFO writes) on the same port (`hls::stream`, streamed array), with `HLS 200-2198` lines | Several accesses to one FIFO in one iteration. A FIFO has one read and one write port, so the accesses are serialized; the 2198 lines list the chain of accesses competing for the port. Typical cause: HLS cannot prove that the accesses go to different streams (e.g. a stream index computed from runtime data) or that they are mutually exclusive. | (c) |
| `HLS 200-885` "Unable to schedule … due to limited memory ports" or "… due to limited resources" | Accesses to a memory (memory ports), or operations on another limited core (limited resources), need more slots than available at this II. | (c); for memory ports, with the analysis in `./reference/memory-ports.md` |
| `HLS 200-882` "User specified resource constraint cannot be honored operation type …" | The limit set by an `allocation` pragma is too low for the operations of that type at this II. | (c) |
| `HLS 200-448` "Lower bound of II is N due to multiple operations accessing core:…" | A bound computed before scheduling: the listed accesses (mutually exclusive groups already counted once) need more port slots than the core has. | (c) |
| `HLS 200-878` "Unable to schedule the loop exit test … in the first pipeline iteration", usually with `HLS 200-2248` "Failed to schedule the side effect node … after the loop exit node …" and `HLS 200-2198` lines | The loop exit condition must be computed within the first II cycles, and its computation takes longer. The 2198 lines show the chain. | (e) |
| `HLS 200-2248` "Failed to schedule '…' operation … on array X within the first N cycles (II = N)", with `HLS 200-2198` lines | A read or write of an input or inout top-level argument must happen within the first II cycles, and the operations before it take longer. The 2198 lines show the chain from the argument read to the access. | (e) |
| `HLS 200-2253` "Unable to schedule … in the first N clock cycle(s)" | Reported after the final schedule; explains extra cycles between consecutive executions of the pipeline (rewind delay), not the II. | not an II cause |
| `HLS 200-886` / `HLS 200-887` / `HLS 200-871` timing warnings next to a failed recurrence | The scheduler squeezed the recurrence chain into fewer cycles to honor II. A symptom of the recurrence, not a separate cause. | the recurrence (Step 3) |
| No II target and no failure message | HLS relaxed II to satisfy timing. | (a), then Step 3 if a recurrence is present |
| The interval comes from a module with no `Pipelining result` line | A module HLS does not schedule. | (d) |

More than one row can apply; follow each one.

**Cross-check with the violation records** (Step 1, item 4), if you have them. They should agree with the log; if they do not, report both.

| Record | Goes with | What it adds |
|---|---|---|
| `DEPENDENCE` | `HLS 200-880`, or `HLS 200-2199` on an array | The II that failed and the iteration distance of the failed dependence, which 200-2199 does not print. One record per failed II. |
| `RESOURCE`, `numPorts` >= 1 | `HLS 200-885` memory ports, or `HLS 200-448` | For 200-885, one record per failed II. For 200-448, a single record whose II is the lower bound, not a failed attempt. |
| `RESOURCE`, `numPorts` = -1 | `HLS 200-2199` on a FIFO | The II that failed, per pair of accesses. |
| `LOOP_EXIT_DEPENDENCE` | `HLS 200-878` | The II that failed. |
| no record | `HLS 200-2248` on a top-level argument, `HLS 200-882`, a black-box module, or a loop that met its II (possibly by breaking timing) | Nothing: these causes are not recorded. |

### Step 3 — Analyse the recurrence

**3a. Rebuild the cycle.** A recurrence fails because a cycle of constraints (the path from the consumer back to the producer, plus the carried dependence that closes it) does not fit into the II. With iteration distance d, the path may take at most II × d cycles (minus the offset of the dependence), so the same path fits a smaller II when d is larger. Take d from the 200-880 line or from the `DEPENDENCE` record; do not assume it is 1.

- If the log printed `HLS 200-2198` "Existing conflicting constraints include from A to B with distance of N" after a 200-2199 line on an array, that list is the path from the dependence's consumer back to its producer. The closing edge — the carried dependence between the two ops named in the 200-2199 line — is **not** in the list; add it yourself to get the whole cycle. "distance of N" is the cycle offset of that edge (how many cycles B must follow A), **not** an iteration distance; a line from an op to itself is that op's own latency.
- Otherwise (`HLS 200-880` only), trace the path in `verbose.sched.rpt` from the consumer named in 200-880 back to the producer, through the operations and stages between them.

**3b. Find why the cycle does not fit.** There are two kinds of answer; the fix direction depends on which one it is.

- **A long element on the cycle.** Follow the cycle through the stages: the operation that spans the most stages (or whose delay dominates) is the long-latency element. Do not infer it from source alone; the log may name only a `store`/`load` of the carried variable while the real cost is a call between them. Common sources (not exhaustive):
  - a non-inlined function call, treated as a black-box latency the scheduler cannot retime across;
  - a memory load/store whose access latency sits on the path;
  - a registered shared-resource mux inserted by resource sharing;
  - a long combinational chain that the scheduler lengthened to satisfy timing (overlaps with (a) when no II target was set).
- **A memory dependence that cannot happen (false dependence).** The cycle runs through memory-ordering edges (store→store, store→load, load→store on the same array, inside one iteration or across iterations) between accesses that never touch the same address. Typical cause: the address difference depends on a runtime variable whose range or parity HLS does not use (loop guards, the algorithm), so HLS must assume a collision. For each memory edge on the cycle, write when the two addresses would be equal and check whether that can happen. Dependences inside one iteration matter too: after unrolling they can serialize the unrolled copies even when the cycle closes across iterations.

Cite the `ST_n … Operation … (delay)` lines (and the 200-2198 lines, if any) that show the cycle and the element or edge you identified.

### Step 4 — Classify

**(a) No II target** — no `II=<N>` was specified. Without a target, timing constraints take priority over most II-related constraints, so HLS may relax II to whatever satisfies timing. Before classifying as (a), cite the schedule-report lines (Step 3) that show it: operations on the recurrence path given more stages to satisfy timing. `HLS 200-886` / `HLS 200-887` are not this evidence; they report the reverse case, a clock period missed to honor an II or latency constraint. Lever: set an II target (re-synthesizing is the caller's action).

**(b) Recurrence does not fit the II** — from Step 3. Name the sub-kind:
- **(b) long element** — name the element (call, memory access, shared mux, timing-lengthened chain). Levers: inline the callee, lower the memory latency, disable sharing, restructure to shorten the chain.
- **(b) false memory dependence** — name the variable and the edges that cannot alias, with the alias condition of each. Levers: a `DEPENDENCE ... dependent=false` pragma on that variable — `type=inter` or `type=intra`, and `direction` when only some dependence types are false (a write-after-read on the same address inside one iteration is usually real) — or a source form that makes the property visible to HLS. State why the dependence is false; the pragma is a promise HLS cannot check.

**(c) Resource shortage** — the accesses in one iteration need more slots than the resource has at the target II:
- **memory ports** (`HLS 200-885`, `HLS 200-448`). Ports per storage type: `RAM_1P` 1 read/write; `RAM_2P` 1 read/write + 1 read-only (so no two writes in one cycle); `RAM_S2P` 1 read + 1 write; `RAM_T2P` 2 read/write; `RAM_1WNR` 1 write + N read; ROM N read.
- **FIFO ports** (`HLS 200-2199` on a FIFO): each `hls::stream`, streamed array or `m_axi` pointer has one read and one write port.
- **operators limited by an `allocation` pragma** (`HLS 200-882`; multipliers, floating-point operations, non-inlined calls); without the pragma HLS replicates them as needed.

**Memory ports: explain why, and find the minimal fix.** For `HLS 200-885` "limited memory ports", read `./reference/memory-ports.md` and follow it. "Insufficient ports" is what the log already says; the analysis uses the snapshot of the failed II attempt in the module's `.adb` file (Vitis HLS 2026.2+, printed by `./hls-scripts/run.sh`) to show which op failed, which op holds its port slot, what pins it there, and which single change is enough.

Do not conclude it from a raw count of accesses: two mutually exclusive accesses can share one slot. HLS proves exclusiveness in two ways: *controllability* (the accesses execute on different outcomes of a `br` / `switch`) and *observability* (their results are selected by a `select` or mux, which keeps loads exclusive after they are hoisted out of a branch; operations with side effects, such as stores, use controllability only). Sharing needs the two accesses in the same cycle of the same iteration, **and** for observability the condition computed no later than the loads (at least one cycle earlier, or in the same cycle when the chained logic fits the clock period); otherwise HLS executes both speculatively and they need separate slots. Look for these two patterns to decide exclusiveness: the predicate printed in the schedule report may or may not include an observability condition, so its absence there proves nothing. Levers: more ports (storage type), partitioning or reshaping (HLS resolves the bank of an access only when the accesses use one index variable with constant offsets, e.g. `A[i]` and `A[i+1]`), fewer accesses per iteration, a condition that is available earlier; for FIFOs, make the accesses provably distinct (e.g. read one wide stream into a partitioned local array); for operators, a higher allocation limit.

**(d) Interval set by a black-box module** — the limiting interval belongs to a module HLS does not schedule, such as a generated IP (e.g. `hls::fft`) or a user RTL black box. It has no `Pipelining result` line and an empty `verbose.sched.rpt`; its csynth row shows `N/A` resources. A black box may or may not be pipelined. Pragmas on the surrounding loops cannot change its interval.

**(e) Pipeline structure constraint** — a constraint of the pipeline itself, not of a recurrence or a resource:
- **Loop exit test** (`HLS 200-878`): the exit condition of the loop must be computed within the first II cycles. A long computation (a loop bound that multiplies several variables, e.g. after loop flattening; floating-point compares) raises the II. Levers: simplify or precompute the exit condition (e.g. a precomputed trip count), lower the latency of its operators (`bind_op latency`, which may cost timing), or set an II target.
- **Top-level argument synchronization** (`HLS 200-2248` on a top-level argument): reads and writes of an input or inout top-level argument must occur within the first II cycles (writes of output arguments in the last II). Long-latency operations before an inout write raise the II. Note that inout arguments can be created by read-modify-write or partial writes of a top-level argument. Levers: `stable` on the argument when it does not change during the call, lower operator latency (`bind_op latency`, may cost timing), or set an II target.

**Report every cause the evidence supports.**
- **Co-occurring causes.** The most common pair is (a) + (b): no II target was set (with the evidence (a) requires) *and* the recurrence carries a long element. Make the relationship explicit (e.g. "(b) is the physical limiter; (a) is why the scheduler accepted the relaxed II"), and cover both levers in `next_step`.
- **Genuine ambiguity.** If the evidence cannot distinguish two plausible categories, report both with their evidence rather than guessing.

## Output

Emit a structured diagnosis:

- `target_label` — the loop or function being diagnosed
- `achieved_ii` / `target_ii`
- `category` — one or more of (a)–(e); for (b), the sub-kind and the element or edges; for (c), the resource (array, FIFO or operator), and for memory ports the items listed in `./reference/memory-ports.md`; for (d), the black-box module; for (e), which constraint
- `source` — where the bottleneck is in the source: the carried variable, the callee, the memory accesses, or the call to the black-box function (line numbers from the log messages; source files from `hls-component-basic-info` if needed)
- `evidence` — for every claim, the supporting artifact: log lines (`Pipelining result`, 200-880 / 2199 / 2198 / 885 / 448 / 882 / 878 / 2248 / 887), the violation records if used, `verbose.sched.rpt` `ST_n … Operation … (delay)` lines, source lines. The caller must be able to verify the diagnosis independently.
- `next_step` — high-level recommendation (e.g. "specify II target", "inline callee", "lower memory latency", "increase memory ports", "remove a false memory dependence", "restructure to break recurrence", "make stream accesses provably distinct", "shorten the loop exit computation"). Pragma or directive names (e.g. `inline`, `bind_storage`, `dependence`) may appear **only when paired with the mechanism they address**. The caller makes the final decision on whether and how to apply them.

## Constraints

This skill MUST NOT:

- Modify source files.
- Run csim / csynth / cosim / impl flows. (Use `hls-run-flow` for that.)
- Recommend a fix without naming the underlying mechanism.
