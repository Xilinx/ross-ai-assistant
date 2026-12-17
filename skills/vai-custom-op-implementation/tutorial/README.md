<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Tutorials and examples

This directory contains examples and tutorials to demonstrate various aspects of the custom ops
flow, and serve as a basis to implement your own custom ops.

In every example, the compiler creates the custom op from a [PDLL pattern](../README.md#matching-an-unmodified-model-with-pdll) referenced by the `custom_ops_patterns` key of the `vitisai_config.json`. Where a standard ONNX operator computes the same thing, the model contains that operator; otherwise, it contains a custom op (e.g. `mydomain.myop`) that the pattern matches.

| Example             | Description                                                                                           |
|---------------------|-------------------------------------------------------------------------------------------------------|
| `negate/5_distributed_vectorized_6stamp`    | Vectorized unary negate distributed across 16 cores per stamp and 6 stamps. |
| `mul/4_distributed_6stamp`    | Element-wise mul distributed across 16 cores per stamp and 6 stamps, with IFM column broadcast and WTS row broadcast. |
| `mul/5_performant_overlay`     | Tiles the element-wise mul on the performant overlay. |
| `conv1d/0_distributed`    | 1-D single-channel convolution distributed over the full 4x4 AIE overlay, with column-broadcast IFM, row-broadcast WTS, and an asynchronous (long-lived) WTS buffer. Worked example for the [tiling guide](../tiling.md). |
| `gemm/0_bf16_gemm`    | **GEMM + bias** on the 8x8x8 `aie::mmul` -- the matmul / linear / pointwise-conv archetype (a 1x1 conv *is* a GEMM: out-ch x in-ch x spatial, no halo, no sliding window). Demonstrates pre-blocking both operands into 8x8 mmul tiles, **per-row weight distribution** (`SpatialDistribute`), **bias folded into the weights** by the PDLL pattern from the stock ONNX `Gemm` (one extra reduction tile, no separate bias DMA), multi-memtile L3->L2 staging with a wide DMA burst, **weight broadcasting** from L3 to L2, and **weight streaming** from L2 when weights don't fit in L1. |
| `gemm/1_mx9_gemm`    | **MX9 microscaling GEMM** replacing a Quark `BFPQuantizeDequantize -> Gemm -> BFPQuantizeDequantize` subgraph: the MX concepts end to end (encode via the accumulator, fifo load/store, the MX9 MMUL `mac_4x16_16x16T` on shuffled operands). Bit-exact against a NumPy MX emulation. |
| `gemm/2_mx6_gemm`    | **MX6 GEMM**: what changes from the MX9 step (8-row loads, no shuffles, op naming). Bit-exact against a NumPy MX emulation. |
| `conv2d/conv3x3_int8_2stamp`    | **Spatial 3x3 stride-1 INT8 convolution** on the 4x8x8 `aie::mmul` (`int8 x int8 -> int32`). The full-conv regime: **halo rows** + an in-register **sliding window** (`shuffle_down_fill`), a **multi-call partial-sum reduction over input-channel depth** (OFM async ratio), and **per-output-channel int8 requantization** with a folded pre-scaled int32 bias. Reproduces a native VAIML conv layer bit-exactly. |
| `topk/0_untiled`    | Simple TopK operation that selects the largest K elements. Runs on a single AIE core and only supports tensors that fit in L1. |
| `topk/1_tiled`    | A tiled TopK implementation that supports tensor sizes that don't fit in L1 memory and demonstrates asynchronous kernel outputs. |
| `affinegrid2d/0_nonvectorized_1x1`    | A non-vectorized AffineGrid2D implementation running on a single AIE core. Simplest starting point for AffineGrid2D.|
| `affinegrid2d/1_vectorized_1x1`    | A tiled and vectorized AffineGrid2D implementation that supports tensor sizes that don't fit in L1 memory.|
| `affinegrid2d/2_distributed_4x4`    | Expands on the previous example by distributing the AffineGrid2D operation across all 16 AIE cores.|
| `topk_indices/0_untiled`    | TopK operation that returns the indices of the K largest elements from a 1D input tensor. Runs on a single AIE core and fits the entire input in L1 memory. |
| [reducemax](reducemax/README.md)           | Custom implementation of ONNX ReduceMax. Two variants show how the reduction axis drives the tiling: a strided outer-axis max, and a de-interleaved inner-most-axis max. |
| `gridsample2d/0_scalar_1x1`           | Non-vectorized scalar GridSample2D implementation running on a single AIE core. Simplest starting point for GridSample2D. |
| `gridsample2d/1_tiled_1x1`           | Single-core tiled GridSample2D implementation. Supports tensor sizes that don't fit in L1 memory. |
| `gridsample2d/2_tiled_1x4`           | Vectorized GridSample2D implementation running on 4 AIE cores. |
| `gridsample2d/3_tiled_4x4`           | Expands on the previous example by distributing the grid sampling operation across all 16 AIE cores. |
| `spacetodepth`           | INT8 SpaceToDepth (`blocksize=2`), showing a custom op that changes the DDR data layout (`ddr_tensor_layout`). |
| [addsub](addsub/README.md)           | A custom op with **two outputs**, `x + y` and `x - y`: a PDLL pattern fuses a stock ONNX `Add` and `Sub` into it, and the tiling writes each output from its own L2 buffer. |
| [addmul](addmul/README.md)           | Custom implementation of `out = (A + B) * C` as a **two-phase** op, with the phase boundary in DDR (`0_l3_scratch`) or **kept in L2** (`1_l2_chain`: one L2 `TensorVar` filled over phase 0's kernel calls and read back over phase 1's, no DDR round trip). Shows `create_l3_scratch()` / `create_phase()`, two separate L1 input buffers reached over the column- and row-broadcast families (one kernel argument each, no packed pointer arithmetic), and `setTemporalIterations()` to stream a tensor through chunk-sized memory tiles. |
| `concat/0_innermost`           | Concat of **four inputs** along the innermost axis. The four DDR inputs are staged into two L2 buffers, one per input memory tile, and each core reads two L1 input buffers, one over the column broadcast and one over the row broadcast. Shows how an op with more than 2 inputs fits the 2 L1 input ports of a core. |

## Setup (Linux)
This description assumes that we are running on Ubuntu 24.04 or later

Source the virtual environment you want to test, e.g.:
```
source <ryzen_ai_dir>/lnx64/bin/activate
```

If you have a Strix machine, source the XRT installation. Skip
this step if you only want to compile but not run the model.
```
source /opt/xilinx/xrt/setup.sh
```

Not strictly required, but highly recommended are:
```
export DEBUG_VAIML_PARTITION=1
export FLEXML_PRINT_VITISTOOLS_OUTPUT=1
```

This will make sure error messages from VAIML are shown on the console.

## Run an example

Copy all example files to some location, we call it `<mydir>` here.

To execute it, use:
```
cd <mydir>
python run.py
```

This will compile the ONNX model, run it on the AIE and output results.
For details, see the python script that is called.
