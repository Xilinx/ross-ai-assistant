<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# ViT Encoder — Free-Form Prompt, Full NPU Offload

Quick-start prompt for driving the **mixed-precision** skill
(`/vai-quantization-guide`) on a Vision Transformer encoder with a single,
free-form request. The skill picks the ViT MHA-MX9 quantization pathway on its
own, compiles the result, and validates that the whole model reaches a single
NPU partition.

Point the skill at the model shipped in [`input/`](input/) and let it run the
whole flow — quantize, compile, analyze the partitioning, and (when full offload
is confirmed) measure on the board.

> The weights ship zstd-compressed as
> [`input/vit_encoder_1mha_1ffn.onnx.data.zst`](input/vit_encoder_1mha_1ffn.onnx.data.zst).
> Decompress them once before running the skill:
>
> ```bash
> python input/prepare_weights.py    # -> input/vit_encoder_1mha_1ffn.onnx.data
> ```

## The prompt

```
Apply mixed-precision quantization to the model:
input/vit_encoder_1mha_1ffn.onnx, targeting ve2-xc2ve3858. After quantization you
should compile the model. Attempt to achieve full offloading. Perform partition
analysis and report in detail what was achieved. If the compilation validates
full offloading, run on the board to identify the inference time speedup.
```

## Notes

- **Device**: name your exact device in the prompt (here `ve2-xc2ve3858`).
  There is no default device — if you leave it out the skill asks for it.
  MX9 attention needs a `ve2` part; on STX the skill reports the MHA-MX9
  pathway as not applicable rather than retargeting the compile.
- **Flags**: no flag arguments are needed — the skill recognizes the ViT,
  enables the `vit-encoder-opt` frontend experiment and registers the BFP
  custom op on its own.
- **No iteration expected**: the ViT MHA-MX9 pipeline is designed to land on a
  single NPU partition in one shot; the partition-analysis step should report
  success without any remediation loop.
- **Board step**: answer the skill's "run on a board?" question with the bundled
  board-run script and provide your VE2 board address/credentials when
  asked.
