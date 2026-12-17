---
name: vai-mha-quant-pattern
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-quantization-guide, vai-fe-args,
  vai-ffn-quantization, vai-quark-op-registration
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: "Block-floating-point Multi-Head Attention (MHA) on the AMD Versal\u2122\
  \ AI Edge Series Gen 2 (VE2). Covers both widths: MX9 (16-bit, SelfAttnMHAMx9Adf\
  \ / CrossAttnMHAMx9Adf) and MX6 (13-bit, SelfAttnMHAAdf / CrossAttnMHAAdf / CrossAttnVariantMHAAdf,\
  \ whose kernels are internally MX6 behind a BF16 interface). Selects the MX6 or\
  \ MX9 datapath by compiler flag for graphs the frontend already matches (e.g. PETR),\
  \ and for ViT-style models additionally extracts and BFP-quantizes MHA blocks, splits\
  \ fused QKV, and optionally folds the attention scale Div. Requires Quark 0.13.\
  \ Not supported on STX (Strix). Use when detecting or quantizing MHA patterns on\
  \ VE2."
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# MHA Block-Float Sub-Skill — MX9 and MX6

> **Read §"Choosing the MHA block-float width" first.** For any model whose
> attention the frontend already matches (PETR self/cross attention), MX6 and
> MX9 are a *flag* choice — no graph surgery, no BFP nodes in the ONNX. The
> extraction / QKV-split / BFP-insertion machinery in the rest of this document
> applies to **ViT-style encoders**, whose attention the frontend does not match
> out of the box.

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Parse Arguments

This skill expects arguments in this form:

```
--model <onnx_model> [--mha-width mx6|mx9] [--output <quantized.onnx>] [--list-only] [--div-fold] [--extract-blocks N]
```

