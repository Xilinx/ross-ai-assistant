# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort
from onnxruntime_custom_ops import (
    register_dynamic_custom_ops_to_onnxruntime,
    vaiml_custom_op_schema,
)


def to_bf16(x: np.ndarray) -> np.ndarray:
    """fp32 -> bf16 (round half to even), returned as fp32."""
    u = np.ascontiguousarray(x, dtype=np.float32).view(np.uint32).astype(np.uint64)
    u = (u + 0x7FFF + ((u >> 16) & 1)) & 0xFFFF0000
    return u.astype(np.uint32).view(np.float32)


def mx6_qdq(x: np.ndarray, axis: int) -> np.ndarray:
    """Quantize-dequantize to MX6 along `axis` (16-value blocks).

    Block: shared exponent E = largest biased fp32 exponent of the 16 values;
    guard bit g per pair, set when both values of the pair are below 2^E;
    element = +-m * 2^(E - 130 - g), m = round-half-even, clipped to 15.
    """
    x = np.moveaxis(np.asarray(x, dtype=np.float32), axis, -1)
    shape = x.shape
    b = x.reshape(-1, 16).astype(np.float64)
    exp = ((b.astype(np.float32).view(np.uint32) >> 23) & 0xFF).astype(np.int64)
    E = exp.max(axis=1, keepdims=True)
    g = np.repeat((exp.reshape(-1, 8, 2) < E[:, :, None]).all(axis=2), 2, axis=1)
    scale = np.exp2((E - 130 - g).astype(np.float64))
    m = np.clip(np.round(np.where(exp == 0, 0.0, np.abs(b)) / scale), 0, 15)
    out = (np.sign(b) * m * scale).astype(np.float32)
    return np.moveaxis(out.reshape(shape), -1, axis)


def main() -> int:
    register_dynamic_custom_ops_to_onnxruntime(
        [
            vaiml_custom_op_schema(
                domain="mydomain", name="gemm13", nb_inputs=2, nb_outputs=1
            )
        ]
    )

    onnx_session = ort.InferenceSession(
        "mx6_gemm.onnx",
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

    # Y = MX6( MX6(X) . MX6(W)^T + bias ): the same graph as 1_mx9_gemm with
    # bit_width=13 BFP nodes. The op_type must not contain "mx6" (VAIML would
    # treat it as its own MX6 kernel), hence "gemm13".
    M, K, N = 32, 128, 64
    rng = np.random.default_rng(0)
    X = rng.normal(0, 1.0, (M, K)).astype(np.float32)
    W = rng.normal(0, 0.05, (N, K)).astype(np.float32)
    bias = rng.normal(0, 0.1, N).astype(np.float32)

    # Two inputs only: fold bias into the weights as one extra 16-wide K block.
    W_aug = np.zeros((N, K + 16), dtype=np.float32)
    W_aug[:, :K] = W
    W_aug[:, K] = bias

    outputs = onnx_session.run(None, {"X": X, "W_aug": W_aug})

    # Reference: the inputs reach the op as bf16; X and W blocks run along K,
    # Y blocks along N; accumulation and bias in fp32.
    Xq = mx6_qdq(to_bf16(X), axis=1)
    Wq = mx6_qdq(to_bf16(W), axis=1)
    raw = (Xq.astype(np.float64) @ Wq.astype(np.float64).T + to_bf16(bias)).astype(
        np.float32
    )
    expected = mx6_qdq(raw, axis=1)

    print(f"Model output shape: {outputs[0].shape}")
    np.testing.assert_array_equal(outputs[0], expected)
    print("SUCCESS: MX6 GEMM output matches the MX6 reference bit-exactly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
