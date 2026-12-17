---
name: vai-ffn-quantization
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: 'Identify and quantize Feed-Forward Network (FFN) layers in ONNX models.
  An FFN is any MatMul+Add (weight+bias) linear layer: MLP projections, attention
  QKV projections, attention output projections, and classifier heads. This skill
  detects all FFN patterns, groups them into blocks, and assigns precision per block.
  In a ViT/MHA context all FFNs go to VINT8 by default; otherwise each FFN block is
  quantized atomically to a single dtype and different blocks may take different dtypes
  (VINT8 or BF16/FP16). Use when detecting or quantizing FFN and projection layers.'
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# FFN Quantization Sub-Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Parse Arguments

This skill expects arguments in this form:

```
--input <onnx_model> [--precision int8|bf16|fp16|fp32] [--context auto|vit|generic] [--output <quantized.onnx>] [--list-only] [--layer-filter <regex>]
```

- `--input <path>`: **(MANDATORY)** Path to the input ONNX model (.onnx or .onnxtxt). This is the argument name of both `ffn_quantize.py` and `extract_ffns.py` (there is no `--model` option).
- `--precision <int8|bf16|fp16|fp32>`: **(OPTIONAL, default: context-dependent)** Target precision for the detected FFN weights and biases. In a ViT/MHA context the default is `int8`. In a generic context there is no default; the precision to be assigned per FFN block is an outcome of the mixed-precision exploration process. An explicit `--precision` forces the same dtype on every block which is useful for obtaining a baseline model.
- `--context <auto|vit|generic>`: **(OPTIONAL, default: auto)** Overrides model-context detection. `vit` forces the all-VINT8 ViT recipe, `generic` implements per-block precision assignment, `auto` runs the detection workflow described below to distinguish between `vit` and `generic` context.
- `--output <path>`: **(OPTIONAL)** Path for the quantized output model. Required unless `--list-only` is given.
- `--list-only`: **(OPTIONAL)** Only detect and report FFN layers/blocks; do not modify the model
- `--layer-filter <regex>`: **(OPTIONAL)** Restrict quantization to FFN layers whose MatMul node name matches this regular expression

**Where the scripts are.** This skill directory contains only this `SKILL.md`.
`ffn_quantize.py` and `extract_ffns.py` are shipped in the `scripts/` directory
of the `vai-quantization-guide` skill (`skills/vai-quantization-guide/scripts/`
in the installed bundle). Run them from there, or with that path.

**`--context` is not a script flag.** The model-context decision (ViT/MHA vs
generic) is driven by this option/switch and is made by the worker following
*Model Context Detection* below. Encode the decision in the `--precision` and
`--layer-filter` values you pass to `ffn_quantize.py`.

## Scope

This skill identifies **all Feed-Forward Network (FFN) layers** in ONNX models
and applies quantization to their weights and biases. An FFN is any linear
layer represented as a `MatMul` with a 2D weight initializer followed by an
`Add` with a 1D bias initializer. This includes:

- MLP projections (up-projection, down-projection)
- Attention QKV projections (fused or separate)
- Attention output projections
- Classifier/head linear layers

An FFN layer consists of:
- A `MatMul` node where one input is a 2D graph initializer (weight)
- An `Add` node immediately downstream whose other input is a 1D initializer (bias)
- Optionally followed by an activation function (GELU, ReLU, SiLU, etc.)

FFNs are grouped into **blocks** based on their structural role in the model:

| Block Type | FFNs per Block | Description |
|------------|----------------|-------------|
| **MLP block** | 2 | Up-projection (with activation) + down-projection (no activation) |
| **Attention block** | 2 | QKV in-projection (no activation) + output projection (no activation) |
| **Tail** | 1–2 | Standalone linear layers (classifiers, heads) at model start/end |

## What This Skill Does (Workflow)

1. **Pattern Detection**: Scans an ONNX graph for **all** MatMul+Add patterns
   where the MatMul has a 2D weight initializer and the downstream Add has a
   1D bias initializer. Does NOT filter by dimension ratio or structural role —
   every such pattern is an FFN.

