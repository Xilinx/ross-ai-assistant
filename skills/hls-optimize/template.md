<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Sub-agent prompt template for a single optimization attempt

Use this template when launching a sub-agent for one optimization attempt.
Fill in all `[bracketed]` fields before sending.

---

Task: Apply [specific technique] to [source file(s), from `source_files` of the `hls-component-basic-info` skill].

Component: [component directory, the one that contains `vitis-comp.json`]

Previous attempts: read `OPTIMIZED.md` in the component directory for the baseline, what was already tried, and the lessons learned. Do not repeat an attempt recorded there.

Goal: [state the optimization criteria, e.g. "minimize true latency"].

Baseline:
- cosim latency: [X] cycles
- post-route clock: [Y] ns
- true latency: [Z] ns  (= X × Y)
- LUT: [A], FF: [B], DSP: [C], BRAM: [D], URAM: [E]

Hypothesis:
- What you will change: [describe exactly what pragma or algorithmic change to apply and where]
- What you expect to happen: [e.g. "II on the k-loop should drop from 5 to 2 because we now have 2 independent memory ports for C"]
- What would confirm the hypothesis: [e.g. "csynth loop table shows the hot loop's II reduced from N to M"]
- What would falsify it: [e.g. "II unchanged, meaning the bottleneck is a recurrence rather than a memory dependency"]

Read every report through its skill (`hls-synth-report`, `hls-cosim-report`, `hls-impl-report`), not by opening `.rpt` files: the skills find the right files and filter the logs. Run every flow with the `hls-run-flow` skill.

Do not revert your change and do not run git commands: report the result, and the main agent records it and decides whether to keep or revert it.

Steps:

### 1. Read the current kernel

Read the source file(s). Understand the current implementation before touching anything.
Also call the `hls-synth-report` skill and read `synthesisReportContent` to confirm you understand the baseline loop structure and bottlenecks.

### 2. Apply the change

Make **only** the change described above. Do not fix, refactor, or optimize anything else
while you are in here — even if you notice an opportunity. One change per attempt.

### 3. Run csim

Run csim with the `hls-run-flow` skill (`run csim`).

csim failed if `vitis-run` exits non-zero, the output contains `ERR: [SIM 100]`, or the testbench printed `FAIL`; a pass prints `CSim done with 0 errors`.
On failure, fix the logic error (if trivial) or stop and report why. Do not proceed to csynth after a failing csim.

### 4. Run csynth

Run csynth with the `hls-run-flow` skill (`run csynth`), then call the `hls-synth-report` skill again. Investigate **thoroughly**:

#### 4a. Loop table

In the new `synthesisReportContent`, check:
- Did II change on the loop you targeted?
- Did II change on any other loop (side effect)?
- Did total latency change? By the expected factor?
- Did resource usage change? By how much?
- After `LOOP_FLATTEN`: is there a single `<outer>_<inner>` row instead of two nested loops?
- Did the estimated clock change? It is only an early warning (true latency uses the post-route clock from impl), so ignore small changes. If it now exceeds the target by a wide margin (a negative `Slack` on the top module, `HLS 200-871` / `HLS 200-886` in `synthesisLogContent`), say so prominently in your report: the cycle gain may be lost after place and route, and impl may take very long or fail to meet timing.

#### 4b. II violations

In `synthesisReportContent`, read the targeted loop's `Issue Type` / `Violation Type`. In `synthesisLogContent`, read its II-violation warnings (e.g. `HLS 200-448`, `HLS 200-880`): they name the array, its RAM core and the conflicting operations.
Does the remaining violation match your hypothesis about what is limiting II?
If it is different from what you expected, note it — the tool is telling you the actual bottleneck. If the cause is not clear, the `hls-ii-diagnose` skill classifies it.

#### 4c. Inferred directives

Find and read the inferred directives file:

```bash
find [component] -name "inferred_directives.ini" 2>/dev/null
```

Did HLS auto-apply any directive that interacts with your change (e.g. auto-partition, auto-flatten, auto-pipeline)?

#### 4d. Warnings in the synthesis log

```bash
echo "$synthesisLogContent" | grep -i "warning\|violation" | head -40
```

Check in particular for warnings that your pragma was ignored or could not be applied: then the change was not applied, and the reports show the unmodified schedule.

### 5. Assess vs. hypothesis

Write down explicitly:
- Did the result match the hypothesis?
- If yes: what does this confirm about the design?
- If no: what does the actual result reveal? Is there a secondary bottleneck?

This assessment determines the next step.

### 6. Decide whether to escalate

| csynth result | Action |
|---|---|
| Latency improved ≥ 10% OR II reduced on dominant loop | Run cosim (if the estimated clock now exceeds the target by a wide margin, only impl tells whether the gain is real; expect a long impl run) |
| Latency unchanged, but hypothesis confirmed (e.g. "acknowledge II" change) | Report it; move to next idea |
| Latency got worse | Investigate why, then report it (do not revert) |
| csim FAIL | Fix (if trivial) or report it |

#### If running cosim:

Run cosim with the `hls-run-flow` skill (`run cosim`), then get the cosim cycles from `coSimulationReportContent` with the `hls-cosim-report` skill.
Compare cosim cycles to the csynth estimate and note any discrepancy: csynth is a static estimate; cosim measures the test data and can be higher (e.g. stalls) or lower.

#### If running impl:

Only when cosim confirms the improvement. Run impl with the `hls-run-flow` skill (`run impl`), then get the post-route clock period from the `Post-Route` row of `implementationReportContent` with the `hls-impl-report` skill.
Compute: `true latency = cosim_cycles × period_ns` (in ns).

### 7. Report back

Provide a concise summary:

```
Technique applied: [exact pragma or code change]
File changed: [source file] lines [N-M]
Change as a diff or snippet: [unless it is a one-line pragma]

Hypothesis: [what you expected]
Confirmed: [yes/no/partial]
Reason: [why the result matched or didn't match the hypothesis]

csynth result:
  Latency: [baseline] → [new] cycles (csynth estimate)
  II (targeted loop): [baseline] → [new]
  II (other loops): [any unexpected changes]
  Resources: LUT [A]→[A'], FF [B]→[B'], DSP [C]→[C'], BRAM [D]→[D'], URAM [E]→[E']
  Estimated clock (csynth): [estimated] ns (target: [X] ns)
  Violations: [list any new or resolved II violations]
  Inferred directives: [any surprises?]

cosim result (if run):
  Latency: [X'] cycles (vs csynth estimate [Y'] — delta: [Z%])

impl result (if run):
  Post-route clock: [Y'] ns
  True latency: [Z'] ns (vs baseline [Z] ns)

Recommendation: [keep / revert / investigate further]
```
