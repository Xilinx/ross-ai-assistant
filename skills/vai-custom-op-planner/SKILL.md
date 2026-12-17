---
name: vai-custom-op-planner
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-custom-op-implementation
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: Plan the optimal decomposition or aggregation of ONNX operations into
  sub-custom-ops before any kernel is written. Relies on the vai-custom-op-implementation
  skill to idealize how each candidate custom op would be tiled, then groups nodes
  into clusters whose inputs and outputs all cross the DDR boundary, so that worker
  agents can implement them in parallel. Produces a node-to-cluster grouping in the
  chat session and a PARTITION.md report with a mermaid graph of the partitioned model.
  Use when deciding how many custom ops to build and which nodes belong to each, before
  spawning custom op workers.
allowed-tools: Read, Write, Edit, Grep, Glob, Bash, Agent
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

## Access command

You may only be called from the `vai-custom-op` skill.

# The Big Problem

A request to implement a Custom Op might vary in scope. In its most simple form, the request matches a single ONNX operation that can be implemented with one round trip to/from the AIE NPU accelerator. It is common that more complex requests require multiple round trips to the DDR memory even with aggressive fusion.

**Your goal is two-fold**: You must find the best graph partitioning that both increases arithmetic intensity and decreases memory traffic.

You need to identify **sub-custom-ops**: An operation that has one or many onnx operations fused together, where **all** inputs and the **all** outputs come from and go to DDR memory.

> Note: The division into sub-custom-ops and their boundaries to the DDR is essential to allow the `/vai-custom-op-worker` agents to work in a parallel fashion such that their work is verifiable and able to be integrated with the other custom ops and the remaining nodes of the original model.

# Context

This skill creates something similar to a graph optimizer compiler. This is a pre-requisite to implement a custom op. Custom op implementation is highly parallel and it needs well-defined boundaries. You can invoke /vai-custom-op-implementation and idealize how a custom op would look like, including its tiling. You should never actually implement it.

# Definitions

The rest of this guide will use the following definitions. Use them precisely and do not extrapolate them.

| Term | Definition |
|------|------------|
| **Phase** | A phase is a subgraph of ONNX ops such that a tile of the output can be produced given a tile of the inputs, without requiring spilling of intermediate values to outside the AIE compute cores |
| **Sub-custom-op** | A sub-custom op is a DAG containing one or more phases such that all inputs and outputs are tensors that exist in the original ONNX graph **and** are passed through L3 |
| **Phase Cluster** | A grouping of multiple phases that together make up one sub-custom-op |
| **Phase Graph** | A DAG consisting of phase clusters |
| **Sub-custom-op Cluster** | A grouping of sub-custom-ops. Generally it defines the full custom-op as requested by the user. |
| **Sub-custom-op Graph** | A grouping of many sub-custom-op clusters |
| **Operator Fusion** | Operators are fused when they are implemented inside the same phase, regardless of how the actual implementation of that phase is done. |

# Recipe

