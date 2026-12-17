---
name: vai-special-structures
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-quantization-guide, vai-fe-args,
  vai-partition-analysis
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: 'Implements a pre-compilation filter to decide which ONNX nodes should
  stay unquantized in order to be able to be matched by the VAIML frontend. The primary
  focus is VINT8 + float mixed-precision models on the AMD NPU. The skill knows which
  multi-node ONNX structures the VAIML frontend recomposes or fuses into one op (including:
  decomposed LayerNorm/RMSNorm, GELU in its erf/tanh forms, SiLU, HardSwish, Mish,
  MatMul + bias Add, SpaceToDepth), which ops it decomposes, and which ops have no
  INT8 kernel at all. It then reports structures that an exclusion plan or a quantized
  model splits with a Q/DQ, so they are kept in one precision through the Quark config.
  Essentially the skill identifies which such ONNX nodes/ops must be excluded from
  quantization and ensures they remain in the appropriate precision. Use when filtering
  ONNX structures that the VAIML frontend must fuse.'
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Special Structures Sub-Skill — keep fused structures in one precision

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Overview of the skill

The skill implements a pre-compilation filter to decide which ONNX nodes should stay
unquantized in order to be able to be matched by the VAIML frontend.

For a single op the answer is in the operator table (does an INT8 kernel exist?).
The hard cases are **structures**: the frontend turns several ONNX nodes into one
op or one kernel, and a Q/DQ pair placed *inside* the structure prevents that from
happening. The nodes are then matched one by one — at best with more kernels and
more rounding, at worst on the CPU. Nothing in the accuracy metric shows this;
it only shows in the compile.

This skill is mostly knowledge (the rules and catalogs below). One script,
`scripts/special_structures.py`, does the mechanical part: find the structures in
a model, and check an exclusion plan or a quantized model against them.

**It changes nothing.** Every fix is a Quark configuration change made by the
orchestrator (`exclude.node_names`), never ONNX graph surgery — see the
Model Modification Policy of `vai-quantization-guide`.

## Parse Arguments

```
--model <float_onnx_model> [--config <quark_config.json>] [--fp-nodes <name> ...]
        [--fp-op-types <op,...>] [--quantized <quantized.onnx>] [--mlir <compile_dir> ...]
        [--node <name> ...]
```

