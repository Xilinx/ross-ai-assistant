---
name: vai-quark-op-registration
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: "Patch an ONNX model for VAIP (Vitis AI Execution Provider) compatibility.\
  \ Runs automatically \u2014 the orchestrator stages it on every model that carries\
  \ com.amd.quark or com.microsoft custom ops, with no separate user request. When\
  \ requested, retags com.microsoft Q/DQ ops to the default ONNX domain for shape\
  \ inference. Adds shape and data_type attributes to custom ops (ExtendedQuantizeLinear,\
  \ ExtendedDequantizeLinear, BFP QDQ) for which VAIP cannot perform shape inference.\
  \ Also fixes zero-point dtype issues (bf16/fp16 not representable in onnxtxt format),\
  \ which the VAIML frontend requires as well. The patched model is the single artifact\
  \ used by every downstream step: compile, partition analysis and board execution."
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# VAIP Model Patching Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Description

Patches ONNX models for compatibility with the VAIP (Vitis AI Execution Provider)
runtime. VAIP requires additional metadata on custom ops because its XIR layer
cannot perform shape inference on unknown operator domains. The zero-point dtype
fix is additionally required by the **VAIML frontend itself** (see
[What each step is needed for](#what-each-step-is-needed-for)), so this patch is
not a VAIP-only concern.

## When this skill runs (automatic — do not wait to be asked)

This patch is **always staged by the orchestrator**. Whenever a model carries
`com.amd.quark` custom ops (Extended QDQ, Quark BFP QDQ / MX) or `com.microsoft`
Q/DQ ops, the orchestrator runs this skill immediately after quantization and
**before any compile, probe, partition analysis or board run**.
The patched model is the artifact every downstream step consumes.

The patch is **safe to run unconditionally**: on a plain QDQ VINT8/BF16 or
VINT8/FP16 model, it finds no custom ops and just writes a copy, so there is
no branch to decide and no reason to skip it. Run it on every quantized model.

## Parse Arguments

This skill expects arguments in this form:

```
--input <path.onnx> --output <patched.onnx> [--no-fix-zp] [--no-shapes] [--fp-type bfloat16|float16] [--no-retag-ms]
```

Using `vaip_quark_op_registration.py` script:

- `--input <path>` (`-i`): **(MANDATORY)** Path to the ONNX model to patch
- `--output <path>` (`-o`): **(MANDATORY)** Path for the patched output model
- `--no-fix-zp`: **(OPTIONAL)** Skip zero-point dtype fixing for bf16/fp16 (fixing is enabled by default)
- `--no-shapes`: **(OPTIONAL)** Skip adding shape/data_type attributes to custom ops (adding is enabled by default)
- `--fp-type <bfloat16|float16>`: **(OPTIONAL, default: bfloat16)** Target floating-point type for the fixed zero-points
- `--no-retag-ms`: **(OPTIONAL)** Skip retagging com.microsoft Q/DQ ops to default ONNX domain (retagging is enabled by default)

## Problem Statement

VAIP's XIR (Xilinx Intermediate Representation) layer requires shape information
for ALL tensors in the graph. Standard ONNX ops have shape inference rules, but
custom ops from `com.amd.quark` domain do not. Without explicit shape attributes:
- VAIP fails during the DPU subgraph partitioning
- XIR cannot construct the graph representation

Additionally, some models contain `com.microsoft` domain
QuantizeLinear/DequantizeLinear nodes. ONNX shape inference does not process
custom domains, so these nodes create shape-inference gaps — downstream
`com.amd.quark` BFP nodes inherit empty shapes and crash VAIP's XIR layer with
`Attribute does not exist`. These `com.microsoft` Q/DQ ops use the standard
`(x, scale, zero_point)` signature and are safe to retag to the default ONNX
domain (opset ≥ 13).

Finally, the ONNX text format parser cannot represent `bfloat16` or
`float16` tensor literals directly. Models created from `.onnxtxt` files will
have zero-point tensors incorrectly typed as `float32` when they should be
`bfloat16` or `float16`.

## Patching Requirements

### Requirement 0: Retag com.microsoft Q/DQ to Default Domain

Some models contain `com.microsoft` domain `QuantizeLinear` and
`DequantizeLinear` nodes. Because ONNX shape inference ignores custom domains,
these nodes produce outputs with no shape, breaking downstream shape propagation.

The fix: retag them to the default ONNX domain (`""`), which makes them
shape-inferable. This is safe because:
- They use the standard `(x, scale, zero_point) → y` signature
- The default opset import (≥ 13) supports QuantizeLinear/DequantizeLinear

**Guardrails**:
- Only `QuantizeLinear` and `DequantizeLinear` ops are retagged — no other
  `com.microsoft` ops are touched
- Each candidate is validated to have 2 or 3 inputs (standard Q/DQ arity);
  nodes with unexpected arity are skipped with a warning
- The default opset version must be ≥ 13; if not, retagging is skipped with a
  warning
- After retagging, the `com.microsoft` opset import is removed if no nodes
  remain in that domain

### Requirement A: Add `shape` and `data_type` Attributes

For each custom op node in the `com.amd.quark` domain:
- `ExtendedQuantizeLinear`
- `ExtendedDequantizeLinear`
- BFP QuantizeLinear / DequantizeLinear

Add two attributes:
1. `shape`: The output tensor shape (list of ints)
2. `data_type`: The output tensor data type as string (e.g., "bfloat16", "float32", "int8")

**Shape propagation rule**: These are pointwise ops, so output shape = first input shape.

**Scalar (empty) shapes**: A custom op on a scalar tensor has an empty shape
(`[]`). `onnx.helper.make_attribute("shape", [])` cannot infer an attribute type
from an empty list and raises `ValueError: Could not infer attribute type from
empty iterator` on newer ONNX releases, while the `attr_type=` keyword that
works around it does not exist on older releases (e.g. ONNX 1.14). The script
therefore builds the `shape` attribute as an `INTS` `AttributeProto` directly
(`make_ints_attribute`), which works on every ONNX version. If the first input
has no known shape at all, the script prints a warning and still writes an
empty `shape` attribute.

**Data type rules**:
- `ExtendedDequantizeLinear`: output dtype = dtype of the scale tensor (input[1])
- `ExtendedQuantizeLinear`: output dtype = dtype of the zero_point tensor (input[2])
- BFP DequantizeLinear: output dtype = float32 (dequantized)
- BFP QuantizeLinear: output dtype matches the BFP format

### Requirement B: Fix Zero-Point Dtype

For `com.amd.quark` ops with bfloat16 zero-points:
1. Find zero-point initializers (3rd input of EQ/EDQ)
2. If they are typed as `float32` (because onnxtxt cannot express bf16):
   - Convert the float32 value to its bfloat16 bit representation
   - Change the initializer data_type to `BFLOAT16` (16)
   - Store the value as int32_data (16-bit pattern in lower bits)

**Conversion formula**:
```python
import struct
# float32 → bfloat16: truncate lower 16 bits of IEEE 754
float_bits = struct.unpack('<I', struct.pack('<f', value))[0]
bf16_bits = float_bits >> 16  # upper 16 bits
```

For float16 zero-points (on ve2):
```python
import numpy as np
fp16_bits = int(np.float16(value).view(np.uint16))
```

## Algorithm

```python
def patch_model_for_vaip(model_path, output_path, fix_zp=True, add_shapes=True, retag_ms=True):
    """Patch model for VAIP compatibility."""
    model = onnx.load(model_path)
    quark_domain = "com.amd.quark"
    ms_domain = "com.microsoft"

    # Check if model has custom ops that need patching
    has_quark = any(opset.domain == quark_domain for opset in model.opset_import)
    has_ms = any(opset.domain == ms_domain for opset in model.opset_import)
    if not has_quark and not has_ms:
        print("No custom ops found - no patching needed")
        return model_path

    # Step 0: Retag com.microsoft Q/DQ to default domain (BEFORE shape inference)
    if retag_ms and has_ms:
        retag_ms_qdq_to_onnx(model)  # only QuantizeLinear / DequantizeLinear

    # Step 1: Fix zero-point dtypes (must happen before shape inference)
    if fix_zp and has_quark:
        cast_quark_zp_to_bfloat16(model)

    # Step 2: Run initial ONNX shape inference (handles standard ops)
    try:
        model = onnx.shape_inference.infer_shapes(model, data_prop=True)
    except Exception:
        pass  # May fail on custom ops, that's expected

    # Step 3: Iteratively propagate shapes through custom ops
    for _ in range(10):  # iterate until stable
        tensor_info = collect_tensor_info(model)
        if not propagate_quark_shapes(model, tensor_info):
            break
        inject_quark_value_info(model, tensor_info)
        try:
            model = onnx.shape_inference.infer_shapes(model, data_prop=True)
        except Exception:
            pass

    # Step 4: Add shape/data_type attributes to custom ops
    if add_shapes:
        tensor_info = collect_tensor_info(model)
        for node in model.graph.node:
            if node.domain != quark_domain:
                continue

            # Determine output shape (= first input shape)
            first_input = node.input[0] if node.input else ""
            out_shape = tensor_info[first_input][0] if first_input in tensor_info else []

            # Determine output dtype
            if "Dequantize" in node.op_type:
                scale_name = node.input[1] if len(node.input) > 1 else ""
                out_dtype = tensor_info.get(scale_name, ([], 1))[1]
            else:  # Quantize
                zp_name = node.input[2] if len(node.input) > 2 else ""
                out_dtype = tensor_info.get(zp_name, ([], 1))[1]

            # Add attributes
            node.attribute.append(make_ints_attribute("shape", out_shape))
            node.attribute.append(
                onnx.helper.make_attribute("data_type", onnx_elem_type_to_str(out_dtype))
            )

    # Step 5: Save patched model
    onnx.save(model, output_path)
    return output_path
```

## Custom Op Registration for VAIP

When running through ONNXRuntime with VAIP, custom ops must be registered
BEFORE creating the session. This is done via the custom op libraries:

### Extended Q/DQ Custom Ops (for VAIP)

Defines the ExtendedQuantizeLinear (`com.amd.quark.ExtendedQuantizeLinear`) and ExtendedDequantizeLinear (`com.amd.quark.ExtendedDequantizeLinear`) custom ops
for VAIP's use.

The implementations are identity/passthrough — VAIP needs them only for
session creation and graph partitioning; actual execution happens on the NPU.

These requires three files for either custom op:
- `dummy_op.cpp`: a dummy C++ implementation
- `dummy_op.py`: a dummy tiler in python
- `dummy_op.yaml`: the custom op configuration

Both ExtendedDequantizeLinear and ExtendedQuantizeLinear have the same input signature
(3 inputs) and output signature (1 output), so they can share the same dummy
implementation.

#### dummy_op.cpp
```cpp
// Empty CPP file, the op is not used
```

#### dummy_op.py
```python
# Empty Python file, the op is not used
```

#### dummy_op.yaml
```yaml
# This is a dummy op, it is not used since VAIML knows about it already

---
tiling: "dummy_op.py"
kernel: "dummy_op.cpp"
signature:
  name: dummy_op
  inputs:
    - async: false
    - async: false
    - async: false
  outputs:
    - async: false
```

### MX6/BFP Custom Ops (for VAIP)

Defines the BFP QDQ (`com.amd.quark.BFPQuantizeDequantize`) custom op for VAIP's use.

These requires three files:
- `dummy_op.cpp`: a dummy C++ implementation
- `dummy_op.py`: a dummy tiler in python
- `dummy_op.yaml`: the custom op configuration

#### dummy_op.cpp
```cpp
// Empty CPP file, the op is not used
```

#### dummy_op.py
```python
# Empty Python file, the op is not used
```

#### dummy_op.yaml
```yaml
# This is a dummy op, it is not used since VAIML knows about it already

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

### Registration Code

```python
from onnxruntime_custom_ops import (
    register_dynamic_custom_ops_to_onnxruntime,
    vaiml_custom_op_schema,
)

def register_quark_ops(model):
    """Register quark custom ops with ORT before session creation."""
    quark_domain = "com.amd.quark"
    seen = set()
    ops = []
    for node in model.graph.node:
        if node.domain == quark_domain:
            key = (node.domain, node.op_type, len(node.input))
            if key not in seen:
                seen.add(key)
                ops.append(vaiml_custom_op_schema(
                    domain=node.domain,
                    name=node.op_type,
                    nb_inputs=len(node.input),
                    nb_outputs=len(node.output),
                ))
    if ops:
        register_dynamic_custom_ops_to_onnxruntime(ops)
```

## What each step is needed for

Measured on an Extended-QDQ model through both paths (VAIML = `flexml`
`get_capability_v4`; VAIP = ONNXRuntime + `VitisAIExecutionProvider`):

| Patch step | VAIML (direct `flexml`) | VAIP (VitisAI EP) |
|---|---|---|
| Zero-point fp32 → bf16/fp16 cast | **Required** | **Required** |
| `shape` / `data_type` attributes | Tolerated and ignored | **Required** |
| `com.microsoft` Q/DQ retag | Tolerated | **Required** |
| Custom op registration (session) | Not needed | Must register before session |

Without the zero-point cast the VAIML frontend aborts before partitioning:

```
ERROR: [VAIML-COMPILE 1000] 'onnx.AMDQuarkExtendedQuantizeLinearOp' op operand #2
  must be tensor of ... bfloat16 type values or none type, but got 'tensor<f32>'
ERROR: [VAIML-COMPILE 1006] Failed to convert ONNX to MLIR: lowerONNXToONNXMLIR
```

The VAIP-only additions do **not** perturb VAIML: the patched model and the
same model patched with `--no-shapes` produce an identical partition count and
AIE/CPU split. That is why one patched artifact serves both paths.

> **Patch once, up front.** Do not stage the patch "later, only for the board
> run", and do not keep a separate unpatched model for compiler experiments —
> the two artifacts drift and the unpatched one does not even reach the
> frontend. `vai-partition-analysis` and the fast `compile_probe.py` capability
> probe both take the **patched** model.

## onnxtxt_to_onnx Conversion

For models originally in `.onnxtxt` format that need BF16 zero-points:

```python
# The onnxtxt parser creates float32 tensors for zero-points.
# After parsing, convert them to bfloat16:

import onnx
from onnx import parser as onnx_parser

# Parse onnxtxt
with open("model.onnxtxt") as f:
    model = onnx_parser.parse_model(f.read())

# Fix zero-point dtypes
patch_model_for_vaip(model, "model_patched.onnx")
```
