---
name: vai-custom-op-implementation
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-aie-kernel-development,
  vai-perf-analysis, vai-custom-op
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: 'End-to-end custom AIE operator development for VAIML: extract a subgraph
  from an ONNX model, develop a custom kernel and tiling, validate with x86sim against
  a CPU reference, and re-integrate the custom op back into the full model. Use when
  the user wants to create a custom op, write a kernel, define tiling, compile for
  AIE, simulate with x86sim, or integrate a custom op into a model.'
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Custom Op Development Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-custom-op-worker`.

## Description

End-to-end workflow for developing custom AIE operators: extract a target subgraph, develop the custom op in isolation, validate with x86sim, and stitch the custom op back into the full model.

For developing **multiple** custom ops in parallel with coordinated agent teams,
use the `vai-custom-op` skill instead.

This skill can also update an existing custom op written for an earlier Vitis AI
release. [versions.md](versions.md) lists the changes to the custom-op authoring
interface between releases; read it before editing the op's kernel, tiling, or YAML.

**IMPORTANT:** When any step fails (compilation, simulation, numeric comparison, integration), do not resort to trial and error. Instead, debug systematically: read the full error output, trace the data/control flow backward to find the root cause, and only then apply a targeted fix. Check if there are other skills available that can help with debugging. See the **Troubleshooting** section at the end of this document for common errors and their solutions.

## Table of Contents

- [Parse Arguments](#parse-arguments)
- [Environment Setup Convention](#environment-setup-convention)
- [Critical Workflow Rules](#critical-workflow-rules)
  - [1. Use Sub-Agents for Compilation and Simulation](#1-use-sub-agents-for-compilation-and-simulation)
  - [2. Use Local Git for State Management](#2-use-local-git-for-state-management)
  - [3. Using a board for validation and performance data retrival](#3-using-a-board-for-validation-and-performance-data-retrival)
  - [4. X86 Simulation using runner_type, and re-compiling](#4-x86-simulation-using-runner_type-and-re-compiling)
- [Development Methodology](#development-methodology)
- [Design Constraints: Inputs, Outputs, and Standard Library](#design-constraints-inputs-outputs-and-standard-library)
  - [Inputs and outputs](#inputs-and-outputs)
  - [Innermost-dim DMA alignment: reshape over pad](#innermost-dim-dma-alignment-reshape-over-pad)
  - [Quantized subgraphs (VINT8 and MX)](#quantized-subgraphs-vint8-and-mx)
- [Compiler Flags: Do Not Touch the Model-Wide Knobs](#compiler-flags-do-not-touch-the-model-wide-knobs)
- [Stack and Heap Sizing](#stack-and-heap-sizing)
  - [The four checks you MUST apply](#the-four-checks-you-must-apply)
- [Phase 1: Extract and match the subgraph with the compiler](#phase-1-extract-and-match-the-subgraph-with-the-compiler)
  - [1a. Context analysis](#1a-context-analysis)
  - [1b. Extract the subgraph](#1b-extract-the-subgraph)
  - [1c. Generate CPU reference data](#1c-generate-cpu-reference-data)
  - [1d. Generate a stub custom op](#1d-generate-a-stub-custom-op)
  - [1e. Create a Vitis AI Configuration file (`vitisai_config.json`)](#1e-create-a-vitis-ai-configuration-file-vitisai_configjson)
  - [1f. Create a PDLL pattern](#1f-create-a-pdll-pattern)
  - [1g. Replace the subgraph with an ONNX Custom operation](#1g-replace-the-subgraph-with-an-onnx-custom-operation)
- [Phase 2: Implement the Custom Op](#phase-2-implement-the-custom-op)
  - [2a. Add attributes to the custom op](#2a-add-attributes-to-the-custom-op)
  - [2b. Insert data layout specification in config YAML (`custom_op_<name>/<name>.yaml`)](#2b-insert-data-layout-specification-in-config-yaml-custom_op_namenameyaml)
  - [2c. Kernel C++ (`custom_op_<name>/<name>.cpp`)](#2c-kernel-c-custom_op_namenamecpp)
  - [2d. Tiling Python (`custom_op_<name>/<name>_tiling.py`)](#2d-tiling-python-custom_op_namename_tilingpy)
  - [2e. Tutorial Examples for Inspiration](#2e-tutorial-examples-for-inspiration)
- [Phase 3: Compile](#phase-3-compile)
- [Phase 4: Simulate and Validate](#phase-4-simulate-and-validate)
  - [4a. Create a copy of `vitisai_config.json` for x86 simulation](#4a-create-a-copy-of-vitisai_configjson-for-x86-simulation)
  - [4b. Run x86sim with the same inputs from Phase 1c](#4b-run-x86sim-with-the-same-inputs-from-phase-1c)
  - [4c. Compare x86sim output against CPU reference](#4c-compare-x86sim-output-against-cpu-reference)
  - [Debugging (only if 4c fails)](#debugging-only-if-4c-fails)
- [Phase 5: Kernel and Tiling Optimization Loop](#phase-5-kernel-and-tiling-optimization-loop)
  - [Optimization loop](#optimization-loop)
  - [Mandatory exit checklist](#mandatory-exit-checklist)
- [Phase 6: Model Re-integration](#phase-6-model-re-integration)
  - [6a. Create the integration directory](#6a-create-the-integration-directory)
  - [6b. Set up vitisai_config.json](#6b-set-up-vitisai_configjson)
  - [6c. Replace the subgraph by an ONNX custom op in the original model](#6c-replace-the-subgraph-by-an-onnx-custom-op-in-the-original-model)
- [Phase 7: End-to-End Verification](#phase-7-end-to-end-verification)
  - [7a. Compile the integrated model (REQUIRED)](#7a-compile-the-integrated-model-required)
  - [7b. Generate full-model CPU reference](#7b-generate-full-model-cpu-reference)
  - [7c. Compare outputs](#7c-compare-outputs)
- [Key Architecture Facts](#key-architecture-facts)
- [Script Reference](#script-reference)
- [Troubleshooting](#troubleshooting)
  - [Common Errors](#common-errors)
  - [Debugging Tiling](#debugging-tiling)
  - [Environment Setup Checklist](#environment-setup-checklist)

## Parse Arguments

This skill expects arguments in this form:

```
[operation_description] [--t <activate_path>] --model <onnx_model> --vitisai-config <config_json> --nodes <node1> [<node2> ...]
```

Extract from `$ARGUMENTS`:
- **Operation description**: what the custom op should do and which ops to target
- `--t <path>`: **(OPTIONAL)** Path to a Ryzen AI / Vitis AI / product virtual environment activate script. Provide this only when the Python environment is NOT already on the shell. Omit it when the environment is pre-provisioned (e.g. inside the official Vitis AI Docker container, where `flexml`, `onnx`, `onnxruntime`, etc. are already importable from system Python). See "Environment Setup Convention" below.
- `--model <path>`: **(MANDATORY)** Path to the ONNX model file
- `--vitisai-config <path>`: **(MANDATORY)** Path to the vitisai_config.json file
- `--nodes <node1> [<node2> ...]`: **(MANDATORY)** Node names or op types to extract as a custom op subgraph

Skill directory: the directory containing this SKILL.md file (referred to as `<skill_dir>` below).

**Validation**: Before proceeding, verify all mandatory arguments are present. If any are missing, ask the user to provide them. Do NOT treat `--t` as missing-and-required: its absence is a deliberate signal to skip venv sourcing (see next section).

## Environment Setup Convention

This skill supports two deployment models:

1. **Sourced venv**: the user passes `--t <path>` and every shell that runs `python3` / `aiecompiler` must `source <path>` first.
2. **Pre-provisioned environment** (e.g. official Vitis AI Docker container, sandbox image): the Python packages and binaries are already on `PATH` / `PYTHONPATH`. `--t` is NOT provided; no sourcing is needed.

Wherever this document shows `<ENV_SETUP>` inside a bash snippet, expand it as follows:
- If `--t <path>` was provided: replace the `<ENV_SETUP>` line with `source <path>`.
- Otherwise: delete the `<ENV_SETUP>` line entirely.

**Do NOT auto-detect or guess an activate script.** If `--t` is absent, trust that the calling shell already has `python3 -c "import flexml"` working. Searching the filesystem for a venv to source is a bug, not a fallback.

A quick sanity check you MAY run once at startup (especially when `--t` is absent) is `python3 -c "import flexml, onnx, onnxruntime"`. If that fails, stop and ask the user how the environment should be set up rather than hunting for one.

## Critical Workflow Rules

### 1. Use Sub-Agents for Compilation and Simulation

**NEVER run compilation or simulation commands directly in the main agent.** These produce verbose output that pollutes the main context window. Always use the vai-custom-op-worker sub-agent.

**For compilation:**
```
Use Agent tool with subagent_type="vai-custom-op-worker" and a prompt like:
"Run the following command and report whether it succeeded or failed,
including any error messages if it failed:
bash -c '
<ENV_SETUP>
export DEBUG_VAIML_PARTITION=1
export FLEXML_PRINT_VITISTOOLS_OUTPUT=1
cd <working_dir>
python <skill_dir>/scripts/compile.py <model>.onnx
'"
```

**For x86sim** (same cache as the compile above; the x86sim config selects the runner -- see Critical Workflow Rule 4):
```
Use Agent tool with subagent_type="vai-custom-op-worker" and a prompt like:
"Run the following command and report the full output, especially any
printf statements from the kernel and the final pass/fail status:
bash -c '
<ENV_SETUP>
cd <working_dir>
python <skill_dir>/scripts/run.py <model>.onnx \
    --input-dir <working_dir>/reference_data \
    --output-dir <working_dir>/x86sim_outputs \
    --vitisai-config vitisai_config_x86sim.json --num-runs 1
'"
```

The sub-agent will return a concise summary. Only escalate to the main context if there are errors that need debugging.

### 2. Use Local Git for State Management

**ALWAYS create a local git repo in the working directory** at the start of development. Commit after every successful milestone so you can easily revert to a known-good state when experimenting. **EXCEPTION** If the user doesn't have git available in their workspace, you can skip this section and the saving of milestones. You should still do defensive programming and create backups if you're not sure about the changes you're about to perform.

```bash
cd <working_dir>
git init
git add -A
git commit -m "Initial custom op files for <op_name>"
```

**Commit at these milestones:**
- After creating all initial files (Phase 2)
- After successful compilation (Phase 3)
- After successful x86sim (Phase 4)
- Before attempting any optimization (Phase 5)
- After each successful optimization step (Phase 5)

### 3. Using a board for validation and performance data retrival

Always establish that there is a board or a script to execute inference on a board
before starting:

- Check for `scripts/run_on_board.py` next to this skill. If it is there, use it.
- If it is not there, or board access is not configured, STOP and ask the user if and how
  they run inference on their board (their own script, harness, or command). Board execution
  might be mandatory or optional depending on user's goals and it is not possible to disambiguate,
  unless explicitely mentioned in the prompt. You MUST prompt the user with the following warnings about not having
  a board in the loop:
    - Not having a board might impact functional correctness. Without board testing, this skill can only rely on x86sim for
      numeric accuracy which doesn't map one to one to the hardware.
    - Not having a board impact the data-driven optimization loop because optimization will only be guided by static metrics
      such as static code analysis and initiation intervals. Without dynamic data optimization is a best guess and it can result
      in sub-optimal solutions
  The user MUST give explicit consent to the above points.
- If the user cannot provide board access, offer to switch to static data collection for performance guidance
  and function validation throuh x86 simulation.
- **Headless (no interactive user):** don't block on the question -- proceed with
  the Phase 5 static metrics and report that latency was not measured.

### 4. X86 Simulation using runner_type, and re-compiling

**One compile serves both hardware and x86 runners, but you MUST ask for the x86
half.** The default build emits only the hardware artifacts (`ctrl_pkts.xclbin`,
`aie_control.elf`) and records `runner_type: "hw"` in the cache. The x86
simulator library (`libx86_sim.so`) is built only when `aiecompiler_args`
carries both x86 flags below. `--custom-op-debug-info=true` gives compiler
debug information for the custom op flow:

```json
      "aiecompiler_args": "--compile-for-x86sim=true --x86sim-as-shared-library=true --custom-op-debug-info=true",
