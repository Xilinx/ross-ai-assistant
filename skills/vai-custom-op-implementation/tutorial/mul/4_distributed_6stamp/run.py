# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort


def main() -> int:
    # No custom-op schema registration is needed: mul.onnx contains a stock
    # ONNX Mul, which the compiler turns into the custom op using the PDLL
    # pattern in custom_op_mul/custom_mul_match.pdll.
    onnx_session = ort.InferenceSession(
        "mul.onnx",
        providers=["VitisAIExecutionProvider"],
        provider_options=[
            {
                "config_file": "vitisai_config.json",
                "ai_analyzer_visualization": True,
                "ai_analyzer_profiling": True,
                "cache_dir": "cache",
            }
        ],
    )
    a = np.random.rand(786432).astype(np.float32)
    b = np.random.rand(786432).astype(np.float32)
    outputs = onnx_session.run(None, {"a": a, "b": b})

    print(f"Model outputs:\n{outputs}")
    np.testing.assert_allclose(outputs[0], a * b, rtol=1.6e-2, atol=1e-3)

    return 0


if __name__ == "__main__":
    sys.exit(main())
