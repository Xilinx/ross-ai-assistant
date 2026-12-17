---
name: vai-mx6-quant
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-quantization-guide, vai-fe-args,
  vai-quark-op-registration
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: "MX6 (microscaling 13-bit block floating-point) quantization of ONNX\
  \ models for the AMD Versal\u2122 AI Edge Series Gen 2 (VE2) only. On Quark 0.14\
  \ it runs the Quark contrib path (quark.contrib.embedded_quant, via quantize_mx6_quark_contrib.py):\
  \ MX6 on the supported Convs, an FP32 selection of the nodes after the last Convs\
  \ (first choice on YOLO-like detectors), and Deep Quantization, which is proposed\
  \ by default. When Quark 0.14 is missing it offers to install it; if the user refuses,\
  \ it warns what is lost and runs the standard path on Quark 0.13 (gen_quark_config_mx6.py\
  \ and mixed_precision_quantize.py). Not supported on STX (Strix)."
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# MX6 Quantization

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Parse Arguments

This skill expects arguments in this form:

```
--model <onnx_model> [--quant-mode mx6|mx6-vint8|mx6-bf16] [--float-format bf16|none] [--fp32-tail auto|before-last-conv|after-last-conv|none] [--deep-quantization auto|on|off] [--nb-images N] [--nb-epochs N] [--mx6-mandatory Conv] [--mx6-spec-types Concat] [--threshold 0.5] [--config <output_config.json>] [--output <quantized.onnx>] [--calibration-data <path>] [--random-data] [--skip-spec-check]
```

- `--model <path>`: **(MANDATORY)** Path to the input ONNX model (.onnx or .onnxtxt)
- `--quant-mode <mx6|mx6-vint8|mx6-bf16>`: **(OPTIONAL, default: mx6)** What happens to the nodes that are not MX6. In every mode the supported Convs are MX6. `mx6` leaves every other node in FP32; `mx6-vint8` quantizes the other nodes to VINT8; `mx6-bf16` quantizes them to BF16. When the user says nothing about precision, use `mx6`. `mx6-bf16` needs Quark 0.14.
- `--float-format <bf16|none>`: **(OPTIONAL, no default)** `bf16` puts the nodes that are not MX6 in BF16, which is the `mx6-bf16` mode. `none` asks for no floating-point node at all, so the nodes that are not MX6 go to VINT8, which is the `mx6-vint8` mode. When the argument is absent, `--quant-mode` decides. `fp16` is not supported: no path has an FP16 mode, so report that to the user and stop.
- `--fp32-tail <auto|before-last-conv|after-last-conv|none>`: **(OPTIONAL, default: auto, Quark 0.14 only)** Keep the last Convs and the nodes after them in FP32 (`before-last-conv`), or only the nodes after the last Convs (`after-last-conv`). `auto` applies the rule in "Accuracy: the FP32 tail selection".
- `--deep-quantization <auto|on|off>`: **(OPTIONAL, default: auto, Quark 0.14 only)** `auto` proposes Deep Quantization whenever it can run and runs it when the user agrees; `on` runs it without asking, and stops with the reasons if it cannot run; `off` skips it. See "Deep Quantization".
- `--nb-images <N>`, `--nb-epochs <N>`: **(OPTIONAL)** Deep Quantization training samples and epochs. Defaults: 100 and 100.
- `--mx6-mandatory <op_type> [...]`: **(OPTIONAL, standard path only)** Op types that must always be assigned to MX6 (e.g. `Conv`)
- `--mx6-spec-types <op_type> [...]`: **(OPTIONAL, standard path only)** Multi-input op types promoted to MX6 by the threshold (e.g. `Concat`)
- `--threshold <float>`: **(OPTIONAL, standard path only, default: 0.5)** Sensitivity threshold used when deciding MX6 vs VINT8 assignment
- `--config <path>`: **(OPTIONAL, standard path only)** Path to write the generated Quark MX6 configuration JSON
- `--output <path>`: **(OPTIONAL)** Path for the MX6-quantized output model
- `--calibration-data <path>`: **(OPTIONAL)** Calibration data (.npy, .npz or image files, or directories of them). MX6 itself is calibration-free; the data calibrates the VINT8 part and is what Deep Quantization trains on.
- `--random-data`: **(OPTIONAL)** Use randomly generated calibration data instead of `--calibration-data`. Deep Quantization never runs on random data.
- `--skip-spec-check`: **(OPTIONAL)** Skip the post-quantization MX6 spec check

## Description

MX6 quantization is an **opt-in** path of the mixed-precision pipeline: the
`vai-quantization-guide` orchestrator dispatches this skill only when the user
explicitly asked for MX6 quantization or an MX6-aware exploration, never on the
model's structure alone. The reason is positioning, not plumbing: MX6 is
primarily a MAC and storage format — the Conv/Gemm kernel family computes in
it, other kernels at most carry it at their ports — not a data type the
compiler supports generally, and its accuracy holds on convolutional models
but not on attention. Its helper
scripts ship in the bundle's shared `scripts/` directory; the graph-pattern
definitions the standard path matches against ship as the `mx6_spec/` package
beside this `SKILL.md`.

Which path runs depends on the installed Quark: the Quark contrib path on
Quark 0.14 (`quark.contrib.embedded_quant`), the standard path on Quark
0.13. See "Choosing the path".

## Hardware Support Warning

Before doing anything, display this banner and obtain explicit user consent:

```
⚠ Warning: MX6 quantization targets VE2 only (any ve2 or ve2-* part).
  It is not supported on STX (Strix) or any other device.
  It runs best on Quark 0.14, which has quark.contrib.embedded_quant.
```

Wait for user consent before executing any MX6 quantization workflow.

## Scope

This skill implements MX6 (microscaling block floating-point) quantization for
mixed-precision scenarios on **AMD Versal™ AI Edge Series Gen 2** (**VE2**)
hardware.  It applies the
**explicit quantization** pipeline: every compute operation is explicitly
surrounded by same-type quantization nodes (either MX6 or VINT8), enabling the
frontend to identify MX6 and VINT8 islands without ambiguity.

MX6 is a microscaling format (13-bit block floating point). Block exponents are
dynamic — computed from tensor values at inference time, not from calibration
data. MX6 provides better accuracy than INT8 for spatially-structured
convolution feature maps, at a modest performance cost.

**This skill does NOT support legacy quantization.** For legacy quantization
flows, use the core `mixed-precision` orchestrator without this skill.

### What "MX6" means in this skill

`mx6` is the default mode, and its name describes the Convs only. It puts the
supported Convs in MX6, with the activation fused after each of them and the
Concats promoted from them, and leaves every other node in FP32. It is not an
all-MX6 model: say so whenever you report an `mx6` result, so neither the user
nor another agent reads "MX6" as "every node in MX6".

Which Convs count as supported differs between the two paths:

- The contrib path (Quark 0.14) never puts a depthwise Conv in MX6. A
  depthwise Conv takes the precision of the non-MX6 nodes: FP32 in `mx6`,
  VINT8 in `mx6-vint8`, BF16 in `mx6-bf16`.
- The standard path (Quark 0.13) selects Convs by op type, so it puts depthwise
  Convs in MX6 too.

An FP32 tail selection (see "Accuracy: the FP32 tail selection") moves more
nodes to FP32. The mode is still called `mx6`; report the selection beside it.

### Hardware Requirements

- **Device**: VE2 only — MX6 is **not supported on STX (Strix)**.
  If the user targets STX, refuse and explain that MX6 requires VE2.
- **Quark**: 0.14 is the recommended version, because it is the first release
  with `quark.contrib.embedded_quant`. The contrib module picks the MX6 nodes
  and the quantization options from the VE2 device specs, and it has features
  such as Deep Quantization and automatic mixed precision (the FP32 tail
  selection). 0.13 is the minimum: it runs the standard path in the `mx6` and
  `mx6-vint8` modes, without these features and without `mx6-bf16`.
- **Deep Quantization** also needs `pyvaisw` with `pyvaisw.embedded_quant`,
  and `torch` 2.6 or later, the minimum `pyvaisw` accepts when it writes the
  trained model.

---

## Supported Scenarios

| Scenario | Description | Float layers | MX6 layers | VINT8 layers |
|----------|-------------|--------------|------------|--------------|
| **mx6** | Supported Convs in MX6, the rest left unquantized | FP32 (all non-MX6 nodes; depthwise Convs on the contrib path) | Conv (+fused activation, promoted Concat) | None |
| **mx6+vint8** | Conv in MX6, rest in VINT8 | None | Conv (+fused activation, promoted Concat) | All others (depthwise Convs on the contrib path) |
| **mx6+bf16** | Conv in MX6, rest in BF16 (Quark 0.14) | BF16 (non-MX6; depthwise Convs) | Conv (+fused activation, promoted Concat) | None |

### Mode names on each path

| `--quant-mode` | Contrib path (`--main-quantization-type`) | Standard path (`gen_quark_config_mx6.py --quant-mode`) | Spec check |
|----------------|-------------------------------------------|---------------------------------------------------------|------------|
| `mx6` (default) | `MX6` | `mx6` | Skip (nodes outside MX6 stay FP32, causing false positives) |
| `mx6-vint8` | `MX6_VINT8` | `mx6-vint8` | Run |
| `mx6-bf16` | `MX6_BF16` | not available | Run |

`mx6-vint8` is the right mode when the user asks for the nodes outside the MX6
group to be quantized to VINT8. `mx6-bf16` is the right mode when the user asks
for BF16 there, or when the non-MX6 part loses too much accuracy in INT8.

