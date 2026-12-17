# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Sigmoid activation after Conv (standalone, not part of SiLU)."""

from onnxscript.rewriter import pattern as onnx_pattern

from mx6_spec.base import MX6PatternSpec


def _sigmoid_after_conv(op, x, w):
    return op.Sigmoid(op.Conv(x, w))


def _sigmoid_after_conv_bias(op, x, w, b):
    return op.Sigmoid(op.Conv(x, w, b))


SPEC = MX6PatternSpec(
    name="ConvSigmoid",
    anchor_op="Sigmoid",
    patterns=[
        onnx_pattern.Pattern(_sigmoid_after_conv),
        onnx_pattern.Pattern(_sigmoid_after_conv_bias),
    ],
)
