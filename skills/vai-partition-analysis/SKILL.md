---
name: vai-partition-analysis
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-fe-args, vai-quantization-guide,
  vai-dequantize-model, vai-quark-op-registration, vai-compiler-options-template,
  vai-compiler-options
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: Inspect the result of a VAIML compilation of a mixed-precision ONNX model
  and reduce the number of NPU partitions toward a single partition. Parses the compiler
  operation statistics (matched kernels / templated graphs), the partition count,
  and the AIE/CPU offload split; when more than one partition is produced, reads the
  CpuBecause messages and compilation warnings, classifies them, and proposes remediation.
  Remediation prefers the correct frontend (fe_args) flags over model patching; when
  the partition break originates from quantization, it proposes Quark configuration
  changes instead. Every proposed change is followed by a re-compilation to evaluate
  the result. After every compilation it always runs mixed_precision_metrics.py to
  record the variant's metrics.json and the exploration's mixed_precision_variant_metrics.json,
  which carry the quant_score figure of merit.
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->


# Partition-Analysis Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Description

Inspect a VAIML compilation of a mixed-precision model and drive it toward a
**single NPU partition**. This skill does not compile by itself: it reads the
artifacts of a compilation that already ran, reports the partitioning it
achieved, and — when the model did not collapse to one partition — proposes the
**smallest change that can remove a partition boundary** and asks to re-compile
to evaluate it.

