<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Memory-port analysis

Read this when the limiter is `HLS 200-885` "… due to limited memory ports" (category (c), memory ports).

**The bar.** "Insufficient memory ports" is what the log already says. A useful diagnosis explains *why* the ports are insufficient even though some accesses may be mutually exclusive, and gives the **minimal** fix: which array needs another port, or which other lever removes the conflict.

**Requires Vitis HLS 2026.2 or later and Python 3.** The analysis reads the snapshot of the failed II attempt that HLS stores in the module's `.adb` file. If the helper says the snapshot is not shown or not recorded, or cannot run, do only the count (step 1) from the log and `verbose.sched.rpt`, list the candidate fixes without ranking them, and say that the failed attempt could not be inspected.

## Run the helper

```bash
<skill_dir>/hls-scripts/run.sh <component_location> [loop_label]
```

Script source: [run.sh](../hls-scripts/run.sh)

For each module with a recorded II violation it prints:

1. **Violation records**: one per failed II attempt, with the type (`RESOURCE`, `DEPENDENCE`, `LOOP_EXIT_DEPENDENCE`), the failed II, the port count of the limiting core, the array, and the two conflicting ops. The region line gives the achieved II and depth. A memory-port case is `RESOURCE` with `numPorts` >= 1; anything else is not covered here (go back to the triage table). For `HLS 200-448` there is one such record whose II is the lower bound computed before scheduling, and no snapshot.
2. **Arrays**: per array, the bound core, its port count and every access (R/W). No cycles are shown: this table comes from the final schedule (see F4).
3. **Failed port table**: the partial schedule of the failed attempt. Ops already `Assigned` with their cycle, the op that `Failed` with the cycle it was tried at, and `Unassigned` ops not reached yet.
4. **Failed-II constraint graph**: the constraints around the failed op, and the cycles in it.
5. **Slot holder**: the op on the failed op's array that already holds the same port slot (cycle mod II), and whether it is inside the constraint graph.

Every op is printed as `name [opcode Lline]`, where `Lline` is the source line.

## Scheduler facts to apply

- **F1. Modulo slots.** At II = k each memory port has k slots per iteration (slot = cycle mod k). The ports per storage type are listed under category (c).
- **F2. Sharing needs the same iteration and the same cycle.** Two accesses can use one port slot only if they are mutually exclusive and in the same cycle of the same iteration. Two accesses in *different cycles* that fall into the same slot belong to *different iterations*, and ops of different iterations are never exclusive, whatever the branch condition.
- **F3. Two kinds of mutual exclusiveness.** HLS proves that two accesses are exclusive in two ways. *Controllability*: the accesses execute on different outcomes of a branch (`br` / `switch`), e.g. `if (c) x = A[i]; else x = A[i+1];`. *Observability*: the results of the accesses are selected by a `select` or mux, so only one of them is used, e.g. `x = c ? A[i] : A[i+1];`. Observability is what keeps two loads exclusive after they are hoisted out of a branch. Operations with side effects (stores, FIFO accesses) have no observability condition; only controllability applies to them. A load can use its observability condition for sharing only if that condition is computed no later than the load (at least one cycle earlier, or in the same cycle when the chained logic fits the clock period). Otherwise the load runs speculatively and needs its own slot.
  *How to tell which accesses are exclusive.* On 2026.2+ the helper lists the exclusive partners of each op (`mutex_with`). Otherwise look for the two patterns: the `br` / `switch` that guards the accesses (controllability), or the `select` / mux that consumes the loaded values (observability). The predicate printed for a load in `verbose.sched.rpt` is not a reliable test. It belongs to the final schedule, and for a hoisted load it sometimes includes the observability condition and sometimes shows only the condition under which the load executes (for example the loop condition), depending on what HLS could apply in that schedule. So a printed predicate without that condition does not show that the load cannot share a slot at the target II.
- **F4. The final schedule hides the failure.** `verbose.sched.rpt` and the Arrays section show the schedule at the relaxed II, where the port is no longer contested. Explain the failure from the failed port table and the constraint graph.
- **F5. Read-first.** A load and a store to the same address (write after read) can share a port in the same cycle on a read-first RAM.
- **F6. Earliest free slot.** Within one try, the scheduler places each memory op at its first free port slot in `[ASAP, ASAP + II)` and never tries a later free slot; retries only change the order of the ops. In rare cases this misses a schedule that needs an op later than its earliest free slot.

## Reading the constraint graph

