<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# MX6 GEMM

The [1_mx9_gemm](../1_mx9_gemm) op for a model whose BFP nodes have
`bit_width=13` (MX6), bit-exact against a NumPy MX6 emulation.

## What changes from MX9

| | MX9 | MX6 |
|---|---|---|
| element | sign + 7-bit magnitude, `m <= 127` | sign + 4-bit magnitude, `m <= 15` |
| value | `+-m * 2^(E-133-g)` | `+-m * 2^(E-130-g)` |
| bytes per 16 values | 18 | 12 |
| native fifo load | `v64mx9` (4 rows x 16 K) | `v128mx6` (8 rows x 16 K) |
| operand shuffles | yes | none |

- **Name the op without "mx6".** VAIML treats an op_type containing `mx6` as its
  own MX6 kernel and fails with `Unsupported mx6 kernel`, so this op is `gemm13`.
- **8 rows per load:** `aie::mmul<8,16,16,mx6,mx6>` takes 8 rows x 16 K from one
  `v128mx6` load and runs both 4-row halves against the same B. The tiling lays
  A out in 8-row tiles.
- **B from two loads:** the 256-value B is `concat` of two fifo-loaded
  `v128mx6`. Inserting 64-value pieces into a `block_vector<mx6,256>` does not
  compile.
- **Decode by an identity:** `aie::accum(block_vector<mx6>)` does not link, so the
  output BFP is decoded as `A x I^T` with an MX6 identity B. The identity is
  built in bf16 in the spare bias block and encoded together with the weights.
- **Fill cadence:** a `v128mx6` load is 768 bits, so the raw reader calls
  `fifo_ld_fill` every 2 pops (every 8 for `v64mx9`).