> **Classification models**: Do not include Gemm/FC in the MX6 set when the
> output is consumed by argmax. MX6's block structure (block_size=16, axis=1)
> on a [N, num_classes] Gemm output collapses logits to a small number of
> unique values (~61 for 1000 classes), destroying classification accuracy.
> Neither path puts a Gemm in MX6 by default. For regression/generation
> models, MX6 on Gemm may be acceptable if accuracy tolerances permit. See
> "MX6 and Gemm/FC Layers" below.

**CLI example (pure MX6):**
```bash
python scripts/gen_quark_config_mx6.py \
    --input model.onnx \
    --quant-mode mx6 \
    --config quark_config.json
```

---

## Choosing the path

```
MX6 request
  └─ VE2 device? ── no ──> stop: MX6 is VE2-only
       └─ yes: Quark 0.14 with quark.contrib.embedded_quant importable?
            ├─ yes ──> contrib path (step 3-C)
            └─ no ───> offer to install Quark 0.14 (step 1b)
                        ├─ accepted and verified ──> contrib path (step 3-C)
                        └─ refused ──> Quark 0.13 usable and the request runs there?
                                        ├─ yes ──> show the 0.13 warning, then standard path (step 3-S)
                                        └─ no ───> stop, or ask for mx6 / mx6-vint8 without Deep Quantization
```

**Contrib path (Quark 0.14, `quark.contrib.embedded_quant`).** One script for
one or two steps, then a post-quantization step in `MX6` mode:

```
┌────────────────────────────────────┐     ┌──────────────────────────────┐
│ 1. Quantize                        │     │ 2. Deep Quantization         │
│ quantize_mx6_quark_contrib.py      │ --> │ (same script, --deep-quant)  │ --+
│ (config from device specs)         │     │ retrains weights on cal data │   |
└────────────────────────────────────┘     └──────────────────────────────┘   |
  output: --output                     output: --output (overwritten)         |
  (the final model when no             pre-Deep-Quant copy kept at            |
   Deep Quant is requested)            <output>_quark.onnx                    |
                                                                              |
  +---------------------------------------------------------------------------+
  |
  v
┌────────────────────────────────────┐     ┌────────────────────┐
│ 3. MX6 spec fix (MX6 only)         │     │ 4. Spec Check      │
│ fix_mx6_spec.py                    │ --> │ explicit_quant_    │
│ in place on --output               │     │ spec_check.py      │
└────────────────────────────────────┘     └────────────────────┘
```

`quantize_mx6_quark_contrib.py` calls `generate_qconfig` from
`quark.contrib.embedded_quant`, which is the single place that builds the
QConfig from the VE2 device specs (the mllib kernel specs and the FlexML fusion
patterns). The script then quantizes the model and optionally runs Deep
Quantization in the same call. Because `generate_qconfig` owns every
quantization option, the user does not set them: the choices follow what the
device does.

**Standard path (Quark 0.13).** The "Three-Step Pipeline" below:
`gen_quark_config_mx6.py` writes a JSON config from a graph analysis, and
`mixed_precision_quantize.py` quantizes with it. It runs on Quark 0.13 and
later. On Quark 0.14, use it only when the user asks for what the contrib path
does not give: a JSON config they can read and edit (`--config`), or their own
choice of MX6 nodes (`--mx6-mandatory`, `--mx6-spec-types`, `--threshold`).
Count only the arguments the user actually typed; defaults the orchestrator
fills in are not a request. When you switch for this reason, tell the user that
the standard path's node choices are not checked against the device specs (for
example, it puts depthwise Convs in MX6).

---

## Deep Quantization

Deep Quantization retrains the weights of the quantized model on the
calibration data, so that its outputs follow the float model's. It recovers
accuracy that post-training quantization alone loses, and it is generally
worth running. It runs after quantization and keeps the MX6, VINT8 and BF16
assignment as it is.

**Propose it by default on Quark 0.14.** Before quantizing, check whether it
can run (step 3-C1). When it can, propose it, state how long it may take, and
run it when the user agrees. When it cannot, say which condition failed and
quantize without it.

It can run when all of these hold:

- Real calibration data, at least `--nb-images` samples (default 100). Random
  data would train the model on noise, so never run it on random samples.
- A model with one input.
- No Gemm stored in INT8: Deep Quantization cannot train an INT8 Gemm. Quark
  stores an INT8 weight already quantized, behind a lone `DequantizeLinear`,
  and pyvaisw reads a weight only when it is a constant or a constant behind a
  full quantize-dequantize pair, so it stops with `SanityError: could not get
  param TensorType.WEIGHTS`. With `mx6-vint8` every non-MX6 node is INT8,
  so a Gemm blocks Deep Quantization in that mode unless the FP32 tail
  selection keeps it in FP32; see step 3-C1 for what to offer instead.
- `pyvaisw.embedded_quant` importable and `torch` 2.6 or later.

It exists only in the contrib path. Quark 0.13 cannot run it.

**Time.** On CPU, the defaults (100 images, 100 epochs, with early stopping)
can take hours on a large model. Propose `--nb-images` and `--nb-epochs` that
fit the user's time, and say what you chose.

**Output.** With Deep Quantization, `--output` is the model after it, and the
model before it is kept as `<output>_quark.onnx`. Report both paths.

---

## Accuracy: the FP32 tail selection

On Quark 0.14, the contrib path can keep the end of the network out of MX6 in
the same run (`--mixed-quantization-type FP32` with `--mixed-selection`):

- `BEFORE_LAST_CONV` puts the last Convs, their fused activation and every node
  after them in FP32.
- `AFTER_LAST_CONV` keeps the last Convs in the main type and puts only the
  nodes after them in FP32.

"Last Convs" means the last Conv, ConvTranspose or Gemm on each path to a graph
output. Run `quantize_mx6_quark_contrib.py --list-selection` to see exactly which nodes a
selection takes, without quantizing.

**YOLO-like detection models: use it first.** A YOLO-like detection model ends
with a detection head: a few last Convs, then a tail that turns their outputs
into boxes and scores (Sigmoid, Reshape, the Mul, Add and Pow of the box
decoding, Concat). On such a model, quantize with `AFTER_LAST_CONV` from the
start; it is the better boundary for YOLO. In the `mx6` mode the mixed-precision
selection is not needed: `mx6` already leaves the detection tail in FP32. Try
`BEFORE_LAST_CONV` only when the user asks for it.

Deep Quantization then runs on top of the selection.

**Other models: use it to recover accuracy.** Start with the mode alone. When
the accuracy check of step 3-C3 misses the budget, offer `BEFORE_LAST_CONV`,
then quantize again.

When `--fp32-tail` names a selection, use it as given. With `none`, never apply
one.

---

## Three-Step Pipeline

The standard path consists of three sequential steps:

```
┌─────────────────────┐     ┌──────────────────┐     ┌────────────────────┐
│ 1. Generate Config  │ --> │ 2. Run Quantize  │ --> │ 3. Spec Check      │
│ gen_quark_config_   │     │ mixed_precision_ │     │ explicit_quant_    │
│ mx6.py              │     │ quantize.py      │     │ spec_check.py      │
└─────────────────────┘     └──────────────────┘     └────────────────────┘
```

All three scripts ship in the bundle's shared `scripts/` directory.

### Step 1: Generate Quark Configuration

**Script**: `scripts/gen_quark_config_mx6.py`

Generates a Quark JSON config file by analyzing the ONNX graph to determine
which operations should be quantized in MX6 vs VINT8. This is non-trivial
because some op types (e.g., Relu) may belong to either island depending on
operation fusion patterns in the frontend.

**Algorithm**:
1. Identify **mandatory MX6 nodes** by op type (default: `Conv`)
2. Assign the activation that directly follows a Conv (Relu, Sigmoid, SiLU)
   to MX6 through the `mx6_spec/` patterns
3. Iteratively propagate to **aggregation nodes** (default: `Concat`)
   when the fraction of their activation predecessors already in the MX6 set
   meets a configurable threshold
4. Remaining nodes default to VINT8 (global config), or stay unquantized in
   `mx6` mode

**Why graph-aware detection is needed**:
- `Conv(MX6) → Relu(MX6)` will be fused into a single ConvMX6 kernel
- `Add(VINT8) → Relu(MX6)` CANNOT be fused — putting Relu in MX6 here is
  counterproductive and breaks the explicit quantization spec
- The `mx6_spec/` patterns match only an activation directly after a Conv,
  so they assign each Relu correctly

**Interface**:
```bash
python scripts/gen_quark_config_mx6.py \
    --input <model.onnx> \
    --quant-mode mx6-vint8 \
    --config <output_quark_config.json> \
    --mx6-mandatory Conv \
    --mx6-aggregation-types Concat \
    --threshold 0.5
```

**Arguments**:
| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `--input` | str | required | Path to the input float ONNX model |
| `--quant-mode` | str | `mx6-vint8` | Quantization mode: `mx6-vint8` or `mx6` |
| `--config` | str | `quark_config.json` | Path to write the generated config JSON |
| `--output` | str | `quarked_mx6.onnx` | Output ONNX path (passed through for pipeline) |
| `--mx6-mandatory` | str[] | `["Conv"]` | Op types always quantized with MX6 |
| `--mx6-aggregation-types` | str[] | `["Concat"]` | Multi-input aggregation ops promoted to MX6 via threshold propagation |
| `--threshold` | float | `0.5` | Minimum fraction of MX6 predecessors required |

**Key configuration choices**:
- `EnableDualQuantNodePairs: True` — Required for the frontend to correctly
  infer MX6 and VINT8 islands. Without this, the frontend cannot distinguish
  which Q/DQ pairs belong to which quantization domain.
- `ConvertClipToRelu: False` — Disabled because in mixed quantization settings,
  converting a Clip in an MX6 island to Relu would break the model. Only safe
  for single-domain VINT8 setups.