```


**The runner is chosen at run time, by the config you hand `run.py`.** Keep a
copy of the vitisai config with one extra key and use different processes for compilation and simulation:

```json
    "runner_type": "x86sim",
```

Pass that copy to `run.py` and the VitisAI EP loads the simulator as a shared
library, so an ordinary ONNX Runtime session *is* the simulation -- against the
same Phase 3 cache, with no recompile. Pass the normal config and the same cache
runs on the board.

**Never put `runner_type: "x86sim"` in the config you compile with.** The value
is written into the cache, and omitting the key later means *unspecified*, not
`"hw"` -- so a subsequent board run falls back to the cached `x86sim`, tries to
load the x86-64 `libx86_sim.so` on the aarch64 board, and fails (see
Troubleshooting). The effective runner is the config's value when present,
otherwise the cached one.

**x86sim is functionally correct, not bit-accurate.** It compiles the kernel for
native x86 while the AIE path may use emulated fp32, so the two round
differently on values near a rounding boundary. Use it to catch functional bugs
(wrong tile, wrong core offset, wrong axis, garbage output); keep the board as
the authority for any exactness claim.

**Both runners are the same `run.py`, so an x86sim run destroys a board run's
profiling data in the same directory.** Profiling is always on and the artifacts
land in the working directory, not in `--output-dir`. Session creation deletes the
whole `record_timer_*.json` glob while `partition.json`/`summary.csv` survive
stale, so spot-checking those two misleads. x86sim also writes only host
wall-clock timers -- `record_timer_ts.json` (NPU cycles) is **board-only**. Copy
board artifacts aside, or simulate elsewhere, before running `/vai-perf-analysis`.

**You MUST re-run `compile.py` after changing any custom op file** -- kernel
.cpp, tiling Python, YAML config, ONNX model, or `vitisai_config.json` -- before
simulating or running on the board. Nothing in the run path recompiles.

## Development Methodology
Start with a single-stamp, 16-core implementation -- x86sim validates correctness on all 16 cores. Use the `mul/4_distributed_6stamp` or `negate/5_distributed_vectorized_6stamp` tutorials as starting templates.

**Always use the AieConfig signature:** `getTiling(opInterface, tiling: tensor_expr.AieConfig)` -- an `AieConfig` has one entry per overlay stamp, so it works on a single-stamp overlay and requires no rewrite when the op moves to a multi-stamp one (see `tiling.md`).

**Honor `tp_size` (from the vitisai_config).** `tp_size: N` provisions the overlay with N stamps (N*16 cores) but does not by itself use them -- your tiling decides. If `tp_size: N` (N>1), distribute across all N stamps (`assert len(tiling) == N`) by giving each its own slice of the DDR tensor; configuring only one leaves N-1 stamps idle. Treat a user-provided `tp_size` as a hard requirement.

1. **4x4 distributed** (single-stamp) -- scalar kernel, validate correctness with x86sim
2. **Optimized kernel** -- vectorize with `aie::vector`, add `AIE_PIPELINE` hints

## Design Constraints: Inputs, Outputs, and Standard Library

A custom op can have any number of inputs and outputs, limited only by the
overlay's L3 <-> L2 channels for the transfers that run at the same time. Work
within that limit using the Tiling API and the DMA controllers. Only add operations
to the model if the previous techniques can't represent the required data layout
transformation. The problem with adding operations to the model is the increase in
data movement which comes with a performance cost.

### Inputs and outputs

Every input and output of a custom op gets its own DDR buffer, data type and
port. See `tutorial/concat` for an example with multi-inputs and `tutorial/addsub`
for an example with two outputs.

During tiling reach input `i` with `opInterface.getOperandInfo(i)` and output
`i` with `opInterface.getResultInfo(i)`. Give each its own L3 -> L2 or L2 -> L3 transfer.

**More buffers than channels.** Pack them in L2 with tiling and DMA instead.
Inputs can share one L2 buffer that a core reads as a single kernel input,
reading each component at a fixed offset. A kernel has one output buffer,
so give each output its own cores and L2 buffer, or write several outputs
into one L2 buffer and split it on the L2 -> L3 transfers (`Slice`,
`Reshape`, `TileTo`). Outputs with different data types need their own
kernel output, so produce them in different phases.

Example of packing: an op with 3 dynamic inputs (`input_a`, `input_b`,
`input_c`) plus constant `weights`, read as two kernel inputs:
```
IFM = [input_a(64), input_b(64)]      = [128]    -- dynamic inputs packed
WTS = [weights(8448), input_c(960)]    = [9408]   -- weights + dynamic input packed
```
The kernel reads `input_b` from `ifm[64]` and `input_c` from `wts[8448]`.
Choose IFM vs. WTS based on the broadcast pattern.

**Constant inputs** must be constant folded. See "Packing operands in the pattern"
in `matching.md` for instructions on how to do it. If a specific constant folding
operation can't be represented in PDLL, use ONNX instead and change the tensor directly.

### Innermost-dim DMA alignment: reshape over pad

L3 DMA transfers are 32-bit granular, so the innermost L3 dimension must
span a whole number of 32-bit words (e.g. an even length for bf16). The
compiler does not pad it for you (it only pads vectorized dimensions).
Padding it from the tiling script with `setExtendEnd()` works (see the
conv1d tutorial), but it adds data movement and, on the output side, it
might introduce a trailing slice to recover. Avoid doing this when possible.

The preferred fix is to **reshape the tensor in L3 memory** during tiling so
the innermost dimension bocomes a multiple of the DMA granularity while
we configure the DMA transfer patterns (e.g. fold a small inner dim into an
adjacent outer one). This costs nothing at runtime.

Caveat: the reshape must obviously be consistent with your tiling. A dimension
that is squeezed (or fused away) by the reshape cannot be tiled along
afterwards, so any axis you still need as a tiling axis must survive
the reshape intact.

Fall back to `setExtendEnd()` padding only when no reshape keeps the tiling axes you
need. If extra padding ends up being needed, pass the untiles shape to the kernel
using the `set_kernel_params()` function.

### Quantized subgraphs (VINT8 and MX)

A quantized ONNX model might not contain low-precision operations, but it can
contain **float operations with extra nodes around them**:

| Format | Nodes in the model | Your op computes in | Worked example |
|---|---|---|---|
| VINT8 | ONNX `DequantizeLinear -> op -> QuantizeLinear` | int8 | `tutorial/conv2d/conv3x3_int8_2stamp` |
| MX6 / MX9 | `com.amd.quark.BFPQuantizeDequantize -> op`, one per quantized tensor | MX | `tutorial/gemm` (steps 1 and 2) |

These nodes only mark which precision a tensor should use. They are not
separate steps to run on the NPU. Pull the ones on your region's inputs,
weights and outputs into the custom op and compute in the quantized type.

**VINT8.**
The bracketed `op` is usually a single operation, but a number of known
chains count as one quantized pattern and must be absorbed **together**.
The most common by far are a conv followed by its activation:

- `Conv -> Relu`
- `Conv -> LeakyRelu`
- `AveragePool -> Mul`

(For a comprehensive list check the `mixed-precision` skill suite)

Copy the saturation and rounding modes the conv2d tutorial sets at kernel
entry, without them the result is not bit-exact.

**MX.**
- A BFP node is MX only with `bfp_method="to_bfp_prime"`: `bit_width` 13 is
  MX6, 16 is MX9. `axis` is the direction of the 16-value blocks; for a
  matmul operand it has to be reduction axis K.
- BFP nodes sit on activations, weights, shared tensors, op outputs and
  between stages. Absorb every one in your region: VAIML silently drops one
  that no op claims (that tensor runs in bf16) and still counts it as
  offloaded.
- Use MX only where the model has BFP nodes. Never move a bf16 op to MX on
  your own. An output BFP can be left out (bf16 output is fine); keeping the
  result in MX only pays off if its consumer is inside your op.
- The custom-op YAML has no MX type, so the op's inputs and outputs stay bf16
  (or int8 if you absorbed a `DequantizeLinear`); MX lives only inside the
  op. Pre-packed weights can be one int8 initializer, which must be rank 3
  or 4.
- Don't put `mx6` in the op_type: VAIML fails with `Unsupported mx6 kernel`.
- BFP nodes left in the model need `shape` and `data_type` attributes,
  otherwise compilation fails with `Attribute does not exist`.
- ONNX Runtime can't run BFP: replace the BFP nodes with `Identity` in the
  CPU reference (Phase 1c and 7b). Expect errors of about
  `|block max| * 2^-6` for MX9 and `* 2^-3` for MX6.
- `onnx_stitch.py` misses BFP nodes fed by initializers. Check the
  replaced-node count and that the weight input survives.

Kernel side: `vai-aie-kernel-development`, section "MX (Microscaling)
Datatypes". Worked example: `tutorial/gemm` (steps 1 and 2).

For more detail on any of this -- the quantization formats and how they
encode scales, which precisions each device supports, and how quantized
boundaries are handled at the whole-model level -- see the
**`mixed-precision`** skill (the quantization orchestrator). It is the
reference for model-level quantization decisions; this section covers
only what a custom op author needs at the subgraph boundary.

## Compiler Flags: Do Not Touch the Model-Wide Knobs

The `vitisai_config.json` flags are **model-wide**: one overlay and one set of
compiler settings serve every partition. A flag you change to make your op fit
therefore changes how every other layer is compiled, and the damage does not show
up where you made it -- your op keeps compiling and passing x86sim, while the
failure surfaces at integration (Phases 6-7), in layers you never touched. Treat
the following as fixed unless the user explicitly tells you otherwise:

- **Overlay selection.** The overlay fixes the core-tile grid and the DMA
  source/destination topology for the entire model. Design your tiling for the
  overlay you were given instead of asking for a different one.
- **`optimize_level`.** It has wide repercussions -- it can change which overlay
  is chosen and how many AIE-to-DDR connections are provisioned -- and it applies
  to the whole model. Leave it alone.
- **`stack_size` / `heap_size`.** These steal L1 from the tiler's buffers. Leave
  them at their defaults and shrink the kernel instead -- see
  [Stack and Heap Sizing](#stack-and-heap-sizing).

## Stack and Heap Sizing

**Do NOT add or modify `stack_size` or `heap_size` in a custom-op YAML.** A stack
or heap overflow is a signal that the **kernel** has too much live state.
Enlarging `stack_size`/`heap_size` silently steals L1 from the tiler's
double-buffered inputs and outputs (those you can transfer into with
`set_l2_to_l1_transfer`), so a "fix" here quietly shrinks the tiles you
can afford elsewhere and masks a kernel that is too heavy. The measured peak in
the `.calltree`/`.map` artifacts is a **diagnostic** to tell you what to shrink
in the kernel -- never a value to copy into the YAML. See "Determining the stack
and heap size" in `README.md` for how to read those two files, but ignore its
closing advice to put the measured peak in the YAML.

### The four checks you MUST apply

Measure as above, then genuinely apply **all four** of the following:

1. **Move scratch out of the stack/heap into a framework-managed buffer.** Any
   multi-KB working buffer belongs in an ADF/DM buffer; the usual idiom is to
   over-allocate the OFM L1 buffer so it holds `output + scratch` and to drain
   only the real output sub-view on the L1->L2 DMA. The kernel binds the full
   allocation, so it has room to scribble with no `static`, no heap, no stack. See
   the OFM L1 psum-scratch sizing in
   `tutorial/conv2d/conv3x3_int8_2stamp/custom_op_myconv/myconv_tiling.py` for
   the sizing rule and the partial drain.
2. **Shrink live sets via loop splitting** (see `vai-aie-kernel-development`):
   break one fat loop into passes that hand intermediates through DM, so each loop
   has fewer simultaneously-live vectors.
3. **Keep temporaries small (per-row / 8-lane)** (see `vai-aie-kernel-development`):
   process one 8-lane row at a time instead of keeping full 64-lane tiles live;
   use named locals instead of addressable vector arrays; keep reductions in
   registers. Remove dynamic/temporary allocations and static scratch/LUTs (they
   consume heap).
4. **Constrain pipelining on the pressure-heavy loops.** Over-aggressive
   pipelining/unrolling widens live ranges and forces spills; disable or limit it
   on the specific loop the `.lst` shows spilling, and re-measure.

A correct kernel that fits the default budget beats a marginally faster one that needs a bigger budget.

## Phase 1: Extract and match the subgraph with the compiler

### 1a. Context analysis

> WARNING: A custom op that fails integration either due to compilation errors or performance degradation is considered a failure. When executing in an interactive session (e.g. with a human) and if the analysis or custom op creation fails due to data layout problems, warn him about the pitfalls and ask for permission to continue. Not doing so, might result in a sub-optimal deisng and a bad user experience.

Phase 1 highlights the importance of looking at the surrounding context. A custom op does not exist on its own -- it is part of a bigger model. That context must be established before you write a line of kernel code, and it must stay in view for the rest of the flow. Subgraph extraction exists only to shorten the round trip from modification to verification;

A custom op may inherit DDR layout requirements from its producer and consumer. A convolution or matmul feeding the op, for instance, constrains the layout of the DDR tensor it ingests. Encode those constraints in the YAML through the `ddr_tensor_layout` / `onnx_tensor_layout` fields. If you don't, the compiler inserts transposes around the custom op, and those transposes routinely cost more than the custom op saves.

**The custom op must not introduce data movement that is not part of the original ONNX model.** Such data movement must be absorbed. Even when the baseline (or `subgraph.onnx`) contains a transpose merely to connect two operations -- one of which becomes the custom op -- that transpose must be absorbed into the custom op.

DDR Layout is an essential component of the custom op; it determines the tiling. Discovering a layout requirement after the kernel works means the tiling you built and tuned needs to be dropped, and the tiling effort repeated.

Consequence of not considering the custom op context:

- **Implementation is thrown away** Absorbing a layout usually forces a different retiling, e.g. transposed L3/L2 shapes or a different DMA configuration. That invalidates the kernel structure, the L1/L2 buffer shapes, and the tiling script together.
- **The optimization rounds are spent against the wrong target.** Every round of board-guided tuning is measured on a tiling that is about to be replaced.
- **The dead end arrives late and is expensive to leave.** By the time an op is complete and validated, a retiling is a large, risky change on working code. In practice the layout fix gets deferred, and the model ships with a compiler-inserted transpose.

Doing the analysis up front costs one compilation of the neighbourhood. Doing it late costs the kernel.

#### Output of this phase

Produce a report of the form:

```
input_<n>:
  async: <false|true>
  onnx_tensor_layout: <layout>
  ddr_tensor_layout: <layout>