2. **Activation Detection**: For each FFN, checks whether the Add output feeds
   directly into an activation function (Gelu, Relu, Silu, etc.).

3. **Block Grouping**: Groups FFNs into blocks (MLP blocks, attention blocks,
   tail) based on weight shapes and activation presence.

4. **Weight/Bias Extraction**: Reports the weight and bias initializer names,
   shapes, and current quantization state for each detected FFN layer.

5. **Context Classification**: Decides whether the model is a ViT/MHA model or a
   generic one, which determines whether FFNs are uniformly VINT8 or typed per
   block — see *Model Context Detection* below.

6. **Quantization Application**: For blocks assigned as VINT8, applies
   QDQ fake quantization (symmetric, power-of-two, per tensor).
   Blocks assigned BF16 or FP16 are left unchanged for compiler force-conversion.

---

## Model Context Detection (mandatory first step)

Before assigning any precision, classify the model context when `--context auto`
has been assumed:

**ViT / MHA context** — detection takes place in a dedicated MHA quantization
sub-skill, when present. In case of successful detection, `--context vit` is passed.

**Generic (non-ViT) context** — no attention primitives have been detected. In such
case, `--context generic` is passed.

---

## Block-Atomic Precision Assignment in the Generic Context

Two rules govern the generic context:

1. **A block is atomic.** Every FFN inside one block (e.g., up-projection and
   down-projection of an MLP block) gets the **same** dtype.
2. **Blocks are independent.** Block *i* may be VINT8 while block *j* is BF16/FP16.

