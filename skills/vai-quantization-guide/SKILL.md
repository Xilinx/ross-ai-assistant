---
name: vai-quantization-guide
license: MIT
compatibility: Requires VitisAI 6.4+; requires skills vai-dequantize-model, vai-fe-args,
  vai-ffn-quantization, vai-mha-quant-pattern, vai-mx6-quant, vai-partition-analysis,
  vai-accperf-pareto, vai-quark-op-registration, vai-special-structures, vai-compiler-options-template,
  vai-compiler-options
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: "Master orchestrator for mixed-precision ONNX model quantization targeting\
  \ AMD NPU (Strix / AMD Versal\u2122 AI Edge Series Gen 2). Guides users through\
  \ quantization strategy selection, accuracy validation, compiler flag configuration,\
  \ and board execution. Supports full bf16, full vint8 (`--mode vint8` for a plain\
  \ INT8-only run), hybrid VINT8+FP32 configurations (the float islands stay FP32\
  \ and are converted by the compiler), block floating-point via the vai-mx6-quant\
  \ (opt-in: only on an explicit MX6 request) and vai-mha-quant-pattern sub-skills,\
  \ and edge quantization in runtime. Further specialized methods are provided as\
  \ optional plugin skills discovered at runtime. Use when planning and executing\
  \ mixed-precision ONNX quantization for an AMD NPU."
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Mixed-Precision Quantization Orchestrator

## Scope

This skill helps you **quantize ONNX models** for deployment on AMD NPU
hardware — Strix (STX) or the **AMD Versal™ AI Edge Series Gen 2**, referred to
below by its short form **VE2**. It covers the full journey from an unquantized
FP32 model to a hardware-optimized mixed-precision model. Specifically, it:

