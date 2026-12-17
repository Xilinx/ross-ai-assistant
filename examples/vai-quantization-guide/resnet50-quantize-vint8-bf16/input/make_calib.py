# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# Export CIFAR-10 calibration tensors as ifm_*.npy files for the mixed-precision
# skill's --calibration-data, using the same dataset and preprocessing as the
# RyzenAI-SW ResNet int8 tutorial (resnet_quantize.py). Each file is one
# [1, 3, 32, 32] input sample.

import argparse
from pathlib import Path

import numpy as np
import torch
from torchvision import transforms
from torchvision.datasets import CIFAR10


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--out-dir", default="calib")
    parser.add_argument("--num", type=int, default=16, help="number of ifm_*.npy files")
    args = parser.parse_args()

    torch.manual_seed(0)
    np.random.seed(0)
    transform = transforms.Compose(
        [
            transforms.Pad(4),
            transforms.RandomHorizontalFlip(),
            transforms.RandomCrop(32),
            transforms.ToTensor(),
        ]
    )
    dataset = CIFAR10(
        root=args.data_dir, train=True, transform=transform, download=False
    )

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for i in range(args.num):
        sample = dataset[i][0].numpy()[None].astype(np.float32)  # [1, 3, 32, 32]
        np.save(out / f"ifm_{i}.npy", sample)
    print(f"wrote {args.num} ifm_*.npy files to {out} (shape 1x3x32x32 each)")


if __name__ == "__main__":
    main()