output_<n>:
  async: <false|true>
  onnx_tensor_layout: <layout>
  ddr_tensor_layout: <layout>
```

If no layout change is required, leave the report empty and the next stage won't set any DDR requirements. If one argument doesn't need to change but another one does, just set `async: <false|true>` and don't set `onnx_tensor_layout`/`ddr_tensor_layout`. The `async` field is required when specifying the DDR tensor layout, but the `onnx_tensor_layout`/`ddr_tensor_layout` pair is optional. `onnx_tensor_layout`/`onnx_tensor_layout` pair **must** be always specified together since it contains a mapping from the onnx data layout to the physical memory layout.

`input_<n>` and `output_<n>` can be set seperately. This means that if we only have requirements on the output we don't need to specify a layout for the input and vice-versa.

As the onnx/ddr layout information can only be applied to the original onnx inputs and outputs. Scratch buffers don't have any layout because they are only writen and read by the same custom op.

Since `--nodes` is provided as a skill argument, extract the subgraph directly. The script auto-infers input/output tensor cut points from the node names.

### 1b. Extract the subgraph

> Note: If the model contains only a single node, there is no subgraph to extract -- skip Phase 1b and use the model directly as the subgraph.

```bash
<ENV_SETUP>
mkdir -p <working_dir>
python <skill_dir>/scripts/onnx_cut.py \
    --model <full_model>.onnx \
    --nodes <node_1> [<node_2> ...] \
    --output <working_dir>/subgraph.onnx
```

The extracted `subgraph.onnx` is the **reference model** -- it uses standard ONNX ops and runs on CPU for golden reference verification.

If the node names are ambiguous or you need to inspect the model first, use `--report`:
```bash
python <skill_dir>/scripts/onnx_cut.py --model <full_model>.onnx --report
```

### 1c. Generate CPU reference data

**Use the user's input data when there is any.** If the subgraph's inputs are
inputs of the full model, copy the user's `inputs.npz` to `reference_data/`
(keyed by the subgraph's input names); otherwise random inputs are generated.

Run the extracted model on CPU to produce golden reference outputs:

```bash
python <skill_dir>/scripts/compile.py \
    <working_dir>/subgraph.onnx --cpu \
    --input-dir <working_dir>/reference_data \
    --output-dir <working_dir>/reference_data
```

**Pass both `--input-dir` and `--output-dir`, pointing at `reference_data`.**
`--output-dir` covers only the outputs; without `--input-dir` the inputs go to
`<model_stem>_inputs/` and every later step expecting `reference_data/inputs.npz`
(Phase 4 x86sim, Phase 5 board run) fails to find it. The directory is generated
on first use and its inputs reused on re-runs.

This saves:
- `reference_data/inputs.npz` (plus one `.npy` per input) -- inputs used
  (**must be reused for x86sim in Phase 4**)
- `reference_data/outputs.npz` -- golden reference outputs
- `reference_data/<output_name>.npy` -- individual output files for comparison with `compare_npy.py`

### 1d. Generate a stub custom op

Create a directory `<working_dir>/custom_op_<name>`. Inside that directory, create:

* a configuration file `custom_op_<name>/<name>.yaml`:

```yaml
---
tiling: "<name>_tiling.py"
```

* a Python tiling script `custom_op_<name>/<name>_tiling.py`:

```py

def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    assert False, "Tiling for operation <name> not yet implemented."

```

### 1e. Create a Vitis AI Configuration file (`vitisai_config.json`)

Create `<working_dir>/vitisai_config.json` with the following template:

```json
{
  "passes": [{
    "name": "vaiml_partition",
    "plugin": "vaip-pass_vaiml_partition",
    "vaiml_config": {
      "device": "ve2",
      "keep_outputs": true,
      "optimize_level": 2,
      "enable_f32_to_bf16_conversion": true,
      "logging_level": "info",
      "fe_args": "small-tensor-threshold-unwrapping=0",
      "experiment_features": ["KeepOrphanNodes", "RequireFullNPUOffload"],
      "ai_analyzer_enhanced_profiling": ["control_instrumentation"],
      "profiling_runtime_config": {
        "control_instrumentation": {
          "aie_tile": "compute_io_bound"
        }
      },
      "aiecompiler_args": "--compile-for-x86sim=true --x86sim-as-shared-library=true --custom-op-debug-info=true"
    }
  }],
  "target": "VAIML",
  "targets": [{"name": "VAIML", "pass": ["vaiml_partition"]}]
}
```

`--compile-for-x86sim=true --x86sim-as-shared-library=true` build the x86
simulator library (`libx86_sim.so`). `--custom-op-debug-info=true` gives
compiler debug information for the custom op flow. **CRITICAL: keep all three
in every config you compile with, in Phase3 to Phase5** -- i.e. Phase 3, Phase 4
each Phase 5 re-compile.

`ai_analyzer_enhanced_profiling` (compile time) and `profiling_runtime_config` (run time)
make the Phase 5 boundness measurement possible, and **both are in the config above on
purpose**: every board run then records the compute-versus-I/O verdict, so it never needs
its own compile or its own run.
To get measurements, these options are required both at compile and run times. They do add
a slight overhead to NPU time, which is fine while iterating but is why 6c drops them before
the integrated build that produces your headline number.

`RequireFullNPUOffload` requires the entire model to successfully compile and go to NPU. If any
compilation error occurs, the ONNX Runtime session will stop immediately.

### 1f. Create a PDLL pattern

A [PDLL](https://mlir.llvm.org/docs/PDLL/) pattern allows the compiler to match the subgraph that you extracted into a custom op, without having to modify the model.
Because the model keeps its original, standard ONNX operations, it also stays runnable outside VAIML (e.g. for the CPU reference), and no custom-op schema registration is needed in ONNX Runtime (besides the custom ops that already exist in the original model).
Create the pattern next to the kernel, at `custom_op_<name>/<name>_match.pdll`. Follow `matching.md` (alongside the present skill).

Attempt to compile the model:

```bash
python <skill_dir>/scripts/compile.py \
    <working_dir>/subgraph.onnx
```

and check the log for the presence of the matched custom op. You should see the assertion being triggered:

```
Tiling for operation <name> not yet implemented.
```

If your subgraph is successfully matched, go to Phase 2. Iterate the PDLL pattern development until you can match the subgraph successfully.
If the subgraph cannot be matched using PDLL, or the user requests the model to be modified to integrate the custom op, follow step 1g to replace it by an ONNX custom op.

### 1g. Replace the subgraph with an ONNX Custom operation

This is to be done only if the subgraph cannot be matched using PDLL, if the operation you want to implement has no ONNX equivalent, or the user explicitly requests it.
Using `onnx_stitch.py`, replace the subgraph to be matched directly by an ONNX custom op, that the compiler using a one-op PDLL pattern will match to your custom op implementation.

If the model already contains the custom op, skip `onnx_stitch.py` and only write the pattern below.

```bash
mv subgraph.onnx original_subgraph.onnx
python <skill_dir>/scripts/onnx_stitch.py \
    --model <working_dir>/original_subgraph.onnx \
    --nodes <node_name_or_op_type> \
    --custom-op-name <op_name> \
    --output subgraph.onnx
```

Create the following pattern `custom_op_<name>/<name>_match.pdll` to match the ONNX custom op. In the compiler, it appears as an `onnx.Custom` op, which you match by its function name:

```
#include "shared/custom_ops.pdll"

Pattern match_<op_name> with benefit(0) {
    let root = op<onnx.Custom>(input: Value<inType: Type>) {function_name = attr<"\"<op_name>\"">} -> (outType: Type);
    isTopLevel(root);
    replace root with createPythonCustomOp(root, (input), "mydomain.<op_name>", "<name>.yaml");
}
```

The attributes of the matched op are forwarded to the custom op, where your tiling script reads them from `opInterface.attributes`.

Add the PDLL matching to `<working_dir>/vitisai_config.json` inside `vaiml_config`:
```json
"custom_ops_patterns": {
    "post_frontend_mlir": ["custom_op_<name>/<name>_match.pdll"]
}
```

Create a `<working_dir>/custom_ops_config.json` (in the same directory as the `vitisai_config.json`) containing the following:
```json
{
  "mydomain.<op_name>": {
    "inputs": <nb_inputs>,
    "outputs": <nb_outputs>
  }
}
```
This file will be used to register the custom op to ONNX Runtime by `compile.py` and `run.py`.

Try to compile and check the custom op is matched:

```bash
python <skill_dir>/scripts/compile.py \
    <working_dir>/subgraph.onnx
```

The compilation log should contain the assertion in the `<name>_tiling.py`:
```
Tiling for operation <name> not yet implemented.
```

If successful, go to Phase 2.

## Phase 2: Implement the Custom Op

The goal of this phase is to create a custom op that can be integrated into the final model. We develop the custom op out of context but we use different techniques (see [Context analysis](#1a-context-analysis)) that allow for faster iteration cycles while keeping integration constraints in check throughout custom op creation.

### 2a. Add attributes to the custom op

You may need to customize the created custom operation and add extra attributes (like parameters) to it.

**In the PDLL pattern:**

The custom op created by `createPythonCustomOp` already carries all the attributes of the matched operation that it replaces.
To add more attributes (or overwrite one), bind the created op in a `rewrite` block and call `setAttribute` (from `shared/custom_ops.pdll`) on it before replacing the root.
To drop an attribute inherited from the matched operation, call `removeAttrUsingPath` (does nothing if the attribute is absent):
```
#include "shared/custom_ops.pdll"