- Analyzes an input model (quantized or not)
- Selects a quantization strategy (VINT8, BF16, or a mix; never INT16/A16W8 — see
  [Supported Precisions Only](#supported-precisions-only-never-propose-int16--a16w8-mandatory))
- Applies quantization via the AMD Quark tool
- Validates accuracy against a reference
- Determines the correct compiler flags
- Compiles and optionally executes on NPU hardware
- Iterates until accuracy and performance targets are met

**What this skill does NOT do**: It does not train models, alter model
architecture (layer count, shapes), or generate training data. It operates
solely on the quantization and precision-mapping of an existing ONNX model.

---

## Model Modification Policy (Mandatory)

> **A model is quantized ONLY through Quark configurations.** This is the
> governing rule of this skill. When something needs to change about how a model
> is quantized — accuracy, precision mapping, unsupported ops, dtype mismatches,
> partitioning problems — the response is to **write or adjust a Quark JSON
> configuration and (re)quantize**, never to hand-edit the ONNX graph.

**NEVER perform ad hoc ONNX graph surgery** to work around a problem. This
includes (but is not limited to) inserting/removing/rewiring nodes, editing
initializers, rewriting `value_info`, or patching tensor dtypes/shapes directly
on the model. If a problem *seems* like it would benefit from ad hoc rewriting
of the model, that is a signal to express the fix as a Quark configuration
instead (e.g., `--mode requantize` with a new config), not to edit the graph.

There are exactly **four** permitted exceptions where direct modification of the
ONNX model is allowed:

1. **The `vai-quark-op-registration` skill — and only for the specific edits it supports.**
   Namely: retagging `com.microsoft` Q/DQ to the default ONNX domain, adding
   `shape`/`data_type` attributes to custom ops (`ExtendedQuantizeLinear`,
   `ExtendedDequantizeLinear`, BFP QDQ), and fixing zero-point `bf16`/`fp16`
   dtypes. No other edits may be made under this exception. Dispatch it to
   `vai-mixed-precision-worker` as `/vai-quark-op-registration` (see
   [Sub-skill Dispatch](#sub-skill-dispatch-mandatory)); do not reimplement its
   edits by hand.
   This exception is not merely permitted but **mandatory and automatic**: stage
   it on every quantized model as [Phase 4](#phase-4-model-patching-automatic-always-staged)
   without being asked, and use its output everywhere downstream.

2. **ViT models — the MHA-MX9 quantization pipeline.** ViT-style encoders
   require graph surgery *by construction* (fused-QKV split, BFP wrapper
   insertion on MHA blocks, attention-path QDQ stripping, and bf16 residual
   `Cast` conversion). This is the **only** quantization pathway permitted to
   modify the graph directly, and only through the dedicated ViT/MHA-MX9
   scripts — never as improvised one-off edits. If graph surgery appears
   necessary and the model is **not** a ViT going through this pipeline
   (apart from exception 3's SiLU gate edit and exception 4's UINT8 input
   preparation), do **not** do it: write a Quark configuration instead.

3. **MX6 — the SiLU gate BFP (`remove_qdq_inside_conv_silu`).** On an MX6
   model, `mixed_precision_quantize.py` removes the `BFPQuantizeDequantize` node on the `Sigmoid → Mul` edge of every SiLU
   `Mul(x, Sigmoid(x))` whose `x` is a Conv output (directly or through its
   output BFP), right after Quark, and reports how many it removed. SiLUs with
   no Conv behind them are not touched.
   `Conv2dMx6` computes Conv + SiLU in bf16 inside one kernel, so that node
   models rounding the hardware never does (the CPU accuracy is pessimistic)
   and hides the shape the kernel matcher binds to. The Conv-output BFP stays;
   Q/DQ pairs are never touched. Quark 0.13 cannot express this: excluding the
   Sigmoid + Mul also drops the Mul-output BFP. It runs only when the config
   sets `"remove_qdq_inside_conv_silu": true`, which `gen_quark_config_mx6.py`
   does by default in `mx6` mode only (see the `vai-mx6-quant` skill); in
   `mx6-vint8` the spec check would reject the bare edge. No other edit is
   allowed under this exception.

4. **UINT8 input preparation in `vai-mx6-quant`.** On VE2 the existing MX6
   delegation may change a model copy to a raw `uint8` NHWC image input. It
   reads the user's preprocessing to decide whether the change also needs a
   normalization fold. Fold weights only for a stem that meets the direct
   `Conv2dRgbMx6` geometry. For a normalized reader and a stride-1 first Conv,
   keep the original model and reader. An unscaled reader may use a UINT8
   layout adapter without folding any weights. Actual kernel selection is
   verified at compile time. Only the MX6 skill's documented preparation may
   perform this rewrite. The guide passes reader context to the worker and
   leaves the model unchanged itself.

In every other situation, changing the model means changing the Quark config and
requantizing — full stop.

---

## Sub-skill Dispatch (Mandatory)

This skill is the orchestrator. It **never invokes a sub-skill directly**. Every
sub-skill call goes through the **`vai-mixed-precision-worker`** agent, which is
the only allowed caller of the sub-skills below and may itself only be called
from this skill:

| Sub-skill | Used for |
|-----------|----------|
| `vai-dequantize-model` | Stripping existing quantization (`--mode requantize`) |
| `vai-quark-op-registration` | Phase 4 model patching for VAIP |
| `vai-fe-args` | Phase 5 compiler flag determination |
| `vai-partition-analysis` | Step 6.2 partition inspection |
| `vai-accperf-pareto` | Step 6.4 accuracy-performance Pareto analysis |
| `vai-ffn-quantization` | FFN detection (`--list-only`) and FFN quantization |
| `vai-mha-quant-pattern` | MX6/MX9 block-float MHA detection (`--list-only`) and quantization (VE2 only) |
| `vai-mx6-quant` | MX6 block-float quantization of conv-heavy models (VE2 only) — dispatched **only on an explicit MX6 request**, see [MX6 Is Opt-In](#mx6-is-opt-in-mandatory) |
| `vai-special-structures` | Structures the compiler fuses (decomposed LayerNorm/RMSNorm, GELU, SiLU, HardSwish, MatMul + bias, ...) that an exclusion plan must not split |

Wherever this guide shows a `/vai-<sub-skill> …` command for one of the nine
sub-skills above, it is the `Command` of a worker assignment, never something
to run in place. Dispatch it in the worker's assignment format:

```
Assignment:
  Sub-skill: vai-fe-args
  Command:   /vai-fe-args --model <quantized_model_patched.onnx> --device <device-id>
  Model:     <quantized_model_patched.onnx>
  Workspace: <working directory>
  Device:    <user's exact device string>
  Expected outputs: vitisai_config.json, flag rationale
```

Include `Tolerances: atol=…, rtol=…, pass_rate=…%` whenever the sub-task
validates accuracy, and always forward the user's exact `--device`. The worker
answers in its structured report format (`Status: SUCCESS | FAILURE |
NEEDS_GUIDANCE`); act on `NEEDS_GUIDANCE` before proceeding.

**Plugins are dispatched the same way.** Once a plugin has been resolved,
validated, and (if it requires it) consented to by this skill — steps 1–4 of the
[Plugin-Calling Facility](#plugin-calling-facility-discovery--validation--delegation) —
its execution is a worker assignment too, with `/vai-plugin <name>` as the
`Command`:

```
Assignment:
  Sub-skill: <plugin-name>                         # discovered under skills/experimental-methods/
  Command:   /vai-plugin <plugin-name> --model <path.onnx> --device <device-id> [plugin-specific args...]
  Model:     <path.onnx>
  Workspace: <working directory>
  Device:    <user's exact device string>
  Consent:   granted by user                       # only when the plugin declares a consent banner
  Expected outputs: quantized model, required compiler flags, accuracy report
```

**`/vai-quantization-guide …` is never a worker `Command`.** It is this skill's
own public entry point (see the user stories and the dry-run
[`next_command`](#caller-contract) for a guide re-entry). It is not in the
worker's Capabilities table, so dispatching it would only return
`NEEDS_GUIDANCE`.

---

## MX6 Is Opt-In (Mandatory)

`vai-mx6-quant` is reached through this guide like every other sub-skill, but it
is **never triggered by this guide's own evidence**. A conv-heavy model, a
collapsed VINT8 baseline, a performance goal, a VE2 target — none of these
route to MX6. The only trigger is the user: an explicit request to quantize
with MX6, or for an MX6-aware exploration. Without that request, stay on the
default VINT8 + FP32 path and its modes.

The reason is what MX6 is. MX6 is primarily a **MAC and storage format**, not a
data type the compiler supports generally: a subset of kernels and templated
graphs compute in or carry it — the Conv/Gemm family computes in MX6, while
elementwise and pooling kernels compute in BF16 with MX6 only at their ports —
and its accuracy holds on convolutional models but not on attention. Defaulting
it on would silently commit a model to that kernel subset and that numerics
profile, with no signal to the user that it happened. An unprompted
`vint8+fp32` result on a conv-heavy model is therefore the intended outcome,
not a missed optimization.

**What counts as an explicit request**: the user names MX6 (or an unambiguous
synonym such as "block float the convs" or "13-bit block floating point") for
this model, run or exploration. **What does not**: naming a VE2 device, asking
for "maximum performance" or "the best quantization", or the model being
conv-heavy. When it is unclear whether MX6 was requested, ask — never infer it.
If the provided model uses MX6-quantization nodes, treat it as an explicit request for MX6, unless the request is for dequantizing the model.

Without a request the guide still **reports**: the dry-run surveys the conv
counts and `device.mx6_supported`, records them in
`pattern_skills.vai-mx6-quant` together with `user_requested: false`, and a
report may *name* MX6 as an available opt-in in its `rationale`. Reporting is
information; routing needs the request.

`vai-mha-quant-pattern` is different and stays evidence-driven: it selects
specific MHA templated graphs (MX6- or MX9-internal behind BF16 ports) that the
compiler really provides. Choosing one of those TGs implies nothing about
general MX6 support, so it needs no MX6 request.

---

## Mixed-Precision Default: VINT8 + FP32 (Mandatory)

**For a mixed-precision model, quantize to VINT8 only. Everything that is not
quantized stays FP32.** Quark must only quantize the floating-point part to
BF16/FP16 if explicitly asked to.

The skill's job in mixed precision is to **select which nodes go to INT8**. The
remaining nodes are *excluded from quantization* (`exclude.node_names` in the
Quark config, or `--fp-nodes` / `--fp-op-types` on
`mixed_precision_quantize.py`) and are left exactly as they are, in FP32. The
VAIML compiler then converts those FP32 islands to bf16 (or fp16 on VE2) during
compilation via `enable_f32_to_bf16_conversion` /
`enable_f32_to_f16_conversion`. This is why the flags in
[Phase 5](#phase-5-compiler-flag-determination) are unchanged — the precision of
the float islands is a *compiler* decision, not a Quark one.

**Never assign `BFloat16Spec` / `Float16Spec` to the float part of a
mixed-precision Quark config.** Doing so makes Quark emit bf16/fp16 Q/DQ and
`Cast` nodes into the ONNX graph, which:

- adds cast nodes at every island boundary that the compiler then has to undo,
- creates dtype/partitioning complications in the mixed-precision flow.

This holds **whichever way round the config is written**. There are two ways to
give the float part a float spec, and both are forbidden:

| Config topology | `global_config` | `specific_layer_config` | Verdict |
|---|---|---|---|
| **Mandatory** | `XInt8Spec` | *(none)*, plus `exclude.node_names` for the float part | ✅ VINT8 + FP32, no casts |
| Float islands | `XInt8Spec` | `BFloat16Spec`/`Float16Spec` on the float part | ❌ rejected — demoted to exclusions |
| **Inverted** | `BFloat16Spec`/`Float16Spec` | `XInt8Spec` on the INT8 part | ❌ rejected — this is the one that bites |

The **inverted** topology is the dangerous one, because it looks like a full
BF16 design: a BF16/FP16 `global_config` with `XInt8Spec`
`specific_layer_config` islands is still a *mixed-precision* model, and with
`BF16QDQToCast` it wraps every non-INT8 node in a
`Cast(to=BFLOAT16) → Cast(to=FLOAT)` pair. It is what you naturally end up with
after a **top-down** search (start from a passing full-BF16 base, promote groups
to INT8 one at a time). That search direction is fine; the *resulting config*
is not. Re-express it before the final quantization run:

```bash
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" --input model_fp32.onnx \
    --config bf16_base_with_int8_islands.json --rewrite-config vint8_fp32.json
```

This keeps exactly the same set of INT8 nodes and moves everything else into
`exclude.node_names`, where it stays FP32 for the compiler to convert.
`mixed_precision_quantize.py` **rejects** the inverted config outright under the
default `--fp-precision fp32`, and fails the run if the quantized model comes
out carrying bf16/fp16 `Cast` nodes anyway.

**The only exceptions** — both requiring the user to ask for it explicitly:

1. **Full BF16 / full FP16 models** (`full_bf16.json`: a float *global* config,
   no INT8 at all — no `specific_layer_config`, no `exclude`). This is not
   mixed precision; it is a single-precision design and is unaffected by this
   rule.
2. Quantization with specialized quantization formats with other methods or
   plugins present different requirements. If these are handled by their own quantization scripts, there is nothing to be decided here.

If the user explicitly asks for BF16/FP16 quantization of selected layers in the
legacy flow, pass `--fp-precision bf16|fp16` to `mixed_precision_quantize.py`;
otherwise leave it at its `fp32` default.

---

## Supported Precisions Only: Never Propose INT16 / A16W8 (Mandatory)

**The only precisions this skill may use, propose, or deliver are the ones in
[Terminology: Quantization Formats](#terminology-quantization-formats):** VINT8,
BF16, FP16 (VE2 only), mixed VINT8 + FP32 islands, and the optional plugin
formats. Anything else is out of scope. In particular:

- **INT16 / UINT16 activations or weights (A16W8, A16W16, `Int16Spec`,
  `UInt16Spec`, the Quark `A16W8*` presets) are never to be used.** VE2 compiler
  and NPU support for them is unverified and no skill in this bundle covers
  them.
- **Not as a deliverable, not as an option in a user question, and not as an
  internal diagnostic** ("let me check whether A16W8 would pass"). A result that
  can never be offered must not be measured either — a "likely to pass" number
  steers the user toward an unsupported deployment. Do not mention INT16 as a
  remedy, a fallback, or a hint in any question, option description,
  recommendation, or report.
- The same applies to any other precision, bit-width, or Quark preset/spec
  outside the supported set, however convenient it looks for closing an accuracy
  gap.

**When VINT8 + FP32 islands cannot meet the accuracy gate**, the options put to
the user must come only from the supported levers:

1. more FP32 exclusions (within the FP32 budget, or beyond it if the user agrees),
2. [AdaRound](#adaround-fine-tuning-opt-in-final-stage-only) and more/better
   calibration data,
3. a full BF16 (or, on VE2, FP16) model,
4. ship the best result and **report the shortfall** against the gate, or stop.

Never fill a gap in this list with an unsupported precision. If every supported
lever is exhausted, say so and report the shortfall; the user decides.

---

## Island Boundaries: INT8 Outputs With FP32 Consumers

When a quantized tensor fans out to both quantized and excluded consumers,
Quark's `DedicatedQDQPair` option decides what the excluded branch reads.
This is a *Quark configuration* property, never something to patch into the
graph afterwards (see
[Model Modification Policy](#model-modification-policy-mandatory)):

| `DedicatedQDQPair` | What Quark emits for a tensor with several consumers |
| --- | --- |
| `true` (**the bundle default**, and the `VINT8` preset's value) | One Q/DQ pair **per quantized consumer**; an excluded consumer keeps reading the unrounded float tensor |
| `false` | One shared Q/DQ pair; `replace_input_of_all_nodes` rewires **every** branch, excluded ones included, to the INT8 value |

`scripts/quark_presets.py` puts `"DedicatedQDQPair": true` in
`NPU_OPTION_DEFAULTS`, so it holds for every config that goes through
`mixed_precision_quantize.py`, with or without the `VINT8` preset (Quark's own
default is `false`).

### Why `true`: the FP32 branch stays FP32

SiLU is `Mul(x, Sigmoid(x))`. Quantized, it is a two-op INT8 island that the
VAIML frontend fuses into a single `SiLU (i8) -> (i8)` kernel. With an FP32
detection head reading the `Mul` (yolo26m-seg `/model.{16,19,22}/cv2/act/Mul`,
yolov7 `/model.75/act/Mul`), `true` gives:

```
  DQ -> Sigmoid -> Q -> DQ -+
  DQ -----------------------+-> Mul -+-> Q -> DQ -> int8 tail
                                     +-> Conv (fp32 head)   <- reads the unrounded Mul
```

The frontend compiles that `Mul` as bf16 and keeps the `Sigmoid` INT8:
`SigmoidTemplated (i8)` -> `DQ (i8 -> bf16)` -> `MulBf16` -> `Q (bf16 -> i8)`.
The FP32 head gets the full-precision value the quantizer intended, and the
other SiLUs of the model stay fused. Measured on the original
`DedicatedQDQPair: true` models: yolo26m-seg 1 partition, 0 CPU ops, 84x
`SiLU (i8)` + 3 split SiLUs; yolov7 1 partition, 0 CPU ops, 85x `SiLUOpt (i8)`.

`false` keeps that `Mul` inside the fused SiLU, but the FP32 head then reads the
INT8-rounded value at a scale chosen for the INT8 consumers. Use it only when
the split SiLUs cost more latency than the head's accuracy is worth. Do
**not** exclude the `Mul` or move the SiLU to BF16 instead: `Sigmoid` and `Mul`
are proper vint8 ops and belong in the island.

### The boundary is a tensor, not a node

**One DequantizeLinear may not feed both a quantized and an excluded
consumer.** Quark emits such a shared DQ with `false`, and also with `true` when
the tensor has exactly one quantized consumer (the dedicated path only kicks
in for two or more). FPConversion then has to preserve that DQ in f32 for the
INT8 consumers, and the excluded consumers are left needing an
f32 -> bf16 cast that has no AIE kernel:

```
ERROR: ... CpuBecause: YAML constraints failed [MLLIB]:
  'CastIntToFloat': 'config.dtype_in' is set to 'float'
```

One CPU op is enough to split the model into two partitions and fail a
full-offload target.

`build_qconfig_from_json` resolves this when it is given the model: an
excluded node that would share a DQ with a quantized one is quantized
instead, so the float region restarts one node later behind its own Q/DQ and
neither domain shares a DQ. It follows the effective `DedicatedQDQPair`: with
`true` it only acts on tensors with a single quantized consumer, with `false`
on every mixed tensor. It iterates, because quantizing a node can expose the
same clash on the node below, and it only counts node-produced tensors — a
graph input is not an island boundary, and a shared constant is handled as in
[Shared constants](#shared-constants-one-copy-per-precision). The run
reports it:

```
  6 excluded node(s) share an input tensor with a quantized node and are
  quantized instead, so neither domain has to share a DequantizeLinear
```

With `false`, yolo26m-seg pulls in six nodes, the first Conv of each
`/model.23/one2one_cv{2,3}.*` head: their input,
`/model.16/cv2/act/Mul`, has three quantized consumers. With `true` those
heads read the float `Mul` directly and stay fully in float.

### MatMul + bias Add: one precision

The frontend fuses a weighted `MatMul` and its bias `Add` into one `Gemm`.
An INT8 `MatMul` with an excluded bias `Add` leaves a Q/DQ inside that
`Gemm`; partitioning and DSE pass, then the VE2 post-DSE passes abort:
```
ERROR: [VAIML-DSE 4000] fused[".../self_attn/Transpose_1_output_0_DequantizeLinear", ...,
  ".../self_attn/MatMul_2", ...]: PseudoOp Reshape input l3TileCount or total L3 should be equal to the operand shape
```
`build_qconfig_from_json` excludes the INT8 partner of such a pair too, so
the pair stays float; for every float pair it also excludes the fused
`Gemm`'s name, `<MatMul output>`. If the shared-boundary resolution above
pulls that `MatMul` back into INT8, the bias `Add` is quantized with it
instead (`N bias Add(s) follow their MatMul back into INT8`). A split resolved
to float is reported as:

```
  41 MatMul/bias-Add node(s) follow their excluded partner into fp32, so the
  Gemm they form has one precision
```

Treat the `MatMul` and its bias `Add` as one decision when ranking or
excluding nodes.

### Shared constants: one copy per precision

A constant read by a quantized node is quantized **once**, and its single
`DequantizeLinear` replaces the constant for every reader, excluded ones
included. A float reader then takes an INT8-rounded operand behind a DQ, which
DSE can reject. RT-DETR-style decoders hit this on the attention scale that
the AIFI encoder `self_attn/Mul` (INT8) shares with every decoder
`self_attn/Mul` (FP32): the frontend accepts 100% of the model, then
```
ERROR: [VAIML-DSE 4000] fused["Gemm_25", ".../decoder/layers.0/self_attn/Mul_1"]:
  input DataFormat does not match the one from operand #2, Current: 'WH', Operand: 'NHW'.
```
fails the only subgraph, so nothing is offloaded.
`partition-mlir` stops before DSE and does not show it.

The sharing need not be in the input model: Quark's preprocessing merges
equal-valued constants (deimv2 has one `Constant` per layer, all merged).
`build_qconfig_from_json` predicts it by grouping float constants by value and
sets Quark's `CopySharedInit` to the op types reading a group that has both
quantized and excluded readers, so each reader gets its own copy:

```
  Constants read by both quantized and excluded nodes are duplicated per reader:
  CopySharedInit ['Mul']
```

`CopySharedInit` works per op type, so it also copies constants that only
float nodes share (the RoPE tables of a ViT backbone: +19 MB on ecseg-m). An
explicit `"CopySharedInit"` in the config's `extra_options` is kept as given
(`null` turns it off). After quantization, a remaining shared constant is
reported:

```
  WARNING: 1 quantized constant(s) are also read by unquantized nodes through the same DequantizeLinear:
```
Do not exclude the INT8 reader or pull the float readers into INT8 to resolve
it: that moves the island boundary for a constant's sake.

### Verifying

`mixed_precision_quantize.py` notes every island output that an unquantized
node reads directly:

```
  NOTE: 3 INT8 island output(s) are also read directly by an unquantized node:
    Mul /model.16/cv2/act/Mul: 3 quantized branch(es) plus float branch(es) /model.23/...
```

With `true` this is expected and compiles; it lists the SiLUs that will not
be fused. Weigh their latency against the head's accuracy before switching to
`"DedicatedQDQPair": false`.

---

## FP32 Islands Must Stay Offloaded (Mandatory on VE2)

An FP32 island is only worth its accuracy gain if VAIML still runs it on the
NPU. A rejected island goes to the ARM CPU and splits the graph, and every
NPU<->CPU transition costs latency. In a model test case, three
excluded Convs gained +0.78 top-1 but split the model into 4 partitions.
End-to-end latency went from 1.95 ms to 7.50 ms (3.9x), and the model was
still 0.48 pt below the base INT8.

Rules:

1. **Check every accepted candidate for offload.** After a candidate set
   passes the accuracy gate, compare its compile with the compile of the
   all-VINT8 baseline. No separate tool is needed:

   - Dispatch `vai-partition-analysis` through `vai-mixed-precision-worker`
     for **both** the candidate and the all-VINT8 baseline. Give each one its
     own variant directory holding its `compile.log`. That skill's Phase 4
     compiles (the `compile_probe.py --mode capability` probe while
     iterating, the full `compile.py` run for the verdict). Its Phase 5 runs
     `mixed_precision_metrics.py variant`, which records the partition
     breaks and `CpuBecause` counts under `compile.offload` in
     `metrics.json`.
   - Then gate the candidate with one command:

     ```bash
     python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" compare \
         --candidate <cand_dir> --baseline <vint8_dir> --json <cand_dir>/offload_check.json
     ```

   Exit code 0 means no regression. Exit code 1 means a regression: the
   candidate has more NPU partitions, a partition break at a node the
   baseline does not break at, more `CpuBecause` nodes, or a compile that
   produced no NPU partition at all (`Partition completed with 0 partition`).
   Reject it, or try a neighbouring island instead. Exit code 2 means the
   verdict is unknown: a compile is missing, or the baseline itself produced
   no NPU partition. If the compiler is unavailable, say so in the report and
   never claim offload was checked. A probe result is only a fast filter.
   Base the final verdict on the full `compile.py` logs of both models.
2. **Weigh latency, not only accuracy.** When ranking candidates, prefer
   islands that keep `num_npu_partitions == 1`. Islands at the high-resolution
   start of a CNN are the most expensive to fall back to the CPU.
3. **Never ship a model that is worse than base INT8 on both axes.** If the
   mixed model is below base INT8 accuracy and also offloads worse, deliver
   base INT8 and report why.
4. **Know what `exclude.node_names` produces.** Excluding a node keeps its
   *weights and bias* in float. Its input and output activations still follow
   the quantized neighbours, so the result is `DQ -> Conv(f32 W/B) -> Q`.
   Recent VAIML builds convert such islands to bf16 on the NPU.
   Older compilers reject them with `ConvBf16x16BufferWrapper ... bias_dtype
   ... 'float'`. That is exactly the failure the offload check catches.
5. **Report it.** Add an `offload_check` block to `metrics.json`
   next to the accuracy numbers. Copy it from the `offload_check.json` that
   `compare` wrote: the `verdict`, the `reasons`, and the candidate and
   baseline `num_npu_partitions`, `partition_breaks` and `cpu_because`.

## Terminology: Quantization Formats

Before you begin, here is what the key terms mean:

| Term | What it is | Accuracy | Speed | Hardware |
|------|-----------|----------|-------|----------|
| **BF16** (BFloat16) | 16-bit floating point with 8-bit exponent. All ops run in reduced-precision float. | Highest (near FP32) | Baseline (1x) | STX + VE2 |
| **FP16** (Float16) | 16-bit floating point with 5-bit exponent. Similar to BF16 but native on VE2. | High | ~1x | **VE2 only** |
| **VINT8** | 8-bit integer with fake-quantization (DQ→op→Q pattern). Scale/zero-point per tensor. | Lower (depends on model) | 2–4x faster | STX + VE2 |
| **Mixed VINT8 + FP32** | Accuracy-critical layers are left unquantized (FP32) and converted to bf16/fp16 by the compiler; the rest is VINT8. **This is what "mixed precision" means in this skill.** | Tunable | 1.2–2x faster | STX + VE2 |

> Additional specialized quantization formats (e.g. block floating-point or
> extended per-layer precision) may be available as **optional plugin skills**.
> See [Plugin Skills](#plugin-skills).

### Hardware Compatibility

| Device family | `--device` values | Supported formats |
|---------------|-------------------|-------------------|
| **STX** (Strix) | `stx`, `stx-*` | BF16, VINT8, Mixed BF16/VINT8 |
| **VE2** | `ve2`, `ve2-*` (e.g. `ve2-xc2ve3858`) | All of the above **plus** FP16 and block-float (MX6/MX9) |

> **Important**: FP16 and block floating-point (MX6/MX9) are only supported on
> the VE2 family. If you target STX (Strix), you can only use BF16
> and VINT8 combinations. Optional plugin skills may add formats with their own
> hardware constraints.
>
> A format that the chosen device does not support is **reported as not
> applicable** — the skill never silently retargets you to another device. See
> [Target Device](#target-device-required-exact-never-overridden-mandatory).

---

## User Stories: Where to Start

Pick the scenario that best matches your situation:

### Story 1: "I have an FP32 model and want maximum performance"

**Goal**: Deploy on NPU as fast as possible, accepting some accuracy loss.

**Recommended approach**:
1. Try full VINT8 first (`--config full_vint8.json`)
2. Check accuracy against FP32 reference
3. If accuracy is OK → done, this is the fastest option
4. If accuracy fails → use `--explore` to find which layers must stay out of INT8

**Command**:
```
/vai-quantization-guide --model my_model.onnx --device ve2-xc2ve3858 --explore
```

### Story 2: "I have a quantized model and want to deploy it"

**Goal**: Compile and run an already-quantized model on NPU.

**Recommended approach**:
1. Run the skill to analyze quantization patterns and determine flags
2. Compile and validate on hardware

**Command**:
```
/vai-quantization-guide --model my_quantized_model.onnx --device ve2-xc2ve3858 --stage exec
```

### Story 3: "I need high accuracy AND good performance"

**Goal**: Find the optimal accuracy/performance trade-off using mixed precision.

**Recommended approach**:
1. Run in exploration mode — the skill will iteratively move layers between
   VINT8 and BF16 until accuracy targets are met
2. This produces a Quark JSON config you can reuse

**Command**:
```
/vai-quantization-guide --model my_model.onnx --device ve2-xc2ve3858 --explore \
  --atol 0.01 --calibration-data calib_data.npy
```

### Story 4: "I just want a full INT8 model as maximum performance is my goal"

**Goal**: One VINT8 artifact, nothing else. No BF16, no mixed precision, no
search.

**Recommended approach**: Run `--mode vint8`. The model is quantized once with
`full_vint8.json`, accuracy is reported against the FP32 reference, and the
result contains no BF16/FP16 `Cast` or QDQ nodes.

**Command**:
```
/vai-quantization-guide --model my_model.onnx --device ve2-xc2ve3858 --mode vint8
```

### Story 5: "Quantize this model with MX6"

**Goal**: Block floating-point quantization of a conv-heavy model on VE2.

**Recommended approach**: An explicit MX6 request is the **only** way MX6 is
reached — the guide never selects it from the model's structure (see
[MX6 Is Opt-In](#mx6-is-opt-in-mandatory)). Once requested, the whole MX6
pipeline is owned by the `vai-mx6-quant` sub-skill, dispatched through
`vai-mixed-precision-worker`; resume this guide at Phase 5 with the model it
returns.

**Command**:
```
/vai-quantization-guide --model my_cnn.onnx --device ve2-xc2ve3858

and use MX6 quantization.
```

---

## Execution Modes Explained

| Mode | What happens step by step |
|------|---------------------------|
| `--mode full` | (1) Analyze model → (2) Run FP32 baseline on CPU → (3) Quantize with Quark → (4) Determine compiler flags → (5) Compile for NPU → (6) Compare accuracy → (7) Report results |
| `--mode vint8` | (1) Analyze model → (2) Run FP32 baseline on CPU → (3) Quantize with `full_vint8.json` → (4) Determine compiler flags → (5) Compile for NPU → (6) Compare accuracy → (7) Report results. No BF16 baseline, no mixed precision, no exploration |
| `--mode dry-run` | (0) Check preconditions, writing a `blocked` report and stopping if one fails → (1) Analyze model → (2) Run FP32 baseline on CPU → (3) Run BF16 baseline on CPU → (4) Run VINT8 baseline on CPU → (5) Survey the pattern sub-skills through their non-modifying `--list-only` listings → (6) Recommend a strategy and write the [dry-run report](#the-dry-run-report-machine-readable) to `<cwd>/dry_run_report.json`. **Never compiles, never runs on a board, never modifies the input model** |
| `--mode requantize` | (1) Strip existing quantization → (2) Apply new quantization from `--config` → (3) Validate accuracy → (4) Report improvement |

### `--mode vint8` in detail

Use this when the user asks for **"just INT8"** / **"a simple VINT8
(quantization)"** / **"full int8, nothing else"** — i.e., a single INT8-only
artifact to feed to the compiler, not an accuracy/performance search.

Steps executed:
1. **Analyze** — same as `--mode full`.
2. **FP32 baseline** — CPU reference, used for the accuracy report only.
3. **Quantize** — one `mixed_precision_quantize.py` run with `full_vint8.json`
   (or the user's `--config`, which must be an INT8 config).
4. **Flags, compile, compare, report** — same as `--mode full`.

Hard rules for this mode:
- **Never pass `--fp-nodes` / `--fp-op-types` / `--fp-precision`.** There is no
  float part to place: the whole model goes to INT8, so the output carries
  neither BF16/FP16 QDQ nor `Cast` nodes.
- **Never run a BF16 baseline and never enter exploration**, even if accuracy
  misses the threshold. `--explore` is ignored here; if the user passed both,
  say so and ask which one they meant.
- **Report, do not fall back.** If accuracy misses `--accuracy-threshold`,
  report the shortfall and *recommend* `--explore` (or `--mode dry-run`) as the
  next step — do not silently start a mixed-precision search.

**Example**:
```
/vai-quantization-guide --model my_model.onnx --device ve2-xc2ve3858 --mode vint8
```

### `--mode dry-run` in detail

Use this when you want to **understand your model's quantization behavior
before committing** to a specific strategy.

#### Guarantees (binding)

These properties hold for *every* dry-run. They are the contract callers rely
on, so nothing in this document may weaken them:

1. **Compile-free.** A dry-run **never** invokes the VAIML compiler, the
   `VitisAIExecutionProvider`, `compile.py`, `compile_probe.py` or
   `vaiml-lite-cli`, and never runs on a board. Every baseline below executes
   on CPU with ONNXRuntime's `CPUExecutionProvider`. `--stage compile|exec` is
   **ignored** in this mode — say so if the user passed it. When a question
   genuinely needs the compiler (partition count, kernel counts, which MHA
   templated graph the frontend instantiated), the dry-run records it as *not
   determined* instead of compiling to find out; `--mode full` / `--mode vint8`
   answer those.
2. **The input model is never modified.** `--model` is opened read-only. The
   BF16/VINT8 baselines quantize *copies*, never the original, and neither the
   original nor anything beside it is rewritten, renamed or deleted.
3. **Only the report survives**, at the fixed path `<cwd>/dry_run_report.json`
   plus its rendered `<cwd>/dry_run_report.md`. Everything else lives in a
   single temporary directory that is removed again — see
   [Temporary files and cleanup](#temporary-files-and-cleanup).
4. **A dry-run always produces a report**, even when it is blocked or fails.
   `status` says which happened, so "no recommendation" is never silent — see
   [Blocked and failed runs](#blocked-and-failed-runs).

#### Temporary files and cleanup

All intermediate artifacts go into **one** dry-run working directory, created
fresh at startup:

```
${TMPDIR:-/tmp}/vai-dry-run-<model_stem>-<YYYYmmdd-HHMMSS>/
├── <model_stem>_bf16.onnx        # temporary full-BF16 copy (step 3)
├── <model_stem>_vint8.onnx       # temporary full-VINT8 copy (step 4)
├── full_bf16.json                # the Quark configs used for those copies
├── full_vint8.json
└── baselines/                    # reference + baseline output tensors
```

`TMPDIR` is the one resolved in
[Cache and Temp Directories: Ask First](#cache-and-temp-directories-ask-first-mandatory),
so the copies land on the filesystem the user picked, never silently in `/tmp`.

- **On success**: the directory is removed (`rm -rf`) once the report is
  written, and `side_effects.temp_dir_removed` is `true`. The report and its
  rendered `.md` are then the only files the dry-run leaves behind.
- **On failure** of a baseline step: the directory is **kept** for inspection,
  its path is printed, and the report (still written, with that baseline marked
  `"status": "failed"` and the top-level `status` set to `failed`) records
  `"temp_dir_removed": false`. Delete it yourself when done.
- **When blocked before any baseline ran**: there is nothing to inspect, so the
  directory is removed as on success.
- Never write temporary copies next to `--model`, into the current working
  directory, or into the cache directory.

Steps executed:
0. **Precondition check** — confirm Quark imports and is the required version
   ([Quark Availability](#quark-availability)), the model is readable, and the
   temp directory is writable. If any of these fails, **stop here** and write a
   `status: "blocked"` report (see
   [Blocked and failed runs](#blocked-and-failed-runs)) — do not continue and do
   not emit a recommendation.
1. **Analyze** — inspect the model for existing quantization nodes, op types,
   input/output shapes, and classify the task type
   ([Phase 0](#phase-0-model-analysis)). Settle the acceptance metric here: it
   is `map` unless mAP cannot be scored on this model and sample set, and the
   report names the metric actually used, never `auto`. When mAP had to give
   way, the report says why.
2. **FP32 baseline** — run the model on CPU with `CPUExecutionProvider` to
   produce golden reference outputs.
3. **BF16 baseline** — quantize a temporary copy to full BF16, run on CPU,
   compare against FP32 (reports PSNR and element-wise pass rate). This shows
   the accuracy ceiling for NPU deployment.
4. **VINT8 baseline** — quantize a temporary copy to full VINT8, run on CPU,
   compare against FP32. This shows the performance-optimum accuracy.
5. **Pattern-skill survey** — find out *which* specialized sub-skills apply and
   *which regions* of this model they would target, using only their
   non-modifying listing modes
   (see [Pattern-skill survey](#pattern-skill-survey-step-5)).
6. **Report** — print the summary table below, decide the recommended mode, and
   write the [dry-run report](#the-dry-run-report-machine-readable).

#### Choosing `recommended_mode`

The decision is the guide's, and it is recorded in one field. Work down this
list and take the **first** match:

| `recommended_mode` | Emitted when | Means |
|--------------------|--------------|-------|
| `unknown` | `status` is not `ok` | No advice. The run never got far enough to have an opinion — read `blocker`. |
| `vint8` | The VINT8 baseline passes the threshold | Take the fastest option: `--mode vint8`. Nothing else is needed. |
| `sub-skill` | VINT8 misses, **and** the regions responsible are covered by an entry in `pattern_skills` with `applicable: true` — and, when that entry is `vai-mx6-quant`, the run was started with an explicit MX6 request (`user_requested: true`; see [MX6 Is Opt-In](#mx6-is-opt-in-mandatory)) | Hand the model to that sub-skill (block float on the attention or conv regions) rather than searching for FP32 islands. Checked before the `full*` modes because a covered region is better served by the specialized path than by exploration. |
| `full` | VINT8 misses by a small, localized margin and the BF16 baseline passes | A mixed VINT8 + FP32 run is expected to close the gap without a search: `--mode full` *without* `--explore`. |
| `full-explore` | VINT8 misses by enough that the FP32 island set is not obvious (or the task metric collapsed) and the BF16 baseline passes | The island set has to be searched for: `--mode full --explore`. |
| `none` | Neither the VINT8 nor the BF16 baseline passes | Quantization is not the lever: the model needs architectural changes or looser tolerances. |

`full` and `sub-skill` refine what used to be a single "use exploration"
answer. Prefer the cheapest mode that the evidence supports — recommending
`full-explore` where `full` would do costs the user a search they did not need.

When [`evaluation.sufficient`](#the-dry-run-report-machine-readable) is `false`,
still emit the best-supported mode but set `recommendation.provisional: true`
and say in `rationale` that the sample count is too low to be conclusive.

#### A metric miss is not a failure

These are different outcomes and the report keeps them apart:

- **A baseline ran and scored badly** — including when
  `mixed_precision_quantize.py --evaluate` **exits 1**, which is how it reports
  a metric miss. That is `status: "ok"` at the top level, the baseline's own
  `"status": "ok"`, and `"passes_threshold": false`. A poor number *is* the
  result; the dry-run did its job. Never report this as `failed`.
- **A baseline could not be produced** — the quantization or the CPU run did
  not complete (crash, unsupported op, OOM). That baseline gets
  `"status": "failed"` with `metric_value: null`, and the top-level `status`
  becomes `failed` with a `blocker` of kind `baseline`.
- **A baseline ran but its gate cannot be scored** — `--evaluate` **exits 2**
  with one `ERROR:` line: a detection head whose boxes cannot be decoded, a
  reference without detections, a metric the model's outputs do not support,
  a budget the metric cannot express. There is no number, but nothing
  crashed. That baseline gets `"status": "unscored"`, `metric_value` and
  `passes_threshold` null, `exit_code: 2`; the top-level `status` is
  `blocked` with a `blocker` of kind `metric`, the `ERROR:` text verbatim as
  its `message`, the command, and `exit_code: 2`. `recommended_mode` is
  `unknown`: fix the gate (another metric, `--map-box-format`, real samples)
  and re-run.

> **CPU evaluation of Quark-op models.** A model that imports the
> `com.amd.quark` domain (BFP/MX6 QDQ, extended Q/DQ) cannot be loaded by a
> plain ONNXRuntime session. `mixed_precision_quantize.py --evaluate` /
> `--evaluate-only` and `compare_accuracy.py` both open their CPU sessions
> through `cpu_session()` in `mixed_precision_accuracy_tools.py`, which
> registers Quark's CPU custom-op library automatically, so `quark` must be
> importable in the environment running the check. `vai-quark-op-registration`
> does not cover this: it patches models for VAIP only. `compare_accuracy.py`
> exits **1** only when a model cannot be run (it still evaluates the remaining
> `--model` arguments); an accuracy `OVERALL: FAIL` exits 0. Treat a non-zero
> exit as "baseline could not be produced", not as a metric miss.

For **detection** models a near-zero score additionally sets
`"detection_collapse": true` on that baseline. A collapse is not an ordinary
miss: the head stopped producing usable boxes, which is the signal to search
top-down rather than exclude layers one at a time (see
[Detection collapse overrides the metric](#detection-collapse-overrides-the-metric)).

#### Blocked and failed runs

A dry-run that cannot measure must say so instead of dressing the result up as
an accuracy verdict. `recommended_mode: "none"` means *"quantization was
measured and nothing worked"* — it must never be used for *"nothing could be
measured"*.

| `status` | When | `recommended_mode` |
|----------|------|--------------------|
| `ok` | The run completed. Baselines may still have missed their thresholds. | A real recommendation |
| `blocked` | A precondition stopped it before measuring: Quark missing or older than the required version, model unreadable, calibration data absent, temp dir not writable | `unknown` |
| `failed` | An unexpected error while running a step that was expected to work | `unknown` |

For both `blocked` and `failed`, fill `blocker` with the `kind`
(`environment` / `model` / `baseline`), the failure text **verbatim** (not a
paraphrase — the caller tells a version refusal from a crash by reading it), and
the `command` that produced it. `model`, `accuracy` and `baselines` may then be
partial or absent; `environment` is still filled in, because the Quark version
is usually the very thing that blocked the run.

#### Pattern-skill survey (step 5)

Both pattern skills offer a `--list-only` mode that **only detects and reports**
— it does not touch the model, and it does not compile. The dry-run uses exactly
those modes, and nothing else, to populate `pattern_skills` in the report. Each
listing is dispatched to `vai-mixed-precision-worker` as an assignment (see
[Sub-skill Dispatch](#sub-skill-dispatch-mandatory)). The commands below and
every `listing_command` recorded in the report are the `Command` field of such
an assignment. So is a `recommendation.next_command` whose `next_args.sub_skill`
is set (`recommended_mode: "sub-skill"`). Any other `next_command` — e.g.
`/vai-quantization-guide --mode full …` — is a re-entry into this guide, not a
worker command; per the [caller contract](#caller-contract), a person copies it
and a programmatic caller builds its own command from `next_args`:

| Sub-skill | Listing invocation (non-modifying) | What lands in the report |
|-----------|------------------------------------|--------------------------|
| `vai-ffn-quantization` | `/vai-ffn-quantization --model <path> --list-only` (`scripts/extract_ffns.py --input <path> --format json`) | FFN blocks: `block_type`, activation, and per-FFN MatMul/weight/bias names and shapes |
| `vai-mha-quant-pattern` | `/vai-mha-quant-pattern --model <path> --list-only` (`scripts/extract_mha_blocks.py --input <path> --format json`) | MHA blocks and their geometry (`num_heads`, `seq_length`, `head_dim`, `emb_dim`, `tg_compatible`), plus the MX6/MX9 width the sub-skill would select |
| `vai-mx6-quant` | *none — do not invoke it* | `conv_node_count` / `gemm_node_count` counted on the input model in memory, as the compile-free evidence for "conv-heavy" |

Rules for this step:

- **Report the width, do not confirm it.** `vai-mha-quant-pattern` picks MX6 or
  MX9 by *compiler flag*; which templated-graph family was really instantiated
  can only be read from a compile log, and a dry-run does not compile. So record
  the width the sub-skill *would* select (its default is `mx9`; `mx6` only when
  pinned via `--mha-width`) together with `"width_confirmed": false`.
- **MX6 is relayed, never reimplemented.** `vai-mx6-quant` owns the MX6 pipeline
  end to end, including its own scripts (`scripts/quantize_mx6_quark_contrib.py` on Quark
  0.14, the config generator `scripts/gen_quark_config_mx6.py` on Quark 0.13).
  They choose the MX6 nodes and options, which the VINT8/BF16 flow of this
  guide does not. The dry-run
  never generates an MX6 Quark config, never runs MX6 quantization, and never
  invokes the sub-skill (it has no non-modifying listing mode); it only reports
  whether handing the model over is worth considering, and names the owning
  scripts in `owner_scripts`.
- **MX6 needs the user's request; the survey only records it.** The
  `vai-mx6-quant` entry is evidence that a hand-over *would* be possible
  (`applicable`: conv-heavy and a VE2 device) plus `user_requested`: whether
  this run was started with an explicit MX6 request
  ([MX6 Is Opt-In](#mx6-is-opt-in-mandatory)). Only `applicable` **and**
  `user_requested` together may make `recommended_mode: "sub-skill"` target
  `vai-mx6-quant`. Without the request, recommend among the core modes and at
  most name MX6 as an available opt-in in the `rationale`.
  Attention blocks in a conv-heavy model do not make it not applicable:
  `vai-mx6-quant` puts only the supported Convs (with their fused activations
  and promoted Concats) in MX6, so attention keeps the non-MX6 precision
  either way. When the request was made but `applicable` is false, the
  `rationale` says why the request is not followed.
- **Device applicability is part of the answer.** Both block-float sub-skills
  are **VE2-only — `vai-mha-quant-pattern` is not supported on STX (Strix)**.
  When `--device stx`, set `device.mha_block_float_supported` and
  `device.mx6_supported` to `false`, set each affected sub-skill's `applicable`
  to `false` with the reason, and add a note. Still run the listings and report
  the regions found: knowing an STX model *has* 12 MHA blocks that cannot use
  block float is exactly the evidence a caller needs. **Do not switch the
  device to VE2** to make the sub-skill applicable — report it as not applicable
  on the device the user asked for.
- A listing that fails (unparseable model, no pattern found) is not a dry-run
  failure: set `applicable: false`, put the cause in `reason`, and carry on.

#### Quantization-boundary check (step 6)

Populate `quant_boundaries` by assessing an **exclusion plan against the input
float model** — no quantization, no compile:

```python
from mixed_precision_quantize import load_model, quant_boundary_report

config = json.load(open(args.config)) if args.config else None
exclude = (config.get("exclude") or {}).get("node_names") if config else None
report["quant_boundaries"] = quant_boundary_report(load_model(args.model), exclude)
```

`quant_boundary_report` returns the schema shape directly — do **not**
hand-assemble it, and do not feed it `check_asymmetric_quant_boundaries`, whose
`{node, quantize}` findings are a different shape for a different job (see the
split below).

> **Do not run this against the VINT8 baseline: it would always report 0.**
> The baseline is quantized to *full* VINT8, so every activation × activation
> MatMul is quantized on both sides — a consistent int8 island, which is
> exactly the case the check is built to pass. The hazard is created by
> *excluding* the attention core while its consumer stays INT8, so only a
> mixed-precision plan can exhibit it. Running the check on the baseline turns
> a real question into a guaranteed `0`.

This is why `checked` exists. With no `--config` there is no plan to assess:
report `checked: false` and a count of 0, which a caller must read as "not
assessed", not "clean". `dynamic_matmul_count` is still reported — those are
the sites any later mixed plan has to keep on the same side of the int8
boundary, and a model with 24 of them deserves the warning even when today's
answer is 0.

When a config *is* supplied, a non-zero count is the one finding in the whole
dry-run that is both *structural* and *decisive*: it means the model cannot
reach the NPU at all, which outranks every accuracy number in the report. Say
so in the `recommendation` `rationale` rather than letting a healthy-looking
VINT8 metric imply the model is ready. See
[Red flag 3](#red-flag-3-a-float-op-with-a-quantized-output).

**Which function, when:**

| stage | function | input | shape |
|---|---|---|---|
| dry-run / before quantizing | `find_asymmetric_quant_boundaries` (via `quant_boundary_report`) | float model + the plan's `exclude.node_names` | `{node: [quantized_consumers]}` |
| after quantizing (Phase 4 gate) | `check_asymmetric_quant_boundaries` | the quantized model, where the Q/DQ actually exist | `[{node, quantize}]` |

Note that this check is **not** a pattern-skill listing and does not depend on
one. `vai-mha-quant-pattern` only reports blocks whose attention it can match;
a model whose MHA it does not recognise still gets this check, and in practice
those are exactly the models that hit the problem.

#### The dry-run report (machine-readable)

A dry-run **always** writes a JSON report. Its schema is
[`dry_run_report.schema.json`](dry_run_report.schema.json), shipped next to this
`SKILL.md`; the keys below are fixed and a caller may rely on all of them being
present.

- **Path**: fixed. The report is always written to **`<cwd>/dry_run_report.json`**
  — the current working directory, that exact name, no flag to change it. A
  caller therefore knows where the report is without being told, and without
  having to derive it from the model name. Alongside it the guide also renders
  **`<cwd>/dry_run_report.md`**, the same content as the human-readable summary
  table; the `.json` is authoritative and the `.md` is a convenience. These two
  are the only artifacts that survive.
- **Choosing the location**: a caller places the report by choosing the
  **working directory it runs the guide in** — e.g. an orchestrator that runs
  the dry-run in `<work-dir>/quantization_dry_run/` gets
  `<work-dir>/quantization_dry_run/dry_run_report.{json,md}`. The guide never
  creates a subdirectory of its own for the report.
- **Overwriting**: a second dry-run in the same directory replaces both files.
  Keep an earlier report by copying it away first.
- **Top-level keys** (all required):

  | Key | Contents |
  |-----|----------|
  | `schema_version`, `mode` | `"1.4"` and `"dry-run"` |
  | **`status`** | **`ok` / `blocked` / `failed`** — the outcome of the *procedure*, never an accuracy verdict (see [Blocked and failed runs](#blocked-and-failed-runs)) |
  | `blocker` | present iff `status` is not `ok`: `kind` (`environment` / `model` / `baseline`), the **verbatim** `message`, and the `command` that produced it |
  | `model` | `path`, `quantization_state`, **`task_type`** and the evidence for it |
  | `environment` | **provenance**: `quark_version`, `required_quark_version`, `adaround_used` |
  | `calibration` | `source` (`user` / `random`) and `num_samples` |
  | `evaluation` | `num_samples`, `min_recommended`, **`sufficient`** — how much evidence the recommendation rests on |
  | `accuracy` | the **resolved** `metric` (never `auto`), `metric_source`, `threshold`, `atol`, `rtol` |
  | `baselines` | **`fp32`, `bf16`, `vint8`** — each with `status`, `executed_on` (always `CPUExecutionProvider`), `metric_value`, `psnr_db`, `pass_rate_pct`, `passes_threshold`, and `detection_collapse` for detection models |
  | `recommendation` | **`recommended_mode`** (`vint8` / `full` / `full-explore` / `sub-skill` / `none` / `unknown`), `rationale`, `next_command`, **`next_args`**, `provisional` |
  | `pattern_skills` | one entry per sub-skill (`vai-ffn-quantization`, `vai-mha-quant-pattern`, `vai-mx6-quant`), each with `applicable`, `reason`, `listing_command` and the **regions** it would target |
  | `quant_boundaries` | **`asymmetric_matmul_count`** and the offending nodes — float activation×activation MatMuls whose output reaches a `Q` ([Red flag 3](#red-flag-3-a-float-op-with-a-quantized-output)). Anything above 0 blocks NPU offload regardless of accuracy |
  | `device` | `requested` device plus `mha_block_float_supported` / `mx6_supported` applicability and `notes` |
  | `side_effects` | `input_model_modified: false`, `compiled: false`, `board_run: false`, `temp_dir`, `temp_dir_removed`, `files_written` |

  When `status` is `blocked` or `failed`, `accuracy`, `baselines`,
  `calibration`, `evaluation`, `pattern_skills`, `quant_boundaries` and
  `device` may be partial or
  absent — the run never got far enough to fill them. `schema_version`, `mode`,
  `status`, `model`, `environment`, `recommendation` and `side_effects` are
  always present.

**Example report** (ViT encoder on VE2, abridged — `blocks` arrays truncated):

```json
{
  "schema_version": "1.4",
  "mode": "dry-run",
  "status": "ok",
  "model": {
    "path": "/work/vit_encoder.onnx",
    "quantization_state": "float",
    "task_type": "classification",
    "task_type_evidence": "single output [1, 1000]; head is Gemm after LayerNormalization"
  },
  "environment": {
    "quark_version": "0.13", "required_quark_version": "0.13", "adaround_used": true
  },
  "calibration": {"source": "user", "num_samples": 64, "path": "/work/calib.npz"},
  "evaluation": {"num_samples": 1000, "min_recommended": 100, "sufficient": true},
  "accuracy": {
    "metric": "pass_rate", "metric_source": "auto",
    "threshold": 99.0, "atol": 0.015, "rtol": 0.01
  },
  "baselines": {
    "fp32":  {"status": "ok", "executed_on": "CPUExecutionProvider", "metric_value": null, "psnr_db": null, "pass_rate_pct": null, "passes_threshold": null, "notes": "golden reference"},
    "bf16":  {"status": "ok", "executed_on": "CPUExecutionProvider", "metric_value": 100.0, "psnr_db": 46.2, "pass_rate_pct": 100.0, "passes_threshold": true,  "notes": "accuracy ceiling"},
    "vint8": {"status": "ok", "executed_on": "CPUExecutionProvider", "metric_value": 68.4,  "psnr_db": 22.1, "pass_rate_pct": 68.4,  "passes_threshold": false, "exit_code": 1, "notes": "--evaluate exited 1: a metric miss, not an error"}
  },
  "recommendation": {
    "recommended_mode": "sub-skill",
    "rationale": "Full VINT8 misses the pass_rate threshold while full BF16 passes; the failing regions are the 12 MHA blocks, which vai-mha-quant-pattern covers on ve2.",
    "next_command": "/vai-mha-quant-pattern --model /work/vit_encoder.onnx --mha-width mx9",
    "next_args": {
      "device": "ve2",
      "accuracy_metric": "pass_rate",
      "accuracy_threshold": 99.0,
      "sub_skill": "vai-mha-quant-pattern",
      "sub_skill_args": {"mha-width": "mx9"}
    },
    "provisional": false
  },
  "pattern_skills": {
    "vai-ffn-quantization": {
      "applicable": true,
      "reason": "48 MatMul+Add FFNs grouped into 24 blocks",
      "listing_command": "/vai-ffn-quantization --model /work/vit_encoder.onnx --list-only",
      "block_count": 24, "ffn_count": 48,
      "blocks": [{"block_type": "mlp", "activation": "Gelu", "ffns": []}]
    },
    "vai-mha-quant-pattern": {
      "applicable": true,
      "reason": "12 self-attention blocks, all TG-compatible",
      "listing_command": "/vai-mha-quant-pattern --model /work/vit_encoder.onnx --list-only",
      "block_count": 12,
      "width": "mx9", "width_source": "default", "width_confirmed": false,
      "blocks": [{"block_index": 0, "block_type": "self_attention", "num_heads": 16,
                  "seq_length": 256, "head_dim": 32, "emb_dim": 512,
                  "tg_compatible": true, "is_quantized": false}]
    },
    "vai-mx6-quant": {
      "applicable": false,
      "user_requested": false,
      "reason": "no Conv nodes; MX6 targets conv-heavy models, and no MX6 request was made",
      "listing_command": null,
      "conv_node_count": 0, "gemm_node_count": 1,
      "owner_scripts": ["scripts/gen_quark_config_mx6.py"]
    }
  },
  "quant_boundaries": {
    "checked": true,
    "dynamic_matmul_count": 24,
    "asymmetric_matmul_count": 0,
    "asymmetric_matmuls": [],
    "repair_node_count": 0
  },
  "device": {
    "requested": "ve2",
    "mha_block_float_supported": true,
    "mx6_supported": true,
    "notes": []
  },
  "side_effects": {
    "input_model_modified": false,
    "compiled": false,
    "board_run": false,
    "temp_dir": "/scratch/tmp/vai-dry-run-vit_encoder-20260214-101133",
    "temp_dir_removed": true,
    "files_written": ["/work/dry_run_report.json", "/work/dry_run_report.md"]
  }
}
```

On STX the same model reports the MHA regions but marks them unusable:

```json
{
  "pattern_skills": {
    "vai-mha-quant-pattern": {
      "applicable": false,
      "reason": "12 MHA blocks found, but MX6/MX9 block float is not supported on STX (Strix)",
      "listing_command": "/vai-mha-quant-pattern --model /work/vit_encoder.onnx --list-only",
      "block_count": 12,
      "width": null, "width_source": "not-applicable", "width_confirmed": false,
      "blocks": [{"block_index": 0, "block_type": "self_attention", "num_heads": 16,
                  "seq_length": 256, "head_dim": 32, "emb_dim": 512,
                  "tg_compatible": true, "is_quantized": false}]
    }
  },
  "device": {
    "requested": "stx",
    "mha_block_float_supported": false,
    "mx6_supported": false,
    "notes": ["vai-mha-quant-pattern and vai-mx6-quant are VE2-only; device left at stx as requested"]
  }
}
```

A model whose attention no pattern skill recognises, but which will still never
reach the NPU — the case `quant_boundaries` exists to catch. The VINT8 baseline
looks healthy, and that is precisely the trap:

```json
{
  "pattern_skills": {
    "vai-mha-quant-pattern": {
      "applicable": false,
      "reason": "no MHA blocks matched (rotary embeddings between the QKV split and Q x K^T)",
      "listing_command": "/vai-mha-quant-pattern --model /work/deimv2.onnx --list-only",
      "block_count": 0,
      "width": null,
      "width_source": "not-applicable",
      "width_confirmed": false,
      "blocks": []
    }
  },
  "quant_boundaries": {
    "checked": true,
    "dynamic_matmul_count": 38,
    "asymmetric_matmul_count": 12,
    "asymmetric_matmuls": [
      {"node": "/model/backbone/dinov3/blocks.0/attn/MatMul_1",
       "quantized_consumers": ["/model/backbone/dinov3/blocks.0/attn/proj/MatMul"]}
    ],
    "repair_node_count": 24
  },
  "recommendation": {
    "recommended_mode": "full",
    "rationale": "The supplied config's exclusion plan leaves 12 of the model's 38 activation x activation MatMuls in float while their O-projections stay INT8: the attn x V MatMul of every backbone block would become a two-node CPU island, cutting the backbone into 13 subgraphs that all fall below THRESHOLD_GOPS_PERCENT. (The VINT8 baseline cannot show this -- it quantizes those MatMuls on both sides.) Quantize through --mode full, whose default --auto-exclude-attention-matmul grows the float region over the 24 O-projection and residual nodes that own those Q's. Accuracy is not the blocker here; NPU offload is.",
    "next_command": "/vai-quantization-guide --mode full --model /work/deimv2.onnx --device ve2",
    "next_args": {
      "mode": "full",
      "device": "ve2"
    }
  }
}
```

**Example blocked report** — Quark is too old, so nothing was measured. Note
that `recommended_mode` is `unknown`, *not* `none`: the guide has no opinion
here, and a caller that treated this as "quantization does not work on this
model" would be drawing a conclusion the run never supports.

```json
{
  "schema_version": "1.4",
  "mode": "dry-run",
  "status": "blocked",
  "blocker": {
    "kind": "environment",
    "message": "amd-quark 0.12post1 is not supported; this bundle requires 0.13",
    "command": "python3 scripts/mixed_precision_quantize.py --version"
  },
  "model": {"path": "/work/vit_encoder.onnx", "quantization_state": "unknown"},
  "environment": {
    "quark_version": "0.12post1", "required_quark_version": "0.13",
    "adaround_used": false
  },
  "recommendation": {
    "recommended_mode": "unknown",
    "rationale": "No baseline could be produced: the installed Quark predates the required 0.13, so no accuracy conclusion is available.",
    "next_command": null,
    "next_args": null
  },
  "side_effects": {
    "input_model_modified": false,
    "compiled": false,
    "board_run": false,
    "temp_dir": "/scratch/tmp/vai-dry-run-vit_encoder-20260214-101133",
    "temp_dir_removed": true,
    "files_written": ["/work/dry_run_report.json", "/work/dry_run_report.md"]
  }
}
```

#### Console summary

**Example output (regression model)**:
```
┌────────────────┬──────────┬────────────┬────────────────┐
│ Configuration  │ PSNR(dB) │ Pass Rate  │ Recommendation │
├────────────────┼──────────┼────────────┼────────────────┤
│ Full BF16      │   46.2   │   100.0%   │ Accuracy ref   │
│ Full VINT8     │   22.1   │    68.4%   │ ✗ fails atol   │
└────────────────┴──────────┴────────────┴────────────────┘
→ Recommendation: Use --explore to find optimal mixed VINT8 + FP32 config
```

**Example output (classification model)**:
```
┌────────────────┬──────────┬────────────┬──────────┬────────────────┐
│ Configuration  │ PSNR(dB) │ Pass Rate  │ Top-1    │ Recommendation │
├────────────────┼──────────┼────────────┼──────────┼────────────────┤
│ Full BF16      │   46.2   │   100.0%   │ ✓ match  │ Accuracy ref   │
│ Full VINT8     │   16.1   │     7.1%   │ ✓ match  │ ✓ USE THIS     │
└────────────────┴──────────┴────────────┴──────────┴────────────────┘
→ Recommendation: Use full VINT8 (top-1 preserved, fastest configuration).
  Low PSNR is expected for classification logits and does not indicate a problem.
```

The console table is a human-readable rendering of `baselines` and
`recommendation`; the JSON report is the authoritative artifact. When the
pattern-skill survey found regions, add one line per applicable sub-skill, e.g.

```
→ Pattern skills: vai-ffn-quantization (24 FFN blocks), vai-mha-quant-pattern
  (12 MHA blocks, width mx9, not confirmed — dry-run does not compile)
→ Report written to: dry_run_report.json (and dry_run_report.md)
```

#### Caller contract

**This guide owns the decision.** `recommendation.recommended_mode` is the
guide's call, made from the baselines, the surveyed regions and the device.
A caller (for example an external orchestrator driving this skill) **reads** the
report and plans against it; it does not re-derive the recommendation from
`baselines`, and it does not override `applicable` flags. If a caller needs a
different decision it must re-run the guide with different arguments
(`--accuracy-metric`, `--accuracy-threshold`, `--device`), not reinterpret the
report.

**Check `status` before anything else.** Only `status: "ok"` makes
`recommended_mode` meaningful. On `blocked` or `failed`, surface
`blocker.message` to the user and stop — do not fall back to a default
strategy, and do not read `unknown` as `none`.

**`next_command` is a convenience, `next_args` is the contract.** The guide
cannot know which flags a given caller is entitled to pass, so it renders
`next_command` for a human to copy and publishes the same recommendation
structurally in `next_args`. A programmatic caller should **build its own
command** from `next_args` rather than forwarding the string. In particular the
guide never places `--adaround`, `--stage` or `--plugin` in `next_args`: those
are the caller's own decisions, and an orchestrator does not pass them.

**Treat `provisional: true` as a request for more data**, not as advice to act
on: it means `evaluation.sufficient` was `false` and the numbers come from too
few samples to be conclusive.

**When to use**: Before spending time on quantization. Helps decide whether
full VINT8 is sufficient or mixed-precision is needed, and which pattern skills
a plan would have to involve.

### `--mode requantize` in detail

Use this when you have an **already-quantized model** whose quantization you
want to replace (e.g., switch from full VINT8 to a mixed config, or update
scale factors with better calibration data).

Steps executed:
1. **Strip quantization** — dispatch `/vai-dequantize-model` to
   `vai-mixed-precision-worker` to remove all
   existing QDQ nodes (QuantizeLinear, DequantizeLinear) and any `com.amd.quark`
   quantization nodes. This produces a clean FP32 model.
2. **Apply new quantization** — quantize the stripped model using the config
   specified by `--config`. If `--calibration-data` is provided, use it for
   calibration; otherwise Quark uses random data.
3. **Validate accuracy** — compare the newly quantized model against the FP32
   baseline (the stripped model). Report PSNR, pass rate, and per-output metrics.
4. **Report improvement** — if previous accuracy metrics are available (from a
   prior dry-run or full run), show the delta.

**Example**:
```bash
# Original model was quantized with full VINT8 and accuracy was poor.
# Requantize with backbone in VINT8, head in BF16:
/vai-quantization-guide --model model_vint8.onnx --mode requantize \
  --config backbone_int8_head_bf16.json --calibration-data calib.npy
```

**When to use**:
- You got a quantized model from a colleague and want to try a different config
- Your first quantization attempt failed accuracy checks
- You have better calibration data and want to re-calibrate
- You want to switch between quantization strategies (e.g., full VINT8 → mixed VINT8 + FP32)

---

## Quark Availability

**AMD Quark ships with the Vitis AI installation**, alongside `flexml` and the
`VitisAIExecutionProvider`, so quantization, compilation and board execution all
run in the **same** environment. Before quantization can proceed, the skill
simply confirms Quark is importable there:

```bash
python -c "import quark" 2>/dev/null
```

If the import fails, the environment is not a complete Vitis AI environment.
**STOP and ask the user** how their Vitis AI environment should be set up (or
for the correct `--t` activate script) instead of searching the filesystem for
another interpreter. Only if the user explicitly asks to install it, install it
into that same environment:

```bash
pip install amd-quark==0.13
```

The scripts in this bundle require **amd-quark 0.13**, which VAI 6.4 and
nightly align on. Earlier releases (including 0.12 and 0.12post1) are not
supported and are rejected at startup.
`mixed_precision_quantize.py` prints the version it resolved.
`vai-mx6-quant` runs best on amd-quark 0.14, the first release with the Quark
embedded contrib (Deep Quantization, FP32 tail selection); it checks the
installed version itself and offers the install when 0.14 is missing.

> **Note**: Never go hunting elsewhere on the filesystem for Quark, and never
> create a side `.venv` for it — mixing a separate Quark environment with the
> Vitis AI one is what this skill deliberately avoids.

`--adaround` is **off by default** (see [AdaRound Fine-Tuning](#adaround-fine-tuning-opt-in-final-stage-only))
and never used for the baselines or exploration loop — only check PyTorch
importability when you are actually about to run that opt-in final-stage pass:

```bash
python -c "import torch" 2>/dev/null
```

If this fails, don't install PyTorch on your own initiative — ask the user,
same as for a missing Quark, or skip the AdaRound pass and report the final
plain-PTQ model if the user prefers not to install it.

---

## Parse Arguments

This skill expects arguments in this form:

```
--model <onnx_model> [--t <activate_path>] [--config <quark_config.json>] --device <device-id> [--target-accuracy <metric>] [--accuracy-metric map|f1|top1|top5|topk|pass_rate|psnr|auto] [--max-accuracy-drop <float>] [--accuracy-threshold <float>] [--max-perf-regression <float>] [--atol 0.015] [--rtol 0.01] [--mode full|vint8|dry-run|requantize] [--stage compile|exec] [--explore] [--calibration-data <path>] [--image-layout auto|nchw|nhwc] [--image-color rgb|bgr|gray] [--image-scale <float>] [--image-mean <f...>] [--image-std <f...>] [--image-resize stretch|center_crop] [--edge-quant none|input|output|both] [--edge-quant-auto] [--adaround | --no-adaround] [--plugin <name> [plugin-args...]]
```

Extract from `$ARGUMENTS`:
- `--model <path>`: **(MANDATORY)** Path to input ONNX model (.onnx or .onnxtxt)
- `--t <path>`: **(OPTIONAL)** Path to a Vitis AI environment activate script, used for the compile / board steps. Provide this only when the Vitis AI Python environment is NOT already on the shell. Omit it when the environment is pre-provisioned (e.g. inside the Vitis AI Docker container, where `flexml` and the `VitisAIExecutionProvider` are already importable). See [Environment Setup Convention](#environment-setup-convention).
- `--config <path>`: **(OPTIONAL)** Path to Quark JSON configuration preset
- `--device <device-id>`: **(REQUIRED for any compile; no default)** The exact
  target device, e.g. `ve2-xc2ve3858`. The family tokens `stx` / `ve2` are still
  accepted for backward compatibility, as are the undocumented shorthands
  (`t50`, …). Whatever is given is written verbatim into `vaiml_config.device`
  and forwarded unchanged to every sub-skill — this skill never defaults,
  re-maps or switches it. See
  [Target Device](#target-device-required-exact-never-overridden-mandatory).
- `--target-accuracy <metric>`: **(OPTIONAL)** Target accuracy metric (e.g., "map>0.99")
- `--max-accuracy-drop <float>`: **(ASK THE USER IF ABSENT; usual value 0.01)** The accuracy budget: the largest acceptable drop below an exact match with FP32. Establish it before quantizing — see [Accuracy Budget: Ask First](#accuracy-budget-ask-first-mandatory). It is a budget to **spend on performance**, not a ceiling to stay far below — see [Spend the Accuracy Budget on Performance](#spend-the-accuracy-budget-on-performance-mandatory). `mixed_precision_quantize.py --max-accuracy-drop` computes `floor = perfect_score - drop`, where the perfect score is what FP32 scores against itself: 1.0 for `map`, `f1`, `top1`, `top5` and `topk` (so `0.01` = within 1%), and 100 for `pass_rate`, which is in **percentage points** (so `1.0` = within 1%; `0.01` would demand 99.99%). These script metrics compare the quantized model with FP32's own outputs. A budget the user stated on a **task metric** (COCO mAP, ImageNet top-1/top-5 **accuracy**, ...) is not one of them: it is checked in the user's eval pipeline, against both models, with `floor = fp32_task_metric * (1 - drop)` — see step 4 of [Accuracy Budget: Ask First](#accuracy-budget-ask-first-mandatory). Never forward a task-metric budget number to `--max-accuracy-drop` unchanged.
- `--max-perf-regression <float>`: **(OPTIONAL, default: 0.10)** The largest predicted NPU slowdown, as a fraction, that the delivered model may have against the fastest [performance baseline](#performance-baselines). Forward it to `mixed_precision_metrics.py perf-guard --max-regression`. See [Performance guard](#performance-guard).
- `--atol <float>`: **(OPTIONAL, default: 0.015)** Absolute tolerance for output comparison
- `--rtol <float>`: **(OPTIONAL, default: 0.01)** Relative tolerance (percent) for output comparison
- `--accuracy-metric <auto|pass_rate|psnr|map|f1|top1|top5|topk>`: **(OPTIONAL, default: `map`)** Metric that decides whether a quantized model is acceptable. `top1` / `top5` score a classification head as the share of samples whose FP32 top-1 class is among the quantized model's top 1 / top 5 classes; `topk` scores both and requires both to pass. These are **agreement with FP32, not top-K accuracy**: they never see a label, so a user's top-1/top-5 accuracy budget is still checked in the user's own eval pipeline, never substituted by them. Name `top1` or `top5` alone only when the user asked for that one metric; otherwise a classifier is scored on `topk`. mAP is the default criterion because it is the only one that scores the output a detector actually produces; left unset it degrades — saying why — to a metric the model and sample set support (`topk` for a classifier, `f1` for a detector with fewer than 10 evaluation samples, `pass_rate` for outputs whose values are consumed directly). Naming a metric is binding: a stated choice is never silently replaced. `auto` resolves from the reference model's output shapes. Forward it to `mixed_precision_quantize.py --evaluate --accuracy-metric`, and only when the user named one. See [Selecting the Accuracy Metric](#selecting-the-accuracy-metric).
- `--accuracy-threshold <float>`: **(OPTIONAL, per-metric default)** Absolute floor for `--accuracy-metric`: 0.99 for `map` (fraction of the FP32 mAP@0.5:0.95 retained), 0.95 for `f1`, 0.99 for `top1` / `top5` / `topk` (for `topk` the floor applies to top-1 and top-5 agreement alike), 99.0 for `pass_rate`, 30.0 dB for `psnr`. Use it when the user stated a minimum rather than a permitted drop; it is mutually exclusive with `--max-accuracy-drop`. Forward this value to every helper script that evaluates accuracy (`mixed_precision_quantize.py --accuracy-threshold`, and `compare_accuracy.py --pass-rate` when the metric is `pass_rate`); never hard-code a threshold. The defaults measure closeness to the FP32 reference; they are **not** a substitute for a user-approved budget.
- `--mode <full|vint8|dry-run|requantize>`: **(OPTIONAL, default: full)** Execution mode. Use `vint8` for a plain INT8-only quantization with no BF16 baseline and no mixed-precision exploration (see [`--mode vint8` in detail](#--mode-vint8-in-detail)). **Infer `vint8` when the user asks for "simple/plain/just INT8" without mentioning accuracy targets or mixed precision**, and say that you did. Keep the `full` default when the user asks for exploration ("explore all the nodes", "find the best mix", an accuracy target) — but `full` is still a **VINT8 + FP32** flow: the BF16 baseline it runs in Phase 1 is a reference number, never the shape of the delivered config (see [Mixed-Precision Default](#mixed-precision-default-vint8--fp32-mandatory)). `dry-run` is compile-free and side-effect free (see [`--mode dry-run` in detail](#--mode-dry-run-in-detail)).
- `--stage <compile|exec>`: **(OPTIONAL, default: compile)** Stage to execute. **Ignored in `--mode dry-run`**, which never compiles; report that it was ignored if the user passed it.
- `--explore`: **(OPTIONAL)** Enable exploration mode to find optimal configuration. Ignored in `--mode vint8`.
- `--calibration-data <path>`: **(OPTIONAL)** Calibration data: `.npy`/`.npz`
  tensors, image files (`.png`, `.jpg`, `.bmp`, `.webp`, `.tif`, `.ppm`), or a
  directory containing them. One image = one calibration sample; images are
  only accepted for single-input models. Arrays are cast to each graph input's declared ONNX
  dtype, so an `.npz` key may hold any numeric type as long as it is convertible. Non-float
  inputs (`int64` token ids, `bool` attention/padding masks) are preserved as-is; they are
  never silently converted to `float32`. If ORT fails calibration with
  `Unexpected input data type. Actual: (tensor(float)), expected: (tensor(bool))`,
  the `.npz` is missing that input and a random sample was substituted — supply
  every model input in the calibration archive.
- `--image-layout <auto|nchw|nhwc>`, `--image-color <rgb|bgr|gray>`,
  `--image-scale <float>`, `--image-mean <f...>`, `--image-std <f...>`,
  `--image-resize <stretch|center_crop>`: **(OPTIONAL)** Preprocessing applied
  to image calibration data. The tensor is
  `(pixels * scale - mean) / std`, with pixel scale defaulting to `1/255`.
  Match these to the training preprocessing, otherwise calibration ranges are
  wrong and INT8 accuracy drops.
- `--edge-quant <none|input|output|both>`: **(OPTIONAL, default: none)** Control edge quantization in runtime:
  - `none`: No edge quantization (Q/DQ at boundaries become NPU kernels, equivalent to `edge-dtype-conversion=npu`)
  - `input`: Enable only input-side quantization in RT (`input-quantization-in-rt=1` or `edge-dtype-conversion=auto`)
  - `output`: Enable only output-side dequantization in RT (`output-dequantization-in-rt=1`)
  - `both`: Enable both input and output (`edge-dtype-conversion=cpu`)
- `--edge-quant-auto`: **(OPTIONAL)** Automatically detect whether edge quantization is beneficial by compiling twice (with and without) and comparing kernel counts
- `--adaround` / `--no-adaround`: **(OPTIONAL, skill default: disabled)** Whether to run AMD Quark's AdaRound weight-rounding fine-tuning (requires PyTorch; see [AdaRound Fine-Tuning](#adaround-fine-tuning-opt-in-final-stage-only)). Off by default, and never applied to the Phase 1 baselines or the Phase 2/3/7 exploration loop — those always use plain PTQ, since AdaRound multiplies per-iteration quantization time and most models reach their accuracy target without it. It is reserved for a single **opt-in final-stage pass** over the already-selected config: pass `--adaround` up front if you want it tried regardless, or let the skill offer it only once exploration converges on a final config that still misses the accuracy gate.
- `--plugin <name> [plugin-args...]`: **(OPTIONAL)** Invoke an optional plugin skill by name (see [Plugin Skills](#plugin-skills)). The plugin is discovered at runtime; any arguments after the name are passed through to the plugin's own sub-commands/options.

## Target Device: Required, Exact, Never Overridden (Mandatory)

`--device` names the **exact part** the model is being compiled for. The value
the user supplies is **authoritative**:

- It is written **verbatim** into `vaiml_config.device` of every
  `vitisai_config.json` this skill generates or updates.
- It is forwarded **unchanged** to every sub-skill and plugin that needs a
  device (`vai-fe-args`, `vai-partition-analysis`, `vai-mx6-quant`,
  `vai-mha-quant-pattern`, `vai-compiler-options`, experimental plugins).
- It is **never** defaulted, re-mapped, or switched — not by this skill, not by
  any sub-skill. See [Never switch the device](#never-switch-the-device).

### Accepted forms

| Form | Example | What lands in `vaiml_config.device` |
|------|---------|-------------------------------------|
| **Full VAIML device ID** — preferred | `ve2-xc2ve3858` | `ve2-xc2ve3858` (verbatim) |
| **Family token** — accepted for backward compatibility | `ve2`, `stx` | `ve2` / `stx` (verbatim) |
| **Shorthand** | `t50` | the full ID it resolves to (`ve2-xc2ve3858`) |

A **family token** does not pin a part. Accept it, pass it through unchanged,
and — in interactive mode only — note once that a full device ID is more precise
and offer the table below. Do not refuse the run and do not substitute a part
for the user.

### Supported devices (VAI 6.3+)

| Part | VAIML device ID | Shorthand |
|------|-----------------|-----------|
| XC2VE3858 | `ve2-xc2ve3858` | `t50` |
| XC2VE3804 | `ve2-xc2ve3804` | `t48` |
| XC2VE3558 | `ve2-xc2ve3558` | `t20` |
| XC2VE3504 | `ve2-xc2ve3504` | `t18` |
| XC2VE3358 | `ve2-xc2ve3358` | `t10` |
| XC2VE3304 | `ve2-xc2ve3304` | `t08` |

Shorthands are accepted but **not advertised**: resolve them silently to the
full ID, echo the resolved ID back once, and use the full ID everywhere
downstream. Present the `ve2-xc2ve*` column — not the shorthand column — when
listing choices to a user.

This table is not a whitelist: newer or product-specific IDs (including
`stx` parts) that the installed Vitis AI EP accepts are passed through unchanged. The authoritative lists are [Supported Devices for Compilation](https://www.amd.com/en/products/adaptive-socs-and-fpgas/versal/gen2/ai-edge-series.html#product-table).

### Resolution rules

1. **No default.** There is no fallback device — in particular, never assume
   `ve2`, `stx`, or any specific part.
2. **`--device` given** → resolve a shorthand to its full ID, otherwise take the
   string verbatim. Echo the resolved value back before the first compile.
3. **`--device` omitted, a `vitisai_config.json` was supplied** → take `device`
   from that config and report where it came from.
4. **`--device` omitted, interactive user** → **ask**, offering the device IDs
   from the table above:

   > "Which device are you targeting? Give the VAIML device ID, e.g.
   > `ve2-xc2ve3858`."

5. **`--device` omitted, headless (no interactive user)** → **fail immediately**
   with a clear message, before quantizing or compiling anything:

   > `ERROR: --device is required. Pass the VAIML device ID (e.g.`
   > `ve2-xc2ve3858). There is no default device.`

   Do not pick a device to keep going.

Quantization itself (Quark) does not depend on the device; only the compile and
board phases do. So in `--mode dry-run`, or when the user has explicitly
declined compilation, the device may stay unresolved — ask for it (or fail) at
the point where a `vitisai_config.json` is first needed, not earlier.

### Deriving capabilities from the device

Format support is a property of the device **family**, which is read off the
device string — never by rewriting it:

| Device string | Family | Formats |
|---------------|--------|---------|
| `stx`, `stx-*` | STX (Strix) | BF16, VINT8, mixed BF16/VINT8 |
| `ve2`, `ve2-*` (`ve2-xc2ve3858`, …) | VE2 | the above **plus** FP16 and block-float (MX6/MX9) |

So `ve2-xc2ve3858` selects FP16 / `enable_f32_to_f16_conversion` exactly as bare
`ve2` does, while the config still carries the full part.

### Never switch the device

**No phase, sub-skill, or plugin may change the device.** Specifically: never
override `stx` to `ve2` (or the reverse), and never swap one `ve2-*` part for
another, even when a chosen quantization format is unsupported on the user's
device.

When a format or pattern does not apply to the user's device — e.g. MX6/MX9
block-float or FP16 on STX — **report it as not applicable and stop that
pathway**:

> ⚠ `<format>` is not supported on `<device>`. Not applying it.
> Options: (a) continue with a format this device supports (BF16 / VINT8 /
> mixed VINT8+FP32), or (b) re-run with a device that supports `<format>`
> (any `ve2-*` part).

Choosing between those options is the **user's** decision. Present it; do not
make it for them by editing the device.

## Environment Setup Convention

The **whole workflow runs in a single environment**: a Vitis AI installation
provides `quark` for quantization together with `flexml` and the
`VitisAIExecutionProvider` for compilation and board execution. There is no
separate quantization venv and no environment hand-off between phases.

This skill supports two deployment models for that environment:

1. **Sourced environment**: the user passes `--t <path>` and every shell the
   skill runs must `source <path>` first.
2. **Pre-provisioned environment** (e.g. the Vitis AI Docker container): the
   Python packages and binaries are already on `PATH` / `PYTHONPATH`. `--t` is
   NOT provided; no sourcing is needed.

Wherever this document shows `<ENV_SETUP>` inside a bash snippet, expand it as
follows:
- If `--t <path>` was provided: emit `source <path>`; otherwise emit nothing for
  that part.
- Always append the `XDG_CACHE_HOME` / `TMPDIR` exports described in
  [Cache and Temp Directories: Ask First](#cache-and-temp-directories-ask-first-mandatory).

**Do NOT auto-detect or guess an activate script.** If `--t` is absent, trust
that the calling shell already has `python3 -c "import flexml, quark"` working.
Searching the filesystem for an environment to source is a bug, not a fallback.

## Accuracy Budget: Ask First (Mandatory)

Quantization trades accuracy for speed. How much accuracy may be traded is a
decision about the product, not about the toolchain, so the skill does not get
to make it. **Establish the budget before Quark runs** — a threshold agreed
after seeing the result is not a budget, it is a rationalisation.

1. **Identify the task metric.** Take it from the user's eval pipeline, not
   from the tensor shapes: the eval script already encodes what this model is
   scored on (mAP, NDS, top-1, IoU, word error rate, PSNR, ...). The
   `--accuracy-metric` this skill applies only decides how *this skill*
   compares two models on CPU; it is a proxy, not the task metric — even when
   both are called mAP, since the skill scores the quantized model against the
   FP32 model's own detections rather than against labelled ground truth.

2. **Ask the user for the budget**, naming the metric you just identified:

   > "This model is scored on <metric>. What is the largest drop from the FP32
   > baseline you are willing to accept — for example 1% of <metric> — or is
   > there an absolute minimum <metric> the quantized model has to reach?"

3. **Record it before quantizing**, in the run's notes and on the command line:

   ```
   mixed_precision_quantize.py ... --require-accuracy-budget \
       --max-accuracy-drop <drop>
   ```

   `--require-accuracy-budget` refuses to start when no budget was stated, so
   the check cannot be skipped by forgetting it. Use `--accuracy-threshold`
   instead when the user gave an absolute floor rather than a drop.

4. **Check the budget on the scale it was stated on.** Every metric this script
   reports compares the quantized model against the FP32 model's *own* outputs,
   so FP32 scores 1.0 (`map`, `f1`, `top1`, `top5`, `topk`), 100 (`pass_rate`,
   in percentage points) or infinity (`psnr`).
   `--max-accuracy-drop` is a drop from that exact match, which for `map` means
   a share of the FP32 mAP: `0.01` asks for 99% of it to be retained.

   A budget on the **real task metric** — "within 1% of the FP32 COCO mAP",
   "top-1 and top-5 each at most 1% below FP32 on ImageNet" — is a different
   scale and must not be handed to this script. Score the FP32 model and the
   quantized model with the user's own eval pipeline, on the same dataset and
   sample count, and compare there. The drop is **relative to the FP32 value**:

   ```
   floor = fp32_task_metric * (1 - max_drop)
   accept iff quantized_task_metric >= floor   # for every metric the user named
   ```

   If the user states the budget in absolute points ("at most 0.5 top-1
   points"), convert it once, `max_drop = points / fp32_task_metric`, and record
   both. A budget set against one pipeline and checked against another measures
   nothing.

5. **The budget decides success.** Report the quantization as successful only
   when the gate passes. If it fails, continue mixed-precision exploration or
   report failure — never present a model that missed the budget as a result,
   however good its other numbers look.

6. **Headless (no interactive user): stop.** Report that no accuracy budget was
   supplied and what the FP32 baseline measured, and let the caller re-run with
   a budget. Do **not** invent an acceptable drop, and do not fall back to the
   built-in defaults and call the outcome a pass.

> The per-metric defaults (`pass_rate` 99.0, `psnr` 30 dB, `map` 0.99, `f1`
> 0.95, `top1`/`top5`/`topk` 0.99) answer a different question: *does the quantized model still behave
> like its FP32 reference?* They say nothing about whether the remaining loss
> is acceptable for the task. `print_accuracy_report` labels a verdict reached
> on a default as `BUILT-IN DEFAULT, not approved by the user` — treat that
> label as an unfinished run.

## Spend the Accuracy Budget on Performance (Mandatory)

The budget is what the user lets the skill trade for speed. A model delivered
at a 0.4% drop against a 1% budget left performance unclaimed; a model that is
slower than not quantizing at all wasted the budget. Both have happened on VE2:
three models within 0.56-0.96% of FP32 — each passing its 1%
budget — ran 19-39% slower on the board than the models they were meant to
replace, because the search stopped at the first passing config and never
looked at what the compiler made of it.

The objective is therefore **the fastest model whose accuracy is within the
budget**. Speed is predicted from the post-partitioning compile
(`vai-partition-analysis`, which writes `perf_factor` into `metrics.json`), not
from counting INT8 nodes. More INT8 is not automatically faster: every new
island boundary adds Q/DQ kernels and re-layouts, and on attention-heavy models
that overhead can exceed what INT8 saves (DINO ViT-B/16: 295 Q/DQ kernels made
the mixed model +35.7% slower than the unquantized model run as BF16).

### Performance baselines

Compile these in Phase 1, next to the accuracy baselines:

| Baseline | What it is | Why |
|---|---|---|
| `fp32_npu` | The **unquantized FP32 model**, compiled with `enable_f32_to_bf16_conversion` (`enable_f32_to_f16_conversion` on VE2) | What the user gets without quantizing. Always within budget |
| `vint8` | The full VINT8 model | The performance ceiling against the fastest of `fp32_npu` and reference (never `vint8`, which is the ceiling) |
| `reference` | The user's existing quantized model, when there is one (e.g. the regression's INT8 model the run is meant to replace) | What a latency regression is judged against |

The Quark `full_bf16.json` model is an **accuracy** reference only. Its
`Cast(to=BFLOAT16)`/`Cast(to=FLOAT)` pairs fragment the compile (100-230 NPU
partitions on selected models), so its `perf_factor` says nothing about
how fast BF16 runs. Never use it as a performance baseline.

### Spending the budget

Once a config meets the gate (see [Exploration Mode](#exploration-mode)), do not
stop there. Take the headroom on the binding metric — the one closest to its
floor, `headroom = value - floor` — and refine while it is larger than the
evaluation noise (one sample, `1/N` of an N-sample set):

1. Consider two kinds of move, one group at a time (a repeated block is one
   group, see [Validate Patterns Across the Model](#step-4-validate-patterns-across-the-model)):
   - **return an FP32 group to INT8** — the compute-heavy ones first: Conv,
     Gemm and MatMul with weights, highest spatial resolution first. On VE2,
     token-major linears are not candidates, see
     [Red flag 4](#red-flag-4-an-int8-linear-on-token-major-activations-ve2);
   - **return a small INT8 island to FP32** — an island with FP32 on both sides
     pays two boundaries for little compute; dropping it cannot cost accuracy.
2. Re-quantize, re-evaluate, compile to `partition-mlir`, and record
   `metrics.json` (`mixed_precision_metrics.py variant`).
3. Keep the move only if the gate still passes **and** the compile is cheaper
   than the current best (`perf-guard --candidate <move> --baseline <best>
   --max-regression 0` exits 0 and reports a negative `predicted_regression`).
4. Stop when no move is kept, when the headroom is within noise, or at the
   iteration cap. There is **one** cap, `min(50, total_compute_layers)`
   iterations, shared with the exclusion loop and counted across both:
   every exclusion iteration spent reaching the gate is one fewer available
   here. The two loops do not each get their own 50.

Deliver the cheapest gate-passing candidate; at equal cost, the more accurate.
Report how much of the budget it used.

### Performance guard

Before delivering a mixed-precision model, gate it against the performance
baselines:

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" perf-guard \
    --candidate <variant>/final --baseline fp32_npu [--baseline reference] \
    --max-regression <--max-perf-regression, default 0.10>
```

Each `--baseline` is a variant dir, its `metrics.json`, or a compile log, so a
reference compiled elsewhere (e.g. a regression run's log) can be used as is.
Exit 0 = not predicted slower than the limit; 1 = predicted slower than the
fastest baseline by more than the limit; 2 = a compile is missing or has no AIE
statistics — not a pass, compile it. The prediction is the ratio of what the
compiler generated,
`npu_cost = partitions * (weighted ICCs + 2 * weighted TGs + weighted pseudo-ops)`.
On the three selected models it predicted +67%, +21% and +27% for board
NPU-time regressions of +39%, +20% and +33%: it ranks candidates, it does not
measure milliseconds.

On exit 1:

- **Slower than `fp32_npu`**: quantizing made the model slower. Keep spending
  the budget; if no candidate passes the guard, deliver the FP32 model (run as
  BF16/FP16 by the compiler) and say why.
- **Slower than a `reference` that meets the budget**: the reference is better
  on both axes. Keep spending the budget; if no candidate passes, recommend the
  reference.
- **Slower than a `reference` that misses the budget**: a trade-off, not a
  defect. Report both points (accuracy and predicted cost) and let the user
  choose; headless, deliver the in-budget candidate with its predicted
  regression in the report.

Never deliver a model that fails the guard without saying so.

## Cache and Temp Directories: Ask First (Mandatory)

Quark writes large intermediate artifacts while quantizing. By default these are
stored in `~/.cache` and `/tmp`, which may NOT provide sufficient space on some machines. Since Quark (and the rest of the toolchain) reads the standard `XDG_CACHE_HOME` and `TMPDIR` environment variables, we should ensure that
these are set before quantizing.

In the case that these environment variables have not been exported in the calling shell: **ask the user where these should point**:

> "Where should Quark write its cache data? Provide a path
> on a filesystem with sufficient free space."

> "Where should Quark write its temporary data? Provide a path on a
> filesystem with sufficient free space."

Resolution rules:
- Create the directories if missing (`mkdir -p`) and verify that they are writable.
- Check free space with `df -h <dir>` and warn the user if it is under 50 GB.
- Check the filesystem type with `df -T <dir>`. If `TMPDIR` is on `nfs`,
  `nfs4`, `cifs` or another network filesystem, tell the user and prefer local
  disk when they allow it. On NFS, removing a temporary directory that still
  has an open file fails (`OSError: [Errno 39] Directory not empty`, from the
  hidden `.nfsXXXX` file). `mixed_precision_quantize.py` ignores these cleanup
  errors during quantization and prints a warning, so a finished calibration or
  AdaRound run is not lost; other tools started directly may still crash.
- **Headless (no interactive user):** don't block — keep whatever
  `XDG_CACHE_HOME` / `TMPDIR` the shell already has and report the values.
- Do not accept silently the `~/.cache` + `/tmp` defaults.

Once resolved, export both in **every** shell the skill opens (this is part of
the `<ENV_SETUP>` expansion above):

```bash
export XDG_CACHE_HOME=<cache-dir>
export TMPDIR=<tmp-dir>
```

Before the first compile, verify the toolchain is usable:

```bash
<ENV_SETUP>
python3 -c "import onnxruntime as ort; \
  assert 'VitisAIExecutionProvider' in ort.get_available_providers(); print('VitisAI EP OK')"
```

If that fails, **STOP and ask the user** how the Vitis AI environment should be
set up (or for the correct `--t` activate script) rather than hunting for one.

The VAIML frontend/partitioner also expects these knobs, so export them in the
compile shell:

```bash
export DEBUG_VAIML_PARTITION=2
export DEBUG_LOG_LEVEL=info
export BF16_SELECT=True
export ADD_TARGET_TO_CFG=True
```

## Board Execution: Ask First (Mandatory)

**Before running any part of the workflow, establish whether the user wants to
execute on a board and how.** Do not defer this to the end of Phase 6 — the
answer determines whether accuracy can be confirmed on real hardware or only
estimated on CPU. Ask:

> "Do you want to run the quantized model on a board?
>  1. **No** — compile only; accuracy is validated on CPU against the FP32 reference.
>  2. **Yes** — tell me how to reach and run on your board (host, credentials/SSH
>     config, board type, and the script/harness/command you use), and I will use that.
>  3. **Yes, using the bundled board-run script** — only available if
>     `run_on_board.py` is present next to this skill in the bundle."

Resolution rules:
- Check whether `run_on_board.py` exists in the scripts folder of the
  `vai-custom-op-implementation` skill. **Only offer option 3, and only mention
  `run_on_board.py` at all,
  when that file is actually present.** It is not part of every installation.
- If the user picks option 2, capture the exact command/harness now and use it
  verbatim in Phase 6 — do not guess a board command.
- If the user picks option 1, say plainly that accuracy claims will rest on CPU
  reference comparisons only, and that on-hardware behavior is unverified.
- **Headless (no interactive user):** don't block — proceed compile-only and
  report that board execution was not performed.

## Static Shape Preservation (Mandatory)

The VAIML compiler requires all tensor shapes to be fully static (no dynamic
dimensions). When the input model has only static shapes, the quantized output
model **must** also have only static shapes.

> The graph-surgery steps described below apply **only** within the permitted
> exceptions of the [Model Modification Policy](#model-modification-policy-mandatory)
> (the `vai-quark-op-registration` skill, the ViT MHA-MX9 pipeline, the MX6
> SiLU gate BFP removal and the MX6 UINT8 input preparation). They are **not** a
> license to hand-edit models in the general case — outside those exceptions,
> shape/precision problems are fixed by adjusting the Quark config and
> requantizing, not by editing the graph.

> **RULE**: Never introduce dynamic or unranked tensor dimensions during
> quantization. If the input model has shape `[1, 1024, 1536]`, every
> intermediate and output tensor in the quantized model must also have fully
> resolved static shapes. Violating this causes the VAIML frontend to emit
> `WARNING: [VAIML-FRONTEND 2018] Operation/s with NON-STATIC SHAPE have been
> detected in MODEL` and crash during ONNX-to-TOSA lowering.

**Checks to enforce**:
1. After every graph surgery step (node insertion, removal, rewiring), run
   `onnx.shape_inference.infer_shapes(model, data_prop=True)` to propagate
   shapes through the modified graph.
2. After saving the final model, verify no tensor has unknown dimensions:
   ```python
   for vi in model.graph.value_info:
       shape = vi.type.tensor_type.shape
       for dim in shape.dim:
           assert dim.dim_value > 0, f"Dynamic dim in {vi.name}"
   ```
3. Custom ops (`com.amd.quark` domain) are not handled by
   `onnx.shape_inference`. After inserting any `com.amd.quark` quantization
   nodes, manually propagate shapes: output shape = first input shape.
4. When splitting, slicing, or reshaping weight tensors (e.g., QKV split),
   compute the output shapes explicitly from the input tensor dimensions —
   never use `-1` or symbolic dimensions.

## Default Tolerances

These tolerances are the standard acceptance criteria for **regression-type**
models (where output values are directly consumed) — that is, for the models
the default `map` criterion does *not* apply to:
- **atol**: 0.015 (absolute tolerance)
- **rtol**: 0.01 (1% relative tolerance)
- **pass rate**: 99.0% (minimum share of elements within atol/rtol; override with `--accuracy-threshold`)
- **PSNR threshold**: 30 dB (for models whose output values are consumed directly, e.g. segmentation masks, super-resolution pixels, embeddings)

Users may override these, but the defaults represent industry-standard acceptance
criteria for quantized model deployment on NPU.

**These tolerances do NOT apply to classification models.** For classification,
the pass/fail criterion is argmax preservation (top-1 or top-k match). A
classification model with PSNR=10 dB but correct top-1 is a PASS; a regression
model with PSNR=25 dB is a FAIL regardless of argmax. Always check the task
type first (Phase 0, step 3) before applying any threshold.

**They do NOT apply to detection models either** — those are gated on `map`,
which is the default criterion. See
[Selecting the Accuracy Metric](#selecting-the-accuracy-metric).

## Selecting the Accuracy Metric

Phase 0 classifies the model's task type; that classification picks the metric
that every later pass/fail decision uses. All four metrics live in
`mixed_precision_accuracy_tools.py` and are driven through
`mixed_precision_quantize.py`, so there is one place to get it right:

```
[--accuracy-metric <auto|pass_rate|psnr|map|f1|top1|top5|topk>] [--accuracy-threshold <float>] --evaluate
```

**The default criterion is `map`.** It is the only one of the four that scores
what a detection model actually emits — the decoded boxes — rather than the
raw tensor they are read out of, so wherever it can be scored it is the metric
to gate on. Pass no flag and mAP is what you get.

mAP is not always computable, and the script says so rather than quietly
scoring something else. Two things rule it out before anything is evaluated:

| Why mAP cannot be scored | What the default gates on instead |
|--------------------------|-----------------------------------|
| The model exposes no detection head — a classifier, a regression model, a generator | `topk` for a class axis, `pass_rate` for outputs whose values are consumed directly. mAP does not apply to these models and nothing is lost |
| The model *is* a detector but fewer than 10 evaluation samples were given | `f1` in detection mode. **mAP is the more suitable criterion here**: it sweeps IoU 0.50:0.05:0.95 and rewards correct score ranking, which is most of what quantization damages. Re-run with ≥10 representative samples to gate on it |

A third case — the model is a detector, but the FP32 reference finds nothing on
the inputs given, which is what random tensors produce — is **refused, not
substituted**. No element-wise metric can stand in: a detector that has stopped
detecting scores well on `psnr` and `pass_rate` alike, so a number produced
from such an input set would not mean anything. Pass real samples.

Naming a metric is **binding**. `--accuracy-metric map` on a model with no
detection head fails the run rather than falling back, and
`--accuracy-metric psnr` on a detection head is refused outright. The default
is advisory; a stated choice is not.

| Task type | `--accuracy-metric` | Default threshold | Meaning |
|-----------|---------------------|-------------------|---------|
| **Detection** | `map` (the default) | 0.99 | Fraction of the FP32 model's own mAP@0.5:0.95 that the quantized model retains |
| **Detection**, ranking-free | `f1` (`--f1-mode detection`) | 0.95 | Precision/recall F1 over decoded boxes matched at `--f1-iou` |
| **Classification** | `topk` (the classifier default) | 0.99 | Top-1 **and** top-5 agreement with the FP32 reference; both must pass. **Agreement, not top-K accuracy**: no label is ever seen, so a top-1/top-5 accuracy budget is still checked in the user's own eval pipeline |
| **Classification**, one top-K | `top1` / `top5` | 0.99 | Share of samples whose FP32 top-1 class is in the quantized top 1 / top 5. Name one alone only when the user asked for that single metric; also agreement, not accuracy |
| **Classification**, F1 | `f1` (`--f1-mode classification`) | 0.95 | Top-1 agreement with the FP32 reference (micro-F1 == accuracy for single-label) |
| Regression / generation | `pass_rate` | 99.0 | % of elements within `atol`/`rtol`, taken over the **worst** output |
| Regression, value-domain | `psnr` | 30.0 | dB, taken over the worst output |

`--evaluate` is **on by default whenever `--calibration-data` is given**, which
is exactly when the score can be trusted. Do not turn it off: a quantization
run that reports no accuracy number has not been checked at all. Pass
`--no-evaluate` only when you are deliberately producing an artifact to score
later.

Element-wise metrics are **refused** on a model that exposes a detection head.
The script raises rather than warning, because such a score is not merely
imprecise: a detector that has stopped detecting entirely still passes it.

### The `map` threshold is strict on purpose

`map` scores how closely the quantized model's *detection set* agrees with the
FP32 model's, so it is sensitive to borderline boxes being reordered even when
the model is numerically excellent. The 0.99 default therefore demands near
identity and a healthy model can legitimately miss it — measure the FP32-vs-
quantized agreement a known-good INT8 model of the same family achieves and
pass that as `--accuracy-threshold`, rather than treating the default miss as
a defect or lowering the bar until something passes.

Use the metric for what it is reliable at: **ranking candidates against each
other**. The checks that catch an outright broken model do not depend on this
threshold at all — see the detection-collapse guard below.

### Detection collapse overrides the metric

Whatever the metric reads, a quantized model that returns (almost) none of the
reference's detections is a failure. `--evaluate` reports this separately as
`DETECTION COLLAPSE` and fails the run independently of
`--accuracy-threshold`, so the verdict does not depend on the threshold being
well tuned. The usual cause is a bounded activation sharing one coarse scale
with a wide-range branch — see [Red flag 2](#red-flag-2-too-much-quantized).

### Raw heads with an objectness channel

A raw head is either `4 + num_classes` channels, where the class scores are
absolute, or `4 + 1 + num_classes`, where they are *conditional* and only
meaningful once multiplied by the objectness channel. Nothing in the tensor's
shape distinguishes the two without knowing the class count.

Reading the gated layout as the plain one drops the gate, so conditional
probabilities — which sit near 1.0 for plenty of background anchors — clear the
score threshold on their own, the detection budget saturates at
`--map-max-det`, and the resulting mAP is dominated by boxes no user would ever
see. `--map-objectness auto` (the default) infers the layout from how many
anchors each reading leaves above the threshold, pooled over all FP32 reference
samples, and reads the quantized model's head the same way; override it with
`yes`/`no` if a model's head is unusual. The report names the reading it used
(`boxes: ...; scores gated by objectness`).

### Raw heads exported without their decode

The four box columns of a raw head are centre and size in input pixels only
when the decode is part of the graph. A head exported without it gives
something else: an anchor-free head (YOLOX, e.g. a `(1, 33600, 85)` output of a
1280x1280 model) gives per-anchor offsets from its grid cell and log sizes, in
units of the pyramid level's stride; an anchor-based head (YOLOv5/v7 exported
without decode) gives offsets whose sizes also need the anchor priors. Read as
pixels, every box lands within a few pixels of the image's top-left corner, and
`map` / detection `f1` score boxes that have nothing to do with the detections
(the Cookbook MX6 YOLOX-l scored 0.16 of FP32 that way while keeping 94% of its
real COCO mAP).

`--map-box-format auto` (the default) tells them apart, in this order:

1. Every box column within [0, 1]: **normalized** boxes (centre and size as a
   share of the input, e.g. RT-DETR's sigmoid boxes). They are read as they
   are; IoU and NMS do not depend on the scale. The offsets and log sizes of a
   grid head leave [0, 1], so they never land here.
2. Over all anchors, the centres of a pixel-space head spread over the image,
   while grid offsets stay near zero. A median centre beyond 10% of the input
   size from the corner: **pixels**.
3. Otherwise:

| Head | What `auto` does |
|---|---|
| One anchor per cell of a stride pyramid (8/16/32, or 8/16/32/64) on the input size: anchor-free, YOLOX | Decodes it, `(offset + cell) * stride` and `exp(log size) * stride`, and reports `boxes: grid offsets and log sizes, decoded over strides ...` |
| Several anchors per cell: anchor-based, YOLOv5/v7 without decode | Stops with an error (exit 2): the anchor priors are not in the tensor |
| No pyramid fits | Stops with an error (exit 2) naming the anchor count and input size |

The input size is read from the evaluation samples (NCHW or NHWC image input).
Override with `--map-box-format grid` (and `--map-strides 8,16,32` for another
pyramid) or `--map-box-format pixels`. For an anchor-based head, export the
model with its decode in the graph, or score it in the model's own eval
pipeline. On the stop, no score is reported: do not iterate the quantization
on it.

How the metric is settled when none is named:

| Reference output | Metric | Note |
|------------------|--------|------|
| A detection head — `(1, 4 + num_classes, num_anchors)`, its transpose, or decoded `(1, N, 6)` — with ≥10 evaluation samples | `map` | The default criterion |
| The same head with fewer than 10 samples | `f1` (detection) | mAP is the better criterion; the run says so and names the sample count needed |
| A trailing class axis on an otherwise flat tensor, e.g. `(1, num_classes)` | `topk` | mAP does not apply; top-1 and top-5 agreement with FP32 must both pass |
| Anything else (feature maps, images, embeddings, waveforms) | `pass_rate` | mAP does not apply |

`--accuracy-metric auto` resolves by the same table. `--f1-mode auto` applies
the same reasoning within `f1`: `detection` when the model exposes a detection
head, `classification` when it exposes a class axis.

### Why detection models must use `map` or `f1`

A detection head emits a raw `(1, 4 + num_classes, num_anchors)` tensor. Almost
every element of it is background: box regressions for anchors that will never
be selected and class logits near zero. Element-wise `pass_rate` and `psnr` are
therefore dominated by values that have no effect on the output detections, and
they move independently of the detections that do matter.

The failure mode is quantitative, not theoretical. Two variants of the same
detector whose task accuracy differs by tens of percent routinely land within a
fraction of a point of each other on element-wise pass rate and within ~1 dB on
PSNR, because both numbers are averages over mostly-background anchors. An
exploration loop driven by such a metric cannot rank its own candidates: it
either stalls — never reaching the threshold, excluding layer after layer to
FP32 long past the point of diminishing returns — or stops on noise. Use `map`
(or `f1`) for anything with a detection head.

### `map` vs `f1` on detection models

`map` sweeps IoU 0.50:0.05:0.95 and rewards correct score *ranking*, so it is
the metric to report and the one to gate on. `f1` matches each decoded box at a
single IoU (`--f1-iou`, default 0.5) and ignores ranking entirely, which makes
it the faster and more legible diagnostic: a collapsed recall says detections
were lost, a collapsed precision says the quantized model invented them. Use
`map` as the acceptance criterion and `f1` to explain a failure.

### Detection metrics require representative inputs

`map` scores the quantized model's detections against the **FP32 model's own
detections**, so it needs no labelled dataset — but it does need inputs that
produce detections. Random tensors do not: a detector fed Gaussian noise emits
class scores orders of magnitude below any usable confidence threshold, and
`evaluate_accuracy` raises rather than reporting a meaningless number. The same
applies to `f1` in detection mode.

Always pass real samples from the model's input domain:

```bash
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" --input model.onnx --output model_vint8.onnx \
  --config full_vint8.json --calibration-data real_samples.npz \
  --evaluate --accuracy-metric map
```

Decode behaviour can be tuned with `--map-score-threshold` (default 0.25,
applied before NMS), `--map-nms-iou` (default 0.7, per-class NMS),
`--map-max-det` (default 300), `--map-objectness` (default `auto`) and
`--map-box-format` / `--map-strides` (see
[Raw heads exported without their decode](#raw-heads-exported-without-their-decode)).
The script auto-detects the detection head and accepts both raw
`(1, 4 + nc, anchors)` heads and already-decoded `(1, N, 6)`
x1/y1/x2/y2/score/class tensors.

The command exits 1 when the metric is below its threshold, so it can gate a
pipeline directly, and 2 when the metric cannot be scored on this model or
input set (no detections in the reference, box columns that are neither
pixels, normalized boxes nor a decodable grid). A dry-run records exit 2 as
described in [A metric miss is not a failure](#a-metric-miss-is-not-a-failure).

## Verify the Quantized Op Coverage

After **every** quantization, check which compute nodes actually ended up in
INT8 before looking at accuracy at all.

Prefer Quark's own summary table, printed at the end of the run: it reports the
precision Quark assigned per op type and is authoritative. Read the graph only
when you need per-node detail, and when you do, classify by **island
membership** rather than by the Q that happens to sit on a node's output:

```bash
python3 - "$QUANTIZED_MODEL" <<'PY'
import collections, sys, onnx

# Ops that only move, reorder or select existing values. A Q anywhere
# downstream of such a chain also quantizes everything upstream of it in the
# chain, because every value it carries is already on the same scale grid.
# Anything that computes a new value — including interpolation and averaging —
# must stay out of this set.
PASSTHROUGH = {
    "Concat", "Reshape", "Transpose", "Squeeze", "Unsqueeze", "Flatten",
    "Identity", "Slice", "Split", "Gather", "MaxPool",
}
graph = onnx.load(sys.argv[1]).graph
consumers = collections.defaultdict(list)
for node in graph.node:
    for name in node.input:
        consumers[name].append(node)

def is_passthrough(node):
    if node.op_type in PASSTHROUGH:
        return True
    # Resize only selects existing values in 'nearest' mode; 'linear' and
    # 'cubic' interpolate, producing values that are not on the input's grid.
    if node.op_type == "Resize":
        mode = next(
            (a.s.decode() for a in node.attribute if a.name == "mode"), "nearest"
        )
        return mode == "nearest"
    return False

def reaches_quantize(node, seen=None):
    """True if the node's values reach a QuantizeLinear without being changed."""
    seen = seen if seen is not None else set()
    for out in node.output:
        for c in consumers[out]:
            if c.op_type == "QuantizeLinear":
                return True
            if is_passthrough(c) and id(c) not in seen:
                seen.add(id(c))
                if reaches_quantize(c, seen):
                    return True
    return False

int8, fp = collections.Counter(), collections.Counter()
for node in graph.node:
    if node.op_type in ("QuantizeLinear", "DequantizeLinear"):
        continue
    (int8 if reaches_quantize(node) else fp)[node.op_type] += 1
print("INT8:", dict(sorted(int8.items())))
print("FP32:", dict(sorted(fp.items())))
print("outputs:", {o.name: 1 for o in graph.output})
PY
```

> **Do not classify a node as FP32 just because its own output has no
> `QuantizeLinear`.** Inside an int8 island, Quark materializes one Q at the end
> of a value-preserving chain and lets the ops before it carry the same scale.
> A pooling op, or a nearest-neighbour resample, feeding a Concat whose output
> is quantized is already running in int8; inserting a Q on it with the
> island's own scale changes nothing. Judging such nodes by the naive rule
> produces phantom "missed" nodes and sends the investigation after a
> configuration bug that does not exist.
>
> The chain only holds for ops that **select** existing values. An op that
> computes a new one — `Resize` in `linear`/`cubic` mode, `AveragePool`,
> `Pad` with a constant that is off the grid — lands between grid points, so
> the downstream Q is a genuine requantization and the op is genuinely in
> float. Check the `mode` attribute before assuming; do not treat an op type
> as value-preserving on the strength of its name.

**Expected**: only genuinely unquantizable post-processing stays FP32 — the
arithmetic after the task head, and shape/index ops.

### Red flag 0: bf16/fp16 Cast ops in a mixed-precision model

Count the float casts in the same pass:

```bash
python3 - "$QUANTIZED_MODEL" <<'PY'
import sys, onnx
from onnx import TensorProto
graph = onnx.load(sys.argv[1]).graph
casts = sum(
    1
    for n in graph.node
    if n.op_type == "Cast"
    and any(
        a.name == "to" and a.i in (TensorProto.BFLOAT16, TensorProto.FLOAT16)
        for a in n.attribute
    )
)
print("bf16/fp16 Cast nodes:", casts)
PY
```

**Expected: 0.** A VINT8 + FP32 model has no bf16/fp16 casts — its float part is
plain FP32. Any non-zero count means a `BFloat16Spec`/`Float16Spec` reached the
float part of the config, almost always through an **inverted** config (BF16
`global_config` plus INT8 `specific_layer_config`). Fix the config and
requantize; see
[Mixed-Precision Default](#mixed-precision-default-vint8--fp32-mandatory).
The only models that legitimately carry these casts are full-BF16/FP16 baselines
and explicit `--fp-precision bf16|fp16` runs.

### Red flag 1: too little quantized

Judge this on **op types that are absent from the INT8 column entirely**, and
only after cross-checking against Quark's summary table. A type that appears in
*both* columns is a per-node decision, not a configuration problem, and a
value-preserving type that appears only in the FP32 column is usually the
island-membership artifact described above — confirm it against Quark's table
before acting.

The real signature is a config that lists only the weighted ops (`Conv`,
`MatMul`, `Gemm`) in `OpTypesToQuantize`, which leaves **every** data-movement
and activation node in float at once: tens of nodes across the whole backbone,
not a handful in one block. Fix the config and requantize — do **not** try to
repair it by excluding layers in exploration, and do **not** patch the graph.

Before concluding anything, confirm that the suspect nodes really differ
numerically. Insert a Q/DQ pair carrying the island's own scale on the node's
output and re-run both models: if the outputs are bit-identical, the node was
already in int8 and there is nothing to fix.

### Red flag 2: too much quantized

An empty, or nearly empty, FP32 column.

**A `Concat` forces one shared scale across all of its inputs and its output.**
When a Concat joins branches whose dynamic ranges differ by orders of
magnitude, the widest branch sets the scale and the narrowest is rounded away
entirely. Post-processing tails are where this bites: they join geometry in
pixel units with probabilities in `[0, 1]`. With one per-tensor int8 scale the
geometry branch wins, the scale lands near `resolution / 127`, and every
probability rounds to zero — the model emits nothing even though the backbone
quantized perfectly.

`mixed_precision_quantize.py` detects and repairs this automatically:
`--auto-exclude-saturating-tail` (on by default whenever `--calibration-data`
is given) measures the dynamic range of every tensor feeding a Concat, flags
the Concats whose branches are more than `--saturating-range-ratio` apart
(default 100x), and grows the float region outwards from them up to the
nearest weighted ops. A weighted op that the region surrounds on every side
(e.g. the YOLOv8 DFL `Conv` between `Softmax` and `Reshape`) joins the region,
so it does not become a one-op INT8 island inside the float head. Let it do the
work; reach for a hand-written `exclude` only when you need to override its
choice.

The three checks that actually discriminate, in order of decisiveness:

- **Detection count.** The quantized model must still produce roughly as many
  detections/outputs as the reference. A collapse to zero is reported by
  `--evaluate` as a `DETECTION COLLAPSE` and fails regardless of the metric
  value. This is the check that catches the catastrophic case.
- **Bounded-activation resolution.** No output of a range-bounded activation
  (`Sigmoid`, `Softmax`, `Tanh`, `HardSigmoid`) may be quantized at a scale
  that leaves it fewer than ~16 representable levels. A `[0, 1]` tensor at
  scale `8.0` has one. `quantize_model` reports these after every run.
- **Graph output precision.** The graph output should still be produced by a
  float op rather than a `DequantizeLinear`. Necessary but *not* sufficient:
  a tail can be thoroughly over-quantized while its last op remains float.

> **Write exclusions under every name Quark may know a node by.** Graph
> optimizations run **before** `exclude` is resolved, and they both rename and
> replace nodes, so one name is often not enough:
>
> - `Split` becomes `Slice` under `ConvertSplitToSlice`, so a pattern keyed on
>   the *output* model's names silently stops matching.
> - **`MatMul` + bias-`Add` is fused into a `Gemm` that takes the name of the
>   MatMul's _output tensor_** — `/…/attn/proj/MatMul` becomes
>   `/…/attn/proj/MatMul_output_0`. Excluding only `/…/attn/proj/MatMul` then
>   matches **nothing**, and the layer is quantized exactly as if you had never
>   excluded it.
>
> The failure is silent in both directions: Quark does not warn about an
> exclusion pattern that matched no node, so a config can look like it keeps a
> whole block in float while actually keeping none of it. List both the
> input-model name and the `<matmul_output>` form for every fusable layer —
> an unmatched pattern is harmless, an unmatched *intent* is not.
> `mixed_precision_quantize.py` does this for the exclusions it derives itself
> (`expand_exclusion_aliases`). **After requantizing, always re-check coverage
> rather than assuming the exclusion applied.**

### Red flag 3: a float op with a quantized output

This one does not cost accuracy — it costs the **whole NPU offload**, and it is
invisible to every accuracy metric.

An activation × activation `MatMul` — the Q×Kᵀ and attn×V products inside
attention — carries no weight. The NPU matches it as a **bf16** kernel
(`GemmBfp16`), which needs bf16 on *both* sides. So there are exactly two
representable states, and any mix of them is a fatal error:

| inputs | output | result |
|---|---|---|
| DQ-fed (int8) | `Q` | fine — a consistent int8 island |
| float | float | fine — a consistent bf16 island |
| **float** | **`Q`** | **`tosa.matmul : (bf16, bf16) -> f32`, nothing matches, CPU** |

**The Q does not have to be adjacent to the MatMul.** This is the second
consequence of the value-preserving rule above: the frontend folds `Transpose`,
`Reshape`, `Squeeze` and friends into their neighbours, and the `Q` slides back
with them. Quark can place the `Q` correctly on the input of a `Gemm` three
hops downstream and still end up with it sitting on the MatMul's output, as a
synthesized node named `<matmul_output>_q` that exists nowhere in the ONNX.

The damage is out of all proportion to the cause. Each offending MatMul becomes
a **two-node CPU island** (`MatMul` + its `Q`) in the middle of the backbone.
Twelve attention blocks means twelve islands, which cut the backbone into
thirteen subgraphs; with `THRESHOLD_GOPS_PERCENT=20` every one of them is below
threshold and falls back to CPU, so **nothing** is compiled and no operators log
is produced. A handful of stranded `Q` nodes take the entire model off the NPU.

`mixed_precision_quantize.py` detects and repairs this automatically, in both
directions:

- **Before quantizing**, `--auto-exclude-attention-matmul` (on by default)
  resolves the config's `exclude` list against the float model, finds the
  dynamic MatMuls that are excluded while a nearest computing consumer is not,
  and grows the float region forward over those consumers. It is pure topology,
  so unlike `--auto-exclude-saturating-tail` it needs **no calibration data**.
- **After quantizing**, `quantize_model` reports any that remain, keyed to the
  `QuantizeLinear` responsible.

> **Excluding the MatMul is not the fix, and is usually already done.** The
> MatMul is excluded — that is *why* it is in float. The offending `Q` belongs
> to its **consumer**. And excluding only that consumer just moves the same
> asymmetry one node downstream: the consumer is then a float op with a
> quantized output and de-matches identically. The float region has to grow
> forward until the next computing op is *already* float, at which point there
> is no `Q` at that boundary at all. On a 12-block ViT backbone this typically
> terminates after the O-projection and the residual `Add` — which is also what
> [`vai-ffn-quantization`](../vai-ffn-quantization/SKILL.md) recommends on
> accuracy grounds, reached here from a purely structural argument.

> **Choosing the attention-core precision is owned by
> [`vai-mha-quant-pattern`](../vai-mha-quant-pattern/SKILL.md#attention-core-precision-in-vint8--float-mixed-models).**
> When a model contains attention, decide its core precision there. That
> section treats the core as one precision unit: the QKV split/Gather, Q×Kᵀ,
> scale, Softmax, attn×V and the head-merge Transpose/Reshape. It applies the
> ladder **VINT8 core → MX6/MX9 TG (only if the compile log shows
> `*MHA*Adf`) → float core**, taking the first rung that passes the accuracy
> gate. Never exclude only part of the core. In the reference case:
>
> - A float attn×V feeding an INT8 out-projection produced 11 subgraphs.
> - A uniformly float core gave 1 partition, 0 CPU ops and 76.28 top-1,
>   against the 76.84 FP32 baseline.
> - A uniformly VINT8 core also compiled to 1 partition but missed the gate at
>   75.76.
>
> With an exclusion list that covers the whole core and the out-projection, `--auto-exclude-attention-matmul`
> has nothing to repair. That is the intended state, not a coincidence.

The check is compile-free, so run it before paying for a compile — the failure
it catches costs ~25 minutes of frontend time to discover otherwise:

```bash
# Run from this skill's scripts folder (the same one that holds
# mixed_precision_quantize.py), or put it on PYTHONPATH first.
python3 - "$QUANTIZED_MODEL" <<'PY'
import sys
from mixed_precision_quantize import (
    check_asymmetric_quant_boundaries,
    load_model,
    report_asymmetric_quant_boundaries,
)
findings = check_asymmetric_quant_boundaries(load_model(sys.argv[1]))
report_asymmetric_quant_boundaries(findings)
print("asymmetric quantization boundaries:", len(findings))
PY
```

**Expected: 0.** A non-zero count means the model will not reach the NPU,
whatever its accuracy says. Requantize — do **not** try to repair it by
stripping the `Q`/`DQ` nodes out of the graph, which is forbidden by the
[Model Modification Policy](#model-modification-policy-mandatory) outside the
ViT/MHA-MX9 pipeline.

> A lone quantized node stranded in a float region is the general shape of this
> bug, and the same island argument as in
> [Breaking ties](#breaking-ties-prefer-fewer-data-type-islands) applies: if
> exploration leaves exactly one INT8 op inside an otherwise float block, it
> buys almost no speed and risks taking the whole partition with it.

### Red flag 4: an INT8 Linear on token-major activations (VE2)

This is a latency problem, not an offload problem. The model compiles to one
partition with 100% of GOPs on the NPU, but it can be slower than the FP32
model run as bf16.

A *token-major Linear* is a `MatMul`/`Gemm` with a 2-D weight whose activation
has rank >= 3: `[B, N, C]` tokens or a channel-last `[B, H, W, C]` map. Examples
are the attention QKV and output projections, the two MLP linears and the Swin
patch-merging `reduction`. Classifier heads over a flat `[B, C]` vector and the
weight-less attention products (`Q x K^T`, `attn x V`) do not count.

By default (`convert-int8-matmul-to-conv` is on, except under the
`vit-encoder-opt` and `mha-tsg` experiment groups), the frontend lowers an INT8
token-major Linear to a 1x1 `Conv2d` in NCHW. Where its neighbours are
token-major, it also wraps the conv in `Transpose4d` kernels to move into and
out of the conv layout. Per-layer NPU time on Swin-B, block `features.5.3`, VE2:

| Linear | float model (bf16 GEMM) | INT8, default flags (Conv2d + Transpose4d) |
|---|---|---|
| `attn/MatMul` (QKV) | 80.9 us | 237.7 us (4 transposes) |
| `attn/MatMul_3` (projection) | 37.5 us | 217.2 us (3 transposes) |
| `mlp/mlp.0` (fc1 + GELU) | 81.0 us | 135.5 us |
| `mlp/mlp.3` (fc2) | 80.3 us | 126.5 us |

The INT8 conv alone is about as fast as the bf16 GEMM; the transposes add the
cost. Over the 18 stage-3 blocks this made the skill model 20.7% slower on the
NPU than the nightly model, which keeps these linears in float. DINO ViT-B/16
showed the same pattern (Conv2d+Add kernels with Reshape wrappers on the
attention value path).

**Fix: keep token-major linears in floating point.** They then compile to the
bf16 GEMM on the tensor's existing layout. The attention products
(`attn/MatMul_1`, `attn/MatMul_2`) have no weight, map to the INT8 `Gemm`
kernel without re-layouts, and stay INT8. So do the backbone Convs and the
classifier head.

`mixed_precision_quantize.py` does this automatically. Before quantizing,
`--auto-exclude-token-linear` (on by default) adds every still-quantized
token-major `MatMul` and its bias `Add` to the exclude list. It adds them under
both the node name and the MatMul output-tensor alias that Quark's
MatMul+Add→Gemm fusion gives the node. On Swin-B it excludes 99 linears
(4 per block plus 3 patch-merging reductions). It is pure topology and needs
no calibration data. Do not offer these linears as "return to INT8" moves when
you spend the accuracy budget.

**Compiler requirement.** Each excluded Linear becomes a single float `Gemm`
between INT8 neighbours (`DQ → Reshape → Gemm → Reshape → Q`). The frontend
must force-convert that island to bf16. This is the same treatment
`fp-conversion-force-convert-unquantized-param-ops` gives a single float Conv
or MatMul, extended to `Gemm`. A compiler without
it keeps the `Gemm` in f32, and the kernel matcher rejects it (`GemmBfp16`:
`config.dtype` 'float'). Then every block breaks the partition: 60 partitions
on Swin-B. If the partition count is above 1 for that reason, report the
compiler as too old. As a stop-gap, requantize with
`--no-auto-exclude-token-linear`: the model then compiles to one partition,
but it is slower.

### Red flag 5: Quark rewrote a Slice + Concat stem into SpaceToDepth

The YOLOX *Focus* stem is `Slice x4 (step 2 on H, W) → Concat → Conv`.
VAIML fuses that form into the first Conv. Quark's preprocessing can rewrite
it into `SpaceToDepth → Gather → Conv`: onnxslim (`SimplifyModel`) merges the
slices, then the ORT graph optimizer behind `OptimizeModel`
(`SliceConcatToSpaceToDepthFusion`, in the onnxruntime of VAI 6.4+) fuses
them. VAIML has no fused path for `SpaceToDepth + Gather` and builds a
separate `Conv2d | SliceHCWC8 | ConcatC8 | Conv2d | SliceHCWC8` chain. On
YOLOX-s that made a 100% INT8 model 29.7% slower on the NPU (stem 139 µs →
724 µs). Precision is not involved.

`mixed_precision_quantize.py` handles this with two config keys. Both are
top-level keys of the skill's JSON config (not `extra_options`, Quark never
sees them):

| Key | Default | Effect |
|---|---|---|
| `ort_disabled_optimizers` | `["SliceConcatToSpaceToDepthFusion"]` | Passed as `InferenceSession(disabled_optimizers=...)` to **every** onnxruntime session Quark creates. A session-config entry does not work. The rest of `OptimizeModel` still runs; do not turn it off to fix this. Must be a list of strings; `[]` disables the guard. |
| `skip_space_to_depth_concat` | `true`, except for a full VINT8 model (see below) | Finds each Focus stem structurally (s×s Slices, s ≥ 2, striding H and W of one rank-4 tensor by s at the s×s distinct phases, joined by a channel `Concat`; both the 4-Slice and the chained 8-Slice export forms) and excludes its Slices and `Concat` from quantization, together with the names onnxslim gives merged Slices. Unnamed stem nodes cannot be excluded and are listed in a warning. The stem Conv stays INT8, so its input Q/DQ (or BFP for MX6) stays. |

Why the second key: with the stem quantized, Quark's `DedicatedQDQPair: true`
(the bundle default) gives each Slice its own copy of the input Q/DQ.
The compiler then cannot fuse the stem, needs a `SliceGenericAdf` that fails
`output_ddr_most_inner_dim_4B_aligned`, and cuts the model into 2 partitions.
With the stem float, YOLOX-s compiles to 1 partition, the stem runs as one
`Conv2DBf16` followed by a `QuantizeLinear (bf16 -> i8)` into the INT8
`Conv_41`. `DedicatedQDQPair: false` with the stem quantized reproduces the
manual model exactly (one shared input Q/DQ, the stem folded into the INT8
Conv) at the cost described in
[Island Boundaries](#island-boundaries-int8-outputs-with-fp32-consumers).

**Full VINT8 keeps the stem INT8.** When the model has a Focus stem and the
config has no float part (no exclusions, no `--fp-*`, only INT8 specs, no
MX), as with `full_vint8.json` in `--mode vint8` and the VINT8 baseline,
the script sets `DedicatedQDQPair: false` (unless the config sets it) and
leaves the stem quantized, so the result is the manual model. There is no
float branch for `DedicatedQDQPair` to protect in such a model. An explicit
`"DedicatedQDQPair": true` or `"skip_space_to_depth_concat": true` brings
back the float stem.

**After quantizing**, `quantize_model` fails if the output has more
`SpaceToDepth` nodes than the float model, because the rewrite
also renames nodes, so exclusions written against the float graph silently
miss them. Extra `Gather` nodes alone are only reported. If it fires, the
Quark or ORT version changed how sessions are created. Report it;
`"OptimizeModel": false` is the fallback. When the stem was kept float, it
also fails if a quantization node still sits between the stem Slices and
the `Concat`.

Both keys apply to every flow that quantizes through `mixed_precision_quantize.py`,
including the MX6 standard path of `vai-mx6-quant`, whose generated configs
also set them explicitly together with the rest of its recipe. The MX6 Quark
0.14 contrib path (`quantize_mx6_quark_contrib.py`) uses neither: Quark's
`preprocess_model` keeps the Slice + `Concat` form on its own.


## Quantization Pipeline: Native Quark vs. Manual FE Pipeline

This skill supports two approaches. Choose the one appropriate for your model:

### Approach A: Native Quark Quantization (Preferred)

Use Quark directly on the ONNX model to apply quantization and compare
numerical accuracy. Quark natively supports mixed-precision quantization with
per-layer configuration, sensitivity analysis, and accuracy comparison against
the FP32 baseline — all in one step, without manual patching.

**When to use**: This is the default and preferred approach. Quark operates
directly on the ONNX graph and produces a quantized model ready for
compilation. Use this whenever FE (Front-End compiler) transformations are
**not** required before quantization.

### Approach B: FE-Transformed Pipeline

Apply FE transformations first, then quantize the transformed model. This
pipeline is only necessary when FE performs quantization-sensitive
transformations that alter the graph structure (e.g., op fusions, layout
changes, constant folding) in ways that affect how quantization should be
applied.

**When to use**: Only when the model requires FE transformations that:
- Fuse operations (e.g., Conv+BN, Conv+Relu) before quantization boundaries
- Change tensor layouts or shapes in ways that affect quantization ranges
- Apply optimizations that Quark cannot replicate on the original ONNX

**Risk**: If FE transformations introduce graph changes not representable back
in ONNX, then the quantization applied in this pipeline comes from the
**original** (pre-transformation) model, not the transformed one. This
mismatch can introduce additional error. Monitor for this by comparing the
native Quark quantization output with the FE-pipeline output — if they
diverge significantly, the FE transformations are affecting quantization
ranges and the FE-transformed pipeline is warranted.

**Recommendation**: Start with Approach A (native Quark). Only fall back to
Approach B if accuracy results on the compiled model diverge from what Quark
predicts, indicating that FE transformations are changing quantization
behavior.

## Workflow Phases

### Phase 0: Model Analysis

0. **Identify the task metric and agree its budget.** Read the user's eval
   pipeline to find what the model is actually scored on, then run
   [Accuracy Budget: Ask First](#accuracy-budget-ask-first-mandatory) before
   anything is quantized. Everything below assumes the budget is already on
   record.

1. **Load and inspect the model**:
   ```python
   import onnx
   model = onnx.load(model_path)
   ```

2. **Determine model state**:
   - Check for QuantizeLinear/DequantizeLinear nodes → quantized (legacy QDQ)
   - Check for `com.amd.quark` domain quantization ops → quantized by a
     specialized method. Block floating-point (BFP) models are handled by the
     `vai-mx6-quant` and `vai-mha-quant-pattern` sub-skills; for anything else,
     if a matching plugin skill is available under
     `skills/experimental-methods/`, delegate its analysis to that plugin
     (see [Plugin Skills](#plugin-skills)); otherwise report that the model
     uses a specialized quantization not handled by the core pipeline.
     If the model does not have any recognized BFP quantization nodes that
     implement the MX6 data type, treat it as non-quantized (float model) as
     `vai-mx6-quant` is an opt-in skill.
   - No quantization nodes → non-quantized (float model)

3. **Classify the model's task type** (determines which accuracy metric to use):

   | Task type | How to identify | Primary accuracy metric |
   |-----------|----------------|------------------------|
   | **Classification** | Output is a single tensor of shape `[N, num_classes]` (logits or probabilities). Typical indicators: final compute ops include Softmax, Gemm, MatMul, or GlobalAveragePool feeding a dense layer; output has no spatial dimensions. | **Top-K agreement with FP32**: is the FP32 top-1 class still the quantized top-1, and within the quantized top-5? Gate with `--accuracy-metric topk` (the classifier default; both must pass), or `top1` / `top5` alone only if the user asked for that one. This is agreement, not top-K accuracy — it never sees a label — so a user's top-1/top-5 accuracy budget is checked in their own eval pipeline. Element-wise logit differences are irrelevant. |
   | **Detection** | A raw head output shaped `[1, 4 + num_classes, num_anchors]` (or its transpose, or a decoded `[1, N, 6]` tensor) or multiple box/score/class outputs; ops like NonMaxSuppression, ScatterND, TopK near the output | **mAP** via `mixed_precision_quantize.py --evaluate --accuracy-metric map`. Element-wise metrics on a raw detection head are dominated by background anchors and must NOT be used. |
   | **Regression / Generation** | Output values are directly consumed (pixel values, embeddings, coordinates, waveforms) | **Element-wise PSNR + atol/rtol**: the numeric value itself matters. |

   **Determine the task type before running any accuracy check.** All
   subsequent pass/fail decisions use the metric that matches the task type —
   pass it as `--accuracy-metric`, see
   [Selecting the Accuracy Metric](#selecting-the-accuracy-metric).
   Do NOT reject a classification model because its element-wise PSNR or
   atol/rtol is poor; it passes if argmax is preserved, regardless of logit
   magnitude differences. Do NOT accept a regression model without verifying
   element-wise tolerance; argmax preservation is meaningless when the output
   values themselves are consumed.

   When the task type is ambiguous, infer from output shape and context:
   - Output `[N, C]` where C is large (100-10000) and no spatial dims → classification
   - Output `[N, C, H, W]` where H, W > 1 → regression (segmentation, generation)
   - Multiple outputs with mixed shapes → detection or multi-task (check each output independently)

4. **Report model characteristics**:
   - Total nodes, op types present
   - Input/output shapes and dtypes
   - **Task type** (classification / detection / regression)
   - Quantization coverage (% of nodes quantized)
   - Island structure (contiguous quantized/float regions)

### Phase 1: Baseline Establishment

#### Sample count requirements

**Calibration**: Use at least 4 representative samples (more is better with
real data; with random data, more samples can widen the MinMax range and hurt
VINT8 precision). If `--calibration-data` is not provided, the script generates
its own deterministic random calibration set from `--random-seed`, so use
`"UseRandomData": false` for reproducibility.

`--num-calibration-samples N` on `mixed_precision_quantize.py` sets how many
calibration samples are used:

- Without `--calibration-data`: N random samples are generated (default 1).
- With `--calibration-data`: only the **first N** samples in load order are
  read and used for calibration (and AdaRound). Load order is `.npz` files,
  then `.npy` groups, then images; directory contents are sorted and explicit
  files keep the order given on the command line. Files beyond the cap are
  never decoded. Leave the flag unset to use every file. The run logs
  `Using the first N of M calibration sample(s)` when it caps, so check that
  line. N larger than the number of samples warns and uses all of them.
- `--evaluate` is **not** capped: the accuracy gate always scores every
  calibration sample, so a small cap for calibration speed does not shrink
  the evaluation set (or push mAP below its minimum sample count).

`--explore-num-samples` is separate: it only bounds the sensitivity ranking
and the saturating-Concat range measurement.

**Evaluation**: Use at least 100 samples for initial validation, 1000 for
final reporting. A single sample is never sufficient; classification models
on random inputs have small logit margins, so single-sample results are
dominated by noise. Always evaluate on a fixed seed for reproducibility.
Detection models have a hard floor on top of this: below **10** samples mAP is
not treated as computable at all, and the run degrades to detection `f1` and
says so — see [Selecting the Accuracy Metric](#selecting-the-accuracy-metric).

For **non-quantized models**, establish accuracy and performance baselines:

> In `--mode vint8` only steps 1 and 3 apply: skip the BF16 baseline, and treat
> the Decision Point as "report and stop" — never fall through to Phase 2.

1. **FP32 CPU Reference**: Run model on CPU with ONNXRuntime CPUExecutionProvider
2. **Full BF16 Baseline** (or FP16 for ve2): Quantize entire model to BF16/FP16
   - This is the accuracy ceiling for NPU execution, used as a **reference**
     only — a mixed-precision model never gets BF16 QDQ from Quark
   - Use config: `full_bf16.json`
   - Compare to FP32: should have PSNR > 40dB typically

3. **Full VINT8 Baseline**: Quantize entire model to INT8
   - This is the performance ceiling
   - Use config: `full_vint8.json`
   - Compare to FP32: check against atol/rtol thresholds

4. **Performance baselines** (skip in `--mode vint8` and `--mode dry-run`):
   compile the unquantized FP32 model with fp32-to-bf16/fp16 conversion
   (`fp32_npu`) and the full VINT8 model to `partition-mlir`, plus the user's
   reference quantized model if there is one, and record each with
   `mixed_precision_metrics.py variant`. The BF16 model of step 2 is not one of
   them — see [Performance baselines](#performance-baselines).
   The BF16 and VINT8 baselines (steps 2-3) use plain PTQ.

> Both baselines above use plain PTQ — never pass `--adaround` here. AdaRound
> is an opt-in pass reserved for the final selected config, see
> [AdaRound Fine-Tuning](#adaround-fine-tuning-opt-in-final-stage-only).

**Decision Point** (apply the metric determined by task type in Phase 0):

- **Classification models**: If top-1 prediction matches FP32 → **DONE**.
  Do NOT proceed to exploration based on element-wise PSNR or atol/rtol
  failures alone. Logit magnitudes can differ substantially without affecting
  the decision boundary. Only explore if the argmax changes.
- **Detection models**: Score the quantized model against the FP32 baseline
  with the user's eval pipeline and apply the agreed budget. If the detection
  accuracy genuinely cannot be measured in this environment, say so and
  **stop** — report that the budget could not be checked. Do not proceed to
  compilation presenting an unvalidated model as done.
- **Regression models**: If element-wise metrics meet thresholds (PSNR ≥ 30 dB
  AND pass rate ≥ the configured `--accuracy-threshold`, default 99.0%, at
  configured atol/rtol) → **DONE**.
- Otherwise → proceed to Phase 2 (mixed-precision exploration).

> **When full VINT8 collapses** (task metric at or near zero, while the full
> BF16 baseline passes) the BF16 baseline is a tempting starting point. Use it
> as a *search* starting point if you like — see
> [Search Direction vs. Config Topology](#search-direction-vs-config-topology)
> — but never as the shape of the delivered config. The model you hand over is
> an INT8 `global_config` plus an `exclude` list, whichever direction you
> searched from.

### Phase 2: Mixed-Precision Strategy Selection

Based on accuracy analysis, select a quantization strategy:

#### Strategy A: Legacy Mixed-Precision (Multi-Island)

Use when: Floating-point operations form contiguous regions (heads/tails/middles).

The quantized regions are VINT8; the floating-point regions are **left in FP32**
(excluded from quantization) and converted by the compiler. Patterns supported:
- `vint8 → fp tail` (quantized core, floating output)
- `fp head → vint8` (floating input, quantized core)
- `fp → vint8 → fp` (floating head+tail, quantized middle)
- `vint8 → fp → vint8` (quantized head+tail, floating middle)
- Four-island+ models (alternating regions)

The Quark config is a global `XInt8Spec` plus an `exclude.node_names` list — no
`BFloat16Spec`/`Float16Spec` entries (see
[Mixed-Precision Default](#mixed-precision-default-vint8--fp32-mandatory)).

The `enable_f32_to_bf16_conversion` flag (or, on VE2, `enable_f32_to_f16_conversion`
with `enable_f32_to_bf16_conversion` disabled) is what turns the FP32 islands into
bf16/fp16 on the NPU.

#### Strategy B: Specialized Quantization via Sub-Skills and Plugins

Some models benefit from specialized quantization formats or per-layer
precision schemes that are not part of the core VINT8 + FP32 pipeline (for
example, block floating-point formats or extended per-layer precision for
frequently-interleaved floating-point layers).

How a specialized method is selected depends on who owns the decision:

- **`vai-mha-quant-pattern`** is evidence-driven: when the model contains MHA
  blocks the sub-skill's templated graphs cover (and the device is VE2), it is
  a candidate on the strength of that evidence alone.
- **`vai-mx6-quant`** is **request-driven**: structure is never grounds for
  selecting it. Only an explicit user request for MX6 quantization puts it
  among the options — see [MX6 Is Opt-In](#mx6-is-opt-in-mandatory).
- **Plugins** under `skills/experimental-methods/` are invoked only through the
  explicit `--plugin <name>` argument and the plugin facility (see
  [Plugin Skills](#plugin-skills)). Each plugin defines its own scope, hardware
  constraints, experimental-feature consent banners, version checks, and
  sub-commands/options — the core orchestrator does not hard-code any of these.

### Phase 3: Quantization Execution

1. **If model is already quantized and mode=requantize**:
   - Dispatch `/vai-dequantize-model` to `vai-mixed-precision-worker` to strip
     existing quantization
   - Proceed with fresh quantization

2. **Apply selected strategy**:
   ```bash
   python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" \
       --input <model.onnx> \
       --output <model_quantized.onnx> \
       --config <selected_config.json> \
       [--calibration-data <data.npz>] \
       [--fp-nodes "node1,node2"] \
       [--fp-precision bf16|fp16] \
       [--tmp-dir <scratch_dir>]
   ```

   `--fp-nodes` / `--fp-op-types` keep the listed nodes **out of INT8**. With
   the default `--fp-precision fp32` they are excluded from quantization and
   stay FP32 — no bf16/fp16 QDQ or `Cast` nodes are inserted. Only add
   `--fp-precision bf16|fp16` when the user explicitly asks for those layers to
   be quantized to a float format.
   `--tmp-dir` sets Quark's `TmpDir`; point it at a filesystem with
   free space. The output model is stamped with the effective
   configuration in its `metadata_props` (every extra option, the
   resolved `algo_config`, `IncludeCLE`, the preset name and the source
   model), so a quantized artifact records how it was produced.

   Note: `--fp-nodes` accepts exact ONNX node names (as shown in the model
   graph, e.g., `/layer4/layer4.1/conv2/Conv`). These are passed as exact
   string matches to Quark. For regex patterns (e.g., `^/layer4/.*`), use the
   JSON config file's `exclude.node_names` field instead.

   **Keep fused structures in one precision.** Before quantizing with a mixed
   exclusion list, dispatch `/vai-special-structures --model <fp32_model.onnx>
   --config <selected_config.json>` and add the nodes it reports as `split`
   (and the producers of a `float_sandwich` norm) to `exclude.node_names`.
   Resolve its `single_ops` too: ops with no INT8 kernel (`GridSample`,
   `Softplus`, ...) and `Div` by a constant must be excluded together with one
   float neighbour. A
   Q/DQ inside a decomposed LayerNorm, a GELU or a SiLU stops the compiler
   from fusing it, and the pieces may fall back to the CPU. After quantizing,
   the same sub-skill with `--quantized` must report no `broken` structure
   and no `stays_fp32` op.

3. **If exploration mode is enabled**:
   - Iteratively try different layer assignments
   - Use sensitivity analysis to identify accuracy-critical layers
   - Exclude the most sensitive layers from INT8 first (they stay FP32)
   - Every iteration here and in [Phase 7](#phase-7-iteration-if-accuracyperformance-not-met)
     uses plain PTQ — do not pass `--adaround`. It is reserved for the
     final-stage pass described next, applied at most once to the config the
     search settles on.

### AdaRound Fine-Tuning (opt-in, final stage only)

`mixed_precision_quantize.py` can attach AMD Quark's AdaRound algorithm
(`QConfig.algo_config`) to any config built from the JSON format above via a
thin wrapper (`apply_adaround`). AdaRound replaces
round-to-nearest weight quantization with a short, data-driven fine-tuning pass
and can recover accuracy that plain PTQ loses — at the cost of much longer
quantization (observed: roughly 4x the plain-PTQ time per run, scaling with the
number of quantized layers). It requires PyTorch, see
[Quark Availability](#quark-availability).

AdaRound's `data_size` is set to the number of calibration samples actually
used, not to the flag value. Use `--num-calibration-samples` to cap the samples
AdaRound fine-tunes on in a large calibration directory (evaluation still uses
every sample), and check the `AdaRound enabled: data_size=...` log line.

- **Off by default, and never used for the Phase 1 baselines or the
  Phase 2/3/7 exploration loop.** The full-BF16/FP16 reference, the full-VINT8
  baseline, and every candidate config tried while searching for an acceptable
  precision mix all use plain PTQ (no `--adaround`). Applying it on every
  iteration multiplies an already-iterative search by AdaRound's per-layer
  cost, and most models meet their accuracy target without it.
- **Apply it as a single, final-stage, opt-in pass** on the one config
  exploration settles on — never on the baselines and never on intermediate
  candidates — in either of these cases:
  - The user explicitly asked for `--adaround` up front, or
  - The final config plain PTQ produced still fails the accuracy gate (or
    exploration ran out of reasonable options), and the user agrees to trade
    quantization time for a chance at recovering it.
  If neither applies, report the plain-PTQ result as final and stop — do not
  run AdaRound speculatively.
- **Sweep learning rate / iterations / QDrop to find the best accuracy**, but
  only at this final stage and only across the one retained config — not for
  every search iteration. A single AdaRound run is not guaranteed to be
  optimal, so run a small sweep over
  `--adaround-learning-rate`, `--adaround-num-iterations`, and
  `--adaround-drop-ratio` (QDrop: values below the default `1.0` randomly feed
  float-model activations instead of quantized ones during fine-tuning, which
  can regularize against overfitting to calibration data), compare each
  resulting model's accuracy (`compare_accuracy.py`), and keep the
  best-accuracy variant. A reasonable starting grid:
  ```bash
  for lr in 0.1 0.03 0.01; do
    for drop in 1.0 0.5; do
      python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" \
          --input <model.onnx> --output "model_adaround_lr${lr}_drop${drop}.onnx" \
          --config <selected_config.json> --adaround \
          --adaround-learning-rate "$lr" --adaround-drop-ratio "$drop" \
          --adaround-num-iterations 1000 \
          [--calibration-data <data.npz>]
    done
  done
  ```
  Keep only the best-accuracy model (and report the winning hyperparameters);
  discard the rest rather than leaving multiple candidate artifacts behind.

### Phase 4: Model Patching (automatic, always staged)

As soon as a quantized model exists, **stage the VAIP patch yourself** — this is
not something to wait for the user to ask for, and not something to postpone
until the board run:

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/vaip_quark_op_registration.py" \
    --input <quantized_model.onnx> --output <quantized_model_patched.onnx>
```

- Dispatch `/vai-quark-op-registration` to `vai-mixed-precision-worker` (the
  worker runs the command above) whenever the graph carries
  `com.amd.quark` custom ops (Extended QDQ, **Quark BFP QDQ / MX** — the formats
  VAIP cannot shape-infer) or `com.microsoft` Q/DQ ops. These cases are
  **always** patched.
- The patch is safe to run on any model: on plain QDQ VINT8/BF16 and VINT8/FP16
  it is a no-op. Run it unconditionally rather than branching, so there is
  exactly **one** model artifact from here on.
- It adds the `shape`/`data_type` attributes VAIP needs and casts zero-points to
  bf16 or fp16, an action which is also required by the VAIML frontend, otherwise
  it fails with
  `'onnx.AMDQuarkExtendedQuantizeLinearOp' op operand #2 ... got 'tensor<f32>'`.
- From this point on, `<quantized_model_patched.onnx>` is **the** model: flag
  determination, compilation, partition analysis and board execution all use it.
  Never keep an unpatched model around for "compiler-only" experiments.

**Gate the patched model before paying for a compile.** Two checks are
compile-free and catch failures that no accuracy metric can see, so run both on
the Phase 4 artifact and resolve them before Phase 6:

1. [Red flag 0](#red-flag-0-bf16fp16-cast-ops-in-a-mixed-precision-model) —
   bf16/fp16 `Cast` count must be **0**.
2. [Red flag 3](#red-flag-3-a-float-op-with-a-quantized-output) — asymmetric
   quantization boundaries must be **0**. A non-zero count means the model
   cannot reach the NPU no matter what the compiler flags say, and a VAIML
   frontend run costs ~25 minutes before it tells you so.

### Phase 5: Compiler Flag Determination

Dispatch `/vai-fe-args --model <quantized_model_patched.onnx> --device <device-id>`
to `vai-mixed-precision-worker` (see
[Sub-skill Dispatch](#sub-skill-dispatch-mandatory) for the assignment format;
the Phase 4 artifact, and the device resolved in
[Target Device](#target-device-required-exact-never-overridden-mandatory)) to
determine:
- Whether `enable_f32_to_bf16_conversion=true` is needed for BF16.
- Whether `enable_f32_to_bf16_conversion=false` in combination with `enable_f32_to_f16_conversion=true` is needed (necessary for F16).
- Device-specific flags (FP16 conversion on the `ve2` family)
- Whether edge quantization in RT should be enabled based on `--edge-quant`
  setting or auto-detection (`--edge-quant-auto`)

`fe_args` and `fe_experiment` are aliases, as are `group_args` and
`experiments`; compiler logs may print either spelling. Write `fe_args` and
`group_args` in generated configs.

If `--edge-quant` was specified:
- `input` → append `input-quantization-in-rt=1` to `fe_args`
- `output` → append `output-dequantization-in-rt=1` to `fe_args`
- `both` → append `edge-dtype-conversion=cpu` to `fe_args`

If `--edge-quant-auto` was specified:
- Analyze the model for standalone Q at inputs and DQ at outputs
- If found, compile once without and once with `edge-dtype-conversion=cpu`
- Compare kernel counts and recommend the better configuration

Generate the appropriate `vitisai_config.json`. Its
`vaiml_config.device` must hold the **exact** device string resolved in
[Target Device](#target-device-required-exact-never-overridden-mandatory) —
e.g., `"device": "ve2-xc2ve3858"`, not a family token substituted for it.

### Phase 6: Compilation and Execution

This phase turns a quantized model into an NPU-runnable artifact. It is
**interactive**: after quantization succeeds, offer compilation as an explicit
choice, and only after a successful compilation proceed with the board decision
already taken in [Board Execution: Ask First](#board-execution-ask-first-mandatory).
Never silently compile or run — and never skip the offer either. The compile /
board scripts referenced here are deployed in the `ai_utils` bundle as siblings
of this skill, in the scripts folder of the `vai-custom-op-implementation`
skill. Before running the snippets below, set
`VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS` to that scripts folder,
`VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS` to the script directory of the
`vai-compiler-options-template` skill, and `VAI_COMPILER_OPTIONS_SCRIPTS` to the
script directory of the `vai-compiler-options` skill (its `vai_profile.py` is
the Vitis AI product profile `compile_probe.py` takes). All three skills are
installed in the same `skills/` directory as this skill, so each variable is
`<skills>/<skill name>/scripts`, where `<skills>` is the directory that contains
this skill's own directory. Set them in every shell command that uses them; a
variable set in one tool call is gone in the next.

#### Step 6.0 — Activate the Vitis AI environment

Compilation and board execution use the **same** environment as quantization: a
Vitis AI installation, which provides the **VAIML compiler toolchain** — the
`flexml` package and, crucially, the `VitisAIExecutionProvider` in ONNXRuntime —
next to Quark.

Follow the [Environment Setup Convention](#environment-setup-convention): in the
Vitis AI Docker container the environment is already provisioned and nothing
needs sourcing; otherwise source the activate script passed via `--t`. Export
the VAIML knobs in the same shell:

```bash
<ENV_SETUP>
export DEBUG_VAIML_PARTITION=2
export DEBUG_LOG_LEVEL=info
export BF16_SELECT=True
export ADD_TARGET_TO_CFG=True
```

**Verify the toolchain is usable** before compiling:

```bash
python -c "import onnxruntime as ort; \
  assert 'VitisAIExecutionProvider' in ort.get_available_providers(); print('VitisAI EP OK')"
```

- If the VitisAI EP is unavailable after the setup above, **STOP and ask the
  user** for the correct Vitis AI environment (or the `--t` activate script) —
  do not assume, hardcode, or search for one.

#### Step 6.1 — Prompt: compile the mixed-precision model with VAIML (a choice)

Once the quantized model exists (and its accuracy is validated), **ask the user
whether to compile it with the VAIML compiler**:

> "Quantization is complete. Do you want to compile the mixed-precision model
> with the VAIML compiler now? [compile / skip]"

- If the user **skips**, report the quantized model path and stop here — do not
  compile or run.
- If the user **compiles**:
  1. Determine the compiler flags first by dispatching
     `/vai-fe-args --model <quantized_model_patched.onnx> --device <device-id> --output-config vitisai_config.json`
     to `vai-mixed-precision-worker` (Phase 5). Ensure the generated `vitisai_config.json` sets
     `keep_outputs: true` so the partition/CpuBecause artifacts are written for
     Step 6.3, and carries the user's exact device string in
     `vaiml_config.device`.
  2. Compile in two steps. First, if Phase 4 has not already produced it,
     **patch the model for VAIP** so `com.amd.quark`
     EQDQ/BFP nodes carry the `shape`/`data_type` XIR attributes and bf16
     zero-points (a no-op copy for plain QDQ VINT8/BF16 models):
     ```bash
     python3 "$VAI_MIXED_PRECISION_SCRIPTS/vaip_quark_op_registration.py" \
         --input <quantized_model.onnx> --output <quantized_model_patched.onnx>
     ```
     Then **compile the patched model** with the shared VAIML compile driver,
     which goes through ONNXRuntime + the `VitisAIExecutionProvider` and
     registers any `com.amd.quark` custom ops found in the graph before
     creating the session:
     ```bash
     python3 "$VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS/compile.py" \
         <quantized_model_patched.onnx> \
         --vitisai-config vitisai_config.json --cache-dir <model_stem> \
         [--session-config KEY=VALUE ...]
     ```
     Pass `--session-config` only with the entries the quantization sub-skill
     returned, and pass the same entries to the board run.
     Always run the patch step, including for plain QDQ (VINT8/BF16) models —
     it costs nothing there and keeps a single artifact for compile, partition
     analysis and board execution.

     **The final binaries must be produced through VAIP.** `compile.py` is the
     only entry point that may produce the artifact you hand to the board,
     because the VAIP component (graph partitioning through the VitisAI EP,
     custom-op registration, the `vaip-pass_vaiml_partition` pass) participates
     in what gets compiled. Driving `flexml` or `vaiml-lite-cli` directly skips
     that component and can compile something different from what an actual
     user's end-to-end flow produces — see
     [Direct compiler calls are for iteration only](#direct-compiler-calls-are-for-iteration-only).

     For a fast frontend/partition-only probe (no AIE binary — useful to check
     partitioning before a full compile) use the `compile_probe.py` probe of the
     `vai-compiler-options-template` skill on the **same patched model**:
     ```bash
     python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_probe.py" <quantized_model_patched.onnx> \
         --product-profile "$VAI_COMPILER_OPTIONS_SCRIPTS/vai_profile.py" \
         --config vitisai_config.json --mode capability \
         --cache-dir <model_stem> -o compile_probe.json
     ```
  3. **Verify the compile actually succeeded.** ORT can print "Compilation
     successful" while AIE errors force CPU fallback — check the log for errors
     and confirm the cache dir is populated, as the compile scripts' own error
     scan does.

#### Direct compiler calls are for iteration only

`vaiml-lite-cli` drives the compiler standalone and **bypasses VAIP**.
`compile_probe.py --mode capability` goes through VAIP, as `compile.py` does,
but stops the compile at `partition-mlir`, so it builds no AIE binary. Neither
produces the deliverable.

- **Use them** to iterate quickly: checking whether a frontend flag removed a
  partition boundary, reading the operation statistics, triaging `CpuBecause`
  messages. They reach the same frontend/partition stage, so the partition
  count they report is the one to steer on.
- **Never use them** to produce the deliverable, to declare a model
  board-ready, or to claim a final result. They stop short of the end-to-end
  flow a user runs: the probe builds no AIE binary, and `vaiml-lite-cli` skips
  VAIP.
- Before reporting a result as final, re-run the full `compile.py` path and
  report **that** compile's numbers. If a flag helped under the probe but the
  VAIP compile disagrees, the VAIP compile wins.

#### Step 6.2 — Inspect the partitioning (recommended after every compile)

A successful compile does not mean the model reached a single NPU partition.
Dispatch the `vai-partition-analysis` sub-skill to `vai-mixed-precision-worker`
on the compile output to report the
operation statistics, the partition count, and the AIE/CPU split, and — when
more than one partition was produced — to propose remediation (frontend flags
first, Quark-config changes when the break is quantization-caused):

```
Assignment:
  Sub-skill: vai-partition-analysis
  Command:   /vai-partition-analysis --compile-dir <model_stem> --model <quantized_model_patched.onnx> \
                 --config vitisai_config.json --device <device-id>
  Model:     <quantized_model_patched.onnx>
  Workspace: <working directory>
  Device:    <user's exact device string>
  Expected outputs: partition count, AIE/CPU split, all CpuBecause messages, proposed changes
```

The goal is **1 partition / 100% on AIE**. If a single partition with 100% offloading
is not possible, then the next best goals would combine the smallest possible number
of partitions with the highest possible offloading percentage. For example:
- "1 partition and greater than 98% offloading"
- "less than 3 partitions and close to 100% offloading".

If `vai-partition-analysis` proposes a
change, apply it and re-compile (Step 6.1) to evaluate — `vai-partition-analysis`
always closes with a re-compilation.

#### Step 6.3 — Run the compiled model on the board

**Only after a successful compilation**, act on the board decision taken up
front in [Board Execution: Ask First](#board-execution-ask-first-mandatory). If
that question was never asked, ask it now before going any further.

- **Board execution declined** — report the compiled artifacts and stop.
- **User's own board setup** — run the exact command / harness the user gave
  you, against the Phase 6.1 compile cache. Do not invent board commands, hosts,
  or flags.
- **Bundled board-run script** — only when
  `run_on_board.py` exists in the scripts folder of the
  `vai-custom-op-implementation` skill. It
  reuses the Phase 6.1 compile cache (no recompile) and handles SSH, file sync,
  the `com.amd.quark` custom-op registration, and VE2 board locking:
  ```bash
  # Remote Strix board via SSH
  python3 "$VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS/run_on_board.py" \
      --boardhost <BOARDHOST> -p . -- <quantized_model_patched.onnx> \
      --input-dir <inputs_dir> --output-dir board_outputs

  # Remote VE2 board (with board locking); -t points at the Vitis AI activate script
  python3 "$VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS/run_on_board.py" \
      --boardhost <BOARDHOST> --board-type telluride -t <activate_path> -p . \
      -- <quantized_model_patched.onnx> --input-dir <inputs_dir> --output-dir board_outputs

  # Locally (already on the board host)
  python3 "$VAI_CUSTOM_OP_IMPLEMENTATION_SCRIPTS/run_on_board.py" \
      -p . -- <quantized_model_patched.onnx> --input-dir <inputs_dir> --output-dir board_outputs
  ```
  When the model was compiled with `--session-config` entries, append the same
  entries after `--`. `run_on_board.py` passes them to `run.py`, so the board
  session gets the graph that was compiled.

After a successful board run, compare the board outputs against the
full-precision CPU reference and report accuracy metrics and performance.
Record both in the variant's `metrics.json`, so the validation level of
Step 6.4 can plot them — always with the same latency measure for every
variant:

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" variant \
    --dir <variant_dir> \
    [--board-accuracy-table <board_outputs_vs_fp32.json>] [--board-accuracy <metric>=<value>] \
    --board-latency-ms <ms> --board-latency-source "<how it was measured>"
```

#### Step 6.4 — Report

Report the quantized model path, the compiler flags used, the partition count
and AIE/CPU split (from Step 6.2), the accuracy drop against the budget (how
much of it was used), the `perf-guard` verdict with the predicted regression
against each performance baseline, and — if the board was run — the on-board
accuracy and performance versus the FP32 reference.

When more than one variant or candidate was compiled, dispatch
`vai-accperf-pareto` to put them on accuracy-performance axes and present the
**Pareto frontier** as the trade-off menu, rather than only the single best
`quant_score`. Each variant's CPU accuracy for the selected metric must be in
its `metrics.json` first. Take it from the quantization run that produced the
variant — pass `--accuracy-json <variant_dir>/accuracy_cpu.json` to that
`mixed_precision_quantize.py --evaluate` run in Phase 3 — and record it with
`mixed_precision_metrics.py variant --accuracy-metric <metric>
--cpu-accuracy-result <variant_dir>/accuracy_cpu.json`. **Never re-run
`mixed_precision_quantize.py` with `--evaluate` here**: it quantizes before it
evaluates, so it would replace the model being reported. If the JSON was not
written, score the existing model with `mixed_precision_quantize.py
--evaluate-only --input <fp32.onnx> --output <variant model> --accuracy-json
<variant_dir>/accuracy_cpu.json` (same evaluation options, no quantization).
For an external eval pipeline use `--cpu-accuracy <metric>=<value>`. If the user
named the metric they care about, pass it as `--metric`.

```
Assignment:
  Sub-skill: vai-accperf-pareto
  Command:   /vai-accperf-pareto --workdir <exploration_root> [--metric <metric>]
  Workspace: <exploration_root>
  Device:    <user's exact device string>
  Expected outputs: accperf_pareto.html, accperf_pareto.md, per-plot frontier, candidates not plotted
```

The prediction level (CPU accuracy vs the post-compile `perf_factor`) needs
only compiles; the validation level (board accuracy vs board latency) appears
once Step 6.3 results are recorded.

### Phase 7: Iteration (if accuracy/performance not met)

If results don't meet criteria:
1. **Accuracy too low**: Keep more layers out of INT8 (they stay FP32)
   - Identify failing output elements
   - Use sensitivity analysis to find problematic layers
   - Exclude the most sensitive layers from quantization
2. **Performance too slow**: Quantize more layers to VINT8, or return small
   INT8 islands to FP32 when their Q/DQ boundaries cost more than they save
   - VINT8 should be faster than BF16 (flag if not)
   - `mixed_precision_metrics.py perf-guard` against the
     [performance baselines](#performance-baselines) decides; see
     [Spending the budget](#spending-the-budget)
3. **Loop back** to Phase 2 with updated configuration, still with plain PTQ
   (no `--adaround`) — every iteration of this loop stays on plain PTQ.
4. **Once a config meets criteria, or exploration has exhausted reasonable
   options**: stop iterating with plain PTQ first. Only then consider the
   opt-in [AdaRound final-stage pass](#adaround-fine-tuning-opt-in-final-stage-only) —
   either because the user asked for it up front, or because the best config
   found still fails the accuracy gate and the user wants to try to recover it.
   Do not fall back to AdaRound earlier in the loop.
5. **Gate still not met after the supported levers**: offer the user only
   supported next steps (more FP32 exclusions, AdaRound, more calibration, full
   BF16/FP16) or report the shortfall. **Never offer, test, or recommend INT16
   activations (A16W8) or any other precision outside the supported set** — see
   [Supported Precisions Only](#supported-precisions-only-never-propose-int16--a16w8-mandatory).

## Performance Expectations

| Configuration | Relative Speed | Relative Accuracy |
|---------------|----------------|-------------------|
| Full BF16 | 1.0x (baseline) | Highest |
| Full VINT8 | 1.2-2x faster or more | Lower (may fail tolerance) |
| VINT8 + FP32 islands (mixed) | 1.2-2x faster | Between BF16 and VINT8 |

The mixed row holds only when the island boundaries are few: a model with many
small INT8 islands can be slower than full BF16. The
[performance guard](#performance-guard) is what checks it.

## Specialized Quantization Sub-Skills

These specialized methods are shipped as regular sibling skills and are always
available:

| Sub-skill | Use it for | Device | Non-modifying listing |
|-----------|-----------|--------|-----------------------|
| `vai-ffn-quantization` | Detecting and quantizing FFN blocks (MLP projections, attention QKV/output projections, classifier heads) | any | `/vai-ffn-quantization --model <path.onnx> --list-only` |
| `vai-mx6-quant` | MX6 (13-bit block floating-point) quantization of conv-heavy models on VE2, with Deep Quantization on Quark 0.14 — **opt-in: only on an explicit MX6 request** ([MX6 Is Opt-In](#mx6-is-opt-in-mandatory)) | **VE2 only** | none |
| `vai-mha-quant-pattern` | MX6/MX9 block-float Multi-Head Attention on VE2 | **VE2 only — not supported on STX** | `/vai-mha-quant-pattern --model <path.onnx> --list-only` |
| `vai-special-structures` | Answering "if I quantize this node, will it become unsupported?": structures the compiler fuses, ops it decomposes, ops with no INT8 kernel | any | `/vai-special-structures --model <path.onnx>` (always non-modifying) |

Like every other sub-skill, they are dispatched to `vai-mixed-precision-worker`
(see [Sub-skill Dispatch](#sub-skill-dispatch-mandatory)), never invoked
directly, e.g.:

```
Assignment:
  Sub-skill: vai-mx6-quant
  Command:   /vai-mx6-quant --model <path.onnx> --quant-mode mx6 --device <device-id>
  Model:     <path.onnx>
  Workspace: <working directory>
  Device:    <user's exact device string>
  Calibration reader: <original reader path or preprocessing settings, if supplied>
  Tolerances: atol=<X>, rtol=<Y>, pass_rate=<T>%
  Expected outputs: quantized model, required compiler flags, ONNX Runtime session config entries (if any), accuracy report
```

Pass them the
user's exact `--device` string. Each supplies the additional compiler flags its
format requires; resume the core workflow at Phase 5 (Compiler Flag
Determination) once it returns its quantized model. When it also returns ONNX
Runtime session config entries (for example, for a Focus stem in
`vai-mx6-quant`), pass each one as `--session-config KEY=VALUE` to the Phase 6.1
`compile.py` and to the board run.

Both formats need a VE2 device. On STX they are **not applicable**:
the sub-skill reports that and stops — it does **not** retarget the compile to
`ve2`. See
[Never switch the device](#never-switch-the-device).

The listing modes modify nothing and compile nothing, which is why
[`--mode dry-run`](#pattern-skill-survey-step-5) uses them to report which
regions a quantization plan would touch.

**MX6 is relayed, not reimplemented here — and only on request.** `vai-mx6-quant`
owns the whole MX6 pipeline: `scripts/quantize_mx6_quark_contrib.py` (the Quark embedded
contrib, with Deep Quantization) on Quark 0.14, and on Quark 0.13 its own
graph-aware Quark config generator `scripts/gen_quark_config_mx6.py` with its
`mx6_spec/` pattern package.
These choose the MX6 nodes and options, which the VINT8/BF16 flow of this guide
does not. Never generate an MX6 Quark config, hand-write
`BFPQuantizeDequantize` placement, or run MX6 quantization from this guide —
delegate to `/vai-mx6-quant` through `vai-mixed-precision-worker` and resume at
Phase 5 with the model it returns. And delegate only when the user explicitly
asked for MX6: the guide's own evidence never selects it
([MX6 Is Opt-In](#mx6-is-opt-in-mandatory)).

For optional UINT8 input preparation, pass the supplied reader path or
preprocessing settings in the existing assignment. If the worker returns a
prepared model, carry its matching raw input path and compiler options
forward to compilation and evaluation. If the worker reports the preparation
skipped, include its reason in the report to the user.

**Device applicability is part of the answer.** Both block-float sub-skills are
VE2-only. When the target is STX, say so explicitly — name the sub-skill and the
regions it *would* have covered — instead of silently omitting it from the
options. In particular, [`--mode dry-run`](#the-dry-run-report-machine-readable)
reports applicability against the device the user asked for (`device.requested`)
and never rewrites it; `vai-mha-quant-pattern` documents its own STX handling
for the quantization path.

## Plugin Skills

The orchestrator also supports **optional plugin skills** located under
`skills/experimental-methods/`.  Plugins extend the quantization workflow with
experimental capabilities (e.g. extended per-layer precision) that are not part
of the core VINT8 + FP32 pipeline.  The orchestrator
provides a generic facility for calling a plugin: it never hard-codes which
plugins exist, validates availability from the filesystem, and only when the
plugin is present does it execute the plugin and its own sub-commands/options.

### Invoking a Plugin

```
/vai-quantization-guide --model <path.onnx> --plugin <plugin-name> [plugin-specific args...]
```

or, equivalently, the shorthand:

```
/vai-plugin <plugin-name> --model <path.onnx> [plugin-specific args...]
```

### Plugin-Calling Facility (Discovery + Validation + Delegation)

Follow this protocol whenever a plugin is requested:

1. **Resolve** the plugin path: `skills/experimental-methods/<plugin-name>/SKILL.md`.
2. **Validate availability** by checking whether that file exists. Do this
   dynamically — do **not** maintain a hard-coded list of plugin names.
3. **If unavailable**: inform the user the plugin is not installed, and list
   what **is** available by enumerating the directories under
   `skills/experimental-methods/`. Stop — do not attempt the specialized method
   in the core pipeline.
4. **If available**: read the plugin's `SKILL.md` to discover its scope,
   hardware constraints, experimental-feature consent banner, version checks,
   and its own sub-commands/options. Display any consent banner and obtain
   user consent before proceeding. Pass the user's exact `--device` string
   through; if the plugin's format is unsupported on that device, it must
   report the format as not applicable — never retarget the device.
5. **Delegate**: dispatch the plugin to `vai-mixed-precision-worker` as an
   assignment with `Command: /vai-plugin <plugin-name> …` (see
   [Sub-skill Dispatch](#sub-skill-dispatch-mandatory)), passing through any
   plugin-specific arguments to its sub-commands/options and recording the
   consent obtained in step 4. The worker executes the plugin's protocol; the
   core orchestrator never executes it itself and does not interpret
   plugin-specific flags.
6. **Resume**: when the plugin returns its quantized model, resume the core
   workflow at Phase 5 (Compiler Flag Determination) for compilation and
   execution. The plugin's `SKILL.md` supplies any additional compiler flags
   its format requires.

### Available Plugins

Plugins ship under `experimental-methods/` and are deployed by the installer
when present.  They are not referenced by any core skill or agent definition —
enumerate the `experimental-methods/` directory at runtime to see which are
installed.

**Red flags**:
- If VINT8 is slower than BF16 → report compilation/mapping issue
- If mixed-precision is slower than full BF16 → too many precision transitions

## VINT8 Mode

When `--mode vint8`:
- Run FP32 CPU reference
- Quantize once with `full_vint8.json` — no `--fp-*` arguments, so the result
  has no BF16/FP16 QDQ or `Cast` nodes
- Determine flags, compile, compare accuracy, report
- Never run a BF16 baseline and never enter exploration

## Dry-Run Mode

When `--mode dry-run` (full contract in
[`--mode dry-run` in detail](#--mode-dry-run-in-detail)):
- Check preconditions first (Quark importable and at the required version,
  model readable); if one fails, write a `status: "blocked"` report with the
  verbatim `blocker.message` and stop — never report that as an accuracy result
- Run FP32 CPU reference
- Run BF16 baseline on CPU — **no compilation**
- Run VINT8 baseline on CPU — **no compilation**
- Survey `vai-ffn-quantization` and `vai-mha-quant-pattern` through their
  non-modifying `--list-only` listings, dispatched to
  `vai-mixed-precision-worker`; record the regions they would target,
  the MX6/MX9 width, and whether the sub-skills apply on `--device`
  (block float is VE2-only)
- Report accuracy metrics WITHOUT modifying the model, and WITHOUT invoking the
  VAIML compiler, the `VitisAIExecutionProvider` or a board
- Treat a metric miss (`--evaluate` exits 1) as `status: "ok"` with
  `passes_threshold: false`; record an unscoreable gate (`--evaluate` exits 2)
  as baseline `status: "unscored"` and a `blocked` report with
  `blocker.kind: "metric"`; reserve `failed` for genuine errors
- Record provenance — Quark version, AdaRound, calibration source and the
  evaluation sample count — so a recommendation made on too few samples is
  visible as `evaluation.sufficient: false` rather than looking conclusive
- Recommend a strategy based on results and write the machine-readable report
  to the fixed path `<cwd>/dry_run_report.json` (plus the rendered
  `<cwd>/dry_run_report.md`) — the only files the dry-run leaves behind;
  temporary BF16/VINT8 copies live in
  `${TMPDIR:-/tmp}/vai-dry-run-<model_stem>-<timestamp>/` and are removed

## Requantize Mode

When `--mode requantize`:
- Strip existing quantization (`/vai-dequantize-model`, dispatched to
  `vai-mixed-precision-worker`)
- Apply new quantization based on `--config`
- Validate accuracy against baselines
- Report improvement over previous quantization

## Exploration Mode

When `--explore`:
1. Start with full VINT8
2. Run sensitivity analysis on each layer
3. Exclude the most sensitive layers from INT8 (they stay FP32), one at a time
4. After each change, measure accuracy delta
5. Stop excluding when the accuracy threshold is met
6. Spend the remaining budget on performance and pass the performance guard —
   see [Spend the Accuracy Budget on Performance](#spend-the-accuracy-budget-on-performance-mandatory)
7. Report the FP32 layers kept, the budget used and the predicted performance
   against the baselines

Exploration searches **only** over which nodes stay FP32 and which go to VINT8
(plus the supported levers: AdaRound, calibration, full BF16/FP16). It never
tries INT16/A16W8 or any other unsupported precision, not even as a diagnostic.
If the gate cannot be met, report the shortfall instead — see
[Supported Precisions Only](#supported-precisions-only-never-propose-int16--a16w8-mandatory).
It also never switches formats: an MX6-aware exploration happens only when the
user explicitly asked for MX6, and then it is owned by `vai-mx6-quant`, not by
this loop ([MX6 Is Opt-In](#mx6-is-opt-in-mandatory)).

This produces an optimal Quark JSON config file that can be reused.

### Search Direction vs. Config Topology

Bottom-up (start at full VINT8, exclude sensitive layers) is the default search
direction. When full VINT8 collapses the task metric — a detection or pose model
scoring 0.0, for example — a **top-down** search is faster: start from a passing
full-BF16 base and promote groups of nodes to INT8 one at a time, keeping the
groups that still pass.

**The search direction is free; the config topology is not.** A top-down search
is naturally expressed as a BF16 `global_config` with `XInt8Spec`
`specific_layer_config` islands, and that config must never be the one used for
the final quantization run — it produces a model full of
`Cast(to=BFLOAT16)`/`Cast(to=FLOAT)` pairs (see
[Mixed-Precision Default](#mixed-precision-default-vint8--fp32-mandatory)).

Before the final run, invert the winning config:

```bash
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" --input model_fp32.onnx \
    --config winning_bf16_base.json --rewrite-config final_vint8_fp32.json
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" --input model_fp32.onnx \
    --output model_mixed.onnx --config final_vint8_fp32.json \
    --calibration-data calib/*.npz
```

The two configs quantize the same nodes to INT8. The difference is what happens
to the rest: BF16 Q/DQ plus `Cast` pairs in the first, untouched FP32 that the
compiler converts in the second. Re-evaluate the inverted model — it is the one
being shipped.

Intermediate *screening* runs may use the BF16-base config with
`--fp-precision bf16` if that is how the candidate groups are being compared,
but the numbers that go in the report must come from the inverted final model.

### Pre-exploration Gate

**Before entering exploration, verify that exploration is warranted:**

0. If `--mode vint8` was requested, do NOT explore under any circumstance — the
   user asked for a plain INT8 model, not a search. Report the VINT8 accuracy
   and recommend `--explore` as a follow-up if it falls short.
1. Verify op coverage first — if whole op types were left unquantized, fix the
   Quark config and requantize instead of exploring (see
   [Verify the Quantized Op Coverage](#verify-the-quantized-op-coverage)).
2. Rule out a scale conflict. If the run reported a saturating Concat, a
   bounded activation with almost no levels, or a detection collapse, the
   model has a structural problem that exploration cannot search its way out
   of. Requantize with the offending region in floating point
   (`--auto-exclude-saturating-tail` does this automatically) and re-check
   before considering exploration.
3. If task type is **classification** and top-1 matches FP32 → do NOT explore.
   Report success immediately with full VINT8.
4. If task type is **detection** and `--accuracy-metric map` passes → do NOT
   explore. Evaluate with
   `mixed_precision_quantize.py --evaluate --accuracy-metric map`, never with
   element-wise pass rate or PSNR.
5. Only enter exploration for regression models that fail element-wise
   thresholds, or classification/detection models where the functional metric
   (argmax, mAP) itself fails.

Skipping this gate check caused the observed failure where a classification
model (ResNet50) was sent into exploration despite correct top-1. Check it
before any exploration logic runs.

### Convergence Guardrails

The exploration mode uses the following guardrails to ensure the search
converges efficiently and avoids wasting iterations:

| Guardrail | Rule | Rationale |
|-----------|------|-----------|
| **Sensitivity ranking** | Layers are sorted by dynamic range (max |activation|) before exploration | High dynamic range → high quantization error → keep out of INT8 first |
| **One-at-a-time exclusion** | Exclude exactly one layer from INT8 per iteration | Isolates the accuracy impact of each layer |
| **Island locality** | When several candidates rank within noise of each other, exclude the one adjacent to an already-excluded layer before one that sits inside an INT8 region | Extending an existing island costs no new boundary; excluding an interior layer splits one island into multiple islands and adds Q/DQ transitions |
| **Monotonic accuracy** | If excluding a layer does not improve accuracy, re-quantize it and try the next | Avoids wasting the FP32 budget on insensitive layers |
| **Performance budget** | Stop if the number of FP32 layers exceeds 30% of total compute layers | Beyond this, the model is mostly float and mixed-precision offers little speed benefit |
| **PSNR plateau** | Stop when PSNR improves by less than 0.5 dB across 3 consecutive exclusions | Diminishing returns — further exclusions won't meaningfully help |
| **Accuracy target** | Stop *excluding* when the user's accuracy budget is met (`--max-accuracy-drop` from the FP32 baseline, or `--accuracy-threshold` as an absolute floor), then spend what is left of it. The per-metric defaults — pass rate 99.0 at the configured atol/rtol, PSNR 30 dB, mAP retention 0.99, F1 0.95, top-1/top-5/`topk` agreement 0.99 — apply only when no budget was agreed, and a run that stops on one is not finished | The first passing config is rarely the fastest one within budget |
| **Budget spending** | After the gate passes, try returning FP32 groups to INT8 and small INT8 islands to FP32; keep a move only if the gate still passes and `npu_cost` drops | Converts unused accuracy budget into speed; see [Spending the budget](#spending-the-budget) |
| **Performance guard** | The delivered model must not be predicted more than `--max-perf-regression` (default 10%) slower than the fastest performance baseline (`perf-guard`) | Stops a model that passes accuracy but runs slower than not quantizing, or than the model it replaces |
| **Max iterations** | Cap at min(50, total_compute_layers) iterations, **shared** by the exclusion loop and the budget-spending loop and counted across both — not a separate cap per loop | Prevents runaway exploration |
| **Rollback on regression** | If excluding a layer degrades the selected metric, revert it | Guards against interactions where a float layer hurts accuracy |
| **Metric sanity** | Never run exploration on a metric that cannot distinguish the candidates. If two variants with very different task accuracy score within noise of each other, the metric is wrong for the task, not the model | Element-wise metrics on detection heads stall exploration and over-exclude layers to FP32 |
| **Coverage first** | Before exploring, confirm no op type was excluded wholesale by `OpTypesToQuantize` (see [Verify the Quantized Op Coverage](#verify-the-quantized-op-coverage)) | Exploration cannot recover accuracy lost to nodes that were never quantized |
| **Saturating concats first** | Before exploring, let `--auto-exclude-saturating-tail` resolve any Concat whose branches differ by orders of magnitude in dynamic range | A crushed probability branch is a scale conflict, not a sensitivity problem; exploration cannot fix it and will burn its whole FP32 budget trying |

### Exploration Output

The exploration produces:
1. **Sensitivity report**: Ranked list of layers with their sensitivity scores
2. **Exclusion log**: Each iteration's accuracy delta and decision
3. **Optimal config**: A Quark JSON config with the minimal `exclude` set
4. **Summary**: Number of FP32 layers, budget used, and the `perf-guard`
   verdict against the [performance baselines](#performance-baselines)

## Identifying Layers to Exclude from Quantization: Step-by-Step Guide

The key question in mixed-precision quantization is: **which layers should stay
out of INT8 (left in FP32, converted to bf16/fp16 by the compiler) to preserve
accuracy?** This section provides a systematic approach with a worked example.

### Step 1: Establish Baselines

Run the model in three configurations and record accuracy metrics:

```bash
# FP32 reference (golden output)
python "$VAI_MIXED_PRECISION_SCRIPTS/compare_accuracy.py" --reference model_fp32.onnx --model model_fp32.onnx

# Full BF16 baseline (accuracy ceiling for NPU)
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o model_bf16.onnx -c full_bf16.json
python "$VAI_MIXED_PRECISION_SCRIPTS/compare_accuracy.py" --reference model_fp32.onnx --model model_bf16.onnx --pass-rate 99.0

# Full VINT8 baseline (performance ceiling)
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o model_vint8.onnx -c full_vint8.json
python "$VAI_MIXED_PRECISION_SCRIPTS/compare_accuracy.py" --reference model_fp32.onnx --model model_vint8.onnx --pass-rate 99.0
```

**Decision**: If VINT8 meets your tolerance (e.g., PSNR > 30 dB, pass rate above
the configured `--accuracy-threshold`, default 99.0%), stop here — use full VINT8.

> For a **detection** model, replace both `compare_accuracy.py` calls above with
> `mixed_precision_quantize.py ... --evaluate --accuracy-metric map
> --calibration-data <real_samples.npz>`. Element-wise pass rate and PSNR cannot
> rank detection variants — see
> [Selecting the Accuracy Metric](#selecting-the-accuracy-metric).

### Step 2: Run Per-Layer Sensitivity Analysis

Identify which layers contribute most to quantization error:

```bash
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o /dev/null \
    -c full_vint8.json --explore --explore-num-samples 50
```

This outputs a ranked list:
```
Layer sensitivity (highest = most accuracy-critical):
  /model/head/Softmax:        42.1503
  /model/head/MatMul_1:       38.7291
  /model/neck/Add_3:          21.4820
  /model/backbone/Conv_47:    18.3102
  /model/backbone/Conv_46:    15.2710
  /model/backbone/Relu_44:     9.0031
  ...
```

Layers with high dynamic range (large activation magnitudes) lose the most
information when quantized to INT8 and are prime candidates for exclusion.

### Step 3: Iterative Layer Exclusion

Starting from full VINT8, exclude the most sensitive layers from INT8 one at a
time. They stay FP32 — no `--fp-precision` is needed, fp32 is the default:

```bash
# Iteration 1: Exclude the most sensitive layer
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o model_iter1.onnx \
    -c full_vint8.json --fp-nodes "/model/head/Softmax"
python "$VAI_MIXED_PRECISION_SCRIPTS/compare_accuracy.py" --reference model_fp32.onnx --model model_iter1.onnx --pass-rate 99.0

# Iteration 2: Add the next most sensitive layer
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o model_iter2.onnx \
    -c full_vint8.json \
    --fp-nodes "/model/head/Softmax,/model/head/MatMul_1"
python "$VAI_MIXED_PRECISION_SCRIPTS/compare_accuracy.py" --reference model_fp32.onnx --model model_iter2.onnx --pass-rate 99.0
```

Track the accuracy improvement at each iteration:
```
Iteration 0 (full VINT8):     PSNR=18.2 dB, pass_rate=72.1%  ← fails
Iteration 1 (+Softmax):       PSNR=24.7 dB, pass_rate=88.3%  ← improving
Iteration 2 (+MatMul_1):      PSNR=31.4 dB, pass_rate=97.5%  ← improving
Iteration 3 (+Add_3):         PSNR=34.8 dB, pass_rate=98.8%  ← close
Iteration 4 (+Conv_47):       PSNR=36.2 dB, pass_rate=99.4%  ← PASS
```

Stop excluding when the configured threshold for `--accuracy-metric` is met — pass rate
≥ `--accuracy-threshold` (default 99.0%) for regression models, mAP retention
≥ 0.99 for detection models — then
[spend the remaining budget](#spending-the-budget) before delivering.

#### Breaking ties: prefer fewer data-type islands

Sensitivity ranking rarely produces a strict order — several layers routinely
score within noise of each other. Resolve those ties by **where** the layer
sits, not only by how sensitive it is.

An **island** is a maximal run of layers at one precision; each Quantize or
Dequantize between two islands is a boundary that costs the computation of a
kernel and the associated data transfers (as it is not chained).
Excluding a layer that already borders an FP32 (after force-conversion, this
is converted to BF16 or FP16) region
extends that island and adds no boundary. Excluding one from the middle of an
INT8 region splits it in two and adds a pair of transitions:

```
before:  [-------- int8 --------]                 1 island,  0 boundaries
exclude an interior layer:
after:   [-- int8 --] DQ [fp32] Q [-- int8 --]    3 islands, 2 boundaries
exclude a layer at the edge of an existing fp32 island:
after:   [-- int8 --] DQ [---- fp32 ----]         2 islands, 1 boundary
```

So, among candidates of comparable sensitivity, exclude in this order:

1. a layer adjacent to an already-excluded layer (grows an island),
2. a layer at the head or tail of the graph (grows the boundary region by exclusion),
3. an interior layer (splits an island) — and when you take one, check whether
   its immediate neighbours are also near the threshold, since excluding a
   contiguous run of two or three costs the same two boundaries as excluding
   one.

Verify the result: the `num_islands_total` and `num_islands` figures
in `metrics.json`, written by `mixed_precision_metrics.py` after every compile,
report the islands the compiler actually produced. If island count grows while
accuracy does not, the last exclusion bought a boundary for nothing — revert
it and take the next candidate. At equal accuracy, the variant with fewer
islands is the better one.

For a detection model the same loop reads:

```bash
python "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_quantize.py" -i model_fp32.onnx -o model_iter1.onnx \
    -c full_vint8.json --fp-nodes "<head>/Sigmoid" --fp-precision bf16 \
    --calibration-data real_samples.npz --evaluate --accuracy-metric map
```

If consecutive iterations score within noise of each other while the model's
real task accuracy clearly differs, stop — the metric is wrong for the task,
and continuing will over-exclude layers to FP32 for no accuracy gain.

### Step 4: Validate Patterns Across the Model

Often, sensitivity follows structural patterns. In the example above, the
head layers (Softmax, MatMul) are the most sensitive. Check if a structural
rule captures the pattern, and express it as an **exclusion** so the whole head
stays FP32:

```json
{
  "exclude": {
    "node_names": ["^/model/head/.*"]
  }
}
```

This is more maintainable than listing individual nodes and generalizes
better to model variants.

The same pattern syntax applies to `exclude.node_names` and to
`specific_layer_config.target_node_names` (see the rules below). Do **not**
express the float island as a `specific_layer_config` entry with
`BFloat16Spec`/`Float16Spec` — see
[Mixed-Precision Default](#mixed-precision-default-vint8--fp32-mandatory).
`mixed_precision_quantize.py` enforces this: in a config with an integer global
spec, float-only `specific_layer_config` entries are turned into exclusions
(the targeted layers stay FP32) unless `--fp-precision bf16|fp16` is given.

**IMPORTANT — JSON Format vs. Quark `QConfig.from_dict` Format:**

The JSON format shown above (list of `{"target_node_names": [...], "layer_config": {...}}`
objects) is our custom format, consumed by `mixed_precision_quantize.py`. It is NOT the
format that Quark's `QConfig.from_dict` expects. The two formats for `specific_layer_config`
are:

- **Our JSON** (used in config files and throughout this guide):
  ```json
  "specific_layer_config": [
    {"target_node_names": ["^/head/.*"], "layer_config": {"input_tensors": {"spec": "BFloat16Spec", "params": {}}, ...}}
  ]
  ```

- **Quark `QConfig.from_dict`** (paired lists of `[layer_config_dict, node_names_list]`):
  ```json
  "specific_layer_config": [
    [{"input_tensors": {"spec": "BFloat16Spec", "params": {}}, ...}, ["^/head/.*"]]
  ]
  ```

`mixed_precision_quantize.py` bridges the two: it reads our JSON, builds
`dict[QLayerConfig, list[str]]`, and passes that to the `QConfig()` constructor
directly (not through `from_dict`). If you need to call `QConfig.from_dict`
yourself, use the paired-list format.

`QLayerConfig` accepts keyword arguments `input_tensors`, `activation`, `weight`,
`bias`, and `output_tensors`, each a `QTensorConfig` (or `None`). Its `from_dict`
parses the same keys, each containing `{"spec": "<SpecName>", "params": {...}}`.

**IMPORTANT — Pattern Syntax Rules for `target_node_names`:**

Quark's `get_all_target_nodes` interprets patterns as follows:
- **Regex patterns**: MUST start with `^` AND contain `.*` (e.g., `"^/layer4/.*"`)
- **Exact node names**: Plain strings without `^` prefix (e.g., `"/layer4/layer4.1/conv2/Conv"`)
- Patterns starting with `^` but missing `.*` will trigger a Quark warning and may not match

Examples:
```json
"target_node_names": [
    "^/layer4/.*",
    "^/model/(head|neck)/.*",
    "/conv1/Conv"
]
```

**CPU Evaluation:**

A default mixed-precision model (VINT8 + FP32 islands) **is** CPU-evaluable with
ONNXRuntime's CPUExecutionProvider: its float part is plain FP32, so accuracy
can be measured directly against the FP32 reference during exploration.

Models that contain BF16/FP16 `Cast` ops (explicit `--fp-precision
bf16|fp16`) or `com.amd.quark` custom ops (EQDQ/BFP plugins) are CPU-evaluable
too. `Cast` is a standard ONNX op, and `run_cpu` in
`mixed_precision_accuracy_tools.py`, which `--evaluate` uses, registers Quark's
CPU custom-op library for a model importing the `com.amd.quark` domain. Validate
the real model on-device after compilation as well.

### Step 5: Compile and Verify on CPU or NPU

Dispatch to `vai-mixed-precision-worker`:

```
Assignment:
  Sub-skill: vai-fe-args
  Command:   /vai-fe-args --model model_mixed.onnx --device <device-id> --analyze
  Model:     model_mixed.onnx
  Device:    <user's exact device string>
```

Use the generated `vaiml_config.json` to compile and execute the model on the
NPU, e.g., using the VitisAI execution provider.

### Worked Example: BEVFormer Detection Head

A BEVFormer model with ~800 nodes shows poor accuracy in full VINT8:
- Full BF16 baseline: PSNR=48.2 dB, pass_rate=100%
- Full VINT8: PSNR=12.4 dB, pass_rate=41.3%

**Sensitivity analysis** reveals:
1. `pts_bbox_head` (detection head): Contains Softmax, MatMul, and
   ScatterND with very high dynamic ranges (>100). These are numerical
   operations sensitive to precision loss.
2. `img_neck` (feature pyramid): Add operations that aggregate multi-scale
   features are moderately sensitive (dynamic range 15–25).
3. `img_backbone` (ResNet/Swin): Conv+Relu chains are relatively robust
   to INT8 quantization (dynamic range < 10).

**Resulting configuration**:
- Backbone (Conv, Relu): **VINT8** — robust to quantization, fastest
- Neck (Add, Concat): **VINT8** — moderate sensitivity but tolerable
- Detection head: **excluded from INT8** — high sensitivity, stays FP32 and is
  converted to BF16 by the compiler
- Also excluded: Gather, Unsqueeze, ScatterND at model boundaries — these
  are shape/indexing ops that don't benefit from quantization

This corresponds to the `backbone_int8_all_layers_other_fp32.json` preset,
which achieves PSNR=35.1 dB at ~2x the speed of full BF16.

## Listings of Quark configurations

### Start from a preset (`"preset"`)

Seed a config from one of Quark's built-in presets:

```json
{
  "preset": "VINT8",
  "global_config": {
    "input_tensors": { "spec": "XInt8Spec" },
    "weight": { "spec": "XInt8Spec" },
    "bias": null
  }
}
```

`"preset"` maps to Quark's `<NAME>_QCONFIG` object (`VINT8`, `BF16`, `BFP16`). Quark's INT16-activation presets (`A16W8*`) are
refused by `quark_presets.load_preset()` — see
[Supported Precisions Only](#supported-precisions-only-never-propose-int16--a16w8-mandatory).
`global_config` and `extra_options` are then applied as overrides.

### Algorithms (`"algo_config"`) and CLE

On the `QConfig` path Quark derives `include_cle` **only** from `algo_config` —
there is no fallback to a config attribute.

**CLE is opt-in and off by default.** It rewrites the graph (Clip6 to Relu,
cross-layer weight equalization) and costs extra quantization time, so reach
for it only when accuracy falls short — not as a baseline setting. Quantize
first without it; if the accuracy target is missed, re-run with CLE and compare.

```json
{ "preset": "VINT8", "algo_config": ["CLE"] }
```

Accepted names: `CLE`, `SmoothQuant`, `AdaRound`, `AdaQuant`, `GPTQ`,
`Quarot`, `BiasCorrection`. AdaRound is better driven through
`--adaround` (see [AdaRound Fine-Tuning](#adaround-fine-tuning-opt-in-final-stage-only)), which
appends to `algo_config` rather than replacing it, so an explicitly
requested CLE survives.

> **GPTQ is weight-only — never an accuracy-recovery arm.** Once `GPTQ` is in
> `algo_config`, Quark's quantizer silently switches to `weights_only`: every
> activation stays in floating point regardless of the configured specs, and
> Quark's `GptqProcessor` rewrites only MatMul nodes with a constant weight —
> Conv, Gemm and activation×activation MatMul are never touched. On a
> VINT8-style request the result is a model with `0 Q + N DQ` nodes that still
> scores a near-perfect PSNR against FP32, because its activations *are* FP32.
> `mixed_precision_quantize.py` therefore refuses `GPTQ` unless the config
> states `"WeightsOnly": true` in `extra_options`, refuses it on a graph
> without a constant-weight MatMul, and fails any run that produced 0
> activation quantize nodes while the config quantizes activations.
> Weight-only quantization is **out of scope** for the VINT8 / mixed-precision
> modes and for exploration — never propose GPTQ to close an accuracy gap. It
> is a valid deliverable only when the user explicitly asked for a weight-only
> model, stated as `"WeightsOnly": true`.

### Rules for `extra_options` (important)

`QConfig` stores extra options in two shapes, and they are **not**
interchangeable:

| Construction | Resulting `extra_options` |
| --- | --- |
| `QConfig(..., extra_options={...})` | nested: `{"extra_options": {...}}` |
| `QConfig.from_dict({"extra_options": {...}})` | flat: `{...}` |

Quark's `_check_q_config` merges the nested dict **over** the flat keys
(`extra_options.update(extra_options.pop("extra_options"))`), and warns
that the flat form "will be deprecated in the next release".

Consequences:

- Never write `qconfig.extra_options["Foo"] = x` — a same-named preset
  value clobbers it. Use `quark_presets.set_options(qconfig, Foo=x)`.
- After `QConfig.from_dict`, call
  `quark_presets.normalize_extra_options()`.
- `scripts/quark_presets.py` is the single place that encodes these
  rules; every entry point in this bundle goes through it.

The built-in presets populate the deprecated `activation` field of
`global_config`; `quark_presets.load_preset()` rewrites it to
`input_tensors` to avoid Quark's removal warning. Always write
`input_tensors` in your own configs.

> **`OpTypesToQuantize` is an allow-list, not a hint.** When it is non-empty,
> Quark quantizes *only* those op types and silently leaves every other compute
> node in float. Leave it as `[]` (Quark's own default op set) unless you
> deliberately want to restrict quantization, and verify the result — see
> [Verify the quantized op coverage](#verify-the-quantized-op-coverage).

> **`DedicatedQDQPair` defaults to `true`.** `NPU_OPTION_DEFAULTS` pins it, so
> an excluded FP32 consumer of an INT8 tensor reads the unrounded value. Set
> `false` in a config's `extra_options` only for the trade-off described in
> [Island Boundaries](#island-boundaries-int8-outputs-with-fp32-consumers).

### full_vint8.json

```json
{
    "preset": "VINT8",
    "global_config": {
        "input_tensors": { "spec": "XInt8Spec", "params": {} },
        "weight": { "spec": "XInt8Spec", "params": {} },
        "bias": { "spec": "XInt8Spec", "params": {} }
    },
    "extra_options": {
        "OpTypesToQuantize": []
    }
}
```

The preset already provides `OptimizeModel`, `ConvertBNToConv`,
`ConvertSigmoidToHardSigmoid`, `ConvertClipToRelu`,
`SplitLargeKernelPool`, `ReplaceClip6Relu`,
`ConvertReduceMeanToGlobalAvgPool` and the four `RemoveQDQConv*` flags,
so they only need listing here when overriding one.

### full_bf16.json

```json
{
    "global_config": {
        "input_tensors": { "spec": "BFloat16Spec", "params": {} },
        "weight": { "spec": "BFloat16Spec", "params": {} },
        "bias": { "spec": "BFloat16Spec", "params": {} }
    },
    "extra_options": {
        "IgnoreWarnings": false,
        "SimplifyModel": false,
        "OptimizeModel": false,
        "BF16QDQToCast": true
    }
}
```

### Sample of mixed vint8 + fp32 config: backbone_int8_all_layers_other_fp32.json

Everything outside the backbone/neck is excluded from quantization and stays
FP32; the compiler converts it to bf16/fp16. There is no `specific_layer_config`
with a float spec — that is the point.

```json
{
  "preset": "VINT8",
  "global_config": {
    "input_tensors": { "spec": "XInt8Spec", "params": {} },
    "weight": { "spec": "XInt8Spec", "params": {} },
    "bias": { "spec": "XInt8Spec", "params": {} }
  },
  "exclude": {
    "node_names": [
      "^(?!/model/module/(img_backbone|img_neck)/).*",
      "^(/Gather|/model/module/pts_bbox_head/(Unsqueeze_64|Concat_36|Reshape_2[0-4]|Tile_1|MatMul|Gather_33|Slice_(70|72|76|80)|Sub|Sub_[1-3]|Div_[2-5]|ScatterND_1[3-5]|Transpose_1|Clip|Clip_[12]|Log))$"
    ],
    "subgraphs": []
  },
  "extra_options": {
    "OpTypesToQuantize": [],
    "ActivationSymmetric": true,
    "ConvertBNToConv": true,
    "ConvertSigmoidToHardSigmoid": false,
    "ConvertClipToRelu": false,
    "ConvertSplitToSlice": true,
    "SplitLargeKernelPool": false,
    "ReplaceClip6Relu": true,
    "ConvertReduceMeanToGlobalAvgPool": false,
    "RemoveQDQConvClip": false,
    "RemoveQDQConvPRelu": false,
    "RemoveQDQConvRelu": false,
    "RemoveQDQConvLeakyRelu": false,
    "Int32Bias": false,
    "IgnoreWarnings": false,
    "SimplifyModel": false,
    "OptimizeModel": false,
    "EnableDualQuantNodePairs": true
  }
}
```

> `BF16QDQToCast` belongs to full-BF16 configs only. It has no effect here
> because nothing is quantized to BF16 — do not copy it into a mixed config.

---

## Edge Quantization in Runtime

### Overview

Edge quantization controls **where** the data type conversions at model
boundaries are performed — on the host (by the runtime) or on the NPU (as
a kernel). This is an orthogonal optimization to the precision-assignment
choices (vint8/bf16) above.

### The `--edge-quant` Option

```
/vai-quantization-guide --model model.onnx --device ve2-xc2ve3858 --edge-quant both
```

| Value | FE Flag Generated | Effect |
|-------|-------------------|--------|
| `none` | (no flag) | Default. Boundary Q/DQ handled by NPU kernels |
| `input` | `input-quantization-in-rt=1` | Input Q handled by runtime |
| `output` | `output-dequantization-in-rt=1` | Output DQ handled by runtime |
| `both` | `edge-dtype-conversion=cpu` | Both handled by runtime |

### When to Use `--edge-quant`

Use edge quantization when your model has:

1. **Float inputs → int8 core**: The model receives fp32 data but the
   backbone runs in int8. Instead of dedicating an NPU QuantizeLinear
   kernel to the input conversion, offload it to the runtime.

2. **Int8 core → float outputs**: The model produces int8 results that
   must be dequantized to fp32 for the application. Offload the
   DequantizeLinear to the runtime.

3. **Mixed-precision models where the input/output precision differs
   from the compute precision**: Common in YOLO models with int8 backbone
   but float detection heads.

**Do NOT use** when:
- Model inputs and outputs are already int8 (no conversion needed)
- Full BF16 models (no quantization at all)
- The Q/DQ at the boundary is part of a fake QDQ pair (these are handled
  differently by the QDQ detection algorithm)

### The `--edge-quant-auto` Option (Stretch Goal: Auto Mode)

When `--edge-quant-auto` is specified, the skill automatically evaluates
whether edge quantization is beneficial:

```
/vai-quantization-guide --model model.onnx --device ve2-xc2ve3858 --edge-quant-auto
```

**Algorithm**:

1. **Detect boundary Q/DQ ops**: Scan the model for QuantizeLinear ops
   that consume model inputs and DequantizeLinear ops that produce model
   outputs. If none exist, report "edge quantization not applicable."

2. **Compile without edge quant**: Run the compiler without edge-quant
   flags and record:
   - NPU kernel count
   - Number of `QuantizeLinear` / `DequantizeLinear` kernels at edges
   - Scale factors used at boundaries

3. **Compile with edge quant**: Run the compiler with
   `edge-dtype-conversion=cpu` and record:
   - NPU kernel count (should be lower by the number of edge Q/DQ ops)
   - Whether any new CpuBecause messages appeared
   - Scale factors in `flexmlrt-hsi.json` `rt_transformations`

4. **Compare and recommend**:
   - If kernel count decreased AND no new CpuBecause → **recommend enabling**
   - If CpuBecause appeared → **recommend disabling** (edge quant broke
     something downstream)
   - If kernel count unchanged → edge Q/DQ were already handled differently

5. **Report tradeoffs**:
   ```
   ┌──────────────────────┬────────────┬────────────────┐
   │ Configuration        │ NPU Kernels│ Edge Q/DQ in RT│
   ├──────────────────────┼────────────┼────────────────┤
   │ Without edge quant   │    247     │      0         │
   │ With edge quant      │    243     │      4         │
   └──────────────────────┴────────────┴────────────────┘
   → Recommendation: Enable `edge-dtype-conversion=cpu`.
     Saves 4 NPU kernels by offloading boundary Q/DQ to runtime.
     Scale factors propagated to flexmlrt-hsi.json.
   ```

6. **Performance estimation** (when board is available):
   - If `--stage exec` is also specified, run both configurations on
     hardware and report the latency difference
   - Typical expectation: edge quant reduces latency by 1-5% depending
     on model size (bigger models see smaller relative benefit)

### How It Works Internally (Domain Knowledge)

The FPConversionPass in the compiler uses edge quantization flags to decide
which Q/DQ operations at function boundaries should be preserved (for
runtime handling) vs. converted (into NPU kernels):

```
With input-quantization-in-rt=1:
  ┌─────┐    ┌───┐    ┌─────────┐
  │ arg │ -> │ Q │ -> │ NPU ops │ -> ...
  └─────┘    └───┘    └─────────┘
                ↑
     This Q is PRESERVED in the compile graph.
     Runtime performs: float_input * (1/scale) → int8
     Scale factor recorded in flexmlrt-hsi.json.

Without input-quantization-in-rt=1:
  ┌─────┐    ┌───────────────────┐    ┌─────────┐
  │ arg │ -> │ NPU QuantizeLinear│ -> │ NPU ops │ -> ...
  └─────┘    └───────────────────┘    └─────────┘
                       ↑
     This Q becomes an NPU kernel (QuantizeLinear3D or similar).
```

The MoveCastDown pass then moves any residual cast operations (from
`fp-conversion-keep-function-signature=1`) closer to the function boundary,
so they combine with the edge quantization annotation rather than creating
separate cast kernels mid-graph.

### Example: YOLO Model with Edge Quantization

A YOLO model with float inputs, int8 backbone, and mixed detection head:

```bash
# Without edge quant: 3 partitions due to input/output Q/DQ kernels
/vai-quantization-guide --model yolov8m_int8.onnx --device ve2-xc2ve3858 \
  --edge-quant none

# With edge quant: single partition, boundary Q/DQ offloaded to RT
/vai-quantization-guide --model yolov8m_int8.onnx --device ve2-xc2ve3858 \
  --edge-quant both

# Auto-detect: compiles both ways and recommends
/vai-quantization-guide --model yolov8m_int8.onnx --device ve2-xc2ve3858 \
  --edge-quant-auto
```

### Integration with Other Flags

Edge quantization flags compose with other FE experiment flags:

```json
{
  "enable_f32_to_bf16_conversion": true,
  "fe_args": "edge-dtype-conversion=cpu"
}
```

The full flag precedence for a mixed-precision model with edge quant:
1. `enable_f32_to_bf16_conversion=true` — force-converts naked fp ops to bf16.
2. `edge-dtype-conversion=cpu` — offloads input boundary Q and output boundary DQ
    to runtime.

These two flags together represent the maximum mixed-precision configuration
with runtime-handled edges. The edge quant flag does NOT conflict with any
other flag; it changes where certain Q/DQ operations are executed.
