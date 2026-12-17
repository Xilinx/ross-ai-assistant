<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Matching a subgraph with PDLL

This guide covers how to write the [PDLL](https://mlir.llvm.org/docs/PDLL/) pattern that replaces the matched subgraph with a custom op: matching subgraphs, choosing the point in the compilation at which the pattern runs and building the operands the kernel expects inside the pattern.

Worked examples: [Custom op tutorial index](tutorial/README.md).

## Table of contents

- [Writing PDLL Patterns](#writing-pdll-patterns)
  - [Single-op pattern](#single-op-pattern)
  - [Multi-node subgraph](#multi-node-subgraph)
  - [PDLL requirements](#pdll-requirements)
  - [Guidelines](#guidelines)
- [Choosing the matching point](#choosing-the-matching-point)
- [Packing operands in the pattern](#packing-operands-in-the-pattern)
  - [Kinds of transformations](#kinds-of-transformations)
  - [Example: LayerNorm packing](#example-layernorm-packing)
  - [Verify the packing](#verify-the-packing)

## Writing PDLL Patterns

The examples in this section use `createPythonCustomOp`. Equivalents exist for the MLIR and MLADF custom op flows, as well as overloads for multi-output custom ops.

### Single-op pattern

```
#include "shared/custom_ops.pdll"

Pattern match_<op_name> with benefit(0) {
    let root = op<onnx.<OpType>>(input: Value<inType: Type>) {<attr> = attr<"<value>">} -> (outType: Type);
    isTopLevel(root);
    replace root with createPythonCustomOp(root, (input), "mydomain.<op_name>", "<name>.yaml");
}
```
A single-op example is available in `tutorial/spacetodepth/custom_op_spacetodepth/custom_spacetodepth_match.pdll`.

### Multi-node subgraph

Chain the ops by binding each op's result as the next op's input `Value`. The op passed to `createPythonCustomOp` is the **root** (the last op, whose result replaces the subgraph output); the `inputs` list is the set of **external** values that feed the matched subgraph (the cut points of the extracted subgraph):
```
#include "shared/custom_ops.pdll"

Pattern match_<op_name> with benefit(0) {
    // first op consumes an external input
    let n0 = op<onnx.<OpTypeA>>(in0: Value<t0: Type>) -> (mid: Type);
    // root op consumes n0's result plus another external input
    let root = op<onnx.<OpTypeB>>(mid, in1: Value<t1: Type>) -> (outType: Type);
    isTopLevel(root);
    replace root with createPythonCustomOp(root, (in0, in1), "mydomain.<op_name>", "<name>.yaml");
}
```

### PDLL requirements

Valid patterns must satisfy these:
- **Call only `Constraint`s in the match section and only `Rewrite`s in the `rewrite` section.** The match section decides whether a subgraph should be replaced with a custom op, the rewrite section performs the replacement. Some functions exist in both forms, e.g. `getTensorTypeFromArray` and `getTensorTypeFromArrayConstraint`.
- **Give every op created in the rewrite an explicit result type**, e.g. with `getTensorTypeFromArray`:
  ```
  let r: Value = op<onnx.Reshape>(wts, createOnnxI64ConstantFromArrayAttr(split, root)) -> (getTensorTypeFromArray(split, dt));
  ```
- **Write floats, negative integers and type attributes as string literals**: these can't be expressed without string literals.
  ```
  attr<"1.2 : f32">
  attr<"-5 : i64">
  attr<"f32">
  ```
  A malformed literal fails with `invalid MLIR type data` or `invalid MLIR attribute data`.

### Guidelines

- **Constrain the match to the shapes and attributes the kernel implements.** An unconstrained pattern captures nodes the custom op may not be able to handle. Do this to avoid matching ops meant for the compiler to lower without custom ops. Fix operand types/shapes and attributes in the matching. When several values are possible, constrain generic types using helpers like `hasRank`, `isEqual` and `getElementFromTensorTypeShapeConstraint`:
  ```
  // bad: match a gemm with any shape & any attributes, including unsupported ones
  let root = op<onnx.Gemm>(a: Value<aType: Type>, wts: Value<wtsType: Type>) -> (outType: Type);

  // good: match a fixed type or limit to specific supported types
  let wtsType = getTensorTypeFromArrayConstraint([128 : i64, 64 : i64], type<"f32">);
  let root = op<onnx.Gemm>(a: Value<aType: Type>, wts: Value<wtsType>) -> (outType: Type);

  // good: a generic type with constrained rank and last dimension
  hasRank(aType, 2 : i64);
  let lastDim = getElementFromTensorTypeShapeConstraint(attr<"-1 : i32">, aType);
  isEqual(lastDim, 64 : i64);
  ```
- **Prefer native functions and literals to string literals** for types and attributes when possible:
  ```
  // good
  let tensorType = getTensorTypeFromArray([2 : i64, 2 : i64], type<"f32">);
  let shape = [3 : i64, 1 : i64, 1 : i64];
  let height = 192 : i64;
  // bad
  let tensorType = type<"tensor<2x2xf32>">;
  let shape = attr<"[3, 1, 1]">;
  let height = attr<"192 : i64">;
  ```
- **Prefer deriving values over hardcoding them** to simplify debugging, do not hardcode values which may be derived from inputs or other hardcodes. Use ops or the PDLL natives for derivations:
  ```
  // bad:
  let svCount = 24 : i64;
  let height = 16 : i64;
  let packedType = getTensorTypeFromArray([1 : i64, 24 : i64, 16 : i64], type<"bf16">);
  // good:
  let svCount = 24 : i64;
  let height = getElementFromTensorTypeShape(2 : i32, inputIfmType);
  let packedType = getTensorTypeFromArray([1 : i64, svCount, height], type<"bf16">);
  ```
- **Keep `benefit(0)`** unless you have overlapping patterns that need an ordering.

## Choosing the matching point

The pattern can match at one of two points in time:

- **`post_frontend_mlir` (default -- prefer this).** Matches the graph after the frontend has ingested the model, before optimizations are applied. It may already differ from the original model, e.g. through constant folding.
The file `<compilation_directory>/vaiml_partition_fe.flexml/model.onnx.mlir`, available after compilation (even unsuccessful), represents the model at that state. If you find all your subgraph in there, use `post_frontend_mlir`. If matching fails, check this file to see which ops, types and annotations should be matched.
- **`pre_onnx_mlir` (fallback).** Matches the literal, unmodified model after ONNX shape inference. Use this only when the ops you want to match cannot be found in the frontend MLIR, e.g. they were constant-folded or fused away by the transformations that run before that point, or when explicitly requested by the user. The file `<compilation_directory>/vaiml_partition_fe.flexml/input.onnx` (in ONNX/Protobuf format) is the one to use to figure out which operations to match.
  Patterns are run after ONNX-MLIR shape inference, so that the matched ops (and hence the created custom op) carry statically-ranked types.

**Remarks:**
* Missing optional inputs of the ONNX operators are imported as `none`-type operands.
* Commutative ops with one constant operand get transformed and the constant is moved last, so `Add(c, x)` becomes `Add(x, c)`.
The matching point selects the key of the `custom_ops_patterns` section inside `vaiml_config`:
```json
"custom_ops_patterns": {
    "post_frontend_mlir": ["custom_op_<name>/<name>_match.pdll"]
}
```
or
```json
"custom_ops_patterns": {
    "pre_onnx_mlir": ["custom_op_<name>/<name>_match.pdll"]
}
```

**Example:** due to constant folding happening before `post_frontend_mlir`, it is only possible to match the `Sqrt` of the following model in `pre_onnx_mlir`:
```
<
    ir_version: 7,
    opset_import: ["" : 13]
>
test(float[1, 4] x) => (float[1, 4] y)
<float[4] var = {4.0, 4.0, 4.0, 4.0}>
{
    std = Sqrt(var)
    y = Div(x, std)
}
```
with such a pattern:
```
Pattern div_by_sqrt with benefit(0) {
    let std = op<onnx.Sqrt>(v: Value<vType: Type>) -> (stdType: Type);
    let div = op<onnx.Div>(x: Value<xType: Type>, std) -> (outType: Type);
    isTopLevel(div);
    replace div with createPythonCustomOp(div, (x, v), "mydomain.<op_name>", "<name>.yaml");
}
```
In the `model.onnx.mlir`, the `Sqrt` no longer appears and has been constant-folded.
```mlir
%0 = onnx.Constant {ResultNames = ["std"]} dense<2.000000e+00> : tensor<4xf32>
%1 = "onnx.Div"(%arg0, %0) ...
```

## Packing operands in the pattern

The packed weights must not be inserted directly into PDLL as dense or constant. The model already contains the unpacked tensors, these should be transformed with further operations into the required packed tensors.

Note that matching happens before tiling. This means that if packing shape depends on tiling, some tiling results (or specific shapes) have to be hardcoded into pdll to be used in the packing logic. This results in correct packing for the desired op shape.

### Kinds of transformations

The transformations fall into four kinds, combined as needed:
- **Relayout** -- `onnx.Reshape`, `onnx.Transpose`, `onnx.Expand`: reorder elements, merge several tensors into one operand.
- **Size adjustment** -- `onnx.Pad`, `onnx.Concat`: pad dimensions up to the multiples the tiling requires.
- **Type change** -- `onnx.Cast`: change the element type.
- **Value computation** -- elementwise ops such as `onnx.Add`, `onnx.Sub`, `onnx.Mul`, `onnx.Div`, `onnx.Floor`, `onnx.GreaterOrEqual`, `onnx.Where`: compute the values the kernel reads, e.g. fold a scale into the weights, or split an `int32` bias into its bytes.

### Example: LayerNorm packing

```
#include "shared/custom_ops.pdll"

Pattern match_layernorm with benefit(0) {
    // only match bf16 scale and bias of width 60
    let sType = getTensorTypeFromArrayConstraint([60 : i64], type<"bf16">); // creates tensor<60xbf16>
    let root = op<onnx.LayerNormalization>(
        x: Value<xType: Type>,
        scale: Value<sType>,
        bias: Value<sType>)
        {axis = 1 : si64} // Packing impl assumes norm on innermost dim, which is normalized to axis 1.
        -> (yType: Type, type<"none">, type<"none">);
    isTopLevel(root);
    // only match a 2D input with 4 rows
    hasRank(xType, 2 : i64);
    let rows = getElementFromTensorTypeShapeConstraint(0 : i32, xType);
    isEqual(rows, 4 : i64);

    rewrite root with {
        let rowMultiple = 32 : i64; // the kernel reads rows in multiples of 32 elements
        let dtype = getDTypeFromTensor(sType);
        let W = getElementFromTensorTypeShape(0 : i32, sType);
        let paddedW = divCeil(W, rowMultiple) * rowMultiple;

        let rowShape = [1 : i64, W];
        let rowType = getTensorTypeFromArray(rowShape, dtype); // tensor<rowshape x dtype>
        let scaleRow: Value = op<onnx.Reshape>(scale, createOnnxI64ConstantFromArrayAttr(rowShape, root)) -> (rowType);
        let biasRow: Value = op<onnx.Reshape>(bias, createOnnxI64ConstantFromArrayAttr(rowShape, root)) -> (rowType);
        let sb: Value = op<onnx.Concat>(scaleRow, biasRow) {axis = 0 : si64} -> (getTensorTypeFromArray([2 : i64, W], dtype));

        let noValue = op<onnx.NoValue>() {value} -> (type<"none">);
        let pads = createOnnxI64ConstantFromArrayAttr([0 : i64, 0 : i64, 0 : i64, paddedW - W], root);
        let packed: Value = op<onnx.Pad>(sb, pads, noValue, noValue) -> (getTensorTypeFromArray([2 : i64, paddedW], dtype));

        // The matched LayerNorm has 3 results, but only the first is needed. So use createPythonCustomOpWithResultTypes instead of createPythonCustomOp to explicitly set the return result
        let customOp = createPythonCustomOpWithResultTypes(root, (x, packed), (yType), "mydomain.LayerNorm", "layernorm.yaml");
        replace root with (customOp, noValue, noValue);
    };
}
```

Worked examples:
- `tutorial/gemm/0_bf16_gemm`: a stock ONNX `Gemm` matched by the pattern, with the bias folded into the weights (`Concat` of W, bias column, zero padding).

### Verify the packing

**Verify packing success**: After compiling, confirm the post-matching `par.subgraph.pre-dse.mlir` contains a single op for every packed buffer, while the pre-matching `model.onnx.mlir` has each unpacked input tensor as a separate `onnx.Constant`.

**Verify correct contents**: An ofm mismatch can be the result of incorrect packing - the resulting packed buffers in `constants.h5` can be compared to a reference packing:
```python
import h5py
import numpy as np

with h5py.File(path_to_constants_h5, "r") as h5:
    raw = h5[buffer_name][()]  # raw bytes, dtype uint8

# Reference packing in numpy
w_aug = np.concatenate([W, B.reshape(N, 1), np.zeros((N, 7), np.float32)], axis=1)
u = w_aug.astype(np.float32).view(np.uint32)
ref = ((u + 0x7FFF + ((u >> 16) & 1)) >> 16).astype(np.uint16)  # to bf16

got = raw.view(np.uint16).reshape(ref.shape)
bad = np.argwhere(got != ref)
print(f"{len(bad)} mismatching elements", bad[:10].tolist())
```

## Unsupported Data Types

- int64 (and its unsigned version, uint64) is not supported by the compiler. The problem is not related to the custom op itself but to the ops surrounding it, which very likely do not have an NPU kernel implementation that supports int64. When int64 is used, and in the particular cases where it is safe to do so (e.g. TopK), downcast the input/output to int16 by directly modifying the respective tensor types of producers and consumers. Casting to/from int64 is also not supported.
