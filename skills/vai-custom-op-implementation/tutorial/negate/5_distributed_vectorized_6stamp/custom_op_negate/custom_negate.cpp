// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <adf.h>
#include <aie_api/aie.hpp>

// loop pragmas: real `#pragma clang loop` on the AIE build, nothing on other
// front-ends (x86sim rejects them)
#if defined(__AIECC__)
#ifndef __STRINGIFY
#define __STRINGIFY(a) #a
#endif
#define AIE_LOOP_MIN_ITERATION_COUNT(x)                                        \
  _Pragma(__STRINGIFY(clang loop min_iteration_count(x)))
#define AIE_LOOP_MAX_ITERATION_COUNT(x)                                        \
  _Pragma(__STRINGIFY(clang loop max_iteration_count(x)))
#define AIE_LOOP_RANGE(a, ...)                                                 \
  AIE_LOOP_MIN_ITERATION_COUNT(a)                                              \
  __VA_OPT__(AIE_LOOP_MAX_ITERATION_COUNT(__VA_ARGS__))
#else
#define AIE_LOOP_MIN_ITERATION_COUNT(x)
#define AIE_LOOP_MAX_ITERATION_COUNT(x)
#define AIE_LOOP_RANGE(a, ...)
#endif

namespace custom_ops {

// lp_params: [t0, ifm_rows_factor]
static constexpr int custom_negate_kernel_lp_size = 2;

// bf16 lanes per vector op (64 B); the tile t0 is a multiple of it and every
// core tile starts on a 64 B boundary

// PERFORMANCE HINT: load addresses that are multiples of the load size allow
// aligned load_v (unaligned is slower)
static constexpr unsigned NEG_VEC = 32;

// IFM sits in bank a, OFM in bank b (L1 addresses chosen by the tiling)

// PERFORMANCE HINT: __restrict tells the compiler input and output never
// overlap, so loads need not wait for stores
template <typename dtype_ifm, typename dtype_ofm>
__attribute__((noinline)) void
custom_negate_kernel_core(const dtype_ifm __aie_dm_resource_a *__restrict in,
                          dtype_ofm __aie_dm_resource_b *__restrict out,
                          unsigned n_vec) {
  // PERFORMANCE HINT: the tiling makes t0 at least 8 vectors, so the loop can
  // be software-pipelined without a guard
  AIE_LOOP_RANGE(8, )
  // PERFORMANCE HINT: aie::neg on bf16 flips the sign bit of 32 lanes in one
  // vector op (exact, no rounding modes)
  for (unsigned v = 0; v < n_vec; ++v) {
    aie::store_v(out, aie::neg(aie::load_v<NEG_VEC>(in)));
    in += NEG_VEC;
    out += NEG_VEC;
  }
}

template <typename dtype_ifm, typename dtype_ofm>
__attribute__((noinline)) void custom_negate_kernel(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[custom_negate_kernel_lp_size]) {
  const uint32_t t0 = lp_params[0];
  const uint32_t ifm_rows_factor = lp_params[1];

  // a shared IFM buffer holds one tile per core row
  const uint16_t core_row = aie::tile::current().id().row % 4;

  // PERFORMANCE HINT: % by a run-time value is a slow library call (no
  // divider); the factor is a power of 2, use &
  custom_negate_kernel_core<dtype_ifm, dtype_ofm>(
      (const dtype_ifm __aie_dm_resource_a
           *__restrict)(ifm.data() + t0 * (core_row & (ifm_rows_factor - 1))),
      (dtype_ofm __aie_dm_resource_b *__restrict)(ofm.data()), t0 / NEG_VEC);
}

} // namespace custom_ops