- **Edge convention.** An edge `a -> b` with weight `w` means `sv(a) - sv(b) <= w` (`sv` = the op's cycle); the helper also prints it as `sv(b) >= sv(a) - w`. The constraints can be met only if no cycle has a negative total weight.
- **What is in it.** The dependence and timing constraints of the loop at the failed II, plus *reuse edges* that order the ops on each port as in the failed attempt.
- **Only the zero-slack part is shown.** Edges with slack are dropped, and the part connected to the failed op is kept. Every op and edge in it is fixed relative to the failed op **for this attempt**: it follows the port order of that attempt and the scheduler's own analyses (e.g. which accesses it considers exclusive). A different order or a more precise analysis may still reach the target II. The graph explains why this attempt failed, not that the target II is impossible.
- **Which attempt.** HLS keeps one snapshot per loop. With an II target it is the attempt at the target II (or, if the target was skipped or did not fail on ports, the first II that did); with no II target it is the largest II that failed on ports. The `II=` on the failed port table tells you which one it is. The violation records list every failed II, but the later failures have no snapshot, so the snapshot explains why that one II failed, not why the loop ended at its final II. Within that II, the snapshot is the retry that placed the most ops before one found no free slot; it is not necessarily the attempt the log reports.
- **Nodes.** `<op>_begin` / `<op>_end` are the start and finish of an op (a load with latency 1 has end = begin + 1). Types: `failed_node` (could not be placed), `success_node` (already holds a port slot), `unscheduled_node` (same core, not yet placed), `normal` (other op on the path). `window=[b,e)` is `[ASAP, ASAP + II)`, the cycles scanned for a free slot. `sv_final` is the cycle in the solved graph. `mutex_with` lists the ops the scheduler considers exclusive with this one (see F2).
- **Edges.**
  - Unmarked edges are data, latency or dependence constraints. An op with latency L gives the pair `<op>_begin -> <op>_end` (w = -L) and `<op>_end -> <op>_begin` (w = +L). Forward dependences inside one iteration never form a cycle by themselves, so every cycle has at least one backward edge: a reuse edge, an op's latency pair, an upper bound (e.g. a latency limit), or a **loop-carried** edge from an op of this iteration to an op of a later iteration (typically a write back to the matching read). A loop-carried edge has weight II x distance minus the separation it requires, so it can be positive, zero or negative.
  - `success_reuse_edge`: the port order of the ops already placed. A pair `a -> b` and `b -> a`, both with w = 0, means the two ops share the port in the same cycle. An edge that touches the failed op is the strict half of its insertion (failed op before the next op on the port).
  - `fail_reuse_edge`: the weak half of the failed op's insertion (failed op not before the previous op on the port). The two halves together try to fit the failed op into the gap between two placed ops.
  - A pair `a -> b` (w = -k) and `b -> a` (w = +k) pins `sv(b) = sv(a) + k`.
- **Cycles.** The helper lists the distinct cycles with their total weight (0 = no slack) and marks those that go through a reuse edge. The reuse edges appear only when they are tight, so the slot holder can be missing from the graph; take it from the Slot holder section.

## Steps

1. **Count.** For each array on the loop: accesses per iteration, ports, and which accesses are mutually exclusive (`mutex_with`, or the controllability and observability patterns of F3). Lower bound = ceil(slots needed / ports), where an exclusive group counts as one slot *only if it can be in one cycle*. If the count already fits the target II, say so explicitly: the failure is then about *when* the accesses happen, not how many there are.
2. **Explain the failure.** Name the failed op, the slot it needs and the slot holder. Then explain, edge by edge, the cycles that pin the failed op: unmarked edges as "y must be at least L cycles after x" (loop-carried: "the next iteration's x needs this iteration's y"), reuse edges as which ops share a port in the same cycle and which op the failed op is ordered against. Show why the failed op cannot reach a free slot, and note which arrays did share a port through exclusivity. If the slot holder is **not** in the constraint graph, it is not fixed relative to the failed op; the conflict may then come from F6 (an earlier op took a slot that a valid schedule would not use). Say so briefly.
3. **Minimal fix.** Either give one array another port (consider the arrays involved one at a time and prefer the fewest ports), or add slack on the pinning cycle (a non-inlined callee, a `latency` pragma, a false memory dependence, the access order) so the failed op can move to a free slot. Give the relative cost (ports on which array, depth, FF/LUT direction).

## What to report

In addition to the skill's Output fields:

- `category`: (c) memory ports, with the array and its ports, the per-array count from step 1, the failed op, the slot it needs, the slot holder, and what pins the failed op.
- `evidence`: the helper lines used (violation record, failed port table, cycles, slot holder), next to the log lines.
- `next_step`: the minimal fix, why it is minimal, and the alternatives with their cost. The II after a fix is a prediction: mark it as not verified.

## Pitfalls

- Stopping at "insufficient ports" without checking which single change is enough.
- Concluding from the final schedule instead of the failed snapshot (F4).
- Treating accesses on exclusive branches as sharing a slot when they are in different cycles (F2).
- Counting a hoisted load as non-exclusive because its printed predicate shows only the loop condition (F3).
- Expecting the slot holder to appear in the constraint graph; it is there only when the reuse edges are tight.
- Claiming the target II is impossible with the current ports. The snapshot only shows why this attempt failed.