> **Scope rule (non-negotiable).** This skill reduces partitions by **choosing
> the right compiler frontend (`fe_args`) flags** and, when the break is
> caused by quantization, by **adjusting the Quark quantization configuration**.
> It does **NOT** patch the ONNX graph, rewrite nodes, change layer
> shapes/counts, or prune the model to force a pass. Model patching and model
> modification are out of scope — if nothing in the flag surface or the Quark
> config can close the gap, say so and stop. The one exception is the
> VAIP-compatibility patch of `vai-quark-op-registration`, which is a
> prerequisite: it is metadata-only, it changes no operator and no partition
> outcome, and the model is expected to arrive already patched (see
> [Which model this skill reads](#which-model-this-skill-reads)).

> **Config key aliases.** `fe_args` and `fe_experiment` are the same option, as
> are `group_args` and `experiments`. Compiler logs and older configs may use either
> spelling — read both, write `fe_args` and `group_args`.

## Parse Arguments

This skill expects arguments in this form:

```
--compile-dir <vaiml_compile_dir> [--log <compile.log>] [--model <onnx>] [--config <vitisai_config.json>] --device <device-id> [--quark-config <quark.json>]
```

- `--compile-dir <path>`: **(MANDATORY)** Directory containing the VAIML
  compilation artifacts (the cache dir produced by `compile.py` /
  `compile_probe.py`, e.g. `<model_stem>/` with `cache/vaiml_par_*` inside).
  The compile must have run with `keep_outputs: true` so the
  `*.chained_kernel.tosa.mlir` and the pass summaries are on disk.
- `--log <path>`: **(OPTIONAL)** The captured compiler stdout/stderr log. If not
  given, look for `compile.log`, `AIECompiler.log`, or the ORT capture under
  `--compile-dir`. The `[VAIML-COMPILE ...]` operation-statistics and
  partition-count lines are read from here.
- `--model <path>`: **(OPTIONAL)** The compiled ONNX model. Needed only when the
  remediation requires re-examining the graph.
  This is the **VAIP-patched** model (the `vai-quark-op-registration` output),
  the same one that was compiled — see
  [Which model this skill reads](#which-model-this-skill-reads).
- `--config <path>`: **(OPTIONAL)** The `vitisai_config.json` that was compiled.
  New flag proposals are written on top of this file, never from scratch —
  every flag already present is carried forward.
- `--device <device-id>`: **(MANDATORY; no default)** The exact target device,
  e.g. `ve2-xc2ve3858`. The family tokens `stx` / `ve2` are still accepted for
  backward compatibility, as are the undocumented shorthands (`t50`, …). The
  **family** read off this string (`stx*` → STX; `ve2*` → **VE2**, the AMD
  Versal™ AI Edge Series Gen 2) governs whether BF16
  (`enable_f32_to_bf16_conversion`) or FP16
  (`enable_f32_to_f16_conversion`) conversion is the right lever. If `--device`
  is missing, take it from `--config`; if neither supplies one, ask the caller
  (or, headless, fail) — never assume a device. Any `device` already present in
  `--config` is carried forward **verbatim**: this skill never proposes
  changing the device, only the flags around it.
- `--quark-config <path>`: **(OPTIONAL)** The Quark JSON config that produced the
  quantized model. Required only when the remediation is a quantization change
  (see [Remediation B - Quark configuration](#remediation-b--quark-configuration)).

Skill directory: the directory containing this `SKILL.md` (referred to below as
`<skill_dir>`). The reused CpuBecause/offload parser is `offload_gap.py` in the
scripts folder of the `vai-compiler-options-template` skill.

Scripts of that skill are addressed through a shell variable: before running any
snippet below, set `VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS` to the script directory of
the `vai-compiler-options-template` skill, set `VAI_COMPILER_OPTIONS_SCRIPTS` to the
script directory of the `vai-compiler-options` skill (its `vai_profile.py` is
the Vitis AI product profile the catalog helpers take), set
`VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS` to the script directory of the
`vai-custom-op-implementation` skill, and set `VAI_MIXED_PRECISION_SCRIPTS` to
the script directory of the `vai-quantization-guide` skill, which carries this
workflow's shared helpers including `mixed_precision_metrics.py`. All four skills
are installed in the same `skills/` directory as this skill, so each variable is
`<skills>/<skill name>/scripts`, where `<skills>` is the directory that contains
`<skill_dir>`. Set them in every shell command that uses them; a variable set in
one tool call is gone in the next.

## Which model this skill reads

This skill always works on the **VAIP-patched** model — the output of
`vai-quark-op-registration`, staged automatically right after quantization. The
patch is **not** something to apply afterwards, for the board run only:

- The zero-point bf16/fp16 cast it performs is required by the **VAIML
  frontend** as well. An unpatched Extended-QDQ / BFP model does not even reach
  partitioning — it dies at
  `'onnx.AMDQuarkExtendedQuantizeLinearOp' op operand #2 ... got 'tensor<f32>'`
  / `[VAIML-COMPILE 1006] Failed to convert ONNX to MLIR`, so there is nothing
  to analyse.
- The VAIP-only additions (`shape`/`data_type` attributes, `com.microsoft` Q/DQ
  retag) are **tolerated and ignored** by VAIML and do not change the partitioning
  outcome.

So analyzing the patched model is both necessary and safe, and every
re-compilation in Phase 4 uses that same artifact. If you are handed an
unpatched model, patch it first rather than to analyze a compilation that is not
representative of the deliverable.

## Phase 1 — Read the partitioning the compiler achieved

The compiler reports the partitioning in its log. Extract three facts, in order.

### 1a. Operation statistics (what matched, and as what)

The compiler prints an operation census after frontend matching:

```
INFO: [VAIML-COMPILE 1000] Operation statistics for the model:
 Operations encountered:
-----------------------
  kernel:AddBf163D (bf16, bf16) -> (bf16)                             , 25
  kernel:DequantizeLinear3D (i8) -> (bf16)                            , 1
  kernel:GeluLUTQi83D (i8, ui8) -> (i8)                               , 12
  kernel:Gemm (i8, i8, i16) -> (bf16)                                 , 12
  kernel:LayerNormRowMajor1Pass (i8, i8, i8) -> (i8)                  , 25
  kernel:QuantizeLinear3D (bf16) -> (i8)                              , 25
  templatedGraph:MX9MHAs256d512m2048Adf (i8, f32, f32, ...) -> (bf16) , 12
```

Parse each line into `(match_kind, name, in_dtypes, out_dtypes, count)` where
`match_kind` is `kernel` or `templatedGraph`. Report this as a table. The dtypes
matter: a `kernel:...Bf16...` line means the op was placed on the NPU in bf16; a
line that still carries `f32`/`float32` in its signature is a red flag (a naked
float op the frontend did not convert — see the `[MLLIB]` `config.dtype` failures
below). The exact kernels and templated graphs differ per model; do not assume a
fixed set.

### 1b. Partition count (the number to drive to 1)

```
INFO: [VAIML-COMPILE 1000] Partition completed with 1 partition
INFO: [VAIML-COMPILE 1046] 100.00% of operations will run on AIE, 0.00% of operations will run on CPU.
```

Extract:
- **partition count** from `Partition completed with N partition`;
- **AIE / CPU split** from `[VAIML-COMPILE 1046] X% ... on AIE, Y% ... on CPU`.

**Success criterion:** exactly **1 partition** and **100.00% on AIE**. When both
hold, report success (with the operation-statistics table for the record) and
stop remediating — Phase 5 still runs.

### 1c. Where each partition breaks (only when count > 1)

For a multi-partition result the compiler names the boundary op of each break:

```
Partition 0 breaks at: CpuBecause("/model.6/.../Transpose_2_output_0_DequantizeLinear") / CpuBecause(".../Split_output_1_DequantizeLinear")
Partition 1 breaks at: CpuBecause("/model.6/.../Transpose_3_output_0_DequantizeLinear")
```

Collect every `Partition N breaks at: CpuBecause(...)` line. The op named inside
each `CpuBecause(...)` is the boundary that split the graph — these are the ops
to remove from the CPU. `graph_partition_trace.csv` under `cache/` carries the
same information in tabular form when present.

## Phase 2 — Read the CpuBecause messages and warnings (when count > 1)

Every operator the compiler pushed to the CPU becomes an `xten_nn.subgraph` with
`Reason = "CpuBecause"`, an `Op` attribute (the responsible operation) and a
`Message` (the compiler's own explanation) in the
`*.chained_kernel.tosa.mlir`. **Do not hand-parse the MLIR** — reuse the parser
that already ships in the `vai-compiler-options-template` skill:

```bash
python3 - <<'PY'
import sys
import os
sys.path.insert(0, os.environ["VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS"])
from offload_gap import find_chained_kernel_mlir, offload_gap, classify_message
mlir = find_chained_kernel_mlir("<compile-dir>")
for entry in offload_gap(mlir):                 # ranked by node count
    route = {m: classify_message(m).route for m in entry.messages}
    print(entry.op, entry.count, entry.messages, route)
print("MLIR:", mlir)
PY
```

`offload_gap()` returns, biggest-first, every op type still on the CPU with the
compiler's verbatim `Message` and a routing tag from `classify_message()`. Also
read the compiler's **warnings** (`WARNING: [VAIML-...]` in the log and
`preliminary-`/`final-vaiml-pass-summary.txt` under `cache/`) — a warning often
names the same boundary from the FE side.

### CpuBecause routing table (from `offload_gap.classify_message`)

Only these markers are attributable to a stage; anything else is
`unclassified` and must be reported **verbatim**, never guessed at.

| Marker in `Message` | Route | What it means | First thing to try |
|---|---|---|---|
| `User requested this layer to be partitioned out` | `user-config` | This run's own config pushed the layer to CPU. | Review the active flags in `--config` before proposing new ones — you may be causing the break. |
| `Unwrapping layer with ...` | `tiling-unwrap` | The tiling engine could not place the named kernel. | Kernel-specific chaining flag or spilling analysis (hand to `vai-compiler-options` / `vai-perf-analysis`), not a quantization change. |
| `... [FE]` | `fe` (frontend) | The frontend did not match the operator. | A frontend flag that **decomposes or rewrites** the op, else it is a quantization-boundary or custom-op issue. |
| `... [BE]` | `be` (backend) | No backend kernel for this shape/dtype. | A rewrite flag (e.g. conv↔gemm) that reaches a supported kernel. |
| `... [MLLIB]` | `mllib` | A kernel-library constraint rejected the layer. | Read the constraint; commonly a `config.dtype` mismatch → a naked float op that must be converted (see below). |

### Common CpuBecause messages and their cause (cite the message verbatim)

These are frequently seen on mixed-precision models. Match on the message text,
then follow the remediation in Phase 3.

| Message (substring) | Cause | Primary remediation class |
|---|---|---|
| `Standalone tosa.cast is not supported [FE]` | A naked float cast left at an island/function edge. | Frontend flag — dtype conversion (Remediation A). |
| `Standalone dequantizeLinear is not supported [FE]` / `Standalone quantizeLinear is not supported [FE]` | A lone Q or DQ sits on a partition/function edge (the classic partition-break op in `Partition N breaks at`). | Frontend flag — edge/power-of-two quant kernel (A). If the Q/DQ cannot be matched, it is a **quantization** issue (B). |
| `YAML constraints failed [MLLIB]: ... 'config.dtype' ... float32 ... incompatible` | A kernel (e.g. `MulBf16`, `GemmBfp16`, `AddBf163D`) was asked to run in `float32` because a naked float op was not converted. | Frontend flag — enable bf16/f16 conversion (A). |
| `Dataformat Edge to Op can not be fixed` | Layout mismatch at a function edge. | Frontend flag — data-storage / layout (A). Not model patching. |
| `Reshape with start garbage cannot be merged into non-AIE consumer` / `PseudoOp:Reshape only supports bf16, fp16, int8, and uint8` | A reshape feeds a CPU consumer or carries an unsupported dtype. | Frontend flag; if dtype is float32, converge it via dtype conversion (A). |
| `Small tensor (threshold 100) in function edge` | A tiny tensor at an edge is cheaper on CPU by the threshold heuristic. | Frontend flag — small-tensor threshold (A), **but this conflicts with a max-offload goal**: only unwrap when a single partition is the explicit goal. |
| `onnx.Transpose in function edge` | A transpose landed on a partition edge. | Frontend flag (A). Never insert/rewrite transposes in the ONNX. |
| `Datatype Unsupported [FE]: tosa.select : i1` / `Unsupported gather with constant data input and non-scalar indices [FE]` | A genuinely unsupported op/dtype at the frontend. | Often not fixable by a public flag — report verbatim; may need quantization change (B) or is a hard limit. |

## Phase 3 — Propose remediation (frontend flags first)

Decide the remediation **class** per gap entry from its route and message, then
propose the concrete change. Always prefer Remediation A. Only use Remediation B
when the break is caused by quantization. Never patch the model.

### Remediation A — frontend (`fe_args`) flags (default)

This is the primary path for reducing partitions. Reuse the analysis already
implemented by the sibling skills:

1. **Delegate dtype/island reasoning to `/vai-fe-args`**
   (`vai-fe-args`): it classifies the model's island
   topology and returns the required conversion + kernel-matching flags. The two
   levers it produces are the ones that collapse most mixed-precision breaks:
   - **Naked float ops** (`config.dtype ... float32 ... incompatible`, standalone
     `tosa.cast`): set `enable_f32_to_bf16_conversion: true` (STX/BF16) or
     `enable_f32_to_f16_conversion: true` on a VE2 device (FP16) —
     keeping the caller's `device` string unchanged either way.
   - **Standalone Q/DQ at edges**: with the default `edge-dtype-conversion=auto`,
     an output-edge DequantizeLinear is matched as an NPU kernel, but an
     input-edge QuantizeLinear (and edge Casts) run on the host. To move them
     onto the NPU, use `fe_args: "edge-dtype-conversion=npu"` (or
     `group_args: "match-all-qdq"`). To keep every edge conversion on the host,
     use `edge-dtype-conversion=cpu`.
2. **Turn the CpuBecause gap into candidate flags** with the
   `vai-compiler-options` catalog. From the same gap entries produced in
   Phase 2:
   ```bash
   python3 - <<'PY'
   import os, sys; sys.path.insert(0, os.environ["VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS"])
   from offload_gap import find_chained_kernel_mlir, offload_gap, match_gap_to_flags
   from flag_catalog import load_catalog, proposable
   from product_profile import load_profile
   vai = load_profile(os.path.join(os.environ["VAI_COMPILER_OPTIONS_SCRIPTS"], "vai_profile.py"))
   gap = offload_gap(find_chained_kernel_mlir("<compile-dir>"))
   cat = proposable(load_catalog(profile=vai), objectives=["offload"], autonomous=False)
   for spec, reason in match_gap_to_flags(gap, cat):
       print(spec.name, "::", reason, "::", spec.path)
   PY
   ```
   `match_gap_to_flags` returns only flags that target an op **still on the CPU**,
   ranked so a flag naming the missing op comes before a generic element-wise
   match. Treat it as a **shortlist**: read each flag's catalog description and
   discard any whose mechanism does not apply to the cited op. Only propose
   `public: true` flags — never a flag outside the public catalog.
3. **Backend `[BE]` gaps**: propose a rewrite flag that reaches a supported
   kernel (e.g. `enable-conv-to-im2col-and-gemm=1` / `prefer-conv-to-gemm-conversion=true`
   for a Conv with no backend kernel). Cite the flag's catalog path.
4. **`tiling-unwrap` gaps**: this is a placement/spilling problem, not a
   frontend or quantization one. Hand the compile dir to `/vai-compiler-options`
   (or `/vai-perf-analysis`) for a kernel-chaining/spilling flag rather than
   changing dtype or quantization.
5. **Respect existing flags and the budget.** Write proposals on top of
   `--config`, carrying every flag already set. Propose at most a **few** flag
   changes per iteration so the effect stays interpretable, and record for each
   flag its catalog source path, the default it deviates from, and a one-line
   rationale drawn from the compiler message. A proposal without a cited source
   and reason is incomplete — do not present it.

**`needs-consent` flags:** never enable an accuracy-trading or
contract-changing flag (e.g. `small-tensor-threshold-unwrapping`,
`use-accurate-mode`, `indices-are-positive`) on the user's behalf. Offer it with
the trade-off stated and wait for consent.

### Remediation B — Quark configuration

Use this only when the partition break originates from **how the model was
quantized**, i.e., the gap is a standalone Q/DQ or a quant-boundary that a
frontend flag cannot match. Typical signals:

- The boundary `QuantizeLinear`/`DequantizeLinear` is **per-channel** or has a
  non-constant scale/zero_point (read the initializers off `--model`): the
  frontend lowers only per-tensor Q/DQ with constant scale and zero_point, so
  the op stays on the CPU. Fix it at the source: quantize the boundary
  activations **per-tensor** (`"ActivationSymmetric": true`, Quark symmetric
  int8 weight/activation specs).
- The mixed-precision assignment creates **many small float islands**, each
  bounded by a DQ→float→Q pair that becomes a partition break. Reduce the number
  of boundaries by moving the float/int8 cut so contiguous regions share one
  precision (fewer transitions), or promote/demote the offending layers — via the
  Quark config's `specific_layer_config` / `target_node_names`, **not** by
  editing the graph. Fewer precision transitions ⇒ fewer partitions.
- Naked float ops leaked because casts were not emitted as QDQ: **in a full
  BF16/FP16 design only**, ensure `"BF16QDQToCast": true` and that
  `enable_f32_to_bf16_conversion` is consistent with the config, and keep
  `EnableDualQuantNodePairs` where dual QDQ pairs are needed at boundaries. In a
  mixed-precision (VINT8 + FP32) model the float islands are plain FP32 by
  design and `BF16QDQToCast` has nothing to act on — do **not** add a
  `BFloat16Spec`/`Float16Spec` to the float part to make casts appear.

Apply the change by re-running quantization through the orchestrator's
`mixed_precision_quantize.py` with the adjusted Quark JSON (hand back to
`/vai-quantize` or `/vai-quantization-guide --mode requantize`). **Do not** hand-edit Q/DQ
nodes in the ONNX — change the Quark config and re-quantize.

> If a break is neither a frontend-flag case nor a quantization case (e.g.
> `Datatype Unsupported [FE]: tosa.select : i1`, a genuine unsupported op),
> report it verbatim and state that it is outside this skill's flag/quant
> surface. Do not invent a fix and do not patch the model.

## Phase 4 — Re-compile to evaluate (every time)

**A proposal is not a result.** Every change this skill proposes MUST be followed
by a VAIML re-compilation so its effect on the partition count is measured, not
assumed. After writing the new `vitisai_config.json` (Remediation A) or producing
a re-quantized model (Remediation B):

1. Ask the user to re-compile (a choice), or state that you are re-compiling in
   autonomous mode, and run the compile with `keep_outputs: true`. Use the same
   compiler entry point the orchestrator uses, on the **VAIP-patched** model:
   ```bash
   # Fast frontend/partition probe (no AIE binary) — enough to read the new
   # partition count and CpuBecause set. Iteration only, see the note below:
   python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_probe.py" <model>_patched.onnx \
       --product-profile "$VAI_COMPILER_OPTIONS_SCRIPTS/vai_profile.py" \
       --config <updated_vitisai_config.json> \
       --mode capability --cache-dir <model_stem> -o compile_probe.json

   # Full board-ready compile through ONNXRuntime + the VitisAI EP
   # (when validating the final result):
   python3 "$VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS/compile.py" <model>_patched.onnx \
       --vitisai-config <updated_vitisai_config.json>
   ```
   The fast `capability` probe reaches the same frontend/partition stage that
   emits the operation statistics and `CpuBecause` set, so it is the cheap way to
   check whether a partition boundary was removed.

   > **The probe stops at `partition-mlir` — it may not conclude the analysis.**
   > `--mode capability` runs the same VAIP compile as `compile.py` and stops
   > after partitioning, so it builds no AIE binary. `vaiml-lite-cli` drives the
   > compiler directly and skips VAIP. Both are fast-iteration tools, not the
   > end-to-end flow a user runs. **Always close the loop with a full
   > `compile.py` run** and report that compile's partition count as the
   > result. Never declare a single-partition / board-ready verdict from a
   > probe, and if the probe and the VAIP compile disagree, the VAIP compile
   > is the answer.
2. Re-run Phase 1 on the fresh artifacts. Report the **partition-count delta**
   (e.g. `3 → 1`) and the new AIE/CPU split, and whether each previously-broken
   `CpuBecause` boundary is gone.
3. **Loop.** If more than one partition remains, take the next-largest gap entry
   and repeat Phases 2–4. Stop when the model reaches **1 partition / 100% AIE**,
   when no untried proposable flag or Quark change remains, or when the residual
   break is outside the flag/quant surface — and say which of these ended the loop.

## Phase 5 — Record the metrics (mandatory, after every compile)

**Always run `mixed_precision_metrics.py`.** It is the single implementation of
the mixed-precision metric definitions — the dtype weighting, the `quant_score`
figure of merit and the rule for which directory counts as a variant. Reporting
numbers you derived by hand instead of running it produces figures the
regression database will disagree with.

The script is a shared helper of this workflow; address it through
`VAI_MIXED_PRECISION_SCRIPTS`, the `scripts` folder of the
`vai-quantization-guide` skill.

### 5a. Per variant, after each compile

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" variant \
    --dir <variant_dir> \
    --accuracy <variant_dir>/accuracy.json \
    --model <variant_dir>/<model>.onnx
```

Writes `<variant_dir>/metrics.json`: the accuracy table keyed by ONNX graph
output, plus every compile statistic parsed out of that variant's
`compile.log` and `partition.json` (partition count, matched kernels and
templated graphs, in-core chains, pseudo-ops, their dtype-weighted totals, and
the ONNX node counts), plus the data-type islands read out of each partition's
`model.post.fsp.stitched.mlir`.

- `--accuracy` takes any JSON holding a per-output table with `psnr_db` and
  `pass_rate` — the output of `compare_accuracy.py`. Omit it to keep the
  accuracy already recorded, which is what you want when re-recording after a
  re-compilation.
- `--compile-log` / `--partition-json` default to `<variant_dir>/compile.log`
  and the `partition.json` in its cache. Pass them when the compile wrote
  elsewhere.
- `--stitched-mlir` defaults to every `vaiml_par_<n>/model.post.fsp.stitched.mlir`
  in the compile cache. Pass it only to score one partition of a compile.
- Re-run it after **every** re-compilation in Phase 4, so `metrics.json` always
  describes the compile you just reported.
- `metrics.json` also records, under `compile.offload`, the partition breaks
  and `CpuBecause` counts. The guide's FP32-island offload gate compares
  them with the all-VINT8 baseline using
  `mixed_precision_metrics.py compare --candidate <dir> --baseline <dir>`
  (exit 0 pass, 1 regression, 2 unknown).

#### Accuracy and performance objectives

The figure of merit is the product of two objectives, recorded separately so
they can be read (and plotted) on their own:

```
quant_score     = accuracy_factor * perf_factor
accuracy_factor = scaled_psnr * pass_rate          (accuracy objective)
perf_factor     = icc_ratio / num_npu_partitions   (post-compilation performance objective)
```

`perf_factor` needs only the compile, so `metrics.json` carries it under
`compile.performance` right after this step, before any accuracy is known.
Report it alongside the partition count.

When the variant's CPU accuracy for the run's selected metric is known, record
it too — it is the accuracy axis of `vai-accperf-pareto`:
`--accuracy-metric <metric> --cpu-accuracy-result <accuracy_cpu.json>` (the
`--accuracy-json` output of the quantization run that produced the variant, or
of `mixed_precision_quantize.py --evaluate-only` on the existing model; a plain
`--evaluate` run re-quantizes it first), or
`--cpu-accuracy <metric>=<value>` for an external eval pipeline. Values are
merged into the recorded ones, so this can be a separate call. Board results
recorded against an earlier compile, and named CPU values recorded against an
earlier model (`--model`), are dropped with a warning when this step records a
different one.

#### Data-type islands

`metrics.json` carries, under `compile.islands`, the precision structure of the
compiled graph. An **island** is a maximal region of the partition that runs at
one precision; the Quantize, Dequantize and cast subgraphs that move between
precisions are its **boundaries** and belong to no island. The report gives,
per partition, each island's dtype and how many kernels, templated graphs and
pseudo-ops it holds, the list of boundary nodes with the transition they make,
and the whole thing again as a node/edge graph for later analysis.

Report `num_islands_total` and the `num_islands` breakdown per precision
alongside the partition count.
They are what distinguishes a model quantized into one clean int8 region from
one divided into many, which the summarized `num_q_kernels` / `num_dq_kernels`
of `compile.log` cannot show because their information is summarized. Fewer islands at equal accuracy is the better result.

### 5b. Once, over the whole exploration

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" aggregate \
    --workdir <exploration_root>
```

Writes `<exploration_root>/mixed_precision_variant_metrics.json`: every
candidate of every variant with its raw dimensions, the scoring definition
verbatim, the per-variant winners and the best variant overall. Print the
`quant_score` table it returns as part of your report.

Give every variant its own directory. When a variant explored several
candidates, put the one you selected in a `final/` subdirectory of it — the
nomination breaks ties, while a better-scoring exploration candidate still
wins on merit. An exploration candidate is only scored if it owns its
`compile.log`; without one it is a probe, and the parent's compile is not its
own.

## Output

Produce a **Partition Analysis report**:
- the operation-statistics table (matched kernels / templated graphs with dtypes
  and counts);
- the **partition count** and **AIE/CPU %** split, with the success verdict
  (1 partition / 100% AIE, or not);
- when > 1 partition: the ranked CpuBecause gap (op, node count, verbatim
  message, route) and, per entry, the proposed remediation (frontend flag with
  its catalog path + rationale, or Quark-config change), each cited to the
  compiler message it addresses;
- the **re-compilation** you ran (or propose to run) to evaluate the change, and
  the resulting partition-count delta once available;
- the metrics files Phase 5 wrote — one `metrics.json` per variant and the
  `mixed_precision_variant_metrics.json` of the exploration — with the
  `quant_score` table, its `accuracy_factor` and `perf_factor` columns, and the
  best variant it selected. To compare the candidates on separate accuracy and
  performance axes, the orchestrator follows up with `vai-accperf-pareto`.

Cite every proposal to a source the user can open (the compiler `Message`, the
flag's catalog path via `FlagSpec.path`, the doc anchor for a `vaiml_config`
field). A proposal without a citation and a reason is incomplete.
