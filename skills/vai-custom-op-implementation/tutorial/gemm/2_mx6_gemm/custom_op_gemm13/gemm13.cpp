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
//   Y = MX6( MX6(X) . MX6(W)^T + bias )      (step 0's op with MX6 instead of
//   MX9)
//
// MX6 keeps 16 values per shared exponent but only 4 magnitude bits per value
// (12 B per block instead of 18). Each core produces MC rows x 16 columns of Y.
//
// What differs from MX9:
//   * One native MX6 load is 128 values = 8 rows x 16, so A tiles are 8 rows.
//   * The MX6 matrix instruction needs no operand shuffles, so the AIE API
//     aie::mmul<8,16,16,mx6,mx6> can be used directly.
//
// Steps:
//   1. Read the bias and start the accumulator from it.
//   2. Write a 16x16 identity into the spare weight block (used in 5).
//   3. Convert X and W from bf16 to MX6, in place.
//   4. For every 8 output rows, multiply-accumulate over K.
//   5. Round to MX6 and convert back to bf16 with the MX6 identity.
//
// L1 buffers (the tiling lays them out this way):
//   ifm : bf16 [MC/8][K/16][8][16]  X as 8-row x 16-value tiles
//   wts : bf16 [K/16 + 1][16][16]   W as 16-column tiles per K block; the extra
//                                   block holds the bias (column 0), then the
//                                   identity
//   ofm : bf16 [MC][16]
//
// lp_params: [0] = MC (output rows of this core), [1] = 16, [2] = K.
static constexpr int gemm13_kernel_lp_size = 3;

// ============================================================================
// Sizes
// ============================================================================

static constexpr unsigned BLOCK = 16;     // values sharing one MX exponent
static constexpr unsigned MMUL_ROWS = 8;  // rows per aie::mmul<8,16,16,mx6,mx6>
static constexpr unsigned MMUL_COLS = 16; // columns of B (= outputs)
static constexpr unsigned VEC = 64;       // values in one 4-row MX6 vector
static constexpr unsigned VEC_BYTES =
    48; // 64 MX6 values in memory (4 blocks x 12 B)
static constexpr unsigned B_PIECES =
    MMUL_COLS * BLOCK / VEC; // 4 x 64 values per B tile
static constexpr unsigned B_TILE_BYTES = B_PIECES * VEC_BYTES; // 192 B

// ============================================================================
// Helpers
// ============================================================================

// Convert `count` chunks of 64 bf16 values to MX6 and write them over the start
// of the same buffer (safe front to back: 48 B written per 128 B read).
static inline void bf16_to_mx6_in_place(bfloat16 *buf, unsigned count) {
  v64mx6_unaligned *out = (v64mx6_unaligned *)buf;
  fifo_state_t store;
  store.pos = 0;
  AIE_LOOP_NO_UNROLL
  for (unsigned i = 0; i < count; ++i) {
    aie::accum<accfloat, VEC> acc;
    acc.from_vector(aie::load_v<VEC>(buf + i * VEC));
    fifo_st_push(out, acc.to_vector<mx6>().to_native(), store);
    fifo_st_flush(out, store);
  }
}

// Reads native 128-value MX6 vectors (96 B) through the load fifo. One fill
// covers two 96 B pops.
struct Mx6Reader {
  v128mx6_unaligned *p;
  fifo_state_t fifo;
  unsigned pops = 0;

  Mx6Reader(bfloat16 *base, unsigned bytes) {
    p = (v128mx6_unaligned *)((char *)base + bytes);
    fifo.pos = 0;
  }
  v128mx6 pop() {
    if (pops++ % 2 == 0)
      fifo_ld_fill(p, fifo);
    return fifo_ld_pop(p, fifo);
  }
};

// One 16x16 B tile = two consecutive 128-value reads joined with concat
// (inserting 64-value pieces into a 256-value MX6 vector does not compile).
static inline v256mx6 read_b_tile(Mx6Reader &reader) {
  const v128mx6 lo = reader.pop();
  const v128mx6 hi = reader.pop();
  return ::concat(lo, hi);
}

