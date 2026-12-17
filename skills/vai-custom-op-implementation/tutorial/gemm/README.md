<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# GEMM tutorials

A GEMM + bias custom op, first in bf16 and then in the MX (microscaling) block
floating point formats.

MX6 / MX9: 16 values share one 8-bit exponent. A Quark model marks them with
`com.amd.quark.BFPQuantizeDequantize` nodes (`bit_width=13` = MX6, `16` = MX9).
MX has no elementwise arithmetic; it exists to feed the matrix multiplier.

| Step | Shows |
|---|---|
| `0_bf16_gemm` | GEMM + bias on the 8x8x8 `aie::mmul` over the 6 stamps of `aie2_6x4x4`: operands pre-blocked into 8x8 tiles, per-row weight distribution (`SpatialDistribute`), bias folded into the weights by the PDLL pattern, multi-memtile L3->L2 staging, the weights read from DDR once and broadcast to every stamp, and weight streaming from L2 |
| `1_mx9_gemm` | The MX concepts end to end: what the BFP nodes mean, bf16 op boundary, encode via the accumulator, rounding mode, fifo store/load, the MX9 MMUL `mac_4x16_16x16T` (A x B^T, operand shuffles, B from two `v128mx9` halves), output BFP decoded with an identity B |
| `2_mx6_gemm` | What changes for MX6: 8-row loads with `mmul<8,16,16,mx6>`, no shuffles, identity decode, op naming |

Each step runs with `python3 run.py` (x86sim). The MX steps check the output
bit-exactly against a NumPy emulation of the format. Details of the format and
APIs: `vai-aie-kernel-development` skill, section "MX (Microscaling) Datatypes".