- `--model <path>`: **(MANDATORY)** Path to the input ONNX model (.onnx or .onnxtxt)
- `--mha-width <mx6|mx9>`: **(OPTIONAL, default: mx9)** Block-float width for the
  attention datapath. For frontend-matched attention (PETR) this selects the
  templated-graph family and is the *only* thing that needs to change — see
  [Choosing the MHA block-float width](#choosing-the-mha-block-float-width).
- `--output <path>`: **(OPTIONAL)** Path for the MX9-quantized output model. Required unless `--list-only` is given.
- `--list-only`: **(OPTIONAL)** Only detect and report MHA blocks and their geometry; do not modify the model
- `--div-fold`: **(OPTIONAL)** Fold the attention scale `Div(sqrt(head_dim))` into the Q projection bias
- `--extract-blocks <N>`: **(OPTIONAL)** Extract a mini-model containing only the first N encoder blocks (typically 2–4) for rapid testing

## Choosing the MHA block-float width

On VE2 the fused attention kernels are **always** block floating-point
internally, with a BF16 interface. Two widths exist, and they are two different
templated-graph families, not two different models:

| width | templated graphs | metadata evidence (`vitis_mllib/L2/metadata`) |
|---|---|---|
| **MX6** (13-bit) | `SelfAttnMHAAdf`, `CrossAttnMHAAdf`, `CrossAttnVariantMHAAdf` | `dtype: defined_value: bfloat16  # kernel internally uses mx6` |
| **MX9** (16-bit) | `SelfAttnMHAMx9Adf`, `CrossAttnMHAMx9Adf`, `CrossAttnVariantMHAMx9Adf` | `dtype: description: type of the data being processed (interface bf16; kernel mx9)`; `CrossAttnMHAMx9Adf` adds *"mx9 block-float datapath … Q/K/V projections (3 GEMMs) -> TSG attention core (QxKt / Softmax / SMV) -> V/output projection"* |

Both cover the **whole** block — projections *and* attention core — and neither
needs `BFPQuantizeDequantize` nodes in the ONNX. "BF16 MHA" in a PETR-style
config therefore already means *BF16 interface, MX6 compute*.

### Selection rule

**MX9 wins whenever `enable-mha-mx9-adf` is true**, even if `enable-mha-adf`
is also set.

### Flag recipes

```jsonc
// MX6 attention (13-bit block float)
"fe_experiment": "enable-mha-adf=1 enable-mha-mx9-adf=0"

// MX9 attention (16-bit block float)
"fe_experiment": "enable-mha-adf=1 enable-mha-mx9-adf=1 match-cast-float-to-float=1"
```

`match-cast-float-to-float=1` is **required for MX9** but not for MX6: the MX9
TGs expose an fp32 weights interface, so the f32->bf16 conversion pass inserts
hundreds of `onnx.Cast` nodes at the MHA boundaries. Without a cast matcher
they fall to CPU and shatter the partitioning. The MX6 TGs take bf16 weights
and need no such flag.

### Trap: `group_args: vit-encoder-opt` silently selects MX9

Both `enable-mha-adf` and `enable-mha-mx9-adf` have
`default_value: first_of: driver_option: group_args → vit-encoder-opt: true`.
Enabling the ViT-encoder bundle therefore turns **both** on, and the ternary
above hands the model to MX9. If MX6 is wanted, pin it explicitly — do not rely
on defaults.

### Verifying which width was selected

The only reliable check is which TG the frontend instantiated — both widths look
like BF16 at the ONNX level. Grep the **last** `Operation statistics for AIE
partitions` block of the compile/probe log:

```bash
grep -oE "templatedGraph:(Self|Cross)Attn\w*MHA\w*Adf" <log> | sort | uniq -c
```

`*MHAAdf` → MX6, `*MHAMx9Adf` → MX9. Seeing **neither** while the model has
attention means the block de-fused (see the warning below).

### Do not force MX6/MX9 with BFP QDQ on a frontend-matched model

Inserting `BFPQuantizeDequantize` nodes around the projection Gemms of a
PETR-style attention block breaks its MHA matching conditions. The result is *less* block
float than the TG already provides — the projections become `GemmMx6` while the
attention core (Q×Kᵀ / Softmax / attn×V) drops back to BF16 — plus a large
accuracy loss from the graph-level MX6 round-trip on the projection
activations.

BFP-node insertion is for **ViT-style encoders whose attention the frontend does
not match** — the pipeline described in the rest of this document. For PETR-style
attention, change the flag, not the graph.

## Attention-core precision in VINT8 + float mixed models

This section applies when `vai-quantization-guide` produces a VINT8 model with
some layers left float (BF16 after `enable_f32_to_bf16_conversion`) and the
model contains attention. This skill owns the decision of **which attention ops
are quantized**. The guide only routes the attention blocks here.

### The attention core is one precision unit

The **attention core** of one MHA block is:

- the data movement that produces Q/K/V after the in-projection: `Reshape`,
  `Transpose`, `Split`, or `Gather`/`Slice` on a fused QKV tensor;
- `MatMul`(Q×Kᵀ), the scale `Mul`/`Div`, `Softmax` and `MatMul`(attn×V);
- the data movement that merges the heads before the out-projection:
  `Transpose`, then `Reshape`.

**Rule:** the core's compute ops (Q×Kᵀ, scale, Softmax, attn×V) share one precision, and no float compute op of the core may reach a Q through data movement. Q/DQ on input-side data movement and on constants changes neither accuracy nor partitioning.

The in-projection Gemms may be VINT8 or float independently of the core. The out-projection may be float with a VINT8 core, but with a float core it must be float too.

On VE2, `mixed_precision_quantize.py` keeps the in- and out-projections over token-major activations in float by default (`--auto-exclude-token-linear`), because their VINT8 form compiles to a 1x1 Conv2d wrapped in `Transpose4d` re-layouts. The core MatMuls stay VINT8. See [Red flag 4](../vai-quantization-guide/SKILL.md#red-flag-4-an-int8-linear-on-token-major-activations-ve2).

Why a partial core breaks partitioning:

- The core MatMuls are runtime×runtime (`dynamic_matmuls()` in
  `mixed_precision_quantize.py`).
- Suppose attn×V is left float, but its consumer `Transpose_2 → Reshape_1` is
  quantized because the out-projection is VINT8.
- fp-conversion then lowers the MatMul to
  `tosa.matmul (bf16, bf16) -> (f32)`. The f32 output stays because it feeds a
  `QuantizeLinear`.
- No NPU kernel exists for that signature, so every such MatMul becomes a
  partition break. For DynamicViT-DeiT-256 that meant 10 breaks and 11
  subgraphs.
- The fix is never "quantize the V input"; that operand is already DQ'd. The
  fix is to make the core uniform.

`mixed_precision_quantize.py --auto-exclude-attention-matmul` (on by default) enforces the output side: it keeps the consumers that own the post-attn×V Q's in float (`find_asymmetric_quant_boundaries`), and `check_`/`report_asymmetric_quant_boundaries` verify the result. It declines when the float region would exceed `MAX_QUANT_BOUNDARY_REGION_FRACTION` (25% of the graph), so when you build an exclusion list by hand, list the core, the out-projection with its bias `Add`, and every computing op after it up to the first one that is already float.

### Precision ladder (pick the first rung that passes the accuracy gate)

1. **VINT8 core.** Un-exclude every core op of every block. This is the fastest
   option when the core lowers to `Gemm (i8, i8)` and `SoftmaxAdf (i8)`.
   Accept it only if top-1 stays within the guide's accuracy gate.
2. **MX6 / MX9 attention TG.** Use the flag recipes above. This rung is only
   reachable if the compile log shows `templatedGraph:*MHA*Adf`. Verify with the
   grep in [Verifying which width was selected](#verifying-which-width-was-selected).
   If no MHA TG appears, the flags are inert for this model, so skip the rung.
3. **Float (BF16) core plus the out-projection.** Exclude the entire core of
   every block, both boundaries included, and the out-projection:
   `attn/proj/MatMul` under both of its names (the node name and its output
   tensor `attn/proj/MatMul_output_0`, which a fused Gemm takes), plus its bias
   `attn/proj/Add`. Then keep excluding the next computing op (usually the
   residual `Add`) until you reach one that is already float.

Never mix rungs inside one block. Different blocks may sit on different rungs
only if each block's core is uniform.

### Evidence: DynamicViT-DeiT-256 on VE2

Setup:

- Fused-QKV attention: `qkv Gemm → Reshape → Transpose → Gather×3`.
- Compiled with `experiments: vit` and `optimize_level 2`.
- FP32 baseline 76.84 top-1 on imagenet_5k; accuracy gate 76.07.

| core precision | partitions | CPU ops | attention kernels | top-1 (5k) |
|---|---|---|---|---|
| partial (V and attn×V float, out-proj VINT8): original bug | 11 | 10× `tosa.matmul bf16→f32` | — | 76.20 |
| VINT8 core (rung 1) | 1 | 0 | 24× `Gemm i8`, 12× `SoftmaxAdf i8` | **75.76 ✗** |
| float core (rung 3), the chosen model | 1 | 0 | 24× `GemmBfp16` (core) + 12× `GemmBfp16` (out-proj), 12× `SoftmaxAdf bf16` | **76.28 ✓** |
| float/VINT8 core + `enable-mha-adf` / `enable-mha-mx9-adf` | 1 | 0 | no `*MHA*Adf` matched | = no flag |

Takeaways:

- The fused-QKV `Gather` attention form is not matched by any MHA PDLL pattern,
  so rung 2 is unreachable for this model with the current compiler.
- Adding Q/DQ only on value-preserving data movement (`Gather`, `Transpose`,
  `Reshape`) inside an otherwise float core gave bit-identical predictions.
  Only Q/DQ on compute ops (MatMul, Softmax) changes accuracy.

## Scope

This skill identifies **Multi-Head Attention (MHA) blocks** in ViT-style ONNX
models and applies MX9 (block-floating-point) quantization to their
projections and attention-score computation.  It handles both non-quantized
(MatMul+Add+Split) and already-quantized (separate Gemm+BFP) model variants.

An MHA block consists of:

| Component | Non-Quantized Pattern | Quantized (MX9) Pattern |
|-----------|----------------------|------------------------|
| **QKV in-projection** | MatMul(W[d,3d]) → Add(b[3d]) → Split(Q,K,V) | 3 Gemm nodes (_qkv0/1/2), each W[d,d], with BFP wrappers |
| **Attention Q×K^T** | MatMul (runtime×runtime) | MatMul with BFP wrappers on both inputs |
| **Scale** | Div(sqrt(d)) | Div folded into Q bias (divfold) or BFP-wrapped |
| **Softmax** | Softmax | Softmax with BFP output wrapper |
| **Attention attn×V** | MatMul (runtime×runtime) | MatMul with BFP wrappers |
| **O-projection** | MatMul(W[d,d]) → Add(b[d]) | Gemm with BFP wrappers on input/weight/output |

## What This Skill Does

1. **MHA Block Detection**: Scans an ONNX graph for complete MHA blocks —
   the Q/K/V/O linear projections and the attention-score computation core
   (Q×K^T, scale, Softmax, attn×V).  Handles both fused-QKV (non-quantized)
   and split-QKV (MX9-quantized) representations.

2. **Geometry Extraction**: Derives num_heads, seq_length, head_dim from
   weight shapes and reshape targets.  Reports TG compatibility with the
   `SelfAttnMHAMx9Adf` and `CrossAttnMHAMx9Adf` definitions.

3. **QKV Split**: Decomposes the fused MatMul(d→3d)+Add+Split into 3
   individual Gemm nodes matching the TG's wts1/wts2/wts3 ports.

4. **BFP Wrapper Insertion**: Wraps projection activations, weights, and
   attention-score activations in `BFPQuantizeDequantize` nodes (block_size=16,
   bit_width=16 — the "MX9" recipe; MX6 uses bit_width=13 with the same
   block_size=16). QBFP quantization is **calibration-free**.

5. **Div Folding** (optional): Absorbs the attention scale factor
   (1/sqrt(head_dim)) into the Q projection bias, matching the `_divfold`
   variant seen in production quantized models.

6. **Mini-Model Extraction**: Extracts a sub-model with a configurable number
   of encoder blocks (2–4) for rapid testing and debugging.

## Supported Patterns

### Non-Quantized (ViT Encoder)

```
LayerNorm → MatMul(W[512,1536]) → Add(b[1536]) → Split(Q,K,V)
  → Reshape → Transpose (×3)
  → Q×K^T MatMul → Div(√d) → Softmax → attn×V MatMul
  → Transpose → Reshape → MatMul(W[512,512]) → Add(b[512])
  → Residual Add
```

Reference model: `vit_encoder_b1_s256_d512_m2048_h16_l12.onnx`
- 12 encoder blocks, each with 1 MHA block (16 heads, d=32, seq=256, emb=512)

### MX9-Quantized (ViT Encoder, vint8 + MX9 MHA)

```
Q/DQ → BFP → Gemm(qkv0/1/2, W[512,512], b[512]) → Reshape
  → Reshape → Transpose → BFP
  → Q×K^T MatMul → BFP → Softmax → BFP → attn×V MatMul
  → Transpose → Reshape → BFP → Gemm(O-proj, W[512,512], b[512]) → BFP
  → Residual Add (bf16)
```

Reference model: `..._mx9mha_int8_addsbf16_divfold.onnx`
- Same geometry; MHA blocks use BFP/MX9, MLP blocks use INT8 (QDQ)

## TG Compatibility

The detection is designed to produce MHA blocks that match the TG patterns
defined in:

- **SelfAttnMHAMx9Adf** (`SelfAttnMHAMx9Adf.yaml`):
  - 2 IFMs: ifm1 (V input), ifm2 (Q and K input, shared)
  - 4 WTS: wts1 (V proj), wts2 (K proj), wts3 (Q proj), wts4 (O proj)
  - 1 OFM
  - Key params: `num_heads`, `seq_length`, `inner_dim`, `dtype=bfloat16`

- **CrossAttnMHAMx9Adf** (`CrossAttnMHAMx9Adf.yaml`):
  - 3 IFMs: separate Q, K, V activation inputs
  - 4 WTS: wts1 (Q proj), wts2 (K proj), wts3 (V proj), wts4 (O proj)
  - 1 OFM
  - Key params: `num_heads`, `q_seq_length`, `kv_seq_length`, `inner_dim`

The PDLL patterns that match these TGs are in
`multi_head_attention_patterns.pdll`:
- `MX9_mha` — base bf16 O-proj output
- `MX9_mha_oproj_bfp` — BFP O-proj output
- `PETR_self_attn_mha` / `PETR_cross_attn_mha` — PETR variants

CpuBecause failures for MHA MX9 TGs occur when the dtype constraint fails
validation (`wrap_cpu_because_failed_evaluating_constraint.pdll`).

## Required Compiler Flags

### Device: VE2 family required (no override)

**MX9/BFP types are not natively supported on STX (Strix).** MHA MX9 blocks
require a device in the `ve2` (VE2) family — `ve2` or any `ve2-*` part
such as `ve2-xc2ve3858`. Compiling MX9 on STX results in CpuBecause failures
due to dtype constraint mismatches in the kernel TG validation.

**Never override the device.** The device the user chose is authoritative: do
not switch `stx` to `ve2`, and do not swap one `ve2-*` part for another. If the
target is STX, report the pattern as not applicable and stop this pathway:

```
⚠ MHA MX9 (BFPQuantizeDequantize) is not supported on <device>.
  Not applying the MX9 MHA pattern.
  Options: (a) keep this device and quantize attention with a format it
  supports (BF16 / VINT8), or (b) re-run targeting a ve2 part
  (e.g. ve2-xc2ve3858), which supports MX9.
```

Choosing between those is the **user's** decision — present it and let the
caller re-invoke with a different device if they want MX9.

When the device *is* in the `ve2` family, write the caller's **exact** device
string into `vaiml_config.device` (e.g. `"device": "ve2-xc2ve3858"`), not a
family token substituted for it.

### FE Experiment Flags

MHA MX9 models require the `enable-mha-mx9-adf=1` FE experiment flag so that
the compiler selects the MX9 variant of the MHA TG instead of the classic ADF
variant.  Without this flag, the PDLL patterns `MX9_mha`,
`PETR_self_attn_mha`, etc. will not match the `SelfAttnMHAMx9Adf` /
`CrossAttnMHAMx9Adf` TGs and the MHA blocks will fall through to CpuBecause.

> **For MX6 do the opposite**: `enable-mha-adf=1 enable-mha-mx9-adf=0`. The
> "classic ADF variant" is not a non-block-float fallback — `SelfAttnMHAAdf` /
> `CrossAttnMHAAdf` / `CrossAttnVariantMHAAdf` are the **MX6** datapath
> (`# kernel internally uses mx6`). See
> [Choosing the MHA block-float width](#choosing-the-mha-block-float-width).

This flag must be combined with the flags determined by the
`/vai-fe-args` skill for the rest of the model's quantization topology
(e.g., for mixed BF16/VINT8 islands).

### ViT Encoder Optimization: `group_args="vit-encoder-opt"`

For **ViT encoder** models, always propose the `vit-encoder-opt` group_args
flag:

```json
{
  "group_args": "vit-encoder-opt"
}
```

This flag enables the ViT-encoder optimization bundle, which makes the
compiler prefer the flags that have been optimized across BE (backend),
TE (tiling engine) / middle-end and BE (backend)** for ViT encoder models.

> Set `group_args="vit-encoder-opt"` whenever the model is a ViT encoder
> (the reference `vit_encoder_*` topology with per-block MHA + Gelu MLP).

This `group_args` setting supersedes the inclusion of only a few `fe_args` flags:
```
  "fe_args": "enable-mha-mx9-adf=1",
```

It also shields the feature from changes in the underlying ViT encoder flags
in the future.

> **Do not use this bundle when you want MX6 attention.** `vit-encoder-opt`
> turns on *both* `enable-mha-adf` and `enable-mha-mx9-adf`, and MX9 wins the
> ternary — so the bundle silently gives MX9. Either drop the bundle or add an
> explicit `enable-mha-mx9-adf=0` to `fe_args`.

### Typical flag combinations

In the examples below `device` is shown for a concrete part; always emit the
caller's **exact** device string instead.

MX9 MHA + INT8 MLP + BF16 residual Adds (ViT encoder):

```json
{
  "device": "ve2-xc2ve3858",
  "enable_f32_to_bf16_conversion": true,
  "group_args": "vit-encoder-opt"
}
```

MX6 MHA + VINT8 FFN + BF16 rest (PETR-style decoder):

```json
{
  "device": "ve2-xc2ve3858",
  "enable_f32_to_bf16_conversion": true,
  "fe_args": "enable-mha-adf=1 enable-mha-mx9-adf=0"
}
```

### Flag reference

| Flag | Effect |
|------|--------|
| `enable-mha-adf=1` | Enables MHA matching. With `enable-mha-mx9-adf` false this selects the **MX6** TGs (`SelfAttnMHAAdf`, `CrossAttnMHAAdf`, `CrossAttnVariantMHAAdf`) |
| `enable-mha-mx9-adf=1` | Selects the **MX9** MHA TG variants (`SelfAttnMHAMx9Adf`, `CrossAttnMHAMx9Adf`) over the MX6 ones; wins whenever true |
| `enable-mha-mx9-adf=0` | Pins **MX6** even under `group_args = vit-encoder-opt`, which would otherwise default it to true |
| `match-cast-float-to-float=1` | Matches the f32<->bf16 `Cast`s the MX9 TGs' fp32 weights interface introduces. **Required for MX9**, unnecessary for MX6 |
| `group_args="vit-encoder-opt"` | Enables the ViT-encoder model optimization flags across FE, TE, BE (implies MX9 attention) |
| `enable_f32_to_bf16_conversion` | Force-converts naked FP32 ops to BF16 (from `/vai-fe-args`) |

### Board Execution: register the BFP custom op in `vitisai_config.json` (mandatory)

MX9-quantized models contain `com.amd.quark:BFPQuantizeDequantize` custom ops.
When the compiled model is run on the board, ONNXRuntime must have this op's
schema registered **before** the inference session is created, otherwise the
model fails to load with:

```
FAIL : Load model ... failed: Fatal error:
com.amd.quark:BFPQuantizeDequantize(-1) is not a registered function/op
```

The `run.py` file part of the `vai-custom-op-implementation` skill registers custom ops
only when they are declared under `vaiml_config.custom_ops` in the
`vitisai_config.json`. Therefore, whenever a model has MHA MX9 attention blocks,
**always add this entry** to the `vitisai_config.json` used for board execution:

```json
{
  "passes": [
    {
      "name": "vaiml_partition",
      "plugin": "vaip-pass_vaiml_partition",
      "vaiml_config": {
        "keep_outputs": true,
        "enable_f32_to_bf16_conversion": true,
        "group_args": "vit-encoder-opt",
        "device": "ve2-xc2ve3858",
        "custom_ops": {
          "com.amd.quark.BFPQuantizeDequantize": {
            "op_config": "custom_op_bfp/dummy_op.yaml"
          }
        }
      }
    }
  ],
  "target": "VAIML",
  "targets": [ { "name": "VAIML", "pass": ["vaiml_partition"] } ]
}
```

- The map key is the fully-qualified op name; `run.py` splits it at the last
  `.` into domain (`com.amd.quark`) and op name (`BFPQuantizeDequantize`).
- **`op_config` is mandatory for the VitisAI-EP compile path.** The frontend
  capability probe (`vaiml_get_capability_v5`, and its `_v4` fallback) parses
  each `custom_ops` entry's `op_config` YAML and **requires that YAML to contain
  a `tiling` field**. An empty value (`"BFPQuantizeDequantize": {}`) has no
  `op_config`, so the probe aborts with:

  ```
  vaiml_get_capability_v5 error: JSON configuration must contain a 'tiling' field
  WARNING: vaiml_get_capability_v5 failed (ret=1), fallback to v3
  ERROR: VAIML get_capability call failed!
  ```

  and the whole model then fails to partition (falls back to CPU). This only
  affects the **VitisAI-EP path** (`compile.py` / `InferenceSession` with
  `VitisAIExecutionProvider`), however because the EP path is the one that
  compiles the deliverable and runs on the board — the standalone `vaiml-lite-cli`
  is an internal iteration tool only — the `op_config` is always required.

- **Provide the referenced dummy op files** next to the config (VAIML already
  knows the op, so they only need to satisfy the schema — the `tiling`, `kernel`
  and single-input/single-output `signature`). Create `custom_op_bfp/`:

  `custom_op_bfp/dummy_op.yaml`:
  ```yaml
  # Dummy op config: VAIML knows com.amd.quark.BFPQuantizeDequantize internally.
  # VAIP get_capability only needs the op_config to carry a 'tiling' field.
  ---
  tiling: "dummy_op.py"
  kernel: "dummy_op.cpp"
  signature:
    name: dummy_op
    inputs:
      - async: false
    outputs:
      - async: false
  ```
  `custom_op_bfp/dummy_op.py`: `# Empty Python file, the op is not used`
  `custom_op_bfp/dummy_op.cpp`: `// Empty CPP file, the op is not used`

  (The `signature` has one input / one output because `BFPQuantizeDequantize`
  takes 1 activation input and produces 1 output; the number of inputs is read
  from `signature.inputs`.)

- **Use the VAIP-patched model** (produced by `vaip_quark_op_registration.py`,
  staged automatically right after quantization) for **every** step — flag
  determination, compile, partition analysis and the board run. It carries the
  `shape`/`data_type` attributes the runtime needs and matches the compile
  cache. Do NOT run the pre-patch quantized `.onnx` on
  the board (it fails to load with the same `BFPQuantizeDequantize(-1)` error).

## Usage Examples

### MHA detection and reporting

```bash
# List all detected MHA blocks
python scripts/extract_mha_blocks.py --input model.onnx

# JSON output
python scripts/extract_mha_blocks.py --input model.onnx --format json

# Extract a 2-block mini-model
python scripts/extract_mha_blocks.py --input model.onnx --extract-blocks 2 \
    --output model_2blocks.onnx
```

### MHA MX9 quantization

```bash
# Apply MX9 quantization to MHA blocks
python scripts/mha_pattern_quantize.py --input model.onnx --output model_mx9mha.onnx

# With Div folding
python scripts/mha_pattern_quantize.py --input model.onnx --output model_mx9mha.onnx \
    --div-fold

# List MHA blocks without modifying
python scripts/mha_pattern_quantize.py --input model.onnx --list-only
```

### MHA templated-graph width verification

```bash
# Report which MHA templated graphs the frontend instantiated (MX6 vs MX9)
python scripts/verify_mha_tg.py <compile-or-probe.log>
```

## Example: ViT Encoder (vit_encoder_b1_s256_d512_m2048_h16_l12)

This model has **12 MHA blocks**, each with identical geometry:

| Parameter | Value |
|-----------|-------|
| Block type | Self-Attention |
| num_heads | 16 |
| head_dim (inner_dim) | 32 |
| emb_dim | 512 |
| seq_length | 256 |
| QKV in-proj weight | [512, 1536] (fused) or 3×[512, 512] (split) |
| O-proj weight | [512, 512] |
| TG compatible | Yes |

## Integration with Mixed-Precision Workflow

This skill implements one of the mixed-precision strategies:

1. Analyze the model to identify MHA blocks (this skill)
2. Apply MX9 quantization to MHA projections and attention scores
3. Apply INT8 quantization to MLP/FFN layers (`vai-ffn-quantization` skill)
4. Combine: MX9 for attention-heavy layers, INT8 for compute-heavy MLP layers
5. Compile and validate on NPU

The MX9 format preserves higher accuracy in attention computation compared to
full INT8, while still enabling hardware acceleration through the fused MHA TG.

### Ordering Constraint: MX9 Before INT8

> **MANDATORY**: MX9 quantization MUST be applied to the **non-quantized
> (FP32) model first**, before any INT8/VINT8 quantization is applied.

The MHA block detector relies on the non-quantized graph patterns
(MatMul+Add+Split for fused QKV, MatMul for attention scores) to identify MHA
blocks. Once INT8 quantization is applied (via Quark or the FFN quantization
skill), the graph structure changes fundamentally:

- MatMul+Add is fused into Gemm by Quark's graph optimizer
- Q/DQ nodes are inserted between every operation
- The Split node is consumed into fused QDQ patterns

These transformations break the MHA detector's pattern matching, causing it
to find **zero MHA blocks** in an already-quantized model.

**Correct order**:
```
FP32 model → (1) MX9 on MHA blocks → (2) INT8 on MLP FFNs → final model
```

**Wrong order** (will silently produce a model with no MX9):
```
FP32 model → (1) INT8 on all layers → (2) MX9 on MHA blocks → FAILS: 0 blocks detected
```

When applying INT8 after MX9, the INT8 quantization (step 2) must **exclude**
MHA projection nodes to avoid renaming weight initializers that BFP nodes
reference. Use `--layer-filter` to target only the MLP layers (identified by
weight shapes like `[d, 4d]` or `[4d, d]` for up/down projections), or
explicitly exclude node names containing `qkv` and O-projection names.

## Key Insight

MHA blocks are accuracy-sensitive because the attention score computation
(Q×K^T, Softmax, attn×V) operates on runtime tensors with a wide dynamic
range.  MX9 block-floating-point provides better accuracy than INT8 for these
operations while still enabling the fused TG kernel.  The projection weights
(Q/K/V/O) can be quantized more aggressively since they have static,
well-behaved distributions.

## Quark Configuration Requirements

### DedicatedQDQPair

Always set `DedicatedQDQPair = True` explicitly in `extra_options`. The MX9/MX6
presets don't enable it by default, and without it the VAIML frontend
over-reports unsupported ops in fused clusters.

### BFP Axis Correction

Quark defaults every `BFPQuantizeDequantize` node to `axis=1`. This is
**wrong** for two cases:

1. **≥3D attention tensors** (Q/K/V activations, scores, softmax output):
   the axis must be corrected to the true reduction axis for the tensor's
   actual rank.
2. **transB=0 Gemm weights** (produced by step 2/3 Gemm fusion for d2048_*
   shapes): weight layout is `[in_features, out_features]`, so the
   block-quantization axis must be `0` (the reduction axis), not `1`. The 9
   smaller shapes (d512/d1024/d1536) use Quark-native `transB=1` Gemms with
   `axis=1` — correct, no fix needed.

`fix_mha_weight_axis.py` corrects this for transB=0 Gemms: finds every such
Gemm's weight-side BFP node and flips axis from 1 to 0 (48 nodes per d2048
model, 4 per layer × 12 layers).

### Strip-Passthrough BFP Nodes

After quantization, remove `BFPQuantizeDequantize` nodes that don't border a
`Gemm`/`MatMul`/`Softmax` — these sit on pure Reshape/Transpose/Split
boundaries and add quantization error without compute benefit. This narrows
MX9 coverage to match the reference recipe's `op_types_to_quantize` scope.
Stripping doesn't move accuracy (within run-to-run noise) despite a real
numeric effect on raw output values.

## In-Proj/Out-Proj Boundary Bug and Fix

`mha_block_nodes()`'s BFS (which decides which tensors get the MX9 override)
starts at each layer's in_proj/out_proj **bias-Add** node and never descends
into the preceding MatMul. This leaves both Gemms' weight, activation input,
and in some cases their output falling through to plain INT8 instead of MX9.

Two post-quantization fixes address this:

- **Fused case** (`fix_mha_gemm_boundaries()` in `quantize_onnx_mx.py`): for
  the 9 shapes where Quark fuses MatMul+bias-Add → Gemm (d512/d1024/d1536).
  Per-boundary fixes: weight → MX9-only; bias → left as raw float (INT8 bias
  can't satisfy `bias_scale == activation_scale × weight_scale` when weight
  is MX9); in_proj IFM → existing INT8 QDQ kept, MX9 added in series;
  in_proj OFM → INT8 QDQ removed (redundant with downstream MX9 before
  Q×K^T); out_proj IFM/OFM → INT8 QDQ replaced with MX9.

- **Unfused case** (`fix_mha_boundary_unfused.py`): for the 3 external-data
  >2GB shapes (d2048_*) where Quark never fuses MatMul+bias-Add. Structurally
  asymmetric: in_proj needs weight+IFM+OFM fixed; out_proj's weight and IFM
  are already correctly MX9-wrapped (tensor names survive without
  fusion-driven renaming) — only its OFM needs a fresh MX9 node.

## Graph Surgery Pipeline (Steps 1–7)

After initial quantization, a 7-step graph surgery pass brings the model to
its final deployment form. All steps are pattern-discovery based, not
name-hardcoded. Run all steps and read their output rather than skipping
steps expected to no-op.

| Step | Script | What | Applies to |
|------|--------|------|------------|
| 0 | *(discovery snippet)* | Audit: detect fused vs unfused, count node types | all 12 |
| 1 | `step1_bf16_residual_adds.py` | Convert remaining INT8 residual Adds to BF16 Cast pairs | all 12 |
| 2 | `step2_fuse_outproj_gemm.py` | Fuse out_proj MatMul→BFP→Add(bias) into Reshape→Gemm→Reshape | d2048_* only (safe no-op elsewhere) |
| 3 | `step3_fuse_inproj_mlp_gemm.py` | Fuse in_proj/mlp MatMul→Q→DQ→Add(bias) into Reshape→Gemm→Reshape | d2048_* only |
| 4 | `step4_split_qkv_gemm.py` | Split combined in_proj QKV Gemm into 3 separate Q/K/V Gemms, remove Split | all 12 |
| 5 | `step5_drop_redundant_requantize.py` | Remove redundant double-quantization around shape-only ops (Transpose/Reshape) | all 12 |
| 6 | `step6_restore_int8_layernorm_branch.py` | Revert LayerNorm-feeding branch from BF16 back to INT8 (only the residual-carry branch should be BF16) | all 12 |
| 7 | `fix_mha_weight_axis.py` | Fix weight-side BFP axis for transB=0 Gemms | d2048_* only |

### Step 4 — QKV Split Details

Two variants exist and are detected automatically:
- **"ofm" variant** (this pipeline's step 2/3 output): `Gemm → Reshape → BFP(OFM) → Split`
- **"direct" variant** (Quark's own fused export): `Gemm → Reshape → Split`

The split slices weight `[dim, 3·dim]` and bias `[3·dim]` into 3 chunks.
Block_size 16 divides evenly into all dim values (512/1024/1536/2048), so
slicing at `k·dim` boundaries never crosses a quantization block.

### Step 5 — Redundant Re-Quantization Patterns

**5a — attn·V → out_proj** (12 per model): `MatMul → BFP(Q1) → Transpose → Reshape(R1) → BFP(Q2) → Reshape(R2) → Gemm` collapsed to `MatMul → Transpose → Reshape(merged) → BFP(Q2') → Gemm`. Update Q2's axis attribute (was 2 for 3D, becomes 1 for 2D).

**5b — QKV Gemm → per-head Reshape** (36 per model): `Gemm → Reshape(R1) → BFP(Q1) → Reshape(R2) → Transpose → BFP(Q2) → MatMul` collapsed to `Gemm → Reshape(R2) → Transpose → Q2 → MatMul`. Only exists post-step-4.

## Target End-State Signature

After all surgery steps, all 12 shapes converge to this node-count signature
(only tensor shapes change with dim/seq):

```
Gemm=72, MatMul=24, Split=0, BFPQuantizeDequantize=144, Add=25
```

After step 6: the 9 self-contained shapes read `QuantizeLinear=134,
DequantizeLinear=233, Cast=74`; the 3 d2048_* shapes read `74/173/74`.

## Validation Requirements

Non-negotiable practices from production, each of which caught a real bug:

- **`onnx.checker.check_model(m, full_check=True)`** after every step — plain
  `check_model` (without `full_check`) missed a stale-dtype `value_info` bug.
- **Real topological re-sort** after all node/initializer edits, not
  position-anchored splicing.
- **Prune dangling `value_info`** after removing nodes; fix stale dtypes.
- **Numeric spot-checks**: extract changed nodes into a tiny standalone model,
  run against a numpy reference. Expect 1e-7–1e-6 float32 rounding; anything
  larger is a real bug.
- **External data**: `onnx.checker` refuses symlinked/hardlinked `.onnx.data`
  — use a real `cp`. `save_model(save_as_external_data=True, location=X)`
  resolves its collision check relative to cwd, not the output path.

## >2GB Model Handling

Models exceeding ~2GB (d2048_* shapes) require:

1. Auto-detect when external tensor bytes exceed ~90% of protobuf's 2GB limit.
2. Pre-set `use_external_data_format=True` in the Quark config.
3. Monkeypatch `create_infer_session_for_onnx_model` to force the
   external-data branch (`patch_quark_for_large_models()`).
4. Use the unfused boundary fix instead of the fused-case fix.
5. Run step 7 (weight axis fix) after the main surgery pipeline.
6. Save with `save_as_external_data=True, all_tensors_to_one_file=True,
   size_threshold=1024`.

## Known Issue: d1536_s1024

This shape loses 6.44pp top-1 post-surgery (every other shape loses
0.16–1.51pp). Confirmed not an eval artifact. Leading hypothesis: an
outlier-channel INT8 collapse in an early rest-of-model layer specific to
d1536 under heavy padding. VINT8 is always per-tensor quantization on AMD
NPU, so per-channel INT8 is not available as a mitigation. Suggested fix:
promote the affected early rest-of-model layers to BF16 (exclude them from
INT8 quantization via `specific_layer_config`).