| Argument | Meaning |
|---|---|
| `--model` | The **float** model (FP32 source, before quantization). Required. |
| `--config` | Quark JSON config of the plan under consideration; its `exclude.node_names` (exact names and `^…` regexes) and the targets of its BF16/FP16-only `specific_layer_config` entries are the float nodes, as `mixed_precision_quantize.py` keeps them in fp32 by default. |
| `--fp-nodes` | More float node names, as passed to `mixed_precision_quantize.py --fp-nodes`. |
| `--fp-op-types` | Comma-separated op types kept float, as passed to `mixed_precision_quantize.py --fp-op-types`. |
| `--quantized` | A model quantized from `--model`: report structures with a Q/DQ between two of their own nodes. |
| `--mlir` | Compile directories of `--model` (the BF16 baseline compile is ideal; a `partition-mlir` compile is enough), or the MLIR files themselves. Adds the kernels the compiler really fused. A path that does not exist, or a directory with no compile MLIR in it, is an error. |
| `--node` | The node(s) the orchestrator asks about. Not a script option: answer with the [decision procedure](#decision-procedure). |

## The rules

**R1 — A recomposition sees only an unbroken float chain.** The stage-2 and
stage-4 matchers follow producer → consumer links op by op. A `Q → DQ` pair
between two nodes of the structure means the next node's producer is a
`DequantizeLinear`, and the match fails. Exceptions that look through one
requantization pair: the `HardSigmoid` recompositions, SpaceToDepth (per-tensor
Q/DQ only), and the INT8 SiLU pattern (`silu_i8_qdq`, one Q/DQ between `Sigmoid`
and `Mul`).

**R2 — An INT8 kernel is `DQ` on every operand → op → `Q`.** Including
parameters: the INT8 `LayerNorm2PassAdf` needs a DQ on the input, the scale *and*
the bias. One operand dequantized and another float matches nothing (a MatMul
with a float Softmax input and a DQ'd V; an `Add` with a float
constant between a DQ and a Q).

**R3 — A float op between a DQ and a Q stays FP32.** FP conversion skips it,
so it must match an INT8 kernel of the `DQ → op → Q` form. For a unary
compound op recomposed into one op this works: `DQ → Gelu → Q` is
`GeluLUTQi8`/`GeluTemplated`, `DQ → HardSwish → Q` is `Hardswish`, `DQ → Softmax → Q`
is `SoftmaxAdf`. For an op with **float parameters** it does not: a float
`LayerNormalization` or the internal `RMSLayerNormalization`, or a float
`Add`/`Mul` with a constant, between a DQ and a Q runs on the CPU and cuts the partition (measured
on VE2 for RT-DETR's LayerNorm). Keep one side of such a structure
float as well. Excluding the op alone does not do that: Quark still quantizes
its input when the producer is INT8 and its output when the consumer is, so an
excluded op between INT8 neighbours ends up as the same `DQ → op → Q`. The
float side must reach the next computing op, through the data-movement ops in
between.

**R4 — A fully INT8 decomposed structure is matched op by op.** Quark puts a Q/DQ
on every internal edge, so R1 rules out the recomposition. The pieces are usually
supported one by one, at the cost of more kernels and more rounding; for a norm
the mean and variance are then computed in INT8, which is rarely accurate. Fused
INT8 forms exist only for SiLU (`silu_i8`), the erf GELU
(`gelu_recomposition_erf_version_qdq_i8`, every internal op and constant
quantized) and `MatMul` + bias `Add` (Quark fuses a 2-D one to `Gemm` itself; a
3-D one keeps a Q/DQ between them).

**R5 — Some ops have no INT8 kernel.** Quantizing them leaves `DQ → op → Q`,
which stays FP32 (R3) and goes to the CPU
([Catalog B](#catalog-b-ops-with-no-int8-kernel)). The same holds for a `Div` by
a constant: the frontend folds the dequantized divisor into a float reciprocal,
so the `Mul` it becomes has a float operand (R2).

**R6 — Quark places Q/DQ on tensors, not nodes.** A tensor read by an INT8 node
and by a float node gets one shared Q/DQ. `mixed_precision_quantize.py` resolves
that by pulling the float reader back into INT8 (it prints *"N excluded node(s)
share an input tensor with a quantized node and are quantized instead"*). If that
reader is the first node of a structure — a pre-norm LayerNorm reads the residual
stream that the residual `Add` also reads — the structure is split again. Exclude
the other readers of that tensor too, and re-check the final exclusion list.
The plan check (`--config` / `--fp-nodes`) runs the same resolution first, so it
lists those nodes as `pulled_back` and reports the split they cause.

**R7 — Every float island needs a QuantizeLinear kernel on its way out.** The
`Q` after a kept-float structure is a `bf16 → i8` conversion. It is matched as an
NPU kernel by default (`match-power-of-two-quant-kernel`,
`match-non-power-of-two-quant-kernel` both on), so no extra flag is needed.

## Decision procedure

For each node `N` the orchestrator asks about:

1. **Does `N` belong to a structure?** Run the script on the float model (with
   `--mlir` on the BF16 baseline compile when one exists — that is the compiler's
   own list of fused kernels) and look for `N` in `structures[].nodes`.
2. **If it does**, quantizing `N` alone splits the structure. Answer *yes, it gets
   worse*: per [Catalog A](#catalog-a-structures-the-frontend-fuses) the fusion is
   lost, and parts may fall back to the CPU (R2, R3). Recommend deciding the
   structure **as a unit**: all float (the default recommendation), or all INT8 only
   where Catalog A lists a fused INT8 form.
3. **If the structure stays float** but its neighbours are INT8, apply R3: for a
   norm (`float_sandwich` finding), also keep its producer (or every consumer)
   float.
4. **If `N` is a single op**, look it up in [Catalog B](#catalog-b-ops-with-no-int8-kernel)
   and [Catalog C](#catalog-c-ops-the-frontend-decomposes). Then check R2: every
   operand that is not an initializer must be quantized too, and constants are
   quantized by Quark only if the node is.
5. **Verify after quantizing**: `--quantized` must report no `broken` structure;
   then compile and let `vai-partition-analysis` confirm there is no `CpuBecause`
   on those nodes.

Report the answer as *supported / degraded (per-op) / unsupported (CPU)*, with
the rule and the evidence (structure kind and nodes, operator-table data types,
or a `CpuBecause` line).

## Catalog A: structures the frontend fuses

| Structure | ONNX form | Becomes (where) | Fully INT8 | Partly INT8 | Recommendation |
|---|---|---|---|---|---|
| LayerNorm (`layernorm`) | `ReduceMean(X)`, `Sub`, `Pow(·,2)` or `Mul(D,D)`, `ReduceMean`, `Add eps`, `Sqrt`, `Div` (or `Reciprocal`/`1/·` + `Mul`), then a constant `Mul` (scale) and `Add` (bias) | `LayerNormalization` (stage 2 + 3) → `LayerNorm*Adf` | per-op, poor accuracy (R4) | split; float part between DQ and Q → CPU (R3) | All float **and** one float side |
| RMSNorm (`rmsnorm`) | `Pow(X,2)`, `ReduceMean`, `Add eps`, `Sqrt` + `Div` (or `1/·` + `Mul`, or `Pow(·,-0.5)`), `Mul(X, ·)`, scale `Mul` | Internal `RMSLayerNormalization` → `RmsNorm*Adf`; standard ONNX `RMSNormalization` is unsupported | per-op | as LayerNorm | as LayerNorm |
| GELU, erf (`gelu_erf`) | `Div(x,√2)`, `Erf`, `Add 1`, `Mul x`, `Mul 0.5` (any order) | `Gelu` (stage 2); `DQ→Gelu→Q` is an INT8 kernel | fused (`…_erf_version_qdq_i8`) | split | All float (INT8 at the boundary still works, R3) |
| GELU, tanh (`gelu_tanh`) | `Pow(x,3)`, `Mul 0.044715`, `Add x`, `Mul √(2/π)`, `Tanh`, `Add 1`, `Mul x`, `Mul 0.5` | `Gelu(approximate=tanh)` (stage 2) | per-op | split | All float |
| SiLU (`silu`) | `x * Sigmoid(x)` | `SiLU*` kernel (stage 7) | fused (`silu_i8`) | split: no SiLU kernel, and the float half sits next to a DQ (R3) | One unit: all INT8 or all float |
| HardSwish (`hardswish`) | `x * HardSigmoid(x)`, `x * Clip(x+3,0,6)/6` | `HardSwish` (stage 2) → `Hardswish*` | per-op | split | All float (`DQ→HardSwish→Q` is INT8) |
| Mish (`mish`) | `x * Tanh(Softplus(x))` | `Mish` (stage 2) | per-op (`Softplus` has no INT8 kernel → CPU) | split | All float |
| MatMul + bias (`matmul_bias`) | `MatMul(x, W)` with the bias `Add` as its only user | `Gemm` (stage 4, `enable-matmul-add-transform-to-gemm`, default on) | fused when Quark makes the `Gemm` (2-D); a 3-D `MatMul` keeps a Q/DQ before the `Add` | a Q between them blocks the `Gemm` | Same precision for both |
| LayerNorm + residual `Add` | `Add(a,b) → LayerNormalization` | `AddLayerNormAdf` (bf16 only) | n/a | loses the fusion | Float, if that fusion matters |
| Conv / elementwise + activation | `Conv`/`Add`/… → `Relu`/`LeakyRelu`/`Clip` | activation folded into the kernel (stage 7) | fused when output and input shifts match | separate kernels | Same precision, no Q/DQ between |
| SpaceToDepth | 4 × `Slice` (step 2) + `Concat`, or `SpaceToDepth` | strided Conv (stage 4) | supported (per-tensor Q/DQ only) | supported | Keep the `Slice` + `Concat` form: `SpaceToDepth + Gather` becomes a separate, ~5x slower kernel chain (`ort_disabled_optimizers` blocks ORT's rewrite). The YOLOX Focus Slices + `Concat` are kept float by default (`skip_space_to_depth_concat`), and stay INT8 in a full VINT8 model, where the script sets `DedicatedQDQPair: false` |
| DepthToSpace | `Reshape`-`Transpose`-`Reshape` | `DepthToSpace` (stage 2) | data movement | — | Nothing special |

The RMSNorm row describes recomposition of an arithmetic subgraph into the
compiler's internal `RMSLayerNormalization` op. It does not establish support
for standard ONNX `RMSNormalization`, introduced in opset 23. Changing precision
does not give that standard operator NPU support.

The script finds the rows with a kind in parentheses. The last five need no
script: the frontend tolerates Q/DQ there, or another skill owns them.

**Only the listed forms are recomposed, but smaller fusions remain.** A model
exported by another framework can compute the same function differently. A model
may compute `x³` as `Mul(x, Mul(x, x))` instead of `Pow(x, 3)`, and
its LayerNorm as `E[x²] − E[x]²` with `ReduceSum`, `Max` and `Expand`. Neither
becomes a `Gelu` or `LayerNorm` kernel, yet the float compile still fuses pieces
of them: `ReduceSum` + `Mul(1/N)` → `ReduceMeanTemplated`, `Sqrt` + `Reciprocal`
→ `RsqrtBf163D`, and the GELU `Mul` + `Add` pairs. `--mlir` on the float compile
lists these as `compiled:<kernel>` structures, so the check protects them too.

## Catalog B: ops with no INT8 kernel

Table of operators that are supported on the NPU, but `data_types` has no `i8`.
Quantizing them (a DQ in, a Q out) leaves them on the CPU.

| Op | Data types | Note |
|---|---|---|
| `ArgMax` | bf16, fp16 | -- |
| `Atan` | bf16, fp16 | -- |
| `GatherElements` | bf16 | -- |
| `GridSample` | bf16, fp16 | TGs `GridSampleAdf`, `GridSampleAdfCLast` support bf16 and fp16. TG `GridSampleMultiIterAdf` is bf16 only and is enabled by the flag: `match-gridsample-multiiter-adf=1` |
| `GroupNormalization` | bf16 | -- |
| `IsNaN` | bf16, fp16 | decomposed to `Equal`/`Not` |
| `LSTM` | bf16 | -- |
| `PRelu`, `Selu`, `ThresholdedRelu` | bf16, fp16 | compound patterns |
| `RotaryEmbedding` | bf16 | -- |
| `Softplus` | bf16, fp16 | -- |
| `TopK` | bf16, fp16 | -- |

The ops that are not on the NPU at all (blank in the table, e.g., `Cast` by default,
`NonZero`, `NonMaxSuppression`) are not affected by quantization either way. A
`Where` on a constant mask is folded away, so quantizing it is harmless.

## Catalog C: ops the frontend decomposes

Quantizing a decomposed op puts the Q/DQ only at the boundary of its
decomposition; the inner ops are float next to a DQ or a Q (R3). Keep these float
unless the table lists an `i8` type for every op they become.

| Op | Becomes | Stage | Quantize? |
|---|---|---|---|
| `Cos`, `Tan`, `Sinh`, `Cosh`, `Asinh`, `Acosh`, `Atanh` | `Sin`/`Exp`/`Log`/`Sqrt`/… arithmetic | 5 (float only) | No |
| `LogSoftmax` | `Log(Softmax)` | 1 | No |
| `Div` by a constant | `Mul` by the reciprocal, folded to a float constant | 7 | No (R2); a `Div` of two activations is fine |
| `IsNaN`, `Trilu`, `PRelu`, `Selu`, `ThresholdedRelu` | comparisons + `Where` | 5 / 7 | No (R5) |
| `Einsum` | `MatMul`, `Mul`, `ReduceSum`, `Transpose`, `Reshape` | 1 | Only like a MatMul (R2) |
| `CumSum` (static shape, constant axis) | `MatMul` by a triangular matrix of ones, with a `Transpose` before and after it for a non-innermost axis. Q/DQ-aware: `DQ → CumSum → Q` becomes an INT8 `MatMul` (matched as `Conv2d`) with a quantized triangle and a Q/DQ around each `Transpose` | 5 | Yes. Some targets also match a quantized `CumSum` directly as an INT8 templated graph (`QDQ_Cumsum*`). A `CumSum` with a non-constant axis or a dynamic shape is not decomposed and runs on the CPU in any precision |
| `Gather` (constant indices), `Split`, `GlobalMaxPool` | `Reshape`/`Transpose`, `Slice`(+`Concat`), `ReduceMax` | 3 / 5 / 7 | Yes (data movement / reduction) |

## Running the check

```bash
# 1. Structures in the float model (add --mlir on the BF16 baseline compile when you have one)
python3 scripts/special_structures.py --model model_fp32.onnx [--mlir <compile_dir>]

# 2. A plan: which structures does this exclusion list split?
python3 scripts/special_structures.py --model model_fp32.onnx --config quark_config.json

# 3. A result: which structures got a Q/DQ inside?
python3 scripts/special_structures.py --model model_fp32.onnx --quantized model_quant.onnx
```

Add `--format json` for a machine-readable result:

| Key | Meaning | Action |
|---|---|---|
| `structures` | `kind`, `nodes`, `fused_as`, `recomposed_by`, `fully_int8` (`fused` / `per-op` / `check`) | context |
| `pulled_back` | excluded nodes the quantizer will put back into INT8 (R6) | exclude the other readers of their input tensor |
| `bias_pulled_back` | excluded bias Adds that go back into INT8 because their MatMul was pulled back | as for the MatMul in `pulled_back` |
| `pushed_float` | INT8 members of a `matmul_bias` pair whose partner is excluded; the quantizer excludes them too (an INT8 MatMul with a float bias Add aborts the VE2 post-DSE passes) | none, or quantize both if the INT8 `Gemm` is wanted |
| `split` | members excluded and members still INT8; `suggest_exclude` lists the latter | add `suggest_exclude` to `exclude.node_names` (or drop the excluded ones if a fused INT8 form is wanted) |
| `float_sandwich` | a fully float norm whose producer and consumers are INT8 | also exclude `quantized_producers` (or all `quantized_consumers`) |
| `single_ops` | Catalog B ops and `Div` by a constant that the plan quantizes (`problem: quantized`) or excludes between INT8 neighbours (`problem: float_sandwich`) | exclude the node and one float side up to the next computing op (R3) |
| `broken` | `qdq_between`: member pairs with a Q/DQ between them in the quantized model. A fully INT8 SiLU or erf GELU (every input dequantized, a Q/DQ on every internal edge) is their fused INT8 form and is not reported | fix the plan and requantize |
| `stays_fp32` | single ops left as `DQ → op → Q` in the quantized model with no INT8 kernel | as for `single_ops`, then requantize |

`--mlir` kinds are named `compiled:<kernel>`. They come from the fused locations
of each kernel in `vaiml_partition_fe.flexml/model.chained_kernel.tosa.mlir`
(whole model, before partitioning, so kernels that later fell back to the CPU
still count), else `vaiml_par_*/model.post.fsp.stitched.mlir` or
`vaiml_par_*/model.chained_kernel.tosa.mlir`. They cover fusions this document
does not know about; their `fully_int8` is `check`. Running `--mlir` on the
compile of the quantized model and taking the diff against the float one shows which
fusions were actually lost.

## Turning findings into a Quark config

Hand the orchestrator the node names to add to `exclude.node_names` (or to
remove from it), with the rule behind each. The orchestrator requantizes with
`mixed_precision_quantize.py` — this skill never quantizes. Afterwards run check
3 on the new model, because R6 can still have moved a node.

## Confidence and limits

- Stages, rules and Catalog A come from the compiler sources (not distributed).
  The operator catalogs come from the operator table.
- A match by the script is a strong hint, not a guarantee: kernel YAML constraints
  (shapes, shift ranges) can still reject the fused op. `--mlir` and
  `vai-partition-analysis` are the ground truth.

## How to extend this skill

To add a structure: add a row to Catalog A, and — if it should be found without a
compile — a matcher in `find_structures` of `scripts/special_structures.py` that
follows the compiler's own matcher exactly (a form the compiler does not
recompose must not be reported).