Pattern match_<op_name> with benefit(0) {
    let root = op<onnx.<OpType>>(input: Value<inType: Type>) {<attr> = attr<"<value>">} -> (outType: Type);
    isTopLevel(root);
    rewrite root with {
        let customOp = createPythonCustomOp(root, (input), "mydomain.<op_name>", "<name>.yaml");
        setAttribute(customOp, "<new_attr>", attr<"42 : i64">);
        removeAttrUsingPath(customOp, "<unneeded_attr>");
        replace root with customOp;
    };
}
```
The value is any MLIR attribute in its textual form, e.g. `attr<"\"a string\"">`, `attr<"[1, 2, 3]">` or `attr<"1.5 : f32">`.

**Inside the ONNX model:**

This only applies if you went through [step 1g](#1g-replace-the-subgraph-with-an-onnx-custom-operation) and created a model with a single ONNX custom op.
Attributes can be edited in the text version of the model (.onnxtxt). See [README.md](README.md) for the `.onnxtxt` format and how to convert between `.onnx` and `.onnxtxt`.

You must preserve (or add, if missing) the `shape` and `data_type` attributes on the custom op node. These are required and used by the ONNX Runtime execution provider in lieu of shape inference.

**Manual creation (if needed) using .onnxtxt format:**
```
<
    ir_version: 7,
    opset_import: ["" : 13, "mydomain" : 1]
>
test(float[<shape>] <inputs>) => (float[<shape>] <output>) {
    <output> = mydomain.<op_name><data_type = "float32", shape = [<shape>]>(<inputs>)
}
```

**Using Python (onnx helper):**
```python
node = onnx.helper.make_node(
    "<op_name>",
    inputs=[...],
    outputs=[...],
    domain="mydomain",
    shape=[...],        # REQUIRED: output shape
    data_type="float32" # REQUIRED: output data type
)
```

### 2b. Insert data layout specification in config YAML (`custom_op_<name>/<name>.yaml`)

Insert the result from Phase 1a context analysis into the configuration YAML:
```yaml
  inputs: # add one entry per input
    - onnx_tensor_layout: "N C H W"
      ddr_tensor_layout: "H C/8 W N 8"   # HCWN_C8 (C vectorized by 8)
```
An example is to be found in the tutorial `spacetodepth/custom_op_spacetodepth/custom_spacetodepth.yaml`.

When compiling your model, inconsistencies in the data layout between your custom op and its surroundings (producer/consumers) will appear as INFO in the compilation log. For instance:
```
Custom op Unary1 (mydomain.unary) operand 0 uses a different memory layout than its producer, possibly causing suboptimal data movement. This op: ONNX tensor layout = "A B C D", DDR Layout = "A B C/8 D 8"; producer op: ONNX layout = "A B C D", DDR layout = "A B C D".
```

### 2c. Kernel C++ (`custom_op_<name>/<name>.cpp`)

**MANDATORY: Target a 4x4 distributed implementation out of the box.** This is the default and expected starting point -- write the kernel so it can run on all 16 cores with broadcast IFM and per-core OFM collection. You can use the following templates (see below) to get started.

- **Unary op** (one IFM): read `tutorial/negate/5_distributed_vectorized_6stamp/`
  (`custom_op_negate/custom_negate_tiling.py`, `custom_op_negate/custom_negate.cpp`, `custom_op_negate/custom_negate.yaml`)
  in full.
- **Binary op** (two IFMs): read `tutorial/mul/4_distributed_6stamp/`
  (`custom_op_mul/custom_mul_tiling.py`, `custom_op_mul/custom_mul.cpp`,
  `custom_op_mul/custom_mul.yaml`) in full. **The second IFM must be
  Transpose-distributed across columns due to the overlay
  architecture** -- the `mul/4_distributed_6stamp` template is the canonical
  example of how to do this.
- **Six-column stamping**: read `tutorial/mul/4_distributed_6stamp/`
  (and the negate equivalent if you need a unary 6-stamp reference)
  so you understand how the 4x4 grid is replicated across the 6
  columns of the overlay.

The focus on this section is to get a kernel that is functionally correct. Performance is a secondary concern but some optimizations that don't increase complexity can already be tackled here. For example, you should prefer native hardware type like `bfloat16` over software emulated types like `float32/64`.

#### Analyze Parallelism Before Choosing a Tiling Strategy

**CRITICAL: Do a proper analysis of the algorithm's parallelism.** The presence of a sequential dependency in one dimension does NOT mean the entire operation is inherently sequential. Different dimensions of the computation may have independent parallelism opportunities.

**Methodology -- work backward from the output to the inputs:**

1. **Identify the output dimensions.** What is the shape of the output tensor? Each dimension is a candidate for tiling/distribution across cores.

2. **For each output dimension, trace the data dependencies.** Ask: "Can two different output elements along this dimension be computed independently?" If yes, this dimension can be tiled across cores.

3. **Separate sequential dependencies from parallel dimensions.** An operation may have a loop-carried dependency in one dimension (e.g., a recurrence across a sequence) while being fully parallel in another dimension (e.g., independent output features). These are **separate concerns** -- a dependency in one dimension does not eliminate parallelism in another.

4. **Choose the tiling strategy based on the parallel dimensions.** Distribute the parallel dimensions across the 4x4 grid. Keep the sequential dimensions within each core (processed in a loop).

5. **Only after exhausting all dimensions** should you consider implementing the op sequentially on a single core. A proper analysis may reveal that an operation assumed to be "inherently sequential" actually has significant parallelism in its output dimensions.

**Example pattern:** An operation computes `output[seq, features]` where `seq` has a recurrence (each step depends on the previous) but `features` is fully independent. The wrong conclusion is "recurrence means single core." The correct approach is to tile the `features` dimension across 16 cores while processing `seq` sequentially within each core. This gives 16x parallel throughput on the feature computation even though the sequence is sequential.

**Common mistake:** Seeing a sequential dependency and immediately deciding the op has no parallelism at all. This wastes 15 of 16 available cores. Always ask: "Which dimensions CAN be parallelized?" before asking "Which dimensions CANNOT?"

**NOTE:** If you need to include `printf` and `<cstdio>` for debug purposes, you must safeguard it with `#ifdef __X86SIM__`. This ensure that the debug messages are only active during x86 simulation and won't break AIE compilation.

**Unary kernel template:**
```cpp
#include <adf.h>
#include <aie_api/aie.hpp>

namespace custom_ops {
static constexpr int <name>_lp_size = 1;

template <typename dtype_ifm, typename dtype_ofm>
__attribute__((noinline)) void <kernel_name>(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[<name>_lp_size]) {
  auto *in = (dtype_ifm *__restrict)(ifm.data());
  auto *out = (dtype_ofm *__restrict)(ofm.data());
  uint32_t size = lp_params[0];
  for (unsigned i = 0; i < size; ++i) {
    out[i] = /* compute */;
  }
}
} // namespace custom_ops
```

**Binary kernel template** -- add second input buffer (and a template parameter `dtype_wts`) between `ifm` and `ofm`.

#### Kernel Guidelines Checklist

Go through every item below before you call the kernel done. These are silent
failure modes -- the kernel compiles either way.

- [ ] **CRITICAL: Always prefer AIE API library calls over ad-hoc implementations of algorithms -- never use `std::`.** The AIE API (`aie::` namespace, from `<aie_api/aie.hpp>`) provides highly optimized, vectorized operations that are portable across AIE architectures. Ad-hoc implementations (LUTs, polynomial approximations) are slower, less accurate, and not portable.
  **Before writing or optimizing any kernel math you MUST read the bundled AIE API
  reference** --
  `aie_api_references.md`, which
  ships with the **vai-aie-kernel-development** skill. It is the detailed catalog of
  AIE API primitives -- core (load/store, arithmetic, reductions), fused /
  advanced (`mac_square`, `msc_square`, `reduce_add_v`,
  `invsqrt`, `to_float`/`to_fixed`), and transcendentals/composition examples
  (`tanh`, `exp2`, sigmoid-via-tanh) -- giving each primitive's dtype support,
  vectorization, accumulator type, and a math-pattern -> API lookup. Going through
  it is not optional: it is how you pick the idiomatic vectorized/fused op instead
  of guessing a signature, hand-rolling a LUT/polynomial, or falling back to
  `std::`.
  For anything the reference does not cover, look the headers up in the active
  product environment; its
  "If it's not here: discover from the headers"
  section covers how to resolve that directory and which header answers which
  question -- including the rule to scope every search to it, because a
  `find`/`grep -r` from the env root stalls.

- [ ] **Always set the core's saturation + rounding modes once at kernel entry** -- in every kernel, unconditionally. This is core-wide state (not per-op) that governs any **narrowing cast out of the accumulator**: `int32 >> shift -> int8/uint8` (requant) *and* `fp32 accum -> bf16`:

  ```cpp
  aie::tile::current().set_saturation(aie::saturation_mode::saturate);  // clamp, don't wrap
  aie::tile::current().set_rounding(aie::rounding_mode::conv_even);     // round-half-to-even; match your reference
  ```

  These are persistent core state, so guard with a `static` flag and set before any `to_vector<...>(shift)` cast. **Strictly required for int8/quantized bit-exactness** (wrong modes = the classic "correct except +/-1 on some elements", or wrapped-overflow garbage); **best practice for bf16** too (they affect the `fp32->bf16` rounding), though tolerance-based bf16 checks often pass without it. Don't rely on defaults -- set them to match your reference. See `tutorial/conv2d/conv3x3_int8_2stamp` and its README "Set saturation + rounding mode for any narrowing cast".

- [ ] **For 4x4 distributed kernels** -- always use `aie::tile::current().id().row % 4` and `aie::tile::current().id().col % 4` to compute offsets into broadcast buffers. Keep the `% 4` even in single-stamp kernels where it looks redundant: `id()` returns absolute physical coordinates, so dropping it silently breaks multi-stamp overlays (every stamp but stamp 0 indexes out of bounds and emits zeros).

### 2d. Tiling Python (`custom_op_<name>/<name>_tiling.py`)

**General instructions:**

Follow the example of kernel tiling and tiling script creation from the `tiling.md` file.

**Very important:** Report to the user the data flow relation that came out of your analysis. It needs to be symbolic and contain information about how tiles of outputs relate to tiles of inputs. For instance, it should look like this:
```
 * Input tiles (buffer `ifm`) of size T + K
 * Kernel weights (buffer `wts`) of size K, need to stay unchanged across all kernel calls.
 * Output tiles (buffer `ofm`) of size T
 * Tiles are indexed from i = 0 to i = L_out / T - 1
 * For the tile indexed by i:
   * The tile of output produced is out[T * i] to out[T * (i+1) - 1],
   * One tile of input is needed, from in[T * i] to in[T * (i+1) + K - 1].
```

Use this symbolic relation to create the tiling script, and report to the user the data movement that you determined:
* which core executes which tile (give a table with row/column layout),
* what does each L2 buffer contain,
* which data from the L2 buffer goes to each column, which goes to each row (if the WTS channel is used),
* what is the position of each result tile collected back in L2.
Then implement a tiling script using that information.

**Dump the overlay before designing the data movement.** Try compiling first with a tiling script whose `getTiling()` starts with `print(tiling)` (see "Overlay channels and dump" in `tiling.md`), and read from the dump the L3 <-> L2, L2 -> L1 and L1 -> L2 channels of each stamp, their memory tiles, and the cores each channel reaches. Plan the data movement only from the channels listed there, and report them to the user.

**Favor broadcasting over unicasting.** L3->L2 channels . If the dump shows such channels, use them for every input that is identical across a parallel dimension of the tiling.

**4x4 distributed template (default starting point):**

