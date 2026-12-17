<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Custom Op example: negate

The examples in this directory computes the negation of its inputs, e.g., like the [onnx negate op](https://onnx.ai/onnx/operators/onnx__Neg.html). It includes both a simpler "emulated" 1x1, and a more complex 4x4 tiling example. You can use these examples as an initial reference when building your custom op.

The models contain a standard ONNX `Neg`; the compiler turns it into a custom op (e.g., `mydomain.mynegate`) using the PDLL pattern `custom_op_*/*_match.pdll`, referenced by the `custom_ops_patterns` key of the `vitisai_config.json`.
