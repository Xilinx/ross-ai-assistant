<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# ViT Encoder — Free-Form Prompt, Full NPU Offload

A Vision Transformer encoder quantized and compiled to a **single NPU
partition** from one free-form prompt, using the **mixed-precision** skill
(`/vai-quantization-guide`).

The model in [`input/`](input/) is a simplified ViT encoder — **one
transformer block** (1 Multi-Head Attention + 1 Feed-Forward Network) plus a
final LayerNorm, `batch=1, seq_len=256, d_model=512`.

## Goal

Show that a ViT can be taken from FP32 to a fully-offloaded NPU binary with a
**single free-form request** — naming only the target device, with no config or
flag arguments — and that the result reaches **1 NPU partition with 100% of
operations on AIE**, **without any exploration/remediation iterations**.

## Skills Used

- **vai-quantization-guide** (orchestrator) — recognizes the model as a ViT and
  selects the **MHA-MX9 quantization pipeline**:
  1. Split fused QKV → `Gemm(transB=1)`, fold `Div`.
  2. Quark INT8 quantization of the FFN/MLP path (residual `Add`s excluded).
  3. Insert MX9 BFP wrappers on the MHA projections/attention.
  4. Strip attention-path QDQ and convert carry-path `Add`s to `bf16` `Cast`s.
- **vai-partition-analysis** — reads the compiler artifacts and confirms the
  model collapsed to a single NPU partition (no remediation needed).

## Prerequisites

- A **Vitis AI** environment providing Quark, the VAIML compiler (`flexml`), and
  the `VitisAIExecutionProvider` in ONNXRuntime. Inside the Vitis AI Docker
  container everything is already provisioned.
- For the board step: an **AMD Versal™ AI Edge Series Gen 2** (**VE2**) board
  reachable via the bundled
  `run_on_board.py` script, and XRT on the board.

## Starting Point

Required files in [`input/`](input/):

| File | Role |
|------|------|
| [`vit_encoder_1mha_1ffn.onnx`](input/vit_encoder_1mha_1ffn.onnx) | FP32 ViT encoder (1 MHA + 1 FFN). Weights live in the external-data file below. |
| [`vit_encoder_1mha_1ffn.onnx.data.zst`](input/vit_encoder_1mha_1ffn.onnx.data.zst) | zstd-compressed external weights (~5.4 MB vs 12.5 MB raw). Decompress to `vit_encoder_1mha_1ffn.onnx.data` before use (see below). |
| [`prepare_weights.py`](input/prepare_weights.py) | Decompresses the `.zst` weights to the `.onnx.data` file the graph references. |

The weights ship zstd-compressed. They are also **bf16-prequantized** (FP32
values rounded to bf16 precision, dtype kept as FP32) so the byte stream
compresses ~2.3x better; this is lossless for this workflow because the model is
INT8/MX9-quantized downstream anyway (max relative weight change ≈ 3.9e-3).
Decompress once before running the skill:

```bash
python input/prepare_weights.py    # -> input/vit_encoder_1mha_1ffn.onnx.data
```

## How to Run

**Follow [`prompt.md`](prompt.md).** Give the skill the single free-form prompt;
it drives the whole flow end to end. The steps it performs (and the commands it
runs under the hood) are:

1. **Quantize** (ViT MHA-MX9 pipeline):
   ```bash
   python scripts/quantize_vit.py \
       --input  input/vit_encoder_1mha_1ffn.onnx \
       --output vit_quantized.onnx \
       --quark-config input/int8_exclude_adds.json
   ```
2. **Patch for VAIP** (adds `shape`/`data_type` attributes to the `com.amd.quark`
   BFP custom ops):
   ```bash
   python scripts/vaip_quark_op_registration.py \
       --input vit_quantized.onnx --output vit_quantized_patched.onnx
   ```
3. **Compile** for the NPU:
   ```bash
   python scripts/compile.py vit_quantized_patched.onnx \
       --vitisai-config input/vitisai_config.json --cache-dir vit_simplified_cache
   ```