// Output BFP node: round a 4x16 fp32 tile to MX6, then read it back as bf16 by
// multiplying with the MX6 identity (the direct MX6 -> float decode does not
// link).
static inline void store_rounded_to_mx6(v64accfloat acc, v256mx6 identity,
                                        bfloat16 *dst) {
  const v64mx6 y_mx6 = ::to_v64mx6(acc);
  aie::accum<accfloat, VEC> y(
      ::mul_4x16_16x16T(::set_v128mx6(0, y_mx6), identity));
  aie::store_v(dst, y.to_vector<bfloat16>());
}

// ============================================================================
// Kernel
// ============================================================================

template <typename dtype_ifm, typename dtype_wts, typename dtype_ofm>
__attribute__((noinline)) void gemm13_kernel(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::input_buffer_conf<dtype_wts, adf::bpc_sync_0d> &__restrict wts,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[gemm13_kernel_lp_size]) {
  // MX encoding rounds with the global rounding mode (reset default: floor).
  aie::set_rounding(aie::rounding_mode::conv_even);
  aie::set_saturation(aie::saturation_mode::saturate);

  const uint32_t rows = lp_params[0];             // MC
  const uint32_t k_blocks = lp_params[2] / BLOCK; // K / 16

  bfloat16 *x = (bfloat16 *)ifm.data();
  bfloat16 *w = (bfloat16 *)wts.data();
  bfloat16 *y = (bfloat16 *)ofm.data();
  bfloat16 *extra_block = w + k_blocks * MMUL_COLS * BLOCK;

  // 1. Bias (column 0 of the extra block), repeated for all 8 accumulator rows.
  aie::vector<bfloat16, MMUL_COLS> bias_row;
  for (unsigned n = 0; n < MMUL_COLS; ++n)
    bias_row.set(extra_block[n * BLOCK], n);
  aie::accum<accfloat, 2 * VEC> bias;
  bias.from_vector(aie::concat(bias_row, bias_row, bias_row, bias_row, bias_row,
                               bias_row, bias_row, bias_row));

  // 2. Identity in the extra block (row n = e_n); the bias has been read.
  for (unsigned n = 0; n < MMUL_COLS; ++n) {
    aie::vector<bfloat16, BLOCK> row = aie::zeros<bfloat16, BLOCK>();
    row.set(bfloat16(1.0f), n);
    aie::store_v(extra_block + n * BLOCK, row);
  }

  // 3. bf16 -> MX6, in place. Each 4-row X piece and each quarter of a W tile
  //    (and of the identity) is one 64-value chunk.
  bf16_to_mx6_in_place(x, rows / 4 * k_blocks);
  bf16_to_mx6_in_place(w, (k_blocks + 1) * B_PIECES);

  Mx6Reader identity_reader(w, k_blocks * B_TILE_BYTES);
  const v256mx6 identity = read_b_tile(identity_reader);

  // 4. For each 8-row group: one 128-value A read and one B tile per K block.
  using MMUL = aie::mmul<MMUL_ROWS, BLOCK, MMUL_COLS, mx6, mx6>;
  for (unsigned g = 0; g < rows / MMUL_ROWS; ++g) {
    Mx6Reader x_tiles(x, g * k_blocks * 2 * VEC_BYTES);
    Mx6Reader w_tiles(w, 0);
    MMUL acc(bias);
    AIE_LOOP_NO_UNROLL
    for (unsigned kb = 0; kb < k_blocks; ++kb) {
      aie::block_vector<mx6, 128> a(x_tiles.pop());
      aie::block_vector<mx6, 256> b(read_b_tile(w_tiles));
      acc.mac(a, aie::op_transpose(b)); // MX has only the A x B^T form
    }

    // 5. Round to MX6 and store as bf16, one 4-row half at a time.
    aie::accum<accfloat, 2 * VEC> result = acc.to_accum();
    store_rounded_to_mx6(result.extract<VEC>(0), identity, y + g * 2 * VEC);
    store_rounded_to_mx6(result.extract<VEC>(1), identity,
                         y + g * 2 * VEC + VEC);
  }
}

} // namespace custom_ops
