# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort
import torch
import torch.nn.functional as F


def main() -> int:
    # No custom-op schema registration is needed: conv1d.onnx contains a stock
    # ONNX Conv, which the compiler turns into the custom op using the PDLL
    # pattern in custom_op_conv1d/custom_conv1d_match.pdll.
    onnx_session = ort.InferenceSession(
        "conv1d.onnx",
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
    rng = np.random.default_rng(0)
    in_ = rng.standard_normal((1, 1, 4103), dtype=np.float32)
    kernel = rng.standard_normal((1, 1, 8), dtype=np.float32)
    outputs = onnx_session.run(None, {"in_": in_, "kernel": kernel})

    in_bf32 = torch.tensor(in_).to(torch.bfloat16).to(torch.float32)
    wts_bf32 = torch.tensor(kernel).to(torch.bfloat16).to(torch.float32)
    expected = F.conv1d(in_bf32, wts_bf32).to(torch.bfloat16).to(torch.float32).numpy()

    print(f"Model outputs:\n{outputs}")
    np.testing.assert_allclose(outputs[0], expected, rtol=1.6e-2, atol=1e-3)

    return 0


if __name__ == "__main__":
    sys.exit(main())