> **VE2 default.** `mixed_precision_quantize.py` keeps FFN linears over
> token-major activations (rank >= 3) in float
> (`--auto-exclude-token-linear`): there, a VINT8 FFN compiles to a 1x1 Conv2d
> with `Transpose4d` re-layouts and is slower than the bf16 GEMM. Both linears
> of a block are excluded together, so rule 1 holds. See
> [Red flag 4](../vai-quantization-guide/SKILL.md#red-flag-4-an-int8-linear-on-token-major-activations-ve2).

## Supported FFN Patterns

The detection handles these structural variants:

| Pattern | Description |
|---------|-------------|
| `MatMul → Add` | Basic FFN: weight matmul followed by bias add |
| `MatMul → Add → Activation` | FFN followed by an activation (GELU, ReLU, SiLU, etc.) |
| `MatMul → Q → DQ → Add` | Already-quantized FFN (INT8 Q/DQ between matmul and bias) |
| `MatMul → BFPQuantizeDequantize → Add` | MX/BFP-quantized FFN |
| `Gemm` (with bias) | Fused MatMul+Add as a single Gemm node |
| `Gemm → Q → DQ → Reshape → Q → DQ → Activation` | Quantized FFN with activation behind Q/
DQ/Reshape chain |
| `Add → Q → DQ → Reshape → Q → DQ → Activation` | Quantized bias Add with activation behind pass-through ops |

### Activation Detection Through Q/DQ Chains

In quantized (QDQ) models, activation functions are not the direct consumer
of the bias Add/Gemm output. Instead, there are intermediate pass-through
nodes (QuantizeLinear, DequantizeLinear, Reshape, Cast, BFPQuantizeDequantize)
between the FFN output and the activation. The detection traces forward through
single-consumer chains of these pass-through ops (up to 8 hops) to find
activations that logically belong to the FFN layer.

## Detection Algorithm

An FFN is identified by three criteria (all must hold):

1. **Has a 2D weight initializer**: One input to the MatMul is a graph
   initializer with exactly 2 dimensions `[in_features, out_features]`.
   This excludes attention score MatMuls (Q×K^T, attn×V) where both
   inputs are runtime tensors.
2. **Has a bias Add immediately downstream**: The MatMul output (possibly
   through Q/DQ) feeds into an Add whose other input is a 1D initializer.
3. **Weight is 2D**: Not 3D/4D (which would indicate a batched matmul).

No dimension-ratio filtering is applied. All MatMul+Add patterns meeting
these criteria are FFNs regardless of their structural role (MLP, attention
projection, classifier head, etc.).

### Previous error (corrected)

Earlier versions of this skill used dimension-ratio heuristics (e.g.,
`out_features / in_features ∈ {2, 3, 4, 8}`) and structural context to
exclude attention projections from FFN detection. This was wrong — attention
QKV projections (`dim → 3*dim`) and output projections (`dim → dim`) are
equally valid FFNs. The ratio heuristic also failed for fused QKV projections
(ratio 3) and square projections (ratio 1).

## Usage Examples

### FFN detection and quantization

```bash
# List all detected FFN layers without modifying the model
python ffn_quantize.py --input model.onnx --list-only

# Quantize all FFN weights and biases to INT8 (ViT/MHA context)
python ffn_quantize.py --input model.onnx --output model_ffn_int8.onnx --precision int8

# Generic (non-ViT) model: demote one block at a time, leave the rest BF16
python ffn_quantize.py --input model.onnx --output model_ffn_mixed.onnx \
    --precision int8 --layer-filter "mlp_block_3"

# Quantize only specific layers (by regex on node name)
python ffn_quantize.py --input model.onnx --output model_ffn_int8.onnx \
    --precision int8 --layer-filter "mlp|ffn"

# Dequantize FFN layers back to float (for re-quantization experiments)
python ffn_quantize.py --input model_quant.onnx --output model_ffn_fp32.onnx --precision fp32
```

### FFN block extraction and reporting

```bash
# Report all FFN blocks in a model
python extract_ffns.py --input model.onnx

# JSON output
python extract_ffns.py --input model.onnx --format json

# Filter by node name pattern
python extract_ffns.py --input model.onnx --layer-filter "mlp"
```

## Example: ViT Encoder (vit_encoder_b1_s256_d512_m2048_h16_l12)

This model has **48 FFNs** organized into 24 blocks:

| Block Type | Count | FFNs/Block | FFN 1 | FFN 2 | Total FFNs |
|------------|-------|------------|-------|-------|------------|
| MLP block | 12 | 2 | up-proj [512→2048] + Gelu | down-proj [2048→512] | 24 |
| Attention block | 12 | 2 | QKV in-proj [512→1536] | out-proj [512→512] | 24 |

- **MLP blocks**: One FFN with activation (Gelu), one without
- **Attention blocks**: Both FFNs without activation
- **Tail**: None (model ends with LayerNormalization)
- **Attention score MatMuls** (Q×K^T, attn×V): 24 nodes excluded — both
  inputs are runtime tensors, no weight initializer

## Integration with Mixed-Precision Workflow

This skill is a building block for the broader mixed-precision strategy:

1. Run pattern detection to identify FFN layers and group them into blocks
2. Classify the model context (ViT/MHA vs generic) — see *Model Context Detection*
3. ViT/MHA context: quantize or convert all FFN weights/biases to the type indicated by
   the `--detection` flag combine with the precision choices selected for attention
   layers
4. Generic context: assign dtypes per block, starting from all-BF16/all-FP16 and
   demoting blocks to VINT8 in rank order, remeasuring accuracy after each
   demotion (or after each small group, if feasible, for larger models). Keep a demotion
   only if it does not regress accuracy below the target.
5. Stop when accuracy degrades.
6. Record the final pre-block data type map in the report.

## Residual-Add Exclusion (mandatory for ViT encoders)

From the ViT encoder quantization sweep (12 shapes, d512–d2048,
s256–s1024): **baseline per-tensor INT8 on the full encoder collapses to
0.10% top-1**. No INT8 scheme recovers it — asymmetric, float-scale,
SmoothQuant+BiasCorrection all stay ≤0.20%. In that research sweep only more
bits (INT16) or **excluding the deep residual-stream Adds** from INT8 recovered
accuracy. INT16 is a research finding only, not a deployment option: this skill
never uses or proposes it. Exclude the Adds.

The cause is entirely the 13 residual-stream Add outputs
(`add_12`..`add_24`), which carry outlier activations (max |x| ≈ 277–281).
These interleave into two kinds — attention residual Adds (odd indices) and
MLP residual Adds (even indices, deep) — and **both branches must be
excluded**: dropping only one branch collapses accuracy back to ≈0%.

| Excluded → BF16 set             | count | top-1 (2k) |
|---------------------------------|------:|-----------:|
| 13 Adds (`add_12..24`)          | 13    |   68.30 %  |
| only the odd attention Adds     |  6    |    0.05 %  |
| only 7 MLP Adds (even, deep)    |  7    |    0.15 %  |

Late residual Adds (20–23) are the most sensitive; early ones tolerate INT8
better — consistent with residual magnitude growing with depth.

### BF16 casting pattern for excluded Adds

In the research sweep, FP32, BF16 and INT16 recovered equally for the excluded
Adds (INT16 is not a supported option here). Use BF16
(via cast-style QDQ) for deployment efficiency:

**Detection** — for each residual Add, inspect what consumes its output:
```python
cons_optypes = {c.op_type for c in consumers.get(add_node.output[0], [])}
# {'QuantizeLinear'} → still INT8, needs conversion
# {'Cast'}           → already BF16, skip
```

**Fix** — replace each `QuantizeLinear` with `Cast(to=BFLOAT16)` (single
input: the Add output; drop scale/zero_point inputs) and each downstream
`DequantizeLinear` with `Cast(to=FLOAT)`. Delete the now-unused
`_scale`/`_zero_point` initializers. Fix stale `value_info` dtype entries.

### Dual-branch nuance: LayerNorm branch stays INT8

Each residual Add output feeds two branches: one into `LayerNormalization`
(the next FFN/MHA sublayer input) and one carrying the residual stream
forward to the next Add. **Only the residual-carry branch should be BF16.**
The LayerNorm-feeding branch should remain INT8, matching the model's general
precision recipe. `scripts/strip_attention_qdq.py` implements this split for
the MX9 MHA flow: `--residual-precision bf16|i8` controls the residual-carry
Adds and `--ln-precision i8|bf16` the Add->LayerNormalization branch (default:
carry branch BF16, LayerNorm branch INT8). It rewrites the Add-output
`QuantizeLinear`/`DequantizeLinear` pairs into `Cast(to=BFLOAT16)` /
`Cast(to=FLOAT)` and fixes the intermediate `value_info` dtype. It relies on
that flow's node naming (`node_add*`, `*_qkv0/1/2` Gemms), so for other models
express the split in the Quark configuration and re-quantize.

### Quark configuration for BF16 Add exclusion

Set `BF16QDQToCast = True` in `extra_options` and pass the 13 Add output
tensor names under `ExtendedQuantType.QBFloat16` in `MixedPrecisionTensor`.
Always set `DedicatedQDQPair = True` explicitly — block
floating-point presets don't enable it by default, and without it the VAIML
frontend over-reports unsupported ops in fused clusters.

## >2GB Model Handling

Models exceeding ~2GB (e.g. d2048 shapes) trigger two separate crashes in
Quark 0.13's `quantize_static`:

1. **Auto-detect crash**: `ByteSize()` is called before the external-data
   flag can be set, itself triggering the protobuf 2GB overflow.
2. **Re-inline crash**: `check_onnx_model` → `create_infer_session_for_onnx_model`
   re-inlines the cached model without forwarding `use_external_data_format`.

`ffn_quantize.py` enables by default the loading of external data when loading
the ONNX model with `onnx.load()`. `ffn_quantize.py` itself does not provide an `--external-data` option; it relies on the default behavior of `onnx.load()` to
handle external data.

## Key Insight from Production Quantization

From ViT encoder quantization experience: all FFN layers (MLP projections
AND attention projections) are reliably quantizable to INT8 without accuracy
loss. The accuracy-sensitive components are the residual-stream Adds (which
**must** be excluded to BF16 — see above) and the attention score
computations (runtime×runtime MatMuls) — not the weight MatMuls. This makes
INT8 FFN quantization a safe default that delivers performance without
sacrificing accuracy, provided the residual-Add exclusion is applied.
