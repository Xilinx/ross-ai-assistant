# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# Export the CIFAR-10 ResNet50 to FP32 ONNX, matching the RyzenAI-SW int8
# tutorial's model definition (ImageNet-pretrained backbone + a 10-class head).

from pathlib import Path

import torch
from torchvision.models import ResNet50_Weights, resnet50


def load_resnet_model():
    resnet = resnet50(weights=ResNet50_Weights.DEFAULT)
    resnet.fc = torch.nn.Sequential(
        torch.nn.Linear(2048, 64), torch.nn.ReLU(inplace=True), torch.nn.Linear(64, 10)
    )
    return resnet


def main() -> None:
    models_dir = Path("models")
    models_dir.mkdir(parents=True, exist_ok=True)
    model = load_resnet_model().eval()
    dummy = torch.randn(1, 3, 32, 32)
    out = str(models_dir / "resnet_trained_for_cifar10.onnx")
    torch.onnx.export(
        model,
        dummy,
        out,
        export_params=True,
        opset_version=17,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch_size"}, "output": {0: "batch_size"}},
    )
    print("saved", out)


if __name__ == "__main__":
    main()