This is the canonical 16-core unary tiling, mirroring `negate/5_distributed_vectorized_6stamp`. IFM is broadcast across columns, OFM is collected per-core via `SpatialDistribute2D`. Double-buffered (ping/pong) at both L2 and L1.

Sample tiling script:
```python
from pathlib import Path

import tensor_expr


def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    OVERLAY_ROWS = 4
    OVERLAY_COLS = 4
    # Must equal tp_size in vitisai_config.json: len(tiling) is the overlay's
    # stamp count, not the number of stamps the op is given.
    N_STAMPS = 2

    ifm, ofm = opInterface  # unary; for binary add `wts`
    assert ifm.getPaddedShape() == ofm.getPaddedShape(), (
        "ifm/ofm padded shape inconsistent"
    )

    # Per-core tile size (in elements). 0x800 = 2K bf16 elements = 4KB.
    # Sized so IFM ping+pong (broadcast across all 4 rows) and OFM
    # ping+pong fit in the 64KB L1 below the 0xA000-0xDFFF stack/heap region.
    tileSize = 0x0800

    # L1 addresses: IFM needs OVERLAY_ROWS x tileSize per buffer
    # because each core in a column holds a full row of the broadcast.
    ifm_ping_addr = 0x0000  # to 0x3FFF (4 * tileSize = 16KB)
    ifm_pong_addr = 0x4000  # to 0x7FFF
    ofm_ping_addr = 0x8000  # to 0x8FFF (tileSize = 4KB)
    ofm_pong_addr = 0x9000  # to 0x9FFF

    # Total elements in the tensor, split evenly over the stamps
    size = 1
    for dim in ifm.getPaddedShape():
        size *= dim
    L2_full_tile_size = tileSize * OVERLAY_ROWS * OVERLAY_COLS
    per_stamp = size // N_STAMPS
    assert per_stamp * N_STAMPS == size and per_stamp % L2_full_tile_size == 0, (
        f"size {size} must split into {N_STAMPS} stamps of whole {L2_full_tile_size}-element L2 tiles"
    )
    nb_temporal_iterations = per_stamp // L2_full_tile_size

    # Each stamp reads and writes its own slice of the DDR tensors
    ifm_stamp_tiles = ifm.getTensorVar().Reshape([size]).TileBy(index=0, tileLen=per_stamp)
    ofm_stamp_tiles = ofm.getTensorVar().Reshape([size]).TileBy(index=0, tileLen=per_stamp)

    for stamp_idx in range(N_STAMPS):
        spu = tiling[stamp_idx][0]  # single-phase op: the stamp's only phase

        # L1 (core) buffers -- IFM holds the full column-broadcast slice
        ifm_mk = tensor_expr.TensorVar.make(
            [tensor_expr.Location(ifm_ping_addr), tensor_expr.Location(ifm_pong_addr)],
            [OVERLAY_ROWS, tileSize],
            type=ifm.getDType(),
        )
        ofm_mk = tensor_expr.TensorVar.make(
            [tensor_expr.Location(ofm_ping_addr), tensor_expr.Location(ofm_pong_addr)],
            [tileSize],
            type=ofm.getDType(),
        )

        # L2 (mem) buffers -- one full 4x4 tile across all cores, ping/pong
        ifm_mem = tensor_expr.TensorVar.make(
            locations=[tensor_expr.Location(0, 0, 0), tensor_expr.Location(0, 0, 0x10000)],
            shape=[OVERLAY_COLS, OVERLAY_ROWS, tileSize],
            type=ifm.getDType(),
        )
        # Set the number of ping-pong buffer rotations of ifm_mem that will take place
        ifm_mem.setTemporalIterations(nb_temporal_iterations)
        ofm_mem = tensor_expr.TensorVar.make(
            locations=[tensor_expr.Location(1, 0, 0), tensor_expr.Location(1, 0, 0x10000)],
            shape=[OVERLAY_COLS, OVERLAY_ROWS, tileSize],
            type=ofm.getDType(),
        )
        # Set the number of ping-pong buffer rotations of ofm_mem that will take place
        ofm_mem.setTemporalIterations(nb_temporal_iterations)

        # DDR -> L2: stream this stamp's slice in L2-sized tiles
        ifm_l3_l2 = [ch for ch in spu.get_l3_to_l2_channels() if ch.mem_tile_port.tile_col == 0][0]
        spu.set_l3_to_l2_transfer(
            ifm_l3_l2,
            ifm_stamp_tiles[stamp_idx].TileBy(index=0, tileLen=L2_full_tile_size),
            ifm_mem.Reshape([L2_full_tile_size]),
        )

        # L2 -> L1 IFM: column-broadcast. Each column gets 1/4 of L2;
        # every core in that column receives the full quarter.
        ifm_l2_l1 = spu.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.COLUMNS)
        tiled_ifm_l2 = ifm_mem.TileTo(index=0, numTiles=OVERLAY_COLS)
        for col, ch in enumerate(ifm_l2_l1):
            spu.set_l2_to_l1_transfer(ch, tiled_ifm_l2[col], ifm_mk)

        # L1 -> L2 OFM: each core writes 1/16 of the tile, gathered via
        # SpatialDistribute2D into the [COLS, ROWS, tileSize] L2 buffer.
        ofm_l1_l2 = spu.get_l1_to_l2_channels()
        distributed_ofm_l2 = ofm_mem.Reshape(
            [OVERLAY_COLS, OVERLAY_ROWS, tileSize]
        ).SpatialDistribute2D(
            dimA=0, dimB=1, tileACount=OVERLAY_COLS, tileBCount=OVERLAY_ROWS
        )
        for col, ch in enumerate(ofm_l1_l2):
            spu.set_l1_to_l2_transfer(
                ch,
                ofm_mk,
                distributed_ofm_l2[col],
            )

        # L2 -> DDR: this stamp's slice
        ofm_l2_l3 = spu.get_l2_to_l3_channels()[0]
        spu.set_l2_to_l3_transfer(
            ofm_l2_l3,
            ofm_mem.Reshape([L2_full_tile_size]),
            ofm_stamp_tiles[stamp_idx].TileBy(index=0, tileLen=L2_full_tile_size),
        )

        # Each kernel invocation processes tileSize elements
        spu.set_kernel_params([tileSize])
        # Set the arguments to be the L1 buffers we passed (plus the lp_params)
        spu.set_kernel_arguments([ifm_mk, ofm_mk])
        # Mandatory: give the kernel's name and containing file
        spu.set_kernel_function_name("sample_op")
        spu.set_kernel_impl(Path("sample_op.cpp"))
        # Mandatory: give the number of kernel calls (even for 1 call)
        spu.set_kernel_nb_calls(nb_temporal_iterations)
```

For binary ops: add a second operand, typically named `wts`, to the `opInterface` unpack; create a corresponding `wts_mem` L2 variable at `Location(3, 0, 0)` (typically row-broadcast via `wts_mem.TileTo(index=0, numTiles=OVERLAY_ROWS)`), and add `set_l3_to_l2_transfer` / `set_l2_to_l1_transfer` calls. Use `spu.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.ROWS)` as channels to pass that input from L2 to L1. See `mul/4_distributed_6stamp` for the canonical binary 4x4 pattern.