- `DedicatedQDQPair: False` — Avoids redundant Q/DQ pairs at island boundaries.
- Global config is VINT8 (XInt8Spec) — all non-MX6 nodes stay in int8.
- All MX6 nodes (mandatory op types resolved to names, and propagation-detected
  nodes) use `specific_layer_config` with explicit node names, because
  `mixed_precision_quantize.py` reads `specific_layer_config` from the JSON
  config but not `layer_type_config`.

**Output example**:
```
MX6 node detection summary (threshold=0.50):
  Conv                 (mandatory):   53 /   53 nodes -> MX6
  Concat               (aggregation):    2 /    4 nodes -> MX6
  [pattern] ConvRelu           :   50 instances -> MX6
  Total: 105 / 312 nodes quantized with MX6
```

**Notes**:
- Quark version 0.13 is validated at runtime
- An activation after a Conv is in MX6 only when an `mx6_spec/` pattern
  matches it; a new one needs a pattern, not a `--mx6-spec-types` entry.

### Step 2: Run Quantization

**Script**: `scripts/mixed_precision_quantize.py`

Quantizes the float ONNX model using the config JSON produced in Step 1. This
is the bundle's shared quantization driver — MX6 needs no separate runner,
because the MX6 recipe lives entirely in the generated config.

**Interface**:
```bash
python scripts/mixed_precision_quantize.py \
    --input <model.onnx> \
    --config <quark_config.json> \
    --output <quantized.onnx> \
    [--calibration-data <file> ...] \
    [--num-calibration-samples N]
```

**Arguments**:
| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `--input` | str | required | Input float ONNX model path |
| `--config` | str | required | Path to the Quark config JSON from Step 1 |
| `--output` | str | required | Output quantized ONNX path |
| `--calibration-data` | str[] | None | Calibration data files (`.npy` or `.npz`) |
| `--num-calibration-samples` | int | 1 (random) / all (`--calibration-data`) | Number of calibration samples. Without `--calibration-data`: random samples generated. With it: only the first N samples in load order (`.npz`, then `.npy` groups, then images; directories sorted, explicit files in the order given) are read and used for calibration. `--evaluate` still scores every sample. AdaRound's `data_size` is set to the number actually used. |

**Behavior**:
- Automatically infers input shapes from the ONNX model (dynamic dims default to 1)
- Loads the config JSON and constructs a `QConfig` object
- Validates the input model before quantization
- Invokes `ModelQuantizer.quantize_model()`

**MX6 recipe defaults (VE2)**. `gen_quark_config_mx6.py` writes these into
every config it generates. They follow the same options of AIModelTesting's
`auto_generate_models` flow. Its `override_quark_config.json` also sets
`RemoveQDQConvSilu: true`, which is not adopted: it strips the quantization on
both sides of the `Sigmoid`, including the Conv-output BFP that
`remove_qdq_inside_conv_silu` keeps. They are top-level keys of the JSON
(except the last), read by `mixed_precision_quantize.py`. They reach only the
standard path (`gen_quark_config_mx6.py` → `mixed_precision_quantize.py`).
The Quark 0.14 contrib path (`quantize_mx6_quark_contrib.py`) applies none of
them; Quark's own `preprocess_model` keeps the Slice + `Concat` form there
(see step 3-C1):

| Key | Value | Effect |
|-----|-------|--------|
| `ort_disabled_optimizers` | `["SliceConcatToSpaceToDepthFusion"]` | Passed as `InferenceSession(disabled_optimizers=...)` to every onnxruntime session Quark creates, so the YOLOX Focus stem is not rewritten into `SpaceToDepth` / `Gather` (whose new names the `exclude` list would miss, putting them in MX6). Quantization **fails** if the output has a `SpaceToDepth` the float model did not have (extra `Gather` nodes are only reported). This only applies to Quark 0.13. |
| `skip_space_to_depth_concat` | `true` | Finds the Focus stem structurally (four strided Slices of one tensor at distinct sub-pixel offsets, joined by a channel `Concat`) and leaves its Slices + `Concat` unquantized. The BFP on the stem Conv input stays. Quantization **fails** if a quantization node still sits between the Slices and the `Concat`. The spec check exempts this float stem. This only applies to Quark 0.13. |
| `remove_qdq_inside_conv_silu` | `true`, **`mx6` mode only** | After Quark, removes the BFP on the `Sigmoid → Mul` edge of every Conv-fed SiLU and keeps the Conv-output BFP; the log reports the count (`removed N BFP node(s) on SiLU Sigmoid->Mul edges`). A sanctioned edit, exception 3 of the guide's Model Modification Policy. Not written in `mx6-vint8`: the spec check (step 3-S3) rejects the bare `Sigmoid → Mul` edge it leaves. On yolox_m: 98 BFP removed (688 → 590), CPU PSNR vs FP32 +2.6 dB, identical kernels and 1 partition at `partition-mlir`. |
| `extra_options.RefineBF16RoundingMode` | `true` | **Not supported by Quark 0.13.** It is dropped before quantization with `RefineBF16RoundingMode: not supported by Quark 0.13, not applied`. A Quark that accepts it applies it with no config change, which changes the BF16 rounding and so the accuracy: the log says `RefineBF16RoundingMode: applied`, and quantization **fails** if no `BFPQuantizeDequantize` node then carries `convert_to_bfloat_with_rounding_mode`. All figures in this skill (e.g. yolox_m) were measured without it. Report it as unsupported on 0.13; do not work around it. |

`BFPAttributes` already equal the recipe's (`to_bfp_prime`, axis 1, bit width
13, block 16, sub-block 2, shift 1, rounding mode 2). Do not remove these keys
from a generated config unless the user asks; set one to `false` / `[]` to turn
it off.

**Calibration data**:
- For best accuracy, provide real calibration data via `--calibration-data`
- With no `--calibration-data`, random data is generated
  (`--num-calibration-samples` samples, default 1); MX6 itself is
  calibration-free, so this only affects the VINT8 portion
- With `--calibration-data`, every file is used unless
  `--num-calibration-samples N` is given, in which case only the first N
  samples in load order are read and used for calibration (the log prints
  `Using the first N of M calibration sample(s)`). Files beyond the cap are
  never decoded, and `--evaluate` still scores every calibration sample

### Step 3: Spec Check (Validation)

**Script**: `scripts/explicit_quant_spec_check.py`

Validates that the quantized ONNX model satisfies the explicit mixed
quantization specification: every compute operation must be surrounded by
same-type quantization nodes.

**Interface**:
```bash
python scripts/explicit_quant_spec_check.py <quantized_model.onnx>
```

**What it checks**:
1. Every activation input to a compute node must come from a quantization
   node (DequantizeLinear or BFPQuantizeDequantize)
2. Every activation output from a compute node must be consumed by a
   quantization node (QuantizeLinear or BFPQuantizeDequantize)
3. All input Q/DQ nodes for a given compute node must use the same
   quantization type
4. All output Q/DQ nodes must use the same type
5. Input and output quantization types must share at least one common type

The Slices + `Concat` of a float Focus stem (`skip_space_to_depth_concat`)
are exempt; the log prints `Float Focus stem exempt: N Slice/Concat node(s)`.

**What it does NOT check**:
- Whether an operation type is compatible with its assigned data type
  (that would require syncing with frontend kernel compatibility tables)
- It only verifies the structural correctness of explicit mixed quantization

**Success output**:
```
Quantization summary (quarked.onnx):
  Add                  XInt8        (e.g. /img_backbone/layer1/layer1.0/Add)
  Conv                 MX6          (e.g. /img_backbone/conv1/Conv)
  MaxPool              XInt8        (e.g. /img_backbone/maxpool/MaxPool)
  Relu                 MX6          (e.g. /img_backbone/relu/Relu)
  Relu                 XInt8        (e.g. /img_backbone/layer1/layer1.0/relu_2/Relu)

Spec check passed (5 op types verified)
```

**Failure output**:
```
Spec check failed (53 violation(s)):
  Node "GlobalAveragePool_140" (GlobalAveragePool): mismatched quantization types
    inputs=['XInt8'] outputs=['MX6'] -- no common type between input and output Q/DQ
```

---

## Sub-Commands / Options

When invoked, this skill accepts the following options (passed through from
the orchestrator):

| Option | Default | Description |
|--------|---------|-------------|
| `--model <path>` | required | Input float ONNX model |
| `--quant-mode <mx6\|mx6-vint8\|mx6-bf16>` | `mx6` | What the non-MX6 nodes become: FP32, VINT8 or BF16 |
| `--float-format <bf16\|none>` | none | `bf16` selects `mx6-bf16`, `none` selects `mx6-vint8` |
| `--fp32-tail <auto\|before-last-conv\|after-last-conv\|none>` | `auto` | FP32 tail selection (Quark 0.14) |
| `--deep-quantization <auto\|on\|off>` | `auto` | Deep Quantization (Quark 0.14) |
| `--nb-images <N>`, `--nb-epochs <N>` | `100`, `100` | Deep Quantization samples and epochs |
| `--mx6-mandatory <OP ...>` | `Conv` | Op types always quantized with MX6 |
| `--mx6-spec-types <OP ...>` | `Concat` | Op types promoted to MX6 when predecessor fraction meets threshold |
| `--threshold <float>` | `0.5` | Minimum fraction of MX6 predecessors for spec-type promotion |
| `--config <path>` | `quark_config.json` | Output config JSON path |
| `--output <path>` | `quarked_mx6.onnx` | Output quantized ONNX path |
| `--calibration-data <path>` | None | Calibration data directory |
| `--random-data` | false | Use random calibration data |
| `--skip-spec-check` | false | Skip the post-quantization spec validation step |

---

## Execution Protocol

### 1. Validate Prerequisites

