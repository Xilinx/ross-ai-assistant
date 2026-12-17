# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Relu activation after Conv."""

from onnxscript.rewriter import pattern as onnx_pattern

from mx6_spec.base import MX6PatternSpec


def _relu_after_conv(op, x, w):
    return op.Relu(op.Conv(x, w))


def _relu_after_conv_bias(op, x, w, b):
    return op.Relu(op.Conv(x, w, b))


SPEC = MX6PatternSpec(
    name="ConvRelu",
    anchor_op="Relu",
    patterns=[
        onnx_pattern.Pattern(_relu_after_conv),
        onnx_pattern.Pattern(_relu_after_conv_bias),
    ],
)