4. **Partition analysis** on the compile output.
5. **Board run** (only after full offload is confirmed) — see below.

## Recorded Run

### 1. Quantization (MHA-MX9)

The skill detects the ViT and runs the four-stage MHA-MX9 pipeline. The final
quantized graph is a mix of INT8 QDQ (FFN/LayerNorm), MX9 BFP (MHA), and bf16
residual carry:

```
Stage 1: Split QKV + fold Div
Stage 2: Quark INT8 quantization          → QDQ nodes: 35 Q + 54 DQ (119 nodes)
Stage 3: BFP insertion on MHA blocks      → MHA Gemms: 4 (3 QKV + 1 Oproj)
Stage 4: Strip attention QDQ + bf16 Casts → Stripping 16 attention QDQ pairs
                                            Converted 2 carry-path Add QDQ → bf16 Cast
Post-fix op mix: Gemm=6  MatMul=2  BFP=12  QuantizeLinear=17  DequantizeLinear=28  Cast=4
```

### 2. Compilation — operation statistics

The VAIML frontend matches every op to an AIE kernel or templated graph. The
whole MHA block is captured by one `MX9MHAs256d512m2048Adf` templated graph:

```
Operation statistics for the model:
  kernel:AddBf163D (bf16, bf16) -> (bf16)                             , 3
  kernel:DequantizeLinear3D (i8) -> (bf16)                            , 1
  kernel:DequantizeLinear3D (i8) -> (f32)                             , 1
  kernel:GeluLUTQi83D (i8, ui8) -> (i8)                               , 1
  kernel:Gemm (i8, i8, i16) -> (bf16)                                 , 1
  kernel:Gemm (i8, i8, i16) -> (i8)                                   , 1
  kernel:LayerNormRowMajor1Pass (i8, i8, i8) -> (i8)                  , 3
  kernel:QuantizeLinear3D (bf16) -> (i8)                              , 3
  kernel:QuantizeLinear3D (f32) -> (i8)                               , 1
  templatedGraph:MX9MHAs256d512m2048Adf (i8, f32, f32, ...) -> (bf16) , 1
```

### 3. Partition analysis — full offload, no iterations

```
Partition completed with 1 partition
100.00% of operations will run on AIE, 0.00% of operations will run on CPU.
```

From `final-vaiml-pass-summary.txt`:

| Metric | Value |
|--------|-------|
| Target device | `ve2-xc2ve3858` (part XC2VE3858) |
| Operators in model | 89 |
| Operators supported by VAIML | 87 (97.75%) |
| GOPs supported / offloaded | 3.074 / 3.074 (**100.00%**) |
| Subgraphs offloaded to NPU | **1** |
| Partitions on CPU | **0** |
| Subgraphs with compile errors (CPU fallback) | 0 |

**Result:** the ViT reaches a single NPU partition with 100% of GOPs on AIE on
the first attempt — the partition-analysis skill reports success and performs
**no remediation loop**.

### 4. Board run — inference speedup

Once full offload is confirmed, the skill measures on a VE2 board with the
bundled script:

```bash
python /path/to/run_on_board.py \
    --board-type telluride --boardhost <ve2-board-host> --board-user <user> \
    -p <project-dir> \
    -- vit_quantized_patched.onnx --cache-dir vit_simplified_cache \
       --vitisai-config input/vitisai_config.json --num-runs 10
```

<!-- BOARD_RESULTS: filled in from the recorded VE2 board run -->
_Board inference results are recorded here once the run completes._

## Expected Behavior

- The skill selects the ViT MHA-MX9 pathway automatically from the model
  structure — beyond naming the device you do **not** pass `--config` or any
  flags. The device itself has no default: name it in the request (as the
  prompt does) or answer the skill's question.
- Compilation validates a **single NPU partition, 100% on AIE**.
- The partition-analysis skill confirms success **without** proposing flag or
  Quark-config changes (no iteration).
- On the board, the fully-offloaded ViT runs end-to-end on the NPU.
