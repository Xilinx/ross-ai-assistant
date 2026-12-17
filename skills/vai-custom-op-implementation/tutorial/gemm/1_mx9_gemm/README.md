<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# MX9 GEMM

`Y = MX9( MX9(X) . MX9(W)^T + bias )` with X[32,128], W[64,128], on one 4x4
stamp. Run with `python3 run.py`; the output is checked bit-exactly against a
NumPy MX9 emulation.

## The model this op replaces

A Quark MX9 model marks every MX tensor with a `com.amd.quark.BFPQuantizeDequantize`
node (`bfp_method="to_bfp_prime"`, `bit_width=16` = MX9, `axis=1`):

```
X -> BFP(MX9) --\
                 Gemm(transB=1, +bias) -> BFP(MX9) -> Y
W -> BFP(MX9) --/
```

All four nodes become one custom op. The BFP on the **input and weight** means
"compute this operand in MX9"; the BFP on the **output** means the result is
rounded to MX9. `axis=1` puts the 16-value blocks along K for X and W (the
reduction axis, which the MX matrix multiply requires) and along N for Y.

## What the op does

The custom-op boundary stays bf16 (there is no MX dtype for custom ops), so the
kernel converts in L1:

1. **Encode in place** (`bf16_to_mx9_in_place`): `load_v` 64 bf16 values ->
   `accum.from_vector` -> `to_vector<mx9>()` -> `fifo_st_push` + `fifo_st_flush`
   **after every push**. MX9 (72 B / 64 values) is smaller than bf16 (128 B), so
   the MX9 stream overwrites the front of the same buffer.
2. **Rounding:** the encode uses the global rounding mode, so the kernel sets
   `aie::rounding_mode::conv_even` first (the reset default is floor).
3. **Multiply:** `mac_4x16_16x16T` computes `C(4x16) += A(4x16) x B^T` -- MX has
   only the transposed form. A is one 64-value MX9 vector (4 rows x 16 K), B is
   256 values (16 output columns x 16 K) read as four 64-value pieces. MX9
   operands need lane interleaves: `T64_4x2` on A, `T64_8x2_lo/_hi` on the B
   pieces (`read_b_tile`). MX vectors are read back only through the load
   fifo: a `v64mx9_unaligned*` pointer and a `fifo_state_t`, `fifo_ld_fill`
   before a group of up to four `fifo_ld_pop`s.
4. **Build B** from the shuffled pieces as two `v128mx9` halves (`concat`),
   inserted into one `v256mx9`.
5. **Bias** is seeded into the fp32 accumulator.
6. **Output BFP:** `to_v64mx9` on the accumulator, then decode by multiplying
   with an MX9 identity B (`Y x I^T`). The identity is written as bf16 into the
   spare bias block and encoded together with the weights.

The tiling lays X out as `[mg][kb][4][16]` and W as `[kb][16][16]` in L1, so each
contiguous 64-value chunk is exactly one encode unit and one MMUL operand piece.

Next: [2_mx6_gemm](../2_mx6_gemm) shows what changes for MX6.
