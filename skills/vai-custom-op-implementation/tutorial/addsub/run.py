# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import sys

import numpy as np
import onnxruntime as ort

# Keep in sync with addsub.onnxtxt.
SHAPE = (2, 64)


def main() -> int:
    # The board run passes vitisai_config_board.json (runner_type "hw"); the
    # default vitisai_config.json runs on x86sim.
    config_file = sys.argv[1] if len(sys.argv) > 1 else "vitisai_config.json"

    # No custom-op registration is needed: addsub.onnx contains a stock ONNX
    # Add and Sub, which the PDLL pattern fuses into the custom op.
    onnx_session = ort.InferenceSession(
        "addsub.onnx",
        providers=["VitisAIExecutionProvider"],
        provider_options=[
            {
                "config_file": config_file,
                "ai_analyzer_visualization": True,
                "ai_analyzer_profiling": True,
                "cache_dir": "cache",
            }
        ],
    )

    # Small integers, and their sums and differences, are exact in bfloat16,
    # so the outputs must match exactly.
    x = np.random.randint(0, 128, size=SHAPE).astype(np.float32)
    y = np.random.randint(0, 128, size=SHAPE).astype(np.float32)
    got_sum, got_diff = onnx_session.run(None, {"x": x, "y": y})

    np.testing.assert_array_equal(np.asarray(got_sum).reshape(SHAPE), x + y)
    np.testing.assert_array_equal(np.asarray(got_diff).reshape(SHAPE), x - y)
    print("addsub: PASS")

    return 0


if __name__ == "__main__":
    sys.exit(main())
