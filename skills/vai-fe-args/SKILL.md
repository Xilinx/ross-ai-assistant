---
name: vai-fe-args
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: "Determine the correct fe_args and vaiml_config flags for a mixed-precision\
  \ ONNX model based on its quantization pattern. Analyzes model structure to identify\
  \ island topology, quantization types, and required compiler features. Targets single\
  \ NPU partition (embedded AMD Versal\u2122 AI Edge Series Gen 2 scenario). Use when\
  \ selecting frontend flags for a mixed-precision ONNX model."
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# FE Args Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed workers: `vai-mixed-precision-worker`, or a compiler-options entry
skill (for example `vai-compiler-options`), each its own entry point.

## Description

Determines the correct `fe_args` frontend flags and `vaiml_config` settings for a
mixed-precision ONNX model. Analyzes the model's quantization topology to select
appropriate compiler flags for single-NPU-partition compilation.

`fe_args` and `fe_experiment` are aliases, as are `group_args` and
`experiments`; compiler logs may use either spelling.
Prefer `fe_args` and `group_args` in new configs.

## Parse Arguments

This skill expects arguments in this form:

```
--model <onnx_model> [--analyze] --device <device-id> [--output-config <vitisai_config.json>]
```

- `--model <path>`: **(MANDATORY)** Path to the quantized ONNX model
- `--analyze`: **(OPTIONAL)** Print detailed analysis without generating config
- `--device <device-id>`: **(MANDATORY when a config is generated; no default)**
  The exact target device. See [Target Device](#target-device).
- `--output-config <path>`: **(OPTIONAL)** Path to write generated vitisai_config.json

## Target Device

The device string is supplied by the caller and is **authoritative**. This skill
copies it **verbatim** into `vaiml_config.device` and never defaults,
substitutes, or switches it.

### Accepted forms

| Form | Example | What lands in `vaiml_config.device` |
|------|---------|-------------------------------------|
| **Full VAIML device ID** — preferred | `ve2-xc2ve3858` | `ve2-xc2ve3858` (verbatim) |
| **Family token** — backward compatibility | `ve2`, `stx` | `ve2` / `stx` (verbatim) |
| **Shorthand** | `t50` | the full ID it resolves to (`ve2-xc2ve3858`) |

VAI 6.4 full IDs: `ve2-xc2ve3858` (`t50`), `ve2-xc2ve3804` (`t48`),
`ve2-xc2ve3558` (`t20`), `ve2-xc2ve3504` (`t18`), `ve2-xc2ve3358` (`t10`),
`ve2-xc2ve3304` (`t08`). Shorthands are accepted but not advertised — resolve
them to the full ID and use that downstream. The list is not a whitelist: any
other ID the installed Vitis AI EP accepts (including `stx` parts) is passed
through unchanged.

### No default

There is **no fallback device** — in particular, never assume `ve2`, `stx`, or
any specific part. If `--device` is missing and a config must be generated:

- **Interactive**: ask the caller for the VAIML device ID (e.g.
  `ve2-xc2ve3858`).
- **Headless**: fail with
  `ERROR: --device is required. Pass the VAIML device ID (e.g. ve2-xc2ve3858). There is no default device.`

`--analyze` alone does not need a device: island classification is a property of
the model. Only the flag rows that depend on the family (BF16 vs FP16) do.

### Deriving the family

Flag selection depends on the device **family**, read off the device string —
never by rewriting it:

| Device string | Family | Float conversion flag |
|---------------|--------|-----------------------|
| `stx`, `stx-*` | STX (Strix) | `enable_f32_to_bf16_conversion` (BF16 only) |
| `ve2`, `ve2-*` | VE2 (AMD Versal™ AI Edge Series Gen 2) | `enable_f32_to_bf16_conversion` set to true, or `enable_f32_to_f16_conversion` set to true for FP16 with `enable_f32_to_bf16_conversion` set to false |

`ve2-xc2ve3858` enables the FP16 path exactly as bare `ve2` does, while the
generated config still carries the full part.

### Never switch the device

Never override `stx` to `ve2` (or the reverse) and never swap one `ve2-*` part
for another. If the model's topology needs a format the caller's device does not
support (FP16 or block-float on STX), **report it as not applicable** and let
the caller decide — do not edit the device to make the flags fit.

## Model Classification

Analyze the model and classify into one of these categories:

### Category 1: Pure VINT8

**Pattern**: Entire graph is wrapped in QuantizeLinear/DequantizeLinear (QDQ)
```
input(int8) → DQ → op → Q → DQ → op → Q → output(int8)
```

**Required flags**:
```json
{
  "enable_f32_to_bf16_conversion": false
}
```

No special flags needed. The compiler handles pure QDQ models natively.

### Category 2: Two-Island Models (BF16/FP16 + VINT8)

**Pattern**: One floating-point region and one quantized region.

Sub-patterns:
- **Float head → VINT8 core**: `input(fp) → [fp ops] → Q → DQ → [int8 ops] → output`
- **VINT8 core → Float tail**: `input(int8) → [int8 ops] → Q → DQ → [fp ops] → output`
- **Float head + tail, VINT8 middle**: `input(fp) → [fp] → Q/DQ → [int8] → Q/DQ → [fp] → output`
- **VINT8 head + tail, Float middle**: `input(int8) → [int8] → Q/DQ → [fp] → Q/DQ → [int8] → output`

**Required flags**:
```json
{
  "enable_f32_to_bf16_conversion": true
}
```

For the **ve2** family (FP16 instead of BF16):
```json
{
  "enable_f32_to_f16_conversion": true,
  "device": "ve2-xc2ve3858"
}
```
(`device` shown for a concrete part — always emit the caller's exact string.)

### Category 3: Multi-Island Models

Same level of support as with Category 2: Two-Island Models.

**Pattern**: Multiple alternating quantized and floating-point regions.
```
[int8] → [fp] → [int8] → [fp] → [int8] → ...
```

**Required flags**:
```json
{
  "enable_f32_to_bf16_conversion": true,
}
```

### Category 4: Pure BF16/FP16 (Non-Quantized, Force-Converted)

**Pattern**: Entire model is floating-point, to be force-converted to bf16/fp16.

**Required flags**:
```json
{
  "enable_f32_to_bf16_conversion": true,
}
```

For FP16 (ve2 family only):
```json
{
  "enable_f32_to_bf16_conversion": false,
  "enable_f32_to_f16_conversion": true,
  "device": "ve2-xc2ve3858"
}
```
(`device` shown for a concrete part — always emit the caller's exact string.)

## Analysis Algorithm

```mermaid
flowchart TD
    A([Start: ONNX model]) --> B{"Any com.amd.quark<br/>quantization op?<br/>(domain com.amd.quark,<br/>op type contains 'Quantize')"}
    B -- yes --> S["SPECIALIZED<br/>Delegate to vai-mx6-quant /<br/>vai-mha-quant-pattern or a plugin skill<br/>under skills/experimental-methods/.<br/>If none applies, report that the core<br/>pipeline cannot flag this model."]
    B -- no --> C{"Any QuantizeLinear or<br/>DequantizeLinear node?"}
    C -- no --> F["PURE_FLOAT<br/>(Category 4)"]
    C -- yes --> D{"Any naked floating-point<br/>compute op?"}
    D -- no --> V["PURE_VINT8<br/>(Category 1)"]
    D -- yes --> E{"Number of precision<br/>islands <= 3?"}
    E -- yes --> T["TWO_ISLAND<br/>(Category 2)"]
    E -- no --> M["MULTI_ISLAND<br/>(Category 3)"]
```

Definitions used by the flowchart. They are applied by reading the graph, not
by a shipped script (the island code in `mixed_precision_metrics.py` works on
compile logs and MLIR, not on ONNX graphs):

- **Naked floating-point compute op**: a compute op (for example `Conv`,
  `MatMul`, `Gemm`, `Add`, `Softmax`, `LayerNormalization`) whose float input
  or output is not bracketed by `QuantizeLinear`/`DequantizeLinear`. Pure
  data-movement ops (`Reshape`, `Transpose`, `Split`, `Concat`) and constants do
  not count.
- **Precision island**: a maximal contiguous region of the graph whose compute
  ops share one precision class (quantized/VINT8 or floating point). Count the
  regions along the graph; a model that alternates quantized and float regions
  has one island per region.

## Generated vitisai_config.json Template

```json
{
  "passes": [
    {
      "name": "vaiml_partition",
      "plugin": "vaip-pass_vaiml_partition",
      "vaiml_config": {
        "keep_outputs": true,
        "optimize_level": 2,
        "enable_f32_to_bf16_conversion": <DETERMINED>,
        "logging_level": "info",
        "fe_args": "<DETERMINED>",
        "device": "<the caller's exact --device string, e.g., ve2-xc2ve3858>"
      }
    }
  ],
  "target": "VAIML",
  "targets": [
    { "name": "VAIML", "pass": ["vaiml_partition"] }
  ]
}
```

## Single NPU Partition (Embedded Scenario)

For the VE2 architecture targeting a single NPU partition:
- All operations must be mapped to NPU (no CPU fallback)
- The entire model must be quantized in some way (no fp32 operations)
- This means every operation is either:
  - Standard QDQ (vint8)
  - Force-converted from fp32 to bf16/fp16
  - Quantized by a specialized method handled by an optional plugin skill
    (e.g. block floating-point or extended per-layer precision)

If `CpuBecause` messages appear in compilation logs, it indicates operations
that could not be mapped to NPU. Common causes:
- Missing force-conversion flag for naked fp32 ops
- YAML constraint failures (dtype mismatch in kernels)
- Unsupported operations

## Flag Interaction Matrix

| Model Type | f32_to_bf16 | f32_to_f16 |
|------------|:-----------:|:----------:|
| Pure VINT8 | - | - |
| 2-island (bf16) | ✓ | - |
| 2-island (fp16) | - | ✓ |
| Multi-island (bf16) | ✓ | - |
| Multi-island (fp16) | - | ✓ |
| Pure BF16 | ✓ | - |
| Pure FP16 | - | ✓ |

> Models quantized by a specialized method are flagged by the corresponding
> sub-skill, which supplies its own flag rows: `vai-mx6-quant` and
> `vai-mha-quant-pattern` for block floating-point. The
> core skill does not determine flags for those formats.

---

## Edge Quantization in Runtime (RT)

Edge quantization allows the runtime (FLEXMLRT/VART) to handle data type
conversions at model boundaries — inputs and outputs — rather than having the
NPU kernel graph perform them. This is relevant for mixed-precision models
where the model's input/output types differ from the NPU compute types.

### What Edge Quantization Does

When enabled, edge quantization **preserves** standalone Quantize (at input)
or Dequantize (at output) operations in the compiled graph metadata
(`flexmlrt-hsi.json`) rather than converting them into NPU kernels. The
runtime then handles these conversions as host-side data transformations.

Concretely:
- **Input edge quantization**: A standalone `QuantizeLinear` at the model input
  (arg → Q → NPU ops) is annotated for runtime processing. The runtime
  performs the float→int8 conversion on the host before feeding data to NPU.
- **Output edge dequantization**: A standalone `DequantizeLinear` at the model
  output (NPU ops → DQ → return) is annotated for runtime processing. The
  runtime performs the int8→float conversion on the host after NPU computation.

### FE Flags for Edge Quantization

| Flag | Description | Default |
|------|-------------|---------|
| `edge-dtype-conversion=cpu` | Enable both input quantization and output dequantization in RT | `npu` |
| `input-quantization-in-rt=1` | Enable only input-side quantization in RT | `false` |
| `output-dequantization-in-rt=1` | Enable only output-side dequantization in RT | `false` |

**Relationship**: `edge-dtype-conversion=cpu` supersedes `edge-quantization-in-rt=1`,
which is the **union** of `input-quantization-in-rt=1` and `output-dequantization-in-rt=1`. Setting the umbrella flag is equivalent to setting both individual flags.

### How Edge Quantization Interacts with FPConversionPass

The FPConversionPass QDQ detection algorithm uses these flags to decide
whether standalone Q/DQ operations at function boundaries should be preserved
or converted:

1. **With `input-quantization-in-rt=1` or `edge-dtype-conversion=cpu` or `auto`**:
   Standalone Quantize ops that consume a block argument (function input)
   directly AND are not part of a fake QDQ pair are added to the
   `keepTypeSet`. Their types are preserved so the runtime can handle the
   conversion. The scale factor from the QuantizeLinear is propagated to the
   `rt_transformations` annotation in the HSI JSON.

2. **With `output-dequantization-in-rt=1` or `edge-dtype-conversion=cpu`**:
   Standalone Dequantize ops that feed a function return AND are not part of
   a fake QDQ pair are added to the `keepTypeSet`. Their types are preserved
   so the runtime can handle the output conversion. The scale factor from the
   DequantizeLinear is propagated to the output `rt_transformations`.

3. **Without these flags**: Edge Q/DQ operations are treated like any other
   operation — they may be force-converted to the target type (bf16/fp16) and
   implemented as NPU DequantizeLinear/QuantizeLinear kernels.

### Interaction with MoveCastDown Pass

The `MoveCastDown` pass attempts to move `tosa.cast` operations closer to
function boundaries (block arguments or return ops), past layout
transformation ops (reshape, transpose). This matters for edge quantization
because:

- When `fp-conversion-keep-function-signature=1` is active, casts are inserted
  at function edges to convert between the original signature type and the
  internal NPU type.
- MoveCastDown moves these casts past reshape/transpose chains so they sit
  directly at the boundary, making them candidates for RT handling.
- If edge quantization in RT is ALSO enabled, the combined effect is that the
  runtime handles both the type cast AND the quantization at the boundary,
  reducing NPU kernel count.

### When to Enable Edge Quantization in RT

| Scenario | Recommendation | Rationale |
|----------|---------------|-----------|
| Model inputs are float, NPU works in int8 | `input-quantization-in-rt=1` | Runtime quantizes inputs on host — avoids an NPU Q kernel |
| Model outputs are float, NPU produces int8 | `output-dequantization-in-rt=1` | Runtime dequantizes outputs on host — avoids an NPU DQ kernel |
| Both of the above | `edge-dtype-conversion=cpu` | Enables both directions |
| Pure int8-in/int8-out model | Not needed | No float↔int8 conversion at edges |
| Full BF16 model | Not needed | No quantization at all |
| Models with floating-point boundaries | Evaluate case-by-case | If the outermost boundary op feeds directly into return, edge quant may help |

### Tradeoffs

| Aspect | Edge Quant Enabled | Edge Quant Disabled |
|--------|-------------------|---------------------|
| **NPU kernel count** | Fewer (Q/DQ handled by RT) | More (Q/DQ are NPU kernels) |
| **Host CPU work** | More (float↔int8 on host) | Less (NPU handles everything) |
| **Latency** | May increase if host is bottleneck | May increase if NPU is kernel-count limited |
| **Data movement** | Int8 crosses PCIe/AXI (smaller) | Float crosses PCIe/AXI (larger) |
| **Accuracy** | Identical (same math, different executor) | Identical |
| **Compilation** | Scale factors in `flexmlrt-hsi.json` | Scale factors baked into NPU graph |

**General guidance**:
- For **embedded** (single NPU partition, VE2): edge quantization in RT
  is beneficial when the model has float inputs but an int8 core. The runtime
  handles the quantization efficiently on the host NPU interface.
- For **performance-sensitive** deployments: measure both configurations.
  Edge quant reduces NPU kernel pressure but adds host-side work.
- For **VAIP** flow: edge quantization flags may be needed to produce
  correct `flexmlrt-hsi.json` annotations that the runtime stack expects.

### Estimating Impact

To estimate whether edge quantization helps:

1. **Compile without edge quant** and note the partition report's kernel count
2. **Compile with edge quant** (`edge-dtype-conversion=cpu`) and compare
3. If kernel count decreases AND no new CpuBecause messages appear, the edge
   quant configuration is viable
4. For performance measurement, run both configurations on the board and
   compare latency

### Example Configuration with Edge Quantization

```json
{
  "enable_f32_to_bf16_conversion": true,
  "fe_args": "edge-dtype-conversion=cpu"
}
```
