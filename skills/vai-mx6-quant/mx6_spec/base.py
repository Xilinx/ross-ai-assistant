# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Base types for MX6 pattern specs."""

from __future__ import annotations

from dataclasses import dataclass

from onnxscript.rewriter import pattern as onnx_pattern


@dataclass
class MX6PatternSpec:
    name: str
    anchor_op: str
    patterns: list[onnx_pattern.Pattern]
