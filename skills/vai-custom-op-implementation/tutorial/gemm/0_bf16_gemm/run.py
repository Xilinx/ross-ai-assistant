# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort


def main() -> int:
    npu_session = ort.InferenceSession(
        "gemm_bias.onnx",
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
    cpu_session = ort.InferenceSession(
        "gemm_bias.onnx", providers=["CPUExecutionProvider"]
    )

    # C[N, M] = W[N, K] . A[K, M] + bias[N]
    K, M = 64, 6144
    rng = np.random.default_rng(0)
    A = rng.standard_normal((K, M), dtype=np.float32)

    def to_bf16(x: np.ndarray) -> np.ndarray:
        u = x.astype(np.float32).view(np.uint32)
        u = (u + 0x8000) & 0xFFFF0000
        return u.view(np.float32)

    inputs = {"A": to_bf16(A)}
    outputs = npu_session.run(None, inputs)
    expected = to_bf16(cpu_session.run(None, inputs)[0])

    print(f"Model output shape: {outputs[0].shape}")
    np.testing.assert_allclose(outputs[0], expected, rtol=3e-2, atol=3e-2)
    print("SUCCESS: GEMM+bias output matches the CPU reference within tolerance")

    return 0


if __name__ == "__main__":
    sys.exit(main())