> **Config baseline**: `gen_quark_config_mx6.py` seeds its
> `extra_options` from Quark's `VINT8_QCONFIG` preset.
> No `algo_config` is set:
> With CLE, the preset's `"ReplaceClip6Relu": true` would rewrite `Clip(0,6)`
> to Relu and undo `"ConvertClipToRelu": false`.
> Set `"ReplaceClip6Relu": false` before enabling CLE.

Verify the target device is in the VE2 family — `ve2` or any
`ve2-*` part such as `ve2-xc2ve3858`. If the user requested STX, report MX6 as
not applicable on that device and stop this pathway — never override the device
to `ve2`:

```
⚠ MX6 (block floating-point) is not supported on <device>.
  Not applying MX6 quantization.
  Options: (a) keep this device and quantize with a format it supports
  (BF16 / VINT8 / mixed VINT8+FP32), or (b) re-run targeting a ve2 part
  (e.g. ve2-xc2ve3858), which supports MX6.
```

#### 1a. Check the installed Quark

Run this with the interpreter that will quantize (the one whose ONNX Runtime
lists `VitisAIExecutionProvider`):

```python
from importlib.metadata import PackageNotFoundError, version

from packaging.version import Version

try:
    quark_version = Version(version("amd-quark").split("+")[0])
except PackageNotFoundError:
    quark_version = None
try:
    from quark.contrib.embedded_quant.quantization import EmbeddedModelQuantizer  # noqa: F401
    has_embedded = True
except ImportError:
    has_embedded = False
```

The import names the `quantization` submodule because the package itself
(`quark.contrib.embedded_quant`) exports nothing.

- `has_embedded` is True: use the contrib path (step 3-C).
- Otherwise: offer the Quark 0.14 install (step 1b).

#### 1b. Offer to install Quark 0.14

