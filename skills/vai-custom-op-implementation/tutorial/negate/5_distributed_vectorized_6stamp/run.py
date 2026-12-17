# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort


def main() -> int:
    # No custom-op schema registration is needed: negate24x512x32.onnx contains
    # a stock ONNX Neg, which the compiler turns into the custom op using the
    # PDLL pattern in custom_op_negate/custom_negate_match.pdll.
    onnx_session = ort.InferenceSession(
        "negate24x512x32.onnx",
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
    to_negate = np.random.rand(24, 512, 32).astype(np.float32)
    outputs = onnx_session.run(None, {"in": to_negate})

    print(f"Model outputs:\n{outputs}")
    np.testing.assert_allclose(outputs[0], -to_negate, rtol=1.6e-2, atol=1e-5)

    return 0


if __name__ == "__main__":
    sys.exit(main())