In order to partition the graph into sub-custom-ops, you need to collect information about [the graph to be partitioned](#2-analyze-the-given-problem), and [the NPU it will be executed on](#1-collect-hardware-and-infrastructure-constraints).
Then, using that information, you will [create the partitioning](#3-suggest-the-optimal-clustering-or-partition-and-define-sub-custom-ops). Sub-custom ops are the base unit of parallism when implementing a custom op. The goal is still to minimize data movement so sub-custom-ops should be minimized when possible. However, for the cases the accelerator must perform a round-trip to L3 they become highly desirable.

## 1. Collect hardware and infrastructure constraints

First, obtain information about the overlay and the memory subsystem from the `/vai-custom-op-implementation` skill.
You need to fully understand the overlay that is being targeted, as this tells you how the AIE is architected and how its different components are connected. Keep in mind:
* The sizes of the different memories of the NPU.
  The amount of available memory directly constrains the tile sizes, and as consequences, the spilling, chaining and boundaries between custom ops.
* From the overlay, obtain:
  * The connections between the different memory levels in the AIE, and the broadcast nature of the L2->L1 transfers.
    Each L2->L1 transfer needs to contain data for several cores, thus limiting the amount of information given to each core.
  * Which L2 tiles may be used as source/destination of L3<->L2 and L2<->L1 transfers, and therefore how much L2 memory can be used for spilling.
    This sets an overall limit on the amount of available L1 and L2 memory for scratch buffers and inputs/outputs.
  * How many physical channels are available for L3<->L2 transfers.
    The maximum number of inputs from L3 per phase is determined by the number of L3<->L2 transfers.

## 2. Analyze the given problem

You need to determine the following information specific to the problem you are faced with:
* The constraints on tiling from the intrinsic properties of each ONNX operators,
* The sizes of the tensors between operators.

### 2.1. Properties of ONNX operators

A mathematical function or operator has intrinsic constraints on how it uses its input tensors and how it produces its output tensors.
Operations can be categorized as:

#### Parallel

Operations like an `onnx.Add` or a `onnx.Mul` are intrinsically parallel: all the outputs can be computed in any order.
Parallel operations may constrain tiling for alignment reasons (dimension adjustments to allow vectorization primitives), but do not add dependences that prevent fusion with its predecessor or successor.

#### Reductions

Reductions need to be treated carefully as they add constraints to tiling:
* either a scheduling constraint: the axis over which the reduction is the innermost dimension of the processing loop,
* or a memory constraint: all partial accumulation results must be preserved until the end of the accumulation; there as as many such values as the size of the reduction axis.

Don't be too eager to classify any operation as a reduction. Reductions can only be fused with other reductions in special cases.

#### Random access

These operations perform accesses to data whose coordinates depend on their input tensors, like `onnx.GatherElements` or `onnx.GridSample`. These operations are rarely encountered in models.
Due to the absence of random accesses into L3 on the AIE, tiling the tensors that carry the coordinates incurs a significant performance penalty, as each tile of randomly accessed data needs to be traversed multiple times.

#### Specific operations

The following operations are frequently encountered and bear specific constraints.

**Softmax**: Special attention needs to be applied to `onnx.Softmax`: This operation performs a reduction as it computes the denominator. Online softmax is an alternative implementation that relaxes tiling constraints allowing it to be fused in cases where a regular softmax operation could not. Online softmax is the prefered implementation for large softmax axis since it allows more fusion opportunities. For smaller axis, the regular softmax might prove more beneficial. The actual implementation gets selected during custom op implementation.

**Conv/Gemm**: Convolutions and Gemms are a particular type of reduction. Their implementation is geared towards the matrix multiplication unit of the NPU accelerator. These are generally the computation bottlenecks of a design and must be implemented very carefully.
Performance of these individual operations has priority over fusion opportunities. While it is possible to fuse other operations together with them, no fusion or tiling solution may inhibit full hardware use by these operations.

### 2.2. Tensor sizes

Tensor sizes play an essential role in deciding at which level in the memory hierarchy spilling should occur.
Use the tensor sizes and the memory sizes obtained in the [hardware constraints](#1-collect-hardware-and-infrastructure-constraints) to determine whether a certain tensor can be placed in a certain level of memory, or if it needs to be stored at an outer level (e.g., in L2 or L3).

**Hint:** Operations on very small tensors should be taken advantage of, the small size allowing to keep the data in L1 or within each AIE core, even when the operations set many constraints on tiling.

## 3. Suggest the optimal clustering or partition, and define sub-custom-ops

### 3.1. Group ONNX ops into phases

You have acquired information and constraints about the graph to be partitioned and the hardware to run on.
The goal here is to create phases clusters. Whenever any L3 round-trip is needed, do not be conservative and aggressively search for a solution that involves using the L2 only. Only keep data in L3 for which you can justify this cannot be avoided. At the end of this step, you will have a **graph of phases**.

Refer as often as needed to the [definitions](#definitions) to check whether what you have come up with meets them or not.

Use the [tensor sizes](#22-tensor-sizes) and the [memory sizes](#1-collect-hardware-and-infrastructure-constraints) to determine whether tensors between ops need to be tiled. Use the [properties of the operators](#21-properties-of-onnx-operators) to determine how they can be tiled, and using the [hardware constraints](#1-collect-hardware-and-infrastructure-constraints), determine in which level in the memory hierarchy the tiles will live in.

**Hints:**
* Parallel operations should never be alone in a phase. They can almost always be fused with their predecessor or successor.
* The custom op infrastructure supports L3 scratch buffers for spilling of large tensors. This is a way out of almost any problem but its use is disincentivized and it is seen only as a last resort - the performance penalty is too high.
* The amount of inputs and outputs from L3 to L2 and vice-versa is constrained to the number of available ports given by the overlay. That means that we might need multiple phases to implement a custom op, but it doesn't say anything about where the data is located.

### 3.2. Cut sub-custom-ops

Partition the graph of phases into sub-custom-ops (i.e. sub-custom-op clustering). Create **as many sub-custom-ops as possible**: you may only promote a phase cluster into a sub-custom-op if the sub-custom-op definition is met. If one tensor between them does not go to L3 constructing the sub-custom-op would require an L3 spilling and result in increased data movement.

> **Note:** Perform this cut into sub-custom-ops no matter how many custom ops you are asked to design. Complex custom ops might contain many sub-custom-ops.

> **Reminder:** A sub-custom op cluster is only valid as a sub-custom-op when **all** its inputs come from DDR and **all** its outputs go to DDR and the DDR tensors correspond to tensors in the model (i.e. they are not intermediate tensors spilled to DDR). Every node must appear in exactly one cluster - no node is left unassigned and no node is duplicated across clusters.

## 4. Report the partitioning result

Write down clearly the facts collected. Label each fact with a number, e.g. (I1), (I2), in the report.
Label each design decision with (R1), (R2), etc. and cite the facts it relies on,
e.g. (R2) uses (I3), (I5).

You must produce **three** artifacts. All are **mandatory**: the planner is not
done until `PARTITION.md` and `partition_plan.json` have been written to disk, and
a chat report without them is an incomplete result. Only exception: if `dlanalyzer`
cannot be imported, skip `partition_plan.json` without retrying (see 4.3).

### 4.1 Chat report

Emit a markdown report directly in the chat session listing which ONNX nodes belong
to which phase, which phases belong to which sub-custom-op, and how the
sub-custom-ops were bundled into sub-custom-op clusters. Keep it compact - this is
what the caller reads to spawn one worker per sub-custom-op:

```markdown
# Partitioning Result

## Phase clusters

| Sub-custom-op | Phase | ONNX nodes (`op_type(name)`) | Rationale |
|---------------|-------|------------------------------|-----------|
| `<op_name_1>` | 0 | `Conv(node_a)`, `Add(node_b)` | <one line: why these ops share a phase> |
| `<op_name_1>` | 1 | `Softmax(node_c)` | <one line: why a new phase was needed> |
| `<op_name_2>` | 0 | `MatMul(node_d)`, `Mul(node_e)` | <one line> |
| _(unpartitioned)_ | - | `Slice(node_f)` | <why it stays on the default backend> |

## Sub-custom-op boundaries

| Sub-custom-op | L3 inputs | L3 outputs | Inter-phase tensors | L3 scratch |
|---------------|-----------|------------|---------------------|------------|
| `<op_name_1>` | `x` | `t1` | `t0` (L2) | none |
| `<op_name_2>` | `t1` | `y` | `t2` (L2) | none |

## Sub-custom-op clusters

| Cluster | Sub-custom-ops | Tensors turned into L3 scratch |
|---------|----------------|--------------------------------|
| `<custom_op_1>` | `<op_name_1>`, `<op_name_2>` | <none, or the tensors spilled to bundle them> |
```

For every sub-custom-op, state explicitly that each of its L3 inputs and outputs
corresponds to a tensor of the original ONNX graph, so the caller can check the
sub-custom-op definition is met.

### 4.2 `PARTITION.md` in the work directory

Write a `PARTITION.md` file at the root of the work directory provided by the
caller (the orchestrator's `<parent_dir>`; if none was given, the current working
directory). It contains a mermaid graph of the partitioned model followed by the design decisions behind it. Use the (Ix) labels for facts and the (Rx)
labels for decisions.

**Graph conventions:**

- One mermaid node per **phase**, labelled
  `Phase <n>: <op_type>(<op_name>)[, <op_type>(<op_name>) ...]` with the ONNX ops
  from the model that it fuses.
- `<op_type>` is the ONNX node's `op_type` field (`Slice`, `MatMul`, `Conv`, ...) and
  `<op_name>` is its `name` field. These are two different fields: always report both,
  because the node name alone usually does not reveal which operation it is. For
  example, a node named `/model/layers.0/attn/Slice_1` is written
  `Slice(/model/layers.0/attn/Slice_1)`.
- Ops within the same phase are grouped together in that one node. The edges between ops inside of the same phase are not represented on the graph.
- One mermaid `subgraph` per sub-custom-op, so the phase cluster boundaries - and
  therefore the DDR boundaries - are visible.
- When sub-custom-ops were bundled, nest their subgraphs inside one outer `subgraph`
  per sub-custom-op cluster, so the custom op the user asked for is visible as a whole.
- Edges go between
  - any phase and an input/output of the model,
  - phases that belong to the same sub-custom-op,
  - phases that belong to different sub-custom-ops.
- Edges between phases of the same sub-custom-op carry the location of the data as their label:
  - `-->|L2|` : the intermediate tensor between the phases stays in L2 memories.
  - `-->|L3|` : the intermediate tensor between the phases goes to DDR as L3 scratch.
- Edges for model inputs/outputs or between sub-custom-ops are **plain edges with no labels** (`-->`): those tensors exist in the original ONNX graph and are always passed through L3.

**Template:**

````markdown
# Partitioning Report

## Partitioned graph

```mermaid
flowchart TD
    in_x(["model input: x"])
    out_y(["model output: y"])

    subgraph cluster_1["custom_op_1 (sub-custom-op cluster)"]
        subgraph op_name_1["op_name_1 (sub-custom-op)"]
            n_a["Phase 0: <op_type>(<op_name>)"]
            n_b["Phase 1: <op_type>(<op_name>), <op_type>(<op_name>)"]
            n_c["Phase 2: <op_type>(<op_name>)"]
            n_a -->|L2| n_b
            n_b -->|L3| n_c
        end

        subgraph op_name_2["op_name_2 (sub-custom-op)"]
            n_d["Phase 0: <op_type>(<op_name>), <op_type>(<op_name>)"]
            n_e["Phase 1: <op_type>(<op_name>)"]
            n_d -->|L2| n_e
        end
    end

    in_x --> n_a
    n_c --> n_d
    n_e --> out_y
```

## How the partition was generated

1. **Hardware budget** - <overlay, usable memory tiles, L1/L2 capacity, port count>
  (I1) There is N KB of L1 available per core.
  (I2) There are 2 L2->L1 input channels and 1 L1->L2 output channel for each core.
2. **Operator properties** - <element-wise / reduction / Conv-Gemm analysis per node>
  (I3) Conv_5 is a reduction on axis 2; it is parallel on axis 1.
  (I4) Add_7 is parallel.
  (I5) SoftMax_8 is a reduction on axis 1. will be implemented using "Online SoftMax".
3. **Tensor sizes** - <the shapes that drove each fusion-level decision>
  (I6) Conv_5's output has shape [4, 16, 1280, 1280].
  (I7) TopK_8's output has shape [4, 16, 2]. It is a very small tensor and should stay in core.
4. **Phase grouping** - <which ops share a phase and why>
  (R1) Using (I4), Add_7 can be put in the same phase as Conv_5.
  (R2) Using (I5) and (I3), SoftMax_8 needs another phase as Conv_5+Add_7 because it is a reduction on axis 1, different from the Conv's axis.
5. **Sub-custom-op cuts** - <where each DDR boundary was placed, and which alternatives were rejected and why>
  (R4) Using (I6), t1 is a tensor of the original graph passed through L3, so the phase producing it ends a sub-custom-op and the phase consuming it starts the next one.
6. **L3 scratch usage** - <where it was unavoidable, and the expected penalty>
  (R3) ReduceMax_6's output of size [2, 8, 4216, 4216] needs to be stored in L3 because it is traversed by its consumer GatherElements_8, which has random accesses.
7. **Sub-custom-op clustering** - <how the sub-custom-ops were bundled to match the
   number of custom ops that was asked for, and which tensors became L3 scratch>
  (R5) op_name_1 and op_name_2 are bundled into custom_op_1 because a single custom op was requested; t1 becomes an L3 scratch buffer.
````

### 4.3 `partition_plan.json`

Write `partition_plan.json` next to `PARTITION.md` so AI Analyzer can show the same
partition as a graph. Its format is the schema shipped with `aianalyzer`; print it with
`python -c "import json; from dlanalyzer.sdk import get_partition_plan_schema as s; print(json.dumps(s().data, indent=1))"`
If `dlanalyzer` or this API is not available, or any `aianalyzer` call fails or hangs,
do not block or retry: skip this artifact, say so, and finish the planner.

Validate with `python -m dlanalyzer.customop.plan_to_viz <work_dir>/partition_plan.json`
and fix the plan until it exits with 0.
