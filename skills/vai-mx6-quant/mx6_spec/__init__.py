# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""MX6 quantization pattern specs for graph-aware node detection.

Each pattern identifies a subgraph structure (e.g. Conv→Relu, SiLU) whose
nodes should be MX6-quantized.  Patterns replace the threshold-based propagation
for single-input activations; multi-input aggregation ops (e.g. Concat) still
use propagation via mx6_aggregation_types in detect_mx6_nodes().
"""

from mx6_spec.base import MX6PatternSpec
from mx6_spec.relu import SPEC as _RELU
from mx6_spec.sigmoid import SPEC as _SIGMOID
from mx6_spec.silu import SPEC as _SILU

__all__ = ["MX6PatternSpec", "ALL_PATTERNS"]

# Most-specific patterns first: SiLU consumes its Sigmoid before ConvSigmoid can claim it
ALL_PATTERNS: list[MX6PatternSpec] = [_SILU, _RELU, _SIGMOID]
