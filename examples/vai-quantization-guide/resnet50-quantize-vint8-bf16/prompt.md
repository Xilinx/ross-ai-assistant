<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# ResNet50 — Quantize to VINT8+BF16 vs. the BF16 Design

Quick-start prompt for the **mixed-precision** skill (`/vai-quantization-guide`):
**quantize** a ResNet50 straight to a mixed **VINT8+BF16** design and show it
**matches the accuracy of the all-BF16 design** while being faster, and is
**clearly more accurate than the full-VINT8 design**.

The all-BF16 model — from the public
[RyzenAI-SW ResNet **bf16** tutorial](https://github.com/amd/RyzenAI-SW/tree/main/CNN-examples/getting_started_resnet/bf16)
— is the **accuracy reference** (a BF16 model is numerically close to the
non-quantized FP32 model).

## The prompt

```
Quantize the ResNet50 model to a mixed VINT8+BF16 design with the mixed-precision
skill, starting from the FP32/BF16 model. The all-BF16 design (RyzenAI-SW
getting_started_resnet/bf16) is the accuracy reference. Goal: match the BF16 design's top-1 accuracy while running faster than all-BF16, and be clearly more
accurate than the full-VINT8 design.

Quantize to INT8 but keep the accuracy-critical layers in floating point (excluded
from INT8) so the VAIML compiler converts those islands to BF16 via
enable_f32_to_bf16_conversion.

/vai-quantization-guide --model input/models/resnet_trained_for_cifar10.onnx \
    --device ve2-xc2ve3858 --target-accuracy "top1>=bf16-1%" \
    --calibration-data input/calib/ifm_0.npy input/calib/ifm_1.npy input/calib/ifm_2.npy
```

After quantization, compile all three designs (BF16 reference, full VINT8, and
VINT8+BF16) for the NPU, confirm full offload, and run on the board to compare
latency and accuracy.

## Notes

- **Model**: a ResNet50 fine-tuned on CIFAR-10 (input `1x3x32x32`, 10 classes) —
  the same model the RyzenAI-SW int8 and bf16 tutorials use.
- **Reference (BF16)**: the FP32 ONNX compiled with
  `enable_f32_to_bf16_conversion` (no Quark) — this *is* the RyzenAI-SW bf16
  design. Its accuracy equals the FP32 model's.
- **Device**: `ve2-xc2ve3858` (XC2VE3858). There is no default device — name it explicitly.
- **Accuracy metric**: **top-1** on the CIFAR-10 test set.
