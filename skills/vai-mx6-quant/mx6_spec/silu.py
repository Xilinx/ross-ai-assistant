# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""SiLU activation pattern: f(x) = x * sigmoid(x), preceded by Conv."""

from onnxscript.rewriter import pattern as onnx_pattern

from mx6_spec.base import MX6PatternSpec


def _silu_after_conv(op, x, w):
    conv_out = op.Conv(x, w)
    return op.Mul(conv_out, op.Sigmoid(conv_out))


def _silu_after_conv_rev(op, x, w):
    conv_out = op.Conv(x, w)
    return op.Mul(op.Sigmoid(conv_out), conv_out)


def _silu_after_conv_bias(op, x, w, b):
    conv_out = op.Conv(x, w, b)
    return op.Mul(conv_out, op.Sigmoid(conv_out))


def _silu_after_conv_bias_rev(op, x, w, b):
    conv_out = op.Conv(x, w, b)
    return op.Mul(op.Sigmoid(conv_out), conv_out)


SPEC = MX6PatternSpec(
    name="SiLU",
    anchor_op="Mul",
    patterns=[
        onnx_pattern.Pattern(_silu_after_conv),
        onnx_pattern.Pattern(_silu_after_conv_rev),
        onnx_pattern.Pattern(_silu_after_conv_bias),
        onnx_pattern.Pattern(_silu_after_conv_bias_rev),
    ],
)
