# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# Top-1 accuracy of an ONNX model on the CIFAR-10 test set (CPU). The legacy
# VINT8 / VINT8+BF16 models use only standard ONNX QDQ ops, so plain ONNXRuntime
# runs them directly -- no custom-op library needed.

import argparse

import numpy as np
import onnxruntime as ort
from torchvision import transforms
from torchvision.datasets import CIFAR10


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--num", type=int, default=500, help="test images to evaluate")
    args = ap.parse_args()

    ds = CIFAR10(
        root=args.data_dir, train=False, transform=transforms.ToTensor(), download=False
    )
    sess = ort.InferenceSession(args.model, providers=["CPUExecutionProvider"])
    iname = sess.get_inputs()[0].name

    correct = 0
    n = min(args.num, len(ds))
    for i in range(n):
        img, label = ds[i]
        x = img.numpy()[None].astype(np.float32)
        out = sess.run(None, {iname: x})[0]
        if int(np.argmax(out)) == label:
            correct += 1
    print(f"{args.model}: top-1 = {100.0 * correct / n:.2f}% ({correct}/{n})")


if __name__ == "__main__":
    main()
