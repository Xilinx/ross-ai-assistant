# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Reviewed index-port contract from ORT's com.microsoft opset-1 schema.

GatherBlockQuantized's indices admit int32 and int64. No valid-index bound is
assumed: out-of-range behavior is not borrowed from standard ONNX Gather.
"""

from types import SimpleNamespace
from typing import Any


def schema(node: Any, version: Any) -> Any:
    if (node.domain, node.op_type, version) != (
        "com.microsoft",
        "GatherBlockQuantized",
        1,
    ):
        return None

    def formal(t: Any) -> Any:
        return SimpleNamespace(type_str=t)

    return SimpleNamespace(
        inputs=[formal(t) for t in ["T1", "Tind", "T2", "T1"]],
        outputs=[formal("T2")],
        type_constraints=[
            SimpleNamespace(
                type_param_str="Tind",
                allowed_type_strs=["tensor(int32)", "tensor(int64)"],
            )
        ],
    )
