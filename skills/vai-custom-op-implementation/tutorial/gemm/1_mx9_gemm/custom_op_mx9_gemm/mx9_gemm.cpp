// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <adf.h>
#include <aie_api/aie.hpp>

#ifndef __X86SIM__
#define AIE_LOOP_NO_UNROLL _Pragma("clang loop unroll(disable)")
#else
#define AIE_LOOP_NO_UNROLL
#endif

namespace custom_ops {

// ============================================================================
// What this kernel computes
// ============================================================================
//
//   Y = MX9( MX9(X) . MX9(W)^T + bias )
//
// MX9 is block floating point: 16 values share one 8-bit exponent. "MX9(T)"
// means "round T to MX9 and back" (what the Quark BFP node does). X and W are
// blocked along K, the reduction axis; Y is blocked along N.
//
// Each core produces one output block: MC rows x 16 columns of Y.
//
// Steps:
//   1. Read the bias and start every accumulator from it.
//   2. Write a 16x16 identity matrix into the spare weight block (used in 6).
//   3. Convert X and W from bf16 to MX9, in place.
//   4. For every group of 4 output rows, multiply-accumulate over K with the
//      MX9 matrix instruction.
//   5. Round the fp32 result to MX9 (the output BFP node).
//   6. Convert it back to bf16 by multiplying with the MX9 identity.
//
// L1 buffers (the tiling lays them out this way):
//   ifm : bf16 [MC/4][K/16][4][16]  X as 4-row x 16-value tiles, one row group
//                                   after another
//   wts : bf16 [K/16 + 1][16][16]   W as 16-column x 16-value tiles per K
//   block;
//                                   the extra last block holds the bias
//                                   (column 0) and later the identity
//   ofm : bf16 [MC][16]
//
// lp_params: [0] = MC (output rows of this core), [1] = 16, [2] = K.
static constexpr int mx9_gemm_kernel_lp_size = 3;

// ============================================================================
// Sizes
// ============================================================================

static constexpr unsigned BLOCK = 16;    // values sharing one MX exponent
static constexpr unsigned MMUL_ROWS = 4; // rows of A per MX9 matrix instruction
static constexpr unsigned MMUL_COLS =
    16;                             // columns of B (= outputs) per instruction
static constexpr unsigned VEC = 64; // values in one native MX9 vector
static constexpr unsigned VEC_BYTES =
    72; // 64 MX9 values in memory (4 blocks x 18 B)
static constexpr unsigned B_PIECES =
    MMUL_COLS * BLOCK / VEC; // 4 vectors per B tile

// ============================================================================
// Helpers
// ============================================================================

// MX9 data `bytes` bytes into a buffer. MX vectors are 72 B, not a power of
// two, so they are read and written only through the load / store fifo, never
// with plain loads and stores.
static inline v64mx9_unaligned *mx9_at(bfloat16 *base, unsigned bytes) {
  return (v64mx9_unaligned *)((char *)base + bytes);
}

// Convert `count` chunks of 64 bf16 values to MX9 and write them over the start
// of the same buffer. This is safe front to back because MX9 is smaller:
// chunk i is read from bytes [128 i, 128 i + 128) and written to [72 i, 72 i +
// 72).
static inline void bf16_to_mx9_in_place(bfloat16 *buf, unsigned count) {
  v64mx9_unaligned *out = (v64mx9_unaligned *)buf;
  fifo_state_t store;
  store.pos = 0;
  AIE_LOOP_NO_UNROLL
  for (unsigned i = 0; i < count; ++i) {
    // MX encoding goes through an accumulator.
    aie::accum<accfloat, VEC> acc;
    acc.from_vector(aie::load_v<VEC>(buf + i * VEC));
    // MX vectors are not a power of two in size, so they are stored with the
    // store fifo. A 72 B push is bigger than the 64 B store word: flush after
    // every push or later chunks are lost.
    fifo_st_push(out, acc.to_vector<mx9>().to_native(), store);
    fifo_st_flush(out, store);
  }
}

// Read the next B tile (16 columns x 16 K values = four 64-value pieces) and
// arrange it the way the matrix instruction expects.
//   - One fifo_ld_fill tops up the load fifo for the four pops that follow.
//   - The pieces must be interleaved with the T64_8x2 lo/hi shuffles.
//   - The 256-value operand is built from two 128-value halves.
static inline v256mx9 read_b_tile(v64mx9_unaligned *&p, fifo_state_t &fifo) {
  fifo_ld_fill(p, fifo);
  const v64mx9 b0 = fifo_ld_pop(p, fifo);
  const v64mx9 b1 = fifo_ld_pop(p, fifo);
  const v64mx9 b2 = fifo_ld_pop(p, fifo);
  const v64mx9 b3 = fifo_ld_pop(p, fifo);
  v128mx9 lo =
      ::concat(::shuffle(b0, b1, T64_8x2_lo), ::shuffle(b2, b3, T64_8x2_lo));
  v128mx9 hi =
      ::concat(::shuffle(b0, b1, T64_8x2_hi), ::shuffle(b2, b3, T64_8x2_hi));
  return ::insert(::insert(::undef_v256mx9(), 0, lo), 1, hi);
}

// acc(4x16, fp32) += A(4x16) x B^T. MX has only this transposed form. The A
// operand must be interleaved with the T64_4x2 shuffle first.
static inline v64accfloat mx9_multiply_add(v64accfloat acc, v64mx9 a,
                                           v256mx9 b) {
  return ::mac_4x16_16x16T(::shuffle(a, T64_4x2), b, acc);
}

// The bias sits in column 0 of the extra weight block, one value per output
// column. Return it repeated for all 4 rows of an accumulator tile.
static inline v64accfloat read_bias(const bfloat16 *extra_block) {
  aie::vector<bfloat16, MMUL_COLS> bias;
  for (unsigned n = 0; n < MMUL_COLS; ++n)
    bias.set(extra_block[n * BLOCK], n);
  aie::accum<accfloat, VEC> acc;
  acc.from_vector(aie::concat(bias, bias, bias, bias));
  return acc.to_native();
}

// Overwrite the extra weight block with a 16x16 identity (row n = e_n). Once
// converted to MX9 together with the weights, it is used to turn MX9 results
// back into numbers (see round_output_to_mx9). It lives in memory rather than
// registers to stay within the stack budget.
static inline void write_identity(bfloat16 *extra_block) {
  for (unsigned n = 0; n < MMUL_COLS; ++n) {
    aie::vector<bfloat16, BLOCK> row = aie::zeros<bfloat16, BLOCK>();
    row.set((bfloat16)1.0f, n);
    aie::store_v(extra_block + n * BLOCK, row);
  }
}

// Output BFP node: round the fp32 result to MX9, then read it back as bf16.
// There is no direct MX -> float decode that works, so multiply by the MX9
// identity: Y x I^T = Y.
static inline aie::vector<bfloat16, VEC> round_output_to_mx9(v64accfloat acc,
                                                             v256mx9 identity) {
  const v64mx9 y_mx9 = ::to_v64mx9(acc);
  aie::accum<accfloat, VEC> y(
      ::mul_4x16_16x16T(::shuffle(y_mx9, T64_4x2), identity));
  return y.to_vector<bfloat16>();
}

// ============================================================================
// Kernel
// ============================================================================

template <typename dtype_ifm, typename dtype_wts, typename dtype_ofm>
__attribute__((noinline)) void mx9_gemm_kernel(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::input_buffer_conf<dtype_wts, adf::bpc_sync_0d> &__restrict wts,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[mx9_gemm_kernel_lp_size]) {
  // MX encoding rounds with the global rounding mode; the reset default is
  // floor, the BFP node rounds to nearest even.
  aie::set_rounding(aie::rounding_mode::conv_even);
  aie::set_saturation(aie::saturation_mode::saturate);

  const uint32_t rows = lp_params[0];             // MC
  const uint32_t k_blocks = lp_params[2] / BLOCK; // K / 16
  const uint32_t row_groups = rows / MMUL_ROWS;   // MC / 4

  bfloat16 *x = (bfloat16 *)ifm.data();
  bfloat16 *w = (bfloat16 *)wts.data();
  bfloat16 *y = (bfloat16 *)ofm.data();
  bfloat16 *extra_block = w + k_blocks * MMUL_COLS * BLOCK;

  // 1. Bias, as the starting value of every accumulator.
  const v64accfloat bias = read_bias(extra_block);

  // 2. Identity matrix in the extra block (the bias has been read already).
  write_identity(extra_block);

  // 3. bf16 -> MX9, in place. Each X tile becomes one 72 B vector; each W tile
  //    (and the identity) becomes four, i.e. 288 B.
  bf16_to_mx9_in_place(x, row_groups * k_blocks);
  bf16_to_mx9_in_place(w, (k_blocks + 1) * B_PIECES);
  const unsigned identity_offset = k_blocks * B_PIECES * VEC_BYTES;

  for (unsigned g = 0; g < row_groups; ++g) {
    // 4. Rows 4g..4g+3: walk K, one MX9 matrix instruction per K block.
    v64mx9_unaligned *x_tiles = mx9_at(x, g * k_blocks * VEC_BYTES);
    v64mx9_unaligned *w_tiles = mx9_at(w, 0);
    fifo_state_t x_fifo, w_fifo;
    x_fifo.pos = 0;
    w_fifo.pos = 0;
    v64accfloat acc = bias;
    AIE_LOOP_NO_UNROLL
    for (unsigned kb = 0; kb < k_blocks; ++kb) {
      fifo_ld_fill(x_tiles, x_fifo);
      const v64mx9 a = fifo_ld_pop(x_tiles, x_fifo);
      acc = mx9_multiply_add(acc, a, read_b_tile(w_tiles, w_fifo));
    }

    // 5 + 6. Round to MX9 and store as bf16.
    v64mx9_unaligned *identity_tile = mx9_at(w, identity_offset);
    fifo_state_t identity_fifo;
    identity_fifo.pos = 0;
    const v256mx9 identity = read_b_tile(identity_tile, identity_fifo);
    aie::store_v(y + g * VEC, round_output_to_mx9(acc, identity));
  }
}

} // namespace custom_ops