For details on how tiles are assigned to the 4x4 cores, see [tiling.md](tiling.md#assignment-of-aie-cores-to-tiles).

### 2e. Tutorial Examples for Inspiration

Complete working examples are bundled at `<skill_dir>/tutorial/`:

| Tutorial | Description | Key pattern |
|----------|------------|-------------|
| `negate/5_distributed_vectorized_6stamp/` | 6-stamp vectorized unary | 16-core tiling per stamp, aie::vector, DDR split across 6 stamps |
| `mul/4_distributed_6stamp/` | 6-stamp distributed binary | IFM column broadcast, WTS row broadcast, DDR split across 6 stamps |
| `mul/5_performant_overlay` | Performant overlay | Channel distribution for the performant overlay |
| `topk/0_untiled/` | Custom attributes | Reads ONNX attributes (k) |
| `topk/1_tiled/` | Async outputs | Asynchronous buffer management |
| `reducemax/` | Reduction over different axes | Outer-axis vs inner-most-axis (de-interleave) strategies |
| `gridsample2d/` | Complex 2D op | Multi-input, 4x4 distribution |
| `affinegrid2d/` | Affine grid generation | Vectorized and distributed variants |
| `gemm/0_bf16_gemm` | GEMM + bias (== pointwise 1x1 conv) | `aie::mmul`, operand pre-blocking, per-row weight distribution, weights and bias folded into packed tensor in PDLL using onnx ops, multi-memtile L2 staging, weight streaming |
| `gemm/1_mx9_gemm` and `gemm/2_mx6_gemm` | GEMM + bias (== pointwise 1x1 conv) | `aie::mmul`, operand pre-blocking, per-row weight distribution, bias folded into weights using old python approach, multi-memtile L2 staging, weight streaming |
| `addmul/1_l2_chain/` | Two phases, intermediate kept in L2 | One L2 `TensorVar` holding the whole intermediate, filled over phase 0's kernel calls and read back over phase 1's kernel calls |
| `concat/0_innermost/` | Four-input op (innermost-axis concat) | Four DDR inputs staged into two L2 buffers, two L1 inputs per core (column and row broadcast) |
| `conv2d/conv3x3_int8_2stamp/` | Spatial 3x3 stride-1 INT8 conv | `aie::mmul` int8, halo rows, in-register sliding window (`shuffle_down_fill`), multi-call depth reduction (OFM async ratio), **persistent psum/scratch via an oversized OFM buffer (not stack/heap)**, int8 requant, native-faithful reproduction |

Read these files to understand patterns for your specific use case. Each tutorial contains:
- `.onnxtxt` / `.onnx` -- model definition
- `custom_op_*/` -- kernel .cpp, tiling .py, config .yaml
- `vitisai_config.json` -- compilation config
- `run.py` -- test script

## Phase 3: Compile

**IMPORTANT: Use `compile.py` to compile the model.**
**IMPORTANT: Run this in a sub-agent -- see "Critical Workflow Rules" above.**

Commit your files to the local git repo before compiling:
```bash
cd <working_dir> && git add -A && git commit -m "Ready to compile <op_name>"
```

```bash
bash -c '
<ENV_SETUP>
export DEBUG_VAIML_PARTITION=1
export FLEXML_PRINT_VITISTOOLS_OUTPUT=1
cd <working_dir>
python <skill_dir>/scripts/compile.py <subgraph>.onnx
'
```

Successful compilation prints `Compilation successful`.

**CRITICAL**: The compiler may report success even when tiling fails (VAIML falls back to CPU silently). Always verify:
- Check for `"Compilation successful"` in the output
- Verify `<model_stem>/cache/vaiml_par_0/0/backend/gen_tg_adf/` is non-empty -- if empty, tiling failed

**IMPORTANT:** When compilation fails, do not guess at fixes. Read the full error output, identify the root cause (tiling plugin, AIE compiler, or linker), and apply a targeted fix. See the **Troubleshooting** section for common compilation errors.

## Phase 4: Simulate and Validate

**IMPORTANT: Run x86sim in a sub-agent -- see "Critical Workflow Rules" above.**

The validation flow uses the **same inputs** for both CPU reference and x86sim, then compares outputs with `compare_npy.py`.

### 4a. Create a copy of `vitisai_config.json` for x86 simulation

To run the model with `x86sim`, copy it to `vitisai_config_x86sim.json` and add one key:

```json
      "runner_type": "x86sim",
```

That configuration is a run-time configuration, given to `run.py`. No need to run `compile.py` again.
See Critical Workflow Rule 4.

### 4b. Run x86sim with the same inputs from Phase 1c

The simulation is just an ONNX Runtime session driven by the x86sim config
(Critical Workflow Rule 4), so you use the ordinary `run.py` against the Phase 3
cache -- no recompile -- and point `--input-dir` at the `reference_data/`
directory that `compile.py --cpu` wrote in Phase 1c, so both runs see identical
data.

```bash
bash -c '
<ENV_SETUP>
cd <working_dir>
python <skill_dir>/scripts/run.py <subgraph>.onnx \
    --vitisai-config vitisai_config_x86sim.json \
    --input-dir <working_dir>/reference_data \
    --output-dir <working_dir>/x86sim_outputs \
    --num-runs 1
'
```

`run.py` reads `inputs.npz` from `--input-dir`, or, when there is none, one
`<input_name>.npy` per model input (`/` and `\` in the name replaced by `_`),
which is also what `compile.py --cpu` accepts. Outputs land in `x86sim_outputs/`
as `outputs.npz` plus one `.npy` per output tensor, named the same way and in the
same format as the CPU reference -- feed them straight to `compare_npy.py`.

**`--num-runs 1` is a correctness requirement, not a performance tip.** The
default of 10 gives you an all-zero `outputs.npz` while still reporting success
under x86sim (Troubleshooting 22). Nothing to time here anyway; large tensors take
minutes.

### 4c. Compare x86sim output against CPU reference

Use `compare_npy.py` to check for numeric mismatches between the CPU golden reference (Phase 1c) and the x86sim output:

```bash
python <skill_dir>/scripts/compare_npy.py \
    <working_dir>/reference_data/<output_name>.npy \
    <working_dir>/x86sim_outputs/<output_name>.npy \
    --rtol 0.01 --atol 0.015 --verbose
```

This prints:
- Max absolute difference
- Mean absolute difference
- Number of elements exceeding tolerance
- `SUCCESS` or `ERROR` verdict

If the comparison passes, the custom op is functionally correct -- proceed to Phase 5 (kernel optimization).

If the comparison **fails**, do not randomly change tiling or kernel code. Instead, work through the **Debugging** subsection below: inspect the generated tiling header (step 1) and add printf to the kernel (step 2) to trace the root cause of the mismatch before applying any fix.

### Debugging (only if 4c fails)

The following debug strategies are listed in terms of complexity. Inpecting the ADF header file is the cheapest thing to do while printf debugging requires a recompilation and might take a bit longer.

#### 1. Inspect the generated tiling header

The compiler generates a tiling header that shows the actual ADF parameters derived from your Python tiler. This is the first thing to check when outputs are wrong:

```
<working_dir>/<model_stem>/cache/vaiml_par_0/custom_ops/<opname>_<instancename>_[0-9]*_multi_layer_overlay.h
```
There is one such header per instance of the custom op. You need to find the problematic header either as given by the AIE Compiler.

Read this file and verify:
- Tile sizes match what you expect
- Buffer addresses and shapes are correct
- Number of kernel invocations matches your tiling strategy
- L2 and L1 buffer dimensions are consistent

See the "Debugging Tiling" section of [README.md](README.md#debugging-tiling) for details.

#### 2. Printf debugging

**Only add printf AFTER Phase 3 compilation succeeds.** Guard all printf calls with `#ifdef __X86SIM__` so they compile for x86sim but not for AIE. After adding printf, re-run `compile.py` and then `run.py` to see the debug output.

**Wrap all printf calls in `#ifdef __X86SIM__` guards** so they are only active during x86 simulation and won't break AIE compilation if left in accidentally:

**Debug iteration loop:**
1. Edit the kernel .cpp to add printf (see examples below)
2. Re-run `compile.py` (normal config) to rebuild with the printf statements
3. Re-run `run.py` with the x86sim config and `--input-dir reference_data`
4. Inspect the printf output to identify the problem
5. Fix the kernel or tiling, re-compile, re-run x86sim, compare again
6. When done, remove debug printf before finalizing

**What to print to diagnose mismatches:**

```cpp
#ifdef __X86SIM__
#include <cstdio>
#endif

// 1. Verify kernel is called the expected number of times
#ifdef __X86SIM__
static uint32_t call_count = 0;
printf("Kernel call #%u, tile_size=%u\n", call_count, lp_params[0]);
call_count++;
#endif

// 2. Check input data arrived correctly (first/last elements)
#ifdef __X86SIM__
printf("  in[0]=%.4f in[%u]=%.4f\n", (float)in[0], size-1, (float)in[size-1]);
#endif

// 3. Check computed output values
#ifdef __X86SIM__
if (i < 4) {
    printf("  [%u] in=%.4f out=%.4f\n", i, (float)in[i], (float)out[i]);
}
#endif

// 4. For 4x4: verify core position and data offsets
#ifdef __X86SIM__
int row = aie::tile::current().id().row % 4;
int col = aie::tile::current().id().col % 4;
printf("Core (%d,%d): offset=%u\n", row, col, offset);
#endif
```

**Common causes of numeric mismatches:**
- **Wrong tile size in lp_params**: kernel processes more/fewer elements than the tile contains
- **Wrong buffer offset in 4x4**: core reads from wrong position in broadcast buffer
- **Wrong data movement**: L2->L1 transfer shape doesn't match kernel expectation
- **Padding mismatch**: compiler pads tensors (use `getPaddedShape()` in tiling)
- **bf16 precision**: expected when comparing bf16 kernel output against float32 CPU reference (rtol=0.01, atol=0.015 should accommodate this)

**Tip:** Using `#ifdef __X86SIM__` guards means printf will only be active during x86 simulation and won't break AIE compilation. However, clean up debug printf before finalizing the kernel.

#### 3. Manually inject ADF code

**WARNING:** Only use this if all possibilities to adapt the python tiling code are exhausted for the `AieConfig` tiling API. Manually injecting ADF is decouraged because it creates (verbose) code that is hard to maintain or adapt to other AIE topologies. Howerver, if you hit a limit on what the tiling `AieConfig` tiling API can represent, and before resorting to other legacy APIs, this is the path you must take.

The ADF header is a header file where the data movement and scheduling of AIE kernels is done. This is the file used to integrate your operator with the overall AIE graph. When you provide a python tiling script, this file is generated for you - togehter with a kernel.yaml file - and contains the data movement instructions the tiling script requested.

You can provide your own manually-written ADF header. To do so, its name needs to be supplied in the custom op config's optional `ml_adf_header` field, alongside the kernel YAML:

```yaml
ml_adf_header: "<mydomain>_<mycustomop>_<output_name>_<instance_nb>_multi_layer_overlay.h"
kernel_yaml: "<path_to>/<kernel>.yaml"
```

> Note: The compiler copies the kernel YAML into its `custom_ops` output directory under the name of the operation, which is where the backend looks it up.

Providing ADF header yourself is possible if you need to modify the automatically-generated ADF header. Doing so stops the auto-generation of ADF headers and kernel YAML for the given custom op. In this case, you can start from the automatically generated header. Assuming that `mydomain.mycustomop` is the name of the custom op in ONNX, you can find the generated ADF header under `custom_ops` inside your results/artifact folder, with the name `mydomain_mycustomop_0_multi_layer_overlay.h`. The generated kernel YAML is located next to it in the same directory.

Before modifying the custom op registration YAML with the new two files, you must perform the following adaptations:
  - Rename `mydomain.mycustomop_0.yaml` -> `mydomain.mycustomop.yaml` as to drop the instance number.
  - Edit the "stamp" entry to have a `defined_value` of 1. We always want a stamp value of 1 even if we implement more than one stamp. This value doesn't really set the number of stamps being used, it is just an indicator to the backend that stamp is implemented by the custom op itself.
    ```yaml
      - name: stamp
        data_type: uint32
    +   defined_value: 1
    ```
  - Edit the number of channels used by the DDR tensors. Those are named `num_ifm_shim_ch`, `num_wts_shim_ch`, `num_ifm<N>_shim_ch`, `num_scratch_0_in_shim_ch`, `num_scratch_0_out_shim_ch` and `num_ofm_shim_ch`. Ideally you have MLIR files that result from the previous compilation from where you can deduce the numbers.
    ```yaml
      - name: num_ifm_shim_ch
        data_type: uint32
    +   defined_value: 2
    ```

## Phase 5: Kernel and Tiling Optimization Loop

**Phase 5 is both CRUCIAL and MANDATORY.** The kernel must be optimized before
proceeding to Phase 6. Users are searching for a Pareto solution in the accuracy-performance curve
and they are generally willing to sacrifice accuracy for performance, unless we're told specific accuracy
requirements.

**Rulebook**

* Optimization is ALWAYS data-driven, regardless of whether we have a board.
* **Never** change a kernel speculatively: measure, optimize the bottleneck the data
points to, re-measure to confirm the change actually helped, then repeat.
* The optimization loop requires **both** types of metrics (static and dynamic) whenever both are obtainable. Static metrics are always available and must always be used. This is specially true when a board run is not available but also when a board run is available.
* Dynamic metrics require a board run. If a board is available dynamic metrics **must** be collected as they provide the most accurate and detailed data about the execution on the accelerator.
* Ensure the exit criteria are met before stopping the optimization loop.
* Beating the stock baseline is not a stopping point; stop only when measurements show you are at the floor.
* Optimization loop keeps the results of Context Analysis in mind while producing kernel level optimizations.


### Optimization loop

**MANDATORY** Before starting an iteration of the optimization loop, you must collect all metrics and create a trustworthy report
that will guide the upcoming optimization iteration. This is the starting point of every optimization iteration. This report should follow the schema presented below and it must be saved to disk under `<work_dir>/iteration_N.md`, where N corresponds to the iteration that's about to start.

````markdown
# Optimization report -- iteration <N>

## A. Measurement
- Commit:            <sha> (<kernel file>, <tiling file>)
- Static source:     <path to .lst>
- Dynamic source:    <board run dir> | n/a (no board)
- Instrumentation:   Enhance profiling present? <yes/no>

## B. Static metrics (.lst)

Rank by `II x trip`, not by II alone -- a high-II loop that runs twice costs
less than a low-II loop that runs a thousand times.

| Rank | .lst label | Source (file:line-line) | II | Trip | Cycles (II x trip) | Pipelined |
|------|------------|-------------------------|----|------|--------------------|-----------|
| 1    |            |                         |    |      |                    |           |
| 2    |            |                         |    |      |                    |           |
| 3    |            |                         |    |      |                    |           |


### Other problems
```cpp
<the exact source lines, copied from the kernel file as they appear there>
```
- Root cause: The issue that was found (e.g. bank conflicts)
- Evidence: <the .lst line, or the -Rpass-missed / -Wpass-failed remark, that
  says so -- quote it>
- Fix candidate: <the change to make>  -> carried into section E

## C. Dynamic metrics (board)
| Metric                                | Value |
|---------------------------------------|-------|
| Custom op NPU time (us)               |       |
| compute (%)                           |       |
| bound (Compute / I/O)                 |       |
| Accuracy                              |       |
| Extra metrics from /vai-perf-analysis |       |

## D. Verdict on the last change
<helped / no effect / regressed -- and the number that says so>

## E. Optimizations to implement next
1. <change> -- motivated by <a loop in B, a finding in Other problems, or a
   metric in C> -- touches <file> -- expect <effect> -- verified by <measurement>
2. ...
3. ...
````

- **Static metrics (every compile, no board required).**
  **Finding the `.lst`:** don't guess the core coordinate -- glob the AIE build
  tree and use whatever kernel listing actually exists. Make a strong effort to
  locate it; if you can't find one, fail loudly and re-check rather than silently
  skipping the analysis.
  - **What to extract from the `.lst`:** The emitted VLIW schedule (software-pipelining status and II, vector vs. scalar slot usage, spills, and stalls). Feed those findings back into the optimization report so the optimization loop can target the
    specific bottlenecks.
- **Address all the performance issues reported in** `performance_issues.json`.
  After each compile, read `performance_issues.json` in the compile cache
  directory (the `--cache-dir` value, or the model stem by default) if it exists.
  Each object in `performance_issues` is a performance issue in the current
  kernel or tiling. Performance issues do not fail the compilation, but `compile.py`
  does fail on L1/L2 buffer overlap, L1 buffer overshoot, and non-`conv_even`
  rounding, because these corrupt or hang the board even when x86sim passes.
- **Dynamic metrics (board).** Check whether you have access to a
  board (e.g., a `BOARDHOST` env var is set) or if the user has provided a mechanism
  to validate on the board.
- **Use `/vai-perf-analysis <run_dir> --mode enhanced` to collect dynamic metrics** on the run
  artifacts to get a per-op timing breakdown. It reports the actual NPU
  compute time per op and performs bottleneck analysis. Use `--mode enhanced` because the
  1e config instruments every board run.
  - Never measure custom-op performance with Python
    `time.time()` wrappers around the inference call: wall-clock
    measurements include host-side overhead (data movement, ORT dispatch,
    sync waits) that can be **10-20x larger** than the NPU compute time
    itself.
  - In the rare cases where enhanced profiling doesn't provide the information at the required level
    of detail try the experimental advanced profiling mode.
- **Compute-bound or I/O-bound (control instrumentation).** Whether the op's cost is
  arithmetic or data movement decides whether you go back to the kernel or to the tiling.
  The 1e config already carries both instrumentation keys, so the board run recorded this: no
  extra compile and no extra run. Ask `/vai-perf-analysis` in `--mode enhanced` for the
  per-layer verdict.
-  **Follow the verdict**: `I/O` means data movement is the limiter and reworking the kernel will not help.

With section E of that report in hand, run one iteration of the loop:

1. Load the following skills for optimization tips & tricks:
    - `/vai-aie-kernel-development` skill which covers architecture-level patterns (vectorization, loop splitting for register pressure, in-place updates, VLIW slot awareness, NOINLINE core pattern).
    - `/vai-aie-compiler-optimizations` skill that covers Peano-compiler-specific pragmas and hints (restrict pointers, DM bank annotations, loop pragmas / hints, software pipelining pre-RA vs post-RA, loop versioning, vector alignment, sub-32-bit handling, optimization remarks, etc).
    - `tiling.md` with instructions on how to get optimal tiling.
2. Use the Optimization Report and apply any optimization techniques from the skill/documentation to the kernel/tiling:
   restrict pointers, DM bank annotations, NOINLINE core pattern,
   vectorization, loop pipelining pragmas, software pipelining hints,
   loop versioning, vector alignment, etc.
3. After each optimization change, loop back to **Phase 4** (simulate
   and validate) to confirm the kernel is still functionally correct.

   > Note: If no board is available, the loop keeps executing only on static metrics and will apply the best-practice optimizations from `/vai-aie-kernel-development` and accompanying skills.

4. **Run on the board:** Reuse the compilation cache from Phase 3 directly to execute on the board.
   Just pass the normal `vitisai_config.json`, not the x86sim copy (Critical Workflow Rule 4).
   - Run on the board, **reusing the same `inputs.npz` from Phase 1c** so the
     board outputs can be compared against the CPU golden reference. Args after
     `--` are forwarded to `run.py`:
     ```bash
     bash -c '
     <ENV_SETUP>
     cd <working_dir>
     python <skill_dir>/scripts/run_on_board.py \
         --boardhost <BOARDHOST> -p <working_dir> \
         -- <subgraph>.onnx \
            --input-dir reference_data \
            --output-dir board_outputs
     '
     ```
     For a Telluride (VE2) board add `--embedded` and `-t` pointing at the
     matching product python environment; the default targets Strix.
     To run your own Python script on the board instead of `run.py` (e.g. a
     loop of inferences), put it in the project and pass `--script <file>`;
     the args after `--` go to that script. Do not modify `run.py`.
   - **Do not pass `--num-runs` for a board run.** Leave it at the default of
     10. The first inference carries overhead. With `--num-runs 1` there is no
     steady-state inference to read. (x86sim is the opposite: `--num-runs 1`
     there is a correctness requirement, see Phase 4b.)
5. **Verify numeric accuracy on the board.** Hardware execution can diverge
     from x86sim (different rounding, real DMA behavior, race conditions), so
     re-run the comparison from Phase 4c against the board outputs:
     ```bash
     python <skill_dir>/scripts/compare_npy.py \
         <working_dir>/reference_data/<output_name>.npy \
         <working_dir>/board_outputs/<output_name>.npy \
         --rtol 0.01 --atol 0.015 --verbose
     ```
     If x86sim passed but the board fails, the bug is hardware-specific (DMA
     alignment, bank conflicts, sync issues) -- do not proceed with performance
     optimization until correctness on the board is restored.
6. Commit each successful optimization step to the local git repo.
7. Produce the next `iteration_N.md` report, following the schema above.
8. **Housekeeping:** Once `iteration_N.md` is written, delete the build artifacts
   it no longer needs (compile caches, run outputs, profiling data). Keep the
   inputs and references the loop reuses, and keep build outputs out of the local
   git repo. Without this cleanup, the disk fills up within a few iterations, the
   loop gets blocked and the optimization effort fails. Then go back to
   the top of the loop.

### Mandatory exit checklist

If no optimization criteria are specified by the user, the goal is to achieve full utilization of the AIE accelerator and its DMA channels.

> Default Goal: Optimize as much as possible re-measuring the static metrics on every compile and the dynamic ones whenever a board is available until the data shows that further optimization shows diminishing returns.

**Diminishing returns** is defined as performing three optimization rounds where performance doesn't improve by a minimum of 10%.

The following criteria must also hold when exiting Phase 5:

- [ ] **Custom op is both correct and optimized.**
- [ ] **Both `/vai-aie-kernel-development` and `/vai-aie-compiler-optimizations` were invoked.** The two are complementary and skipping either skill is not allowed. They provide many wins (e.g. unblocking software pipelining, fixing alignment-driven scalarization).
- [ ] **Kernel code makes aggressive use of hardware units and vectorization** and relies as much as possible on the AIE API instead of doing ad-hoc implementations.
  - A scalar `for` loop is acceptable as the *final* kernel ONLY if vectorization was tried, broke correctness or was structurally infeasible for this op, and the reason is documented in the report (or `optimization_verdict` / `peer_insights` when running under `vai-custom-op`).
- [ ] **Tiling and data movement reduction have been considered as an important optimization parameter.** Tiling was implemented based on first principles and following the instructions in `tiling.md`. Important considerations:
  - Transpose/Repeat or any other tricks are used to minimize L3<->L2 data transfers.
  - After each L3<->L2 Transpose, the innermost (DMA burst) axis is still large. Don't push a small/sub-word axis innermost -- reorder in-kernel instead.
- [ ] **The custom op makes use of all available cores and stamps** allocated to it (honoring `tp_size`; see Development Methodology).
- [ ] **The custom op leaves `stack_size`/`heap_size` at defaults.** (They must be -- if the kernel overflows, apply the four checks in "Stack and Heap Sizing" instead of raising the budget.)
- [ ] **Optimization report with static and dynamic metrics was inspected on every iteration** -- the `.lst` schedule and trace files have guided optimizations.
- [ ] **Board-based measurement was performed if a board is available.** Board measurement is an integral part of Phase 5, and mustn't be deferred to Phase 7 -- the kernel's per-op cost, bottleneck class (compute vs DMA vs sync), and the impact of each
  optimization step must be known on real hardware before declaring
  Phase 5 complete. Skipping board measurement is allowed ONLY when
  no board is reachable, and the absence must be documented.
- [ ] **The compute-bound / I/O-bound verdict was collected before claiming the op is at its floor.** Whether the op's time is arithmetic or data movement
  decides whether the kernel or the tiling is the thing to change; deciding
  that by reasoning rather than measurement is not an acceptable exit. One
  board run settles it.
- [ ] **Each successful optimization step was committed to the local git repo.** This only holds true if a system has git installed.
- [ ] **Every optimization stays correct for any input the model accepts.** Do not overfit for the reference data: never drop a numerical safeguards (e.g. max subtraction in softmax, overflow guards) because the reference data happens not to need it.
- [ ] **Results on Context Analysis were used while optimizing the kernel.** Context Analysis contains information about the DDR tensor layouts and the optimization loop must know about it (e.g. to absorb transposes and padding within the AIE and reduce data movement).


## Phase 6: Model Re-integration

After validating the custom op, create an integration directory, and integrate your custom op into the full model.

### 6a. Create the integration directory

Create a new directory next to the custom op working directory to hold the config and the compilation artifacts. `<integration_dir>` defaults to `integration/`:

```bash
mkdir -p <integration_dir>
```

The `<integration_dir>` should only contain one `record_timer_ts.json` - `record_timer_ts.json` in sub-directories are also forbidden which means that one folder contains only one board run - from executing the final model on the board. `<integration_dir>` is called `integration` by default and stays right under `<working_dir>`. The cache directory with the compilation artifacts must also stay in `integration`: this is inteded to be an hermetic directory from which we can analyze performance data with AI Analyzer.

### 6b. Set up vitisai_config.json

Copy the original vitisai_config.json to the integration directory:

```bash
cp <original_vitisai_config> <integration_dir>/vitisai_config.json
```

Then perform the following:

**Leave the instrumentation keys out.** If you carried `ai_analyzer_enhanced_profiling` and
`profiling_runtime_config` from 1e, drop both here: the headline number must come from a
clean build. Dropping them costs you nothing you need at this point, because
`record_timer_ts.json` and the rest of the AI Analyzer output come from ordinary profiling,
not from `control_instrumentation`.

**Add strict VAIP flags**:
For the integration, use the `RequireFullNPUOffload` or `RequireAllVAIMLPartitionsOnNPU` flag:
* If the original model without the custom op went to NPU as a single partition, then require
the entire model to go to NPU:
```json
        "experiment_features": ["RequireFullNPUOffload"],
```
* Otherwise, VAIML partitions out unsupported ops to CPU, and compiles the ops it supports inside
VAIML partitions. Use the softer `RequireAllVAIMLPartitionsOnNPU` that just requires each individual
partition to compile successfully:
```json
        "experiment_features": ["RequireAllVAIMLPartitionsOnNPU"],
```
The second flag still allows ops not supported by VAIML to go to CPU. If you use it, watch out
that your custom op was not classified as not supported by VAIML.

**Add the PDLL pattern to the `vitisai_config.json`.**

Port the `custom_ops_patterns` section from the `<working_dir>/vitisai_config.json` to the
integration `vitisai_config.json`:
```json
"custom_ops_patterns": {
    "<matching_point>": ["custom_op_<name>/<name>_match.pdll"]
}
```

### 6c. Replace the subgraph by an ONNX custom op in the original model

This step is only necessary if you went through [step 1g](#1g-replace-the-subgraph-with-an-onnx-custom-operation).
In that case, you need to physically stitch the custom op node into the original model. This produces an `integrated_model.onnx` that already contains `mydomain.<op_name>`:

```bash
<ENV_SETUP>
python <skill_dir>/scripts/onnx_stitch.py \
    --model <full_model>.onnx \
    --nodes <node_name_or_op_type_1> [<node_name_or_op_type_2> ...] \
    --custom-op-name <op_name> \
    --domain mydomain \
    --output <integration_dir>/integrated_model.onnx
```

This replaces the original subgraph with a `mydomain.<op_name>` custom op node, preserving:
- All other nodes in the graph
- Initializers used by the custom op (as additional inputs)
- Graph inputs and outputs
- Opset declarations (adds the custom domain)

Also copy over the `<working_dir>/custom_ops_config.json` used for ONNX Runtime registration of the custom op,
into the integration directory:

```sh
cp <working_dir>/custom_ops_config.json integration/
```

With this flow, compile `integrated_model.onnx` in Phase 7 instead of the original full model.

## Phase 7: End-to-End Verification

**This phase is MANDATORY.** At minimum, the integrated model must compile successfully.

### 7a. Compile the integrated model (REQUIRED)

**Run in a sub-agent.** This verifies the custom op is correctly wired into the full model and that the compiler accepts it.

```bash
bash -c '
<ENV_SETUP>
export DEBUG_VAIML_PARTITION=1
export FLEXML_PRINT_VITISTOOLS_OUTPUT=1
cd <integration_dir>
python <skill_dir>/scripts/compile.py \
    <full_model>.onnx \
    --vitisai-config vitisai_config.json
'
```

Verify: check for `"Compilation successful"` and verify that the custom op appears in a list of ops starting by:
```
-----------------------
INFO: [VAIML-COMPILE 1000] Operation statistics for AIE partitions:
 Operations encountered:
-----------------------
[...]
  templatedGraph:mydomain.myop ...
```
The op MUST NOT appear in a list of ops starting by:
```
-----------------------
INFO: [VAIML-COMPILE 1000] Operation statistics for CPU partitions:
 Operations encountered:
-----------------------
```

**IMPORTANT:** When integration compilation fails, trace the root cause systematically -- this is a different failure mode from Phase 3. The full model context introduces new constraints (e.g., different tensor shapes, shim channel conflicts), so the bug may be either in the config or in the custom op itself. The bug is not from compile.py, do not attempt to fix this script.

### 7b. Generate full-model CPU reference

```bash
python <skill_dir>/scripts/compile.py \
    <full_model>.onnx --cpu \
    --input-dir <integration_dir>/full_reference_data \
    --output-dir <integration_dir>/full_reference_data
```

Same rule as Phase 1c: pass `--input-dir` too, or the full-model inputs land in
`<model_stem>_inputs/` and the 7c comparison has no inputs to feed the integrated
model with.

### 7c. Compare outputs

Run the integrated model and compare its outputs against the original model's CPU output to verify end-to-end correctness.

**If a board is available, run the integrated model on the board and do not run x86sim on it.**

## Key Architecture Facts

See [tiling.md](tiling.md#aie-architecture-in-vaiml) for the complete architecture reference.

**Quick reminders:**
- VAIML converts float32 -> bfloat16 automatically; kernels receive bfloat16
- L1: 64KB total, 0xA000-0xDFFF reserved for stack/heap
- L2: 512KB per mem tile column; input tensor placement: for column-wise broadcast to L1 on tiles 0-2, for row-wise broadcast to L1 on tiles 2-3
- Output in L2 on tiles 0-2
- Tile sizes must be aligned to kernel vectorization (e.g., multiples of 16 for bfloat16 vectors)
- DMA requires 32-bit aligned transfers
- Respect the architecture's L1 buffer alignment requirements (64 B on AIE2PS, see tiling.md)
- **No stdc++ runtime**: `std::exp`, `std::tanh`, `std::sqrt`, `<cmath>`, `<algorithm>` are NOT available. Use the AIE API (`aie::` namespace) and NLF hardware intrinsics (`::tanh()`, `::exp2()`) instead.

## Script Reference

| Script | Usage |
|--------|-------|
| `compile.py` | `python <skill_dir>/scripts/compile.py <model>.onnx` (VitisAI compile) or `compile.py <m> --cpu --output-dir <dir>` (CPU inference) |
| `run.py` | `python <skill_dir>/scripts/run.py <model>.onnx --input-dir <dir>` -- runs on VitisAI hardware, **or in x86sim** when the `--vitisai-config` you pass sets `runner_type: "x86sim"`; inputs from `<dir>/inputs.npz` or one `<input_name>.npy` per input |
| `onnx_cut.py` | `python <skill_dir>/scripts/onnx_cut.py --model <m> --report` or `--nodes <n1> [<n2>] --output <out>` |
| `onnx_stitch.py` | `python <skill_dir>/scripts/onnx_stitch.py --model <m> --nodes <n1> [<n2>] --custom-op-name <n> --output <out>` |
| `compare_npy.py` | `python <skill_dir>/scripts/compare_npy.py <ref>.npy <test>.npy --rtol 0.01 --atol 0.015` |
| `run_on_board.py` | `python <skill_dir>/scripts/run_on_board.py` (run on remote board via SSH) |
| `custom_ops_utils.py` | Imported by other scripts (not called directly) |

## Troubleshooting

### Common Errors

1. **`custom op shape infer get shape and data_type failed`** -- The custom op node in the ONNX model is missing the required `shape` and `data_type` attributes.
2. **`unsupported data type 1`** -- XRT not installed; compilation succeeded but inference cannot run.
3. **Buffer overlap in L1** -- Check that ping/pong addresses don't overlap and avoid 0xA000-0xDFFF.
4. **DMA alignment errors** -- Innermost dimension must allow 32-bit aligned transfers.
5. **Shape mismatch in transfers** -- L2 buffer inner dims must match L1 buffer shape exactly.
6. **`kernel_ratios` mismatch** -- Async buffer acquire/release count in C++ must match Python `kernel_ratios`.
7. **Compilation reports success but tiling failed silently** -- Check for `"Compilation successful"`, `"ERROR:"` messages during compilation, and that the op is under `"Operation Statistics for CPU"` instead of `"Operation statistics for AIE Partitions"`.
8. **x86sim NaN / garbage** -- When `enable_f32_to_bf16_conversion: true`, data files must contain bfloat16 data, not float32.
9. **`RepeatToMatch` shape error** -- Use `.Reshape([flat_size])` on DDR tensor before `set_l3_to_l2_transfer`.
10. **`Reshape sizes invalid`** -- Use `getPaddedShape()` instead of `getShape()` when computing buffer sizes.
11. **`set_l2_to_l1_transfer()` TypeError with 2D list** -- `SpatialDistribute2D` returns a nested 2D Python list of `TensorExpr`s, which `set_l2_to_l1_transfer()` does not accept. Use `tensorvar.TileTo(index=0, numTiles=n_rows)` instead, which returns a single `TensorExpr` encoding the row distribution (also works with columns).
12. **`We have not finished Reshape for TensorExprs`** -- This VAIML error is **non-fatal**. The framework logs it as a plugin warning (tags `VAIML-MKT 13999` / `VAIML-COMPILE 1000`) but does not abort compilation. If this error shows up, despite the process exiting with 0 and printing `"Success!"`, the compilation of the custom op failed. You need to fix the tiling in that case.
13. **Compilation exit code 0 masks tiling errors** -- VAIML may log `Reshape sizes invalid` or `RepeatToMatch shape mismatch` errors but still exit 0 with `"Custom ops model compiled successfully"`. These plugin errors are not propagated to the process exit code. Always check the actual log output for errors, not just the exit code. A model that compiles with logged errors may still fail at runtime.
14. **Kernel signature mismatch from YAML** -- If the YAML `signature` block does not declare a `params` or `attributes` field but the tiling code passes `lp_params` via `set_kernel(lp_params=[...])`, the AIE compiler generates a call like `kernel<bf16,bf16>(buf, buf, {4, 4, 300, ...}, buf)` that does not match the C++ function signature. Fix: either (a) add the `lp_params` declaration to the kernel C++ signature with the `const uint32_t (&lp_params)[N]` pattern, or (b) bake constants into the kernel as template parameters and remove `lp_params` from the tiling.
15. **YAML signature mismatching ONNX op** -- The ONNX custom ops must have the same number of operands as the custom op kernel. This error is signaled with an error message like `Custom op <op name> (configuration from /path/to/config/yaml) operand count (2) differs from configuration input count (1)` (tagged by `VAIML-COMPILE 1000`).
16. **AIE runtime failure despite successful compilation** -- The custom op compiles and VAIML reports 100% AIE offload, but `sess.run()` throws `RUNTIME_EXCEPTION: Custom op '<name>' couldn't be executed on the AIE`. CPU fallback is not supported for custom ops. Common causes: (a) kernel C++ signature does not match the generated ADF call from tiling, (b) tiling produces data movement specs that pass compile validation but fail hardware execution, (c) `gen_tg_adf/` files contain errors masked by exit code 0. Check `l2_to_l3_tiling_analysis.csv` and the `pm_reload_analysis0.cc` generated source for clues.
17. **`mydomain:<op_name>(-1) is not a registered function/op`** -- OnnxRuntime cannot find the custom op during session creation. This happens when:
* the custom op shared library fails to properly load. When running `compile.py` or `run.py`, this is signaled by an error that reads "Cannot load VAIP DLL". The reason for that is then explained next to the error. Typically, XRT is not loaded and needs to be added to the environment before compilation or execution is attempted.
* the custom op has been stitched into the model to be compiled, but is not registered correctly to ONNX Runtime. Check that the `custom_ops_config.json` is present next to `vitisai_config.json` and contains an entry for `mydomain:<op_name>`.
18. **`Reshape()` after `Tile()` is not supported** -- Calling `.Reshape()` on a `TensorExpr` that has already been tiled (via `Tile()` or `TileBy()`) causes `RuntimeError: "not finished Reshape"`. Reshape must be applied before tiling operations. Reorder the chain to `.Reshape([...]).TileBy(...)` instead of `.TileBy(...).Reshape([...])`.
19. **Wrong dimension tiling on multi-dimensional data** -- When tiling multi-dimensional data (e.g., `[Cin, Din, Hin, Win]`), tile on the correct dimension to preserve data layout. Flattening to 1D then tiling loses the multi-dimensional structure. Wrong: `Reshape([Cin*Din*HW]).Tile(0, ...)` (mixes Cin and D dimensions). Right: `Reshape([Cin, Din*HW]).Tile(1, ...)` (tiles D within each Cin channel).
20. **Daemon endpoint bind failure on board** -- If a board-side runtime daemon log reports `"Failed to create acceptor endpoint ..., exception: bind: Cannot assign requested address"`, the daemon cannot bind to its loopback endpoint -- typically because the relevant IPv4/IPv6 stack is disabled on the board host. This is an infrastructure issue, not a kernel/tiling bug. Check the loopback configuration on the board host.
21. **`Failed to load x86sim library ...` on the board**, then `RUNTIME_EXCEPTION ... HW context creation unsuccessful` -- the effective runner was `x86sim` (rerun with `FLEXMLRT_LOG_LEVEL=debug`: the runtime logs `runner_type='x86sim'`), so the board tried to load the x86-64 `libx86_sim.so` on aarch64. Either you passed the x86sim config, or you *compiled* with the key: the cache stores it, and omitting it later means unspecified, not `"hw"`. Check with `grep -o 'runner_type[^,}]*' <cache>/vaiml_par_0/compile_flags.json` and recompile without it.
22. **x86sim outputs all zeros, yet `Execution successful` and exit code 0** -- `--num-runs` left at its default of 10. Only the first iteration computes (`ERROR: Layered execution is supported only for designs that have a single run iteration`); the rest yield zeros and `run.py` saves the last. Use `--num-runs 1`. Not a cache/config problem -- recompiling with `runner_type: "x86sim"` changes nothing.
23. **PDLL pattern did not match -- custom op absent, original ops still present (Phase 6/7)** -- The model compiles but `mydomain.<op_name>` never appears in the AIE-partition op stats and the original ONNX ops are still there, so PDLL found nothing to rewrite. Common causes, in order:
(a) **wrong matching point** -- the target ops were constant-folded/fused away before the AI Analyzer graph; switch `post_frontend_mlir` to `pre_onnx_mlir` (or vice-versa).
(b) **over-constrained attributes** -- an attribute literal in the pattern (e.g. `blocksize = attr<"2 : si64">`) does not match the actual node; relax or correct it.
(c) **op-name mismatch** -- the string in `createPythonCustomOp(...)` differs from the `custom_ops` key in the vitisai config; they must be byte-identical (`mydomain.<op_name>`).
(d) **`isTopLevel` excludes the op** -- the root op is nested (e.g. inside a region) and not top-level.
(e) **wrong root/inputs in a multi-node pattern** -- the op passed to `createPythonCustomOp` must be the subgraph's output-producing op and the `inputs` list must be the external values feeding the match.

### Debugging Tiling

After compilation, find the generated tiling header:
```
<model_stem>/cache/vaiml_par_0/0/backend/gen_tg_adf/_<opname>_res.h
```

### Environment Setup Checklist

```bash
<ENV_SETUP>                                    # source <activate>, or omit if pre-provisioned
export DEBUG_VAIML_PARTITION=1                 # Show partition info
export FLEXML_PRINT_VITISTOOLS_OUTPUT=1        # Show aiecompiler output
rm -rf /tmp/$USER/vaip/.cache                  # Clear cache if needed
```
