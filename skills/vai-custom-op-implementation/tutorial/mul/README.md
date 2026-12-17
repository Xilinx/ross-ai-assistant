<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Custom Op example: mul

The examples in this directory demonstrate a simple custom op with two inputs.
It computes the product of its inputs, e.g., like the [onnx Mul op](https://onnx.ai/onnx/operators/onnx__Mul.html).

The models contain a standard ONNX `Mul`; the compiler turns it into the `mydomain.mymul` custom op using the PDLL pattern `custom_op_mul/custom_mul_match.pdll`, referenced by the `custom_ops_patterns` key of the `vitisai_config.json`.