Tell the user that Quark 0.14 is missing (give the version found, or "not
installed"). Before asking whether to install it, show this warning, so that
the user decides knowing that the choice affects accuracy:

```
⚠ Quark 0.14 is the recommended version for MX6. Quark 0.13 is not
  recommended for MX6, because the quantized model is likely to lose more
  accuracy:
  - 0.13 has no Deep Quantization, which retrains the weights to recover the
    accuracy lost to quantization.
  - 0.13 has no FP32 tail selection, which keeps the last Convs and the nodes
    after them out of MX6. On YOLO-like detection models those last Convs are
    where MX6 costs the most accuracy.
  - 0.13 picks the MX6 nodes by op type, not from the VE2 device specs (for
    example, it puts depthwise Convs in MX6).
  0.14 also adds the mx6-bf16 mode.
```

Then ask whether to install it. Do not install anything without their approval.

When they accept:

1. Use the interpreter from step 1a. Check Python `>=3.11,<3.14`; if
   outside that range, stop and report it. Record before changing anything:
   `torch`, `flexml`, `onnx` and ONNX Runtime versions and paths,
   `onnxruntime.get_available_providers()`, and `pip check`.
2. Ask the user for the Quark 0.14 source: `amd-quark==0.14` from a package
   index, a wheel path, or a source checkout path. Do not search for or guess
   an artifact.
3. Build the install plan. Collect the commands below, but do not run them
   yet.
   - **Torch.** Quark 0.14 was tested on torch 2.14 and 2.15 (the release
     notes say "tested against PyTorch 2.15.0, with compatibility testing
     on PyTorch 2.14.1"). Quark's own runtime requirements do not include
     torch, so installing Quark does not upgrade it. When the installed
     torch is older than 2.14, add a torch upgrade from the CPU index,
     before the Quark install (a source build of Quark compiles against
     the installed torch). Upgrade torchvision with it, because
     torchvision is paired to a torch major.minor. Use `torch==2.14.*`
     and `torchvision==0.29.*` (the minimum Quark-tested version; 0.29 is
     the torchvision that pairs with torch 2.14).
     `pip install "torch==2.14.*" "torchvision==0.29.*" --index-url https://download.pytorch.org/whl/cpu`
     In the Vitis AI release Docker image, torch later than 2.6 can crash
     Deep Quantization with a segmentation fault; see "Segmentation fault
     during Deep Quantization" in step 3-C1.
   - **Quark.** Install Quark with its dependencies, without the `[cli]`
     extra (that extra adds a CPU-only `onnxruntime` that would replace
     the VitisAI one).
     - Package index or wheel: `pip install "<source>"`
     - Source checkout: `pip install --no-build-isolation "<path>"`, with
       `QUARK_ACCELERATOR=cpu` and a real `git` on `PATH`. Check
       `git --version` first: the build stops without git, and the Vitis AI
       image has none, so ask the user to install it. Add `-e` and
       `--config-settings=editable_mode=compat` only when the user asks for
       an editable install.
   - **pyvaisw.** Deep Quantization also needs pyvaisw. It comes from AMD's
     public index:
     `pip install amd-pyvaisw-vitis-ai --extra-index-url https://pypi.amd.com/acas/pyvaisw/simple/`
4. For each install command, run `pip install --dry-run` first and show the
   planned changes. Stop if any `onnxruntime*`, `flexml`, `vaip`, `onnx` or
   `numpy` distribution would change: FlexML pins `onnx` and `numpy`, and a
   different version would leave it on a combination nobody tested.
5. Show all the commands to the user and run them only after the user
   approves them.
6. Verify from a directory outside any source checkout:
   - `amd-quark` reports 0.14 (a build of the `release/0.14` branch before
     the final tag reports `0.14rcN`, which is fine), and `quark.__file__`
     points where expected:
     under `site-packages` for a normal install, or in the checkout for an
     editable one;
   - `EmbeddedModelQuantizer` and `generate_qconfig` import;
   - `flexml` imports, ONNX Runtime still lists `VitisAIExecutionProvider`,
     and `pip check` reports no problem that was not there in item 1. Compare
     by package and requirement, not by line: a requirement that was already
     unmet in item 1 still counts as the same problem when the installed
     version it names has changed;
   - the torch version, and whether `pyvaisw.embedded_quant` and
     `DeepQModelQuantizer` import. When `pyvaisw` does not import, tell
     the user that Deep Quantization is unavailable and continue on the
     contrib path with Deep Quantization off.
7. Compare with the state recorded in item 1. If the provider disappeared,
   a path changed unexpectedly, or a new dependency is unsatisfied, stop and
   report it.

When they refuse, go to step 1c.

#### 1c. Continue on Quark 0.13 (install refused)

- If Quark is not installed, is older than 0.13, or does not import, stop:
  there is no path to run.
- If the request needs Quark 0.14 (`mx6-bf16`, `--deep-quantization on`, or a
  `--fp32-tail` selection), say that 0.13 cannot run it, and ask whether to
  continue with `mx6` or `mx6-vint8` without it, or stop.
- Otherwise show this warning and wait for the user to confirm:

```
⚠ Staying on Quark 0.13 loses quark.contrib.embedded_quant, first shipped in 0.14.
  It has features such as Deep Quantization, which retrains the weights to
  recover accuracy lost to quantization, and automatic mixed precision (the
  FP32 tail selection). mx6-bf16 is also unavailable.
  The 0.13 standard path picks MX6 nodes by op type, not from the VE2 device
  specs (depthwise Convs go to MX6). Accuracy depends on the model and is
  likely lower. The Convs stay in MX6, so the performance intent is kept;
  the compile shows where nodes run, and only a board run measures speed.
```

Then use the standard path (step 3-S).

### 2. Determine Scenario

Based on user arguments and model analysis:

| User specifies | Resulting scenario |
|----------------|-------------------|
| nothing about precision | mx6 (default: supported Convs in MX6, the rest FP32) |
| `--float-format bf16` | mx6+bf16 (`--quant-mode mx6-bf16`, Quark 0.14) |
| `--float-format fp16` | not supported: report it and stop |
| `--float-format none` | mx6+vint8 (no floating-point layers) |

If the user typed `--float-format bf16` together with a `--quant-mode` other
than `mx6-bf16`, the two ask for different modes. Ask the user which one they
want instead of choosing.

Decide also whether the model is YOLO-like (see "Accuracy: the FP32 tail
selection"); on the contrib path it decides the default tail selection.

### 3-C. Contrib path (Quark 0.14, `quark.contrib.embedded_quant`)

**Optional UINT8 input preparation (before Quark preprocessing).** For `MX6`
with or without an FP32 tail, consult
[UINT8 input preparation](references/uint8-input-preparation.md) when the user
supplies an image calibration reader or its preprocessing settings. Write and
run a small probe for this reader and model in the run directory. Start from
the reader's code, including the transforms it calls and the settings it uses.
Determine whether the same spatial preprocessing can return raw NHWC bytes.
For an original FP32 NCHW input, the model copy must cast those bytes to FP32
and transpose to NCHW before the original consumers. If the reader already
supplies unscaled pixel values, this change alone suffices, even for a Focus
stem. No weights change in that case.

**If the reader normalizes, first check `Conv2dRgbMx6` stem geometry.**
Have the probe inspect the original graph and report the first Conv's actual
geometry before changing either the reader or the model. If it has stride 1, keep both
originals and continue ordinary MX6 quantization. A `/255` fold can preserve
FP32 detections at stride 1, but it cannot enable this kernel and can change
MX6 detections. Only propose the fold when the geometry passes and the reader
uses fixed per-channel coefficients. If accepted, pass the model copy and its
raw calibration data to step 3-C1. Check the quantized input and report kernel
selection separately as described in the reference. If preparation is skipped, run the
ordinary MX6 path with the original model and reader.

**Record why the preparation was skipped.** Whenever the model copy does not
get a UINT8 input, write one sentence in the run directory that names the
first check that stopped it and the evidence behind it, and carry that
sentence into the report (step 4). Examples: no image calibration reader or
preprocessing settings were supplied; the reader's code could not be found;
the transform depends on image statistics; the first Conv is stride 1; the
output height is 33 for an input height of 65; another consumer of the image
would lose the normalization; the FP32 comparison failed at a named tensor;
the user declined the proposal. Cite the probe output for any check the probe
ran, so the decision can be repeated.

#### 3-C1. Check Deep Quantization, then quantize

Unless `--deep-quantization off`, first check whether Deep Quantization can run
with the main type, the tail selection and the calibration data you will use:

```bash
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" --device "$DEVICE" \
    --main-quantization-type <MX6|MX6_VINT8|MX6_BF16> \
    [--mixed-quantization-type FP32 --mixed-selection <BEFORE_LAST_CONV|AFTER_LAST_CONV>] \
    [--calibration-data <path>] [--nb-images N] \
    --check-deep-quantization
```

It prints `{"ready": true|false, "reasons": [...]}` and changes nothing. Pass
the same tail selection as the quantization, because a Gemm that the FP32
selection keeps in FP32 does not block Deep Quantization under `MX6_VINT8`.

- `ready` is true: propose Deep Quantization with the time estimate (see
  "Deep Quantization"), unless `--deep-quantization on` already asked for it.
- `ready` is false: tell the user every reason. If the only reason is an INT8
  Gemm under `MX6_VINT8`, the two routes are `MX6_BF16` with Deep Quantization
  (every non-MX6 node becomes BF16 instead of VINT8) or `MX6_VINT8` without
  it; ask which one they want. With `--deep-quantization on`, stop instead of
  quantizing without it.

On a YOLO-like model, see the selected nodes before quantizing:

```bash
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" --device "$DEVICE" \
    --main-quantization-type <MX6|MX6_VINT8|MX6_BF16> \
    --mixed-quantization-type FP32 --mixed-selection <BEFORE_LAST_CONV|AFTER_LAST_CONV> \
    --list-selection
```

Then quantize:

```bash
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --device "$DEVICE" \
    --main-quantization-type <MX6|MX6_VINT8|MX6_BF16> \
    [--mixed-quantization-type FP32 --mixed-selection <BEFORE_LAST_CONV|AFTER_LAST_CONV>] \
    [--calibration-data <path>] \
    [--num-calibration-samples N] \
    [--deep-quantization --nb-images N --nb-epochs N \
     --deep-quantization-loss-target-op-types conv \
     --deep-quantization-layer-loss-factor 1]
```

Whenever Deep Quantization runs, pass
`--deep-quantization-loss-target-op-types conv --deep-quantization-layer-loss-factor 1`
unless the user asks for other values. The loss then uses only the Conv
outputs, with no term for the model's final output. Left unset, Quark puts
every operator in the loss and weights the intermediate-layer losses 0.7
against 0.3 for the final output.

`--device` is the VE2 device checked in step 1; the script refuses any other.
Pass `--calibration-data` when the user gave calibration data. Without it, the
script generates `--num-calibration-samples` random samples, which is what
`--random-data` asks for, and refuses `--deep-quantization`.

**YOLOX Focus stem.** Quark 0.14's `preprocess_model` runs the ORT
optimizer without `SliceConcatToSpaceToDepthFusion` (its
`onnx_optimize_with_ort_keep_slice_concat` pass), so the Focus stem keeps its
Slices + `Concat` instead of becoming `SpaceToDepth` / `Gather`. The script
adds nothing for the stem. The VitisAI session that compiles the model runs
the same ORT fusion again; see "Focus stem: keep the Slices in the VitisAI
session".

Output files:

- Without `--deep-quantization`: `--output` is the quantized model.
- With `--deep-quantization`: `--output` is the model after Deep Quantization,
  and the model before it is `<output>_quark.onnx`.

| Option | Default | Description |
|--------|---------|-------------|
| `--deep-quantization` | off | Run Deep Quantization after quantization |
| `--nb-images` | 100 | Training samples; needs at least as many calibration samples |
| `--nb-epochs` | 100 | Training epochs (early stopping after 5 without improvement) |
| `--learning-rate` | 1e-5 | Training learning rate |
| `--data-splitting-ratio` | 0.8 | Training share of the samples, the rest validates |
| `--training-batch-size` | 1 | Batch size for training |
| `--validation-batch-size` | 1 | Batch size for validation |
| `--deep-quantization-loss-target-op-types` | Quark: `all`; this skill passes `conv` | Operators in the loss: `all`, `auto`, or IRIZ OpType names separated by `;` |
| `--deep-quantization-layer-loss-factor` | Quark: 0.7; this skill passes 1 | Weight of the intermediate-layer losses; 1 drops the final-output loss |

**When the script crashes**, for example with a Python traceback, an import
error or an out-of-memory error, no usable model was produced. Tell the user
what the error was. If they agree, run the standard path so they still get a
quantized model, and say what that path does not have.

**Segmentation fault during Deep Quantization in the Vitis AI release Docker
image.** With torch later than 2.6, Deep Quantization can die with a
segmentation fault (exit code 139, often without a Python traceback). Install
torch 2.6 with its paired torchvision 0.21, then run the quantization again:
`pip install "torch==2.6.*" "torchvision==0.21.*" --index-url https://download.pytorch.org/whl/cpu`.
Run `pip install --dry-run` first, apply the stop rules of step 1b item 4,
and install only after the user approves.

#### 3-C2. Fix the BFP QDQ nodes to the MX6 spec (MX6 only)

With `--main-quantization-type MX6`, run this on the final `--output` once
quantization, and Deep Quantization when it ran, are done:

```bash
python scripts/fix_mx6_spec.py "$OUTPUT" "$OUTPUT"
```

Skip it for `MX6_VINT8` and `MX6_BF16`. It patches `--output` in place, which
is the model after Deep Quantization when that ran; leave
`<output>_quark.onnx` untouched.

Run it before the VAIP patch (`vaip_quark_op_registration.py`): the patch adds
`shape` and `data_type` only to the BFP nodes present when it runs.

`check_mx6_spec.py` defines the rules: which operators FlexML runs on an MX6
or C16 kernel (`Conv2dMx6`, `AddBf16C16`, `SubBf16C16`, `MulBf16C16`,
`Maxpool2dbf16C16`, `AvgPool2dbf16C16`, `ResizeNearestMx6Adf`, the MX6
Concat), which BFP QDQ nodes each kernel needs to be matched, and which edges
are MX6 or bf16 in the compiled model, in-core chains included. Quark does
not follow these rules: for example, it gives no QDQ to an op that reads
another C16 candidate directly, so FlexML runs that op on another kernel.
`fix_mx6_spec.py` changes only the BFP QDQ nodes on activations, never the
operators:

* it sets `convert_to_bfloat_before_bfp` of every BFP QDQ to the kind its
  edges need: 1 (MX6) or 2 (bf16-only), so the CPU reference sees the dtype
  the board uses;
* a BFP QDQ that feeds both MX6 and bf16 edges becomes bf16-only, and the
  consumers of its MX6 edges get an MX6 copy of it;
* it inserts the BFP QDQ nodes an operator needs to run on its C16 or MX6
  kernel, and a BFP QDQ on every MX6 edge that has none;
* it takes an Add, Sub or Mul off its C16 kernel when its IFM2 is bf16, by
  removing the BFP QDQ on IFM2. A (bf16, bf16) `AddBf16C16` gave a wrong
  board output on yolo12n. The kernel metadata supports a bf16 IFM2, so the
  rule comes from that failure and costs only latency.

An inserted node is named `<tensor>_qdq`. The script repeats the changes until
the model passes the rules, because a new BFP QDQ can let the frontend match
another kernel. It does not fix the BFP QDQ attribute check or the depthwise
Conv check.

The rules depend on the VAIML `optimize_level`: from level 3, a Slice can
carry MX6. The default is 3, the level of the MX6 regression runs. Pass
`--optimize-level 2` when the model compiles at level 2.

The script prints every change and `N change(s)`, then checks the output
model. `0 change(s)` is a valid result. The exit code is 0 when the output
model passes `check_mx6_spec.py`. When it is 1, the script prints the
remaining errors as `ERROR: <node>: <error>`: report them to the user, and
check the model again with `python scripts/check_mx6_spec.py "$OUTPUT"`.

Numerics caveat: the rules do not model the rounding differences between a
CastMx6 inserted by FlexML and a BFP QDQ, the precision inside a kernel, or
the operators that run on the CPU, so the CPU reference can still differ from
the board. Evaluate accuracy in step 3-C3 on the patched model.

#### 3-C3. Evaluate accuracy

`quantize_mx6_quark_contrib.py` does not measure accuracy. Measure it with
`mixed_precision_quantize.py --evaluate-only`, which runs an inference pass of
the existing `--output` model and of the FP32 `--input` model on the same
images and compares them, without quantizing again.

Evaluate on images that are not in the calibration data, for example 100
images for a quick evaluation. Deep Quantization trains the weights on the
calibration samples, so a score measured on those samples rewards overfitting
and does not show how the model does on new inputs. Ask the user for these
images when they did not give any.

`--evaluate-only` reads its images from the option named `--calibration-data`,
so pass the evaluation images there. When it points at files, every file found
is used and `--num-calibration-samples` is ignored, so the size of the
evaluation set is the number of images in the directory. Pass the same
`--image-*` options as the quantization call, because they describe how the
model expects its input to be preprocessed:

```bash
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --evaluate-only \
    --calibration-data <evaluation images> \
    [--image-* options of the quantization call] \
    [--accuracy-metric <metric>] \
    [--accuracy-threshold <value> | --max-accuracy-drop <value>]
```

When this command ends with a line like `ACCURACY (map): [FAIL]`, the
quantized model is still valid and in place at `--output`: its accuracy is
below the threshold, which is why the command exits with code 1. Do not
switch paths. Report the measured value and the threshold, then offer the
next recovery step: the FP32 tail selection if it was not used, otherwise
more Deep Quantization epochs or `mx6-bf16`.

#### 3-C4. Validate with Spec Check

**Skip this step in `mx6` mode.** In `mx6` mode the nodes outside the MX6 group
stay FP32 (no Q/DQ pairs), and the spec check expects every compute node to be
wrapped by Q/DQ, so it raises false positives on those FP32 nodes.

In `mx6-vint8` and `mx6-bf16` modes, run the check on the final output whether
or not Deep Quantization ran:

```bash
python scripts/explicit_quant_spec_check.py "$OUTPUT"
```

If the check fails, report the violations to the user.

### 3-S. Standard path (Quark 0.13, or by request on 0.14)

These are the steps of the "Three-Step Pipeline" above.

#### 3-S1. Generate Config

```bash
python scripts/gen_quark_config_mx6.py \
    --input "$MODEL" \
    --quant-mode "$QUANT_MODE" \
    --config "$CONFIG_PATH" \
    --mx6-mandatory $MX6_MANDATORY \
    --mx6-aggregation-types $MX6_AGGREGATION_TYPES \
    --threshold $THRESHOLD
```

Always pass `--quant-mode`: the script's own default is `mx6-vint8`, while the
skill's default is `mx6`.

Review the detection summary output. If the summary shows unexpected
assignments (e.g., too few Concat nodes promoted), consider adjusting:
- `--threshold` (lower = more aggressive MX6 promotion)
- `--mx6-spec-types` (add more op types to propagate)
- an `mx6_spec/` pattern, for an activation after a Conv that is missing

#### 3-S2. Run Quantization

```bash
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --config "$CONFIG_PATH" \
    --output "$OUTPUT" \
    [--calibration-data $CALIBRATION_FILES]
```

If calibration data was specified by the user (`--calibration-data`), pass it
through. Otherwise, omit it and let random data be generated for initial
validation.

#### 3-S3. Validate with Spec Check

```bash
python scripts/explicit_quant_spec_check.py "$OUTPUT"
```

**If spec check passes**: Report success with the quantization summary.

**If spec check fails**: Report the violations. Common causes and fixes:

| Violation pattern | Likely cause | Fix |
|-------------------|--------------|-----|
| Mismatched input/output types | Node at MX6/VINT8 boundary not handled | Add node's op type to `--mx6-spec-types` or adjust threshold |
| Missing quantization on input | Initializer/constant input not exempt | Check if the node has graph-input predecessors (these are exempt) |
| Output not consumed by Q node | Graph output node | Expected for final outputs; not a real violation |

**Skip this step in `mx6` mode** (the same false-positive issue as 3-C4: FP32
nodes outside the MX6 group are flagged). In `mx6-vint8`, run it unless
`--skip-spec-check` was passed.

### 4. Report to Orchestrator

Report the results back to the orchestrator: the skill name (`vai-mx6-quant`),
the Quark version and path used (contrib or standard), the mode and what it
means for the non-MX6 nodes, the FP32 tail selection if any, whether Deep
Quantization ran (or why not), whether the UINT8 input preparation was
applied (with the variant, the raw input path and the compiler options) or
skipped (with the recorded reason from 3-C), the number of changes made by
`fix_mx6_spec.py` and whether the output model passes its MX6 spec check (or
"skipped (not MX6)"), the spec-check result, and the output model
paths (`<output>_quark.onnx` too after Deep Quantization). For a Focus stem,
also report the ONNX Runtime session config
entry that the compile and the board run need (see "Focus stem: keep the
Slices in the VitisAI session"). The orchestrator resumes at the VAIP patch,
then compiler flag determination and compilation.

---

## Required Compiler Flags

MX6 models require MX6-specific frontend flags in addition to any flags the
core `vai-fe-args` skill determines for the rest of the model's topology.

**Pattern**: BFP (Block Floating Point / MX6) quantized convolutions with
VINT8 and optionally naked floating-point operations.

```
input → [MX6 Conv] → [vint8 ops] → [fp ops?] → output
```

**Required flags** (`device` shown for a concrete part — always emit the
caller's exact device string):
```json
{
  "device": "ve2-xc2ve3858",
  "enable_f32_to_bf16_conversion": true,
  "te_experiment": "enable-rtr-removal=1"
}
```

`enable-rtr-removal` is off by default. It lets the tiling engine skip a round
trip to L3 when the producer and the consumer can exchange a tensor directly.

If the model also has Gemm/MatMul in MX6:
```json
{
  "fe_args": "match-gemm-mx6=1"
}
```

When not certain, enable the MX6 frontend options with `"group_args": "mx6"`.
It turns on three frontend options, `match-gemm-mx6`,
`enable-mx6-stride-folding` and `enable-maxpool-mx6-ifm`, and nothing in the
tiling engine or the backend.
```json
{
  "group_args": "mx6"
}
```

**Notes**:
- `match-gemm-mx6=1` must be explicitly enabled for MX6 Gemm/MatMul, or come
  from `"group_args": "mx6"`
- FP16 force-conversion is NOT supported with MX6 models
- For MX6+BF16: compile with `enable_f32_to_bf16_conversion=true`. The
  contrib path (`--quant-mode mx6-bf16`) already sets `BF16QDQToCast=true` in
  the QConfig, so there is nothing to add to a config

**Flag interaction rows** (MX6 additions to the core matrix):

| Model Type | f32_to_bf16 | f32_to_f16 | match-gemm-mx6 |
|------------|:-----------:|:----------:|:--------------:|
| MX6+VINT8 | ✓ | - | (if Gemm) |
| MX6+VINT8+BF16 | ✓ | - | (if Gemm) |

### Focus stem: keep the Slices in the VitisAI session

A Focus stem (four strided Slices of the image joined by a channel `Concat`,
as in YOLOX) reaches `Conv2dRgbMx6` only when the frontend receives the
Slices. The frontend turns them into a SpaceToDepth, folds it into the next
Conv as a `6x6` stride-2 Conv (`enable-space-to-depth-mx6-fusion`), and pads
that kernel to `7x7` with `HWPadding [[3,2],[3,2]]`. ONNX Runtime creates the
VitisAI session, and before the EP receives the graph, its
`SliceConcatToSpaceToDepthFusion` rewrites the same Slices into SpaceToDepth +
`Gather`. The frontend cannot fold that form, so the stem falls back to the
ordinary `Conv2dMx6`.

For such a model, pass the same session option to the compile and to the
board run. The scripts are the `compile.py` and `run.py` of the
`vai-compiler-options` skill, in `../vai-compiler-options/scripts/` from this
skill's directory; `run_on_board.py` there forwards the arguments after `--`
to `run.py`:

```bash
python ../vai-compiler-options/scripts/compile.py "$MODEL" --vitisai-config vitisai_config.json \
    --session-config optimization.disable_specified_optimizers=SliceConcatToSpaceToDepthFusion
python ../vai-compiler-options/scripts/run.py "$MODEL" --vitisai-config vitisai_config.json \
    --session-config optimization.disable_specified_optimizers=SliceConcatToSpaceToDepthFusion
```

Without it on the board, the run sees a different graph than the one that was
compiled. Leave it out for a model without a Focus stem.

Set the three frontend options of the stem in `fe_experiment`:
`enable-conv-rgb-mx6=1 enable-space-to-depth-recompose=1
enable-space-to-depth-mx6-fusion=1`. The first selects the kernel and is off
by default. The two others form the `6x6` Conv from the Slices; they are on by
default, but pass them too, because when either is off the stem falls back to
`Conv2dMx6` without any error.

`"group_args": "mx6"` also turns on `enable-mx6-stride-folding`, which can turn
a stride-2 stem into stride `(2,1)`, so it no longer matches `Conv2dRgbMx6`.
If the stem ends up as `Conv2dMx6` with `group_args` set, keep the other
settings and retry with `enable-mx6-stride-folding=0` in `fe_experiment`.

Then check the compile: the frontend `input.onnx` still has the four Slices
and no SpaceToDepth, and the stem is `Conv2dRgbMx6` with `kernel_height = 7`
(see the [UINT8 input preparation](references/uint8-input-preparation.md)
reference).

### Custom ops (`com.amd.quark`) need an `op_config` with a `tiling` field

When the model contains `com.amd.quark` custom quantization ops, they must be
declared under `vaiml_config.custom_ops`. On the **VitisAI-EP compile path**
(`InferenceSession` with `VitisAIExecutionProvider`, i.e., `compile.py`), the
frontend capability probe parses each custom op's `op_config` YAML and
**requires that YAML to carry a `tiling` field**. Declaring the op with an empty
value is not enough. Generate the `op_config` and its YAML instead:

```json
"custom_ops": {
  "com.amd.quark.BFPQuantizeDequantize": {
    "op_config": "custom_op_bfp/dummy_op.yaml"
  }
}
```

The full spec as described by the `dummy_op.yaml` of an
`com.amd.quark.BFPQuantizeDequantize` op for an MX quantized type is:
```yaml
# custom_op_bfp/dummy_op.yaml — VAIML knows the op internally; the op_config
# needs to carry a 'tiling' field (+ kernel + signature).
---
tiling: "dummy_op.py"        # empty placeholder .py next to the yaml
kernel: "dummy_op.cpp"       # empty placeholder .cpp next to the yaml
signature:
  name: dummy_op
  inputs:                    # one entry per op input (BFP = 1 input)
    - async: false
  outputs:
    - async: false
```

Notes:
- The standalone `vaiml-lite-cli` compiler does **not** need this (it knows the
  op internally) — but it is an internal iteration tool, not a deployment path.
  Final binaries are compiled through the VitisAI-EP path (which is what runs on
  the board), so always provide the `op_config`.
- `signature.inputs` sets the registered input count, so match it to the op
  (`BFPQuantizeDequantize` = 1 input, 1 output).

### Board Execution: register the BFP custom op in `vitisai_config.json` (mandatory)

MX6 quantization inserts `com.amd.quark:BFPQuantizeDequantize` nodes with `bit_width=13`.
When the compiled model is run on the board, ONNXRuntime must have this op's schema
registered **before** the inference session is created, otherwise the model fails
to load with:

```
FAIL : Load model ... failed: Fatal error:
com.amd.quark:BFPQuantizeDequantize(-1) is not a registered function/op
```

The `run.py` file part of the `vai-custom-op-implementation` skill registers custom ops
only when they are declared under `vaiml_config.custom_ops` in the
`vitisai_config.json`. Use the same `vitisai_config.json` for compilation and
board execution, including the `op_config` from the preceding section:

```json
{
  "passes": [
    {
      "name": "vaiml_partition",
      "plugin": "vaip-pass_vaiml_partition",
      "vaiml_config": {
        "keep_outputs": true,
        "device": "ve2-xc2ve3858",
        "enable_f32_to_bf16_conversion": true,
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
- **Use the VAIP-patched model** (produced by `vaip_quark_op_registration.py`,
  staged automatically after step 3-C2) for **every** step — flag
  determination, compile, partition analysis and the board run. It carries the
  `shape`/`data_type` attributes the runtime needs and matches the compile
  cache. Do NOT run the pre-patch quantized `.onnx` on
  the board (it fails to load with the same `BFPQuantizeDequantize(-1)` error).

---

## MX6 and Gemm/FC Layers (Critical Constraint)

**MX6/BFP on Gemm/FC output layers is destructive for classification models.**

MX6 uses a block floating-point representation with `block_size=16` along
`axis=1`. For a Gemm output of shape `[N, 1000]` (1000 class logits), this
creates 62 blocks of 16 values sharing a single exponent per block. Adjacent
class indices (e.g., class 0 and class 15) have unrelated magnitudes but are
forced to share an exponent, collapsing the representable values to ~61
distinct levels (steps of 0.125 to 1.0). This destroys the fine logit margins
needed for correct top-1 classification.

**Key facts about MX6 (BFP) that distinguish it from VINT8:**

- MX6 block exponents are computed **dynamically from tensor values at inference
  time**, not from pre-computed calibration data. Calibration sample count does
  NOT affect MX6 precision; the accuracy loss is inherent to the block structure
  when applied to unstructured data.
- MX6 is designed for **spatially-structured** conv feature maps where values
  within a 16-element block along the channel axis share similar magnitudes.
- It works poorly on:
  - **Gemm/FC output logits in classification models**: N-class scores are
    unstructured; adjacent indices have unrelated magnitudes, so a shared block
    exponent is destructive when the output is consumed by argmax.
  - **Bias vectors**: A 1000-element bias quantized with block_size=16 suffers
    the same problem.

For **regression/generation models** (where output values are consumed
directly rather than through argmax), MX6 on Gemm may be acceptable if the
resulting quantization noise is within tolerance. The block structure still
reduces precision, but the impact depends on the application's sensitivity.

**Recommended MX6 configuration for classification models:**
- Conv layers → MX6/BFP (good: spatial structure, uniform magnitudes per block)
- Gemm/FC → BF16 or VINT8 (preserves classification precision)
- Model output → not BFP-quantized

**Validated example (ResNet50, 1000 samples, random Gaussian inputs, seed=42):**

| Config | vs FP32 | vs BF16 | Samples |
|--------|---------|---------|---------|
| BF16 (reference) | 97.2% | — | 1000 |
| MX6 Conv-only (Gemm=BF16) | 96.0% | 94.0% | 200 |
| Full VINT8 (4 calib) | 79.0% | 78.4% | 1000 |
| Full VINT8 (20 calib) | 65.4% | 66.2% | 1000 |
| MX6+VINT8 (Conv=BFP, Gemm=INT8) | 68.4% | 67.5% | 1000 |
| Full MX6 (BFP on Gemm output) | 41.5% | 40.0% | 200 |

Note: VINT8 with 20 calibration images performs worse than 4 because MinMax
calibration on random Gaussian data extends the observed range with more
samples, producing wider (less precise) quantization bins. With representative
data the relationship reverses. MX6 is unaffected by calibration count because
its block exponents are computed dynamically at inference time.

The `gen_quark_config_mx6.py` script excludes Gemm by default (only Conv is
in `--mx6-mandatory`). Applying `full_mx6.json` globally without exclusions
will hit this failure on classification models. If hardware constraints
require full MX6 including Gemm, be aware of the accuracy trade-off and
verify with the appropriate metric for the task type.

---

## Quark Configuration Presets (MX6)

These configs are reference examples for `mixed_precision_quantize.py`; no
step of this skill uses them.

### full_mx6.json

> **WARNING — Classification models**: MX6/BFP on Gemm/FC output layers is
> destructive when the output is consumed by argmax or similar decision
> functions. For classification models, exclude Gemm from MX6 and keep it in
> BF16 (or VINT8). For regression/generation models where Gemm outputs are
> not consumed by argmax, full MX6 including Gemm may be acceptable depending
> on accuracy requirements. See "MX6 and Gemm/FC Layers" above.

```json
{
    "global_config": {
        "input_tensors": { "spec": "MX6Spec", "params": {} },
        "weight": { "spec": "MX6Spec", "params": {} },
        "bias": { "spec": "BFloat16Spec", "params": {} }
    },
    "extra_options": {
        "UseRandomData": false,
        "IgnoreWarnings": false,
        "SimplifyModel": false,
        "OptimizeModel": false,
        "BFPAttributes": {
            "bfp_method": "to_bfp_prime",
            "axis": 1,
            "bit_width": 13,
            "block_size": 16,
            "sub_block_size": 2,
            "sub_block_shift_bits": 1,
            "rounding_mode": 2
        }
    }
}
```

### backbone_mx6_bf16_conv_relu_mixed_other_bf16.json

```json
{
  "global_config": {
    "input_tensors": { "spec": "BFloat16Spec", "params": {} },
    "weight": { "spec": "BFloat16Spec", "params": {} },
    "bias": { "spec": "BFloat16Spec", "params": {} }
  },
  "specific_layer_config": [
    {
      "target_node_names": ["^/model/module/(img_backbone|img_neck)/.*/(Conv|Relu)(_\\d+)?$"],
      "layer_config": {
        "input_tensors": { "spec": "MX6Spec", "params": {} },
        "weight": { "spec": "MX6Spec", "params": {} },
        "bias": { "spec": "BFloat16Spec", "params": {} }
      }
    }
  ],
  "extra_options": {
    "OpTypesToQuantize": [],
    "UseRandomData": false,
    "IgnoreWarnings": false,
    "SimplifyModel": false,
    "OptimizeModel": false,
    "BF16QDQToCast": true,
    "EnableDualQuantNodePairs": true,
    "BFPAttributes": {
      "bfp_method": "to_bfp_prime",
      "axis": 1,
      "bit_width": 13,
      "block_size": 16,
      "sub_block_size": 2,
      "sub_block_shift_bits": 1,
      "rounding_mode": 2
    }
  }
}
```

### backbone_mx6_int8_conv_relu_mixed_other_bf16.json

```json
{
  "global_config": {
    "input_tensors": { "spec": "XInt8Spec", "params": {} },
    "weight": { "spec": "XInt8Spec", "params": {} },
    "bias": { "spec": "XInt8Spec", "params": {} }
  },
  "specific_layer_config": [
    {
      "target_node_names": ["^(?!/model/module/(img_backbone|img_neck)/).*"],
      "layer_config": {
        "input_tensors": { "spec": "BFloat16Spec", "params": {} },
        "weight": { "spec": "BFloat16Spec", "params": {} },
        "bias": { "spec": "BFloat16Spec", "params": {} }
      }
    },
    {
      "target_node_names": ["^/model/module/(img_backbone|img_neck)/.*/(Conv|Relu)(_\\d+)?$"],
      "layer_config": {
        "input_tensors": { "spec": "MX6Spec", "params": {} },
        "weight": { "spec": "MX6Spec", "params": {} },
        "bias": { "spec": "BFloat16Spec", "params": {} }
      }
    }
  ],
  "exclude": {
    "node_names": ["^(/Gather|/model/module/pts_bbox_head/(Unsqueeze_64|Concat_36|Reshape_2[0-4]|Tile_1|MatMul|Gather_33|Slice_(70|72|76|80)|Sub|Sub_[1-3]|Div_[2-5]|ScatterND_1[3-5]|Transpose_1|Clip|Clip_[12]|Log))$"],
    "subgraphs": []
  },
  "extra_options": {
    "OpTypesToQuantize": [],
    "ActivationSymmetric": true,
    "UseRandomData": false,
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
    "BF16QDQToCast": true,
    "EnableDualQuantNodePairs": true,
    "BFPAttributes": {
      "bfp_method": "to_bfp_prime",
      "axis": 1,
      "bit_width": 13,
      "block_size": 16,
      "sub_block_size": 2,
      "sub_block_shift_bits": 1,
      "rounding_mode": 2
    }
  }
}
```

> **Warning about the config above**: `EnableDualQuantNodePairs: true` is set
> here. For models with residual connections (ResNet-style skip connections),
> this can degrade accuracy on the Add path by forcing an unnecessary
> mx6→int8 roundtrip. Consider setting it to `false` and relying on
> `specific_layer_config` to precisely assign which layers get MX6 vs VINT8.
> Also note `ConvertClipToRelu: false` is correctly set — never enable it in
> mixed configs where bf16 domains contain Clip operations.

---

## Quark Pitfalls for MX6+VINT8 Mixed Quantization

1. **Prefer `specific_layer_config` over `layer_type_config` for MX6 domain.**
   Do NOT use `layer_type_config` to assign MX6 to op types like Relu. In
   architectures with residual connections (e.g., ResNet), a Relu can appear in
   both the mx6 domain (when it follows a Conv) and the vint8 domain (when it
   follows an Add). Using `layer_type_config` would incorrectly force ALL Relus
   into MX6. Instead, use `specific_layer_config` with explicit layer names to
   precisely define the mx6 domain.

2. **`extra_options` interference in mixed setups.**
   Options like `ConvertClipToRelu=True` were designed for single-domain vint8
   setups and can silently break mixed quantization. For example, in a bf16-vint8
   setup, `ConvertClipToRelu=True` converts `Clip(0,6)` nodes to Relu during
   Quark's preprocessing — this destroys accuracy in bf16 domains where the Clip
   semantics are needed. Always set `ConvertClipToRelu: false` in mixed configs.

3. **Residual connections create dual-domain branching points.**
   In ResNet-style blocks, a Relu output fans out to both a Conv (needs mx6
   quantization) and an Add (needs int8 quantization). With
   `EnableDualQuantNodePairs=True`, Quark inserts a BFP node on the shared Relu
   output, forcing the Add's skip path through an unnecessary mx6→int8 roundtrip.
   This adds quantization noise on the residual path. Evaluate whether
   `EnableDualQuantNodePairs` is beneficial for your specific topology — for
   models with frequent residual connections, setting it to `false` and using
   explicit `specific_layer_config` per-layer assignment is often more accurate.

---

## Extending the Detection Logic

### Adding New Patterns

To detect another fused activation after a Conv, add a pattern module to the
`mx6_spec/` package (see `mx6_spec/silu.py`) and add its `SPEC` to
`ALL_PATTERNS` in `mx6_spec/__init__.py`. Do not add the activation to
`--mx6-spec-types`: propagation would promote it after any MX6 node, not only
after a Conv.

### Adjusting the Threshold

- **threshold=1.0**: Only promote spec-type nodes where ALL predecessors are MX6
  (most conservative — fewest nodes in MX6)
- **threshold=0.5**: Promote when at least half of predecessors are MX6
  (default — balanced)
- **threshold=0.0**: Promote every spec-type node that has a predecessor, even
  one with no MX6 predecessor, since any fraction is at least 0

For models with many residual connections, a higher threshold (0.7–1.0) avoids
pulling too many nodes into MX6 where they would create type mismatches on
skip connections.

---

## Error Handling

### Quark Version Too Old

```
RuntimeError: amd-quark >= 0.13 required, found 0.12.post1. Earlier releases are not supported. Upgrade with:
  pip install --upgrade 'amd-quark==0.13'
```

**Fix**: `pip install --upgrade amd-quark==0.13`

### Unnamed Nodes

If the model has unnamed ONNX nodes, the script warns:
```
WARNING: 5 detected MX6 nodes have no name and cannot be added to specific_layer_config
```

The config refers to nodes by name, so an unnamed node always takes the
global config of the mode, whatever the detection decided:
- In `mx6-vint8`, MX6 is assigned by name. An unnamed node that was detected
  as MX6, Conv included, ends up in VINT8.
- In `mx6`, the global config is MX6 and the undetected nodes are excluded by
  name. An unnamed node that was not detected cannot be excluded, so it ends
  up in MX6.

The detection summary still counts the unnamed nodes as detected, so the
summary and the config disagree for them.

**Fix**: Name your ONNX nodes before running the pipeline:
```python
import onnx
model = onnx.load("model.onnx")
for i, node in enumerate(model.graph.node):
    if not node.name:
        node.name = f"{node.op_type}_{i}"
onnx.save(model, "model_named.onnx")
```

### Spec Check Failures

See the violation table in step 3-S3 above. Most spec check failures indicate
that the config generation missed some boundary nodes. Iteratively add
op types to `--mx6-spec-types` or lower `--threshold` until the spec check
passes. For an activation after a Conv, add an `mx6_spec/` pattern instead.

---

## Complete Example

### Contrib path, YOLO-like detector (Quark 0.14, the default route)

```bash
MODEL="yolo.onnx"
OUTPUT="yolo_mx6.onnx"
DEVICE="ve2-xc2ve3858"

# 3-C1: Can Deep Quantization run on this data?
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" --device "$DEVICE" \
    --main-quantization-type MX6 \
    --mixed-quantization-type FP32 --mixed-selection AFTER_LAST_CONV \
    --calibration-data calibration/ --nb-images 64 \
    --check-deep-quantization

# 3-C1: Which nodes does the FP32 tail selection take?
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" --device "$DEVICE" \
    --main-quantization-type MX6 \
    --mixed-quantization-type FP32 --mixed-selection AFTER_LAST_CONV \
    --list-selection

# 3-C1: Quantize: MX6 on the Convs, the nodes after the last Convs in FP32,
# then Deep Quantization (the user agreed to 64 images and 2 epochs).
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --device "$DEVICE" \
    --main-quantization-type MX6 \
    --mixed-quantization-type FP32 --mixed-selection AFTER_LAST_CONV \
    --calibration-data calibration/ \
    --deep-quantization --nb-images 64 --nb-epochs 2 \
    --deep-quantization-loss-target-op-types conv \
    --deep-quantization-layer-loss-factor 1
# Writes yolo_mx6.onnx (after Deep Quantization) and yolo_mx6_quark.onnx (before it).

# 3-C2: MX6 only: fix the BFP QDQ nodes to the MX6 kernel rules, so FlexML
# matches the C16 and MX6 kernels and the CPU reference sees the dtype of every
# edge on the board. Patches yolo_mx6.onnx in place, prints every change, and
# exits with 1 when the output model still fails check_mx6_spec.py.
python scripts/fix_mx6_spec.py "$OUTPUT" "$OUTPUT"

# 3-C3: Score the final model against the FP32 model on 100 images that are not
# in calibration/ (the user agreed to a 1% mAP drop).
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --evaluate-only \
    --calibration-data evaluation/ \
    --accuracy-metric map --max-accuracy-drop 0.01

# 3-C4: skipped in the mx6 mode, because the FP32 nodes cause false positives.
```

### Contrib path, `mx6-vint8` on a model with a Gemm (Quark 0.14)

```bash
MODEL="resnet50.onnx"
OUTPUT="resnet50_mx6_vint8.onnx"

# 3-C1: The check reports that MX6_VINT8 quantizes the Gemm to INT8, which
# Deep Quantization cannot train. The user chooses between MX6_BF16 with Deep
# Quantization and MX6_VINT8 without it; here they keep VINT8.
python scripts/quantize_mx6_quark_contrib.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --device ve2-xc2ve3858 \
    --main-quantization-type MX6_VINT8 \
    --calibration-data calibration/

# 3-C2: skipped, it applies to MX6 only.

# 3-C3: Score the model against the FP32 model on 100 images that are not in
# calibration/ (the user agreed to a 1% top-1 drop).
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --output "$OUTPUT" \
    --evaluate-only \
    --calibration-data evaluation/ \
    --accuracy-metric top1 --max-accuracy-drop 0.01

# 3-C4: Spec check on the final model
python scripts/explicit_quant_spec_check.py "$OUTPUT"
```

### Standard path (Quark 0.13, after the user refused the 0.14 install)

```bash
# Full MX6 quantization pipeline for a ResNet model on VE2 (mx6-vint8 mode)
MODEL="resnet50.onnx"
CONFIG="resnet50_quark_config.json"
OUTPUT="resnet50_explicit_quant.onnx"

# Step 1: Generate config (mx6-vint8)
python scripts/gen_quark_config_mx6.py \
    --input "$MODEL" \
    --quant-mode mx6-vint8 \
    --config "$CONFIG" \
    --mx6-mandatory Conv \
    --mx6-aggregation-types Concat \
    --threshold 0.5

# Step 2: Quantize
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --config "$CONFIG" \
    --output "$OUTPUT"

# Step 3: Validate (required for mx6-vint8)
python scripts/explicit_quant_spec_check.py "$OUTPUT"

# If passed, return control to the orchestrator for compilation on ve2.
```

**Pure MX6 example (no spec check needed):**
```bash
MODEL="resnet50.onnx"
CONFIG="resnet50_mx6_config.json"
OUTPUT="resnet50_mx6_quant.onnx"

# Step 1: Generate config (pure mx6)
# NOTE: --mx6-mandatory Conv excludes Gemm by default. For classification
# models this is important (BFP on Gemm output collapses logits to ~61
# unique values, destroying argmax accuracy). For regression models, adding
# Gemm to --mx6-mandatory may be acceptable if accuracy tolerances permit.
python scripts/gen_quark_config_mx6.py \
    --input "$MODEL" \
    --quant-mode mx6 \
    --config "$CONFIG" \
    --mx6-mandatory Conv \
    --mx6-aggregation-types Concat \
    --threshold 0.5

# Step 2: Quantize
python scripts/mixed_precision_quantize.py \
    --input "$MODEL" \
    --config "$CONFIG" \
    --output "$OUTPUT"

# Step 3: skipped in the mx6 mode, because the FP32 nodes cause false positives.
```

---

## Integration with Mixed-Precision Workflow

This skill implements one of the mixed-precision strategies:

1. Start from a non-quantized (FP32) model.
2. Apply MX6 quantization to the supported Convs (this skill).
3. The other nodes stay FP32 (`mx6`, the default), or go to VINT8
   (`mx6-vint8`) or BF16 (`mx6-bf16`, Quark 0.14). On Quark 0.14, Deep
   Quantization then retrains the weights when it can run.
4. Return control to the core orchestrator for compiler flag determination
   and compilation/execution on VE2.

MX6 preserves higher accuracy for spatially-structured conv feature maps
compared to full INT8, while still enabling hardware acceleration on VE2.
