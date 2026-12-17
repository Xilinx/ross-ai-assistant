// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <adf.h>
#include <aie_api/aie.hpp>

namespace custom_ops {

// lp_params: [t0, ifm_rows_factor, wts_cols_factor]
static constexpr int custom_mul_kernel_lp_size = 3;

// bf16 lanes of the multiply (64 B, native width); the tile t0 is a multiple of
// it and 64 B aligned

// PERFORMANCE HINT: load addresses that are multiples of the load size allow
// aligned load_v (unaligned is slower)
static constexpr unsigned MUL_VEC = 32;

// IFM sits in bank a, WTS in bank b and OFM in bank c (L1 addresses chosen by
// the tiling)

// PERFORMANCE HINT: __restrict plus a distinct __aie_dm_resource bank per
// pointer lets both loads issue in one cycle
template <typename dtype_ifm, typename dtype_wts, typename dtype_ofm>
__attribute__((noinline)) void
custom_mul_kernel_core(const dtype_ifm __aie_dm_resource_a *__restrict a_in,
                       const dtype_wts __aie_dm_resource_b *__restrict b_in,
                       dtype_ofm __aie_dm_resource_c *__restrict out,
                       uint32_t n_vec) {
  for (uint32_t i = 0; i < n_vec; ++i) {
    // bf16 x bf16 into an fp32 accumulator, rounded back to bf16
    aie::store_v(
        out, aie::mul(aie::load_v<MUL_VEC>(a_in), aie::load_v<MUL_VEC>(b_in))
                 .template to_vector<dtype_ofm>());
    a_in += MUL_VEC;
    b_in += MUL_VEC;
    out += MUL_VEC;
  }
}

template <typename dtype_ifm, typename dtype_wts, typename dtype_ofm>
__attribute__((noinline)) void custom_mul_kernel(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::input_buffer_conf<dtype_wts, adf::bpc_sync_0d> &__restrict wts,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[custom_mul_kernel_lp_size]) {
  // fp32 -> bf16: saturate, round half to even; PERFORMANCE HINT: core-wide
  // modes, set once per core (static flag)
  static bool modes_set = false;
  if (!modes_set) {
    aie::tile::current().set_saturation(aie::saturation_mode::saturate);
    aie::tile::current().set_rounding(aie::rounding_mode::conv_even);
    modes_set = true;
  }

  const uint32_t t0 = lp_params[0];
  const uint32_t ifm_rows_factor = lp_params[1];
  const uint32_t wts_cols_factor = lp_params[2];

  // a shared IFM buffer holds one tile per core row, a shared WTS buffer one
  // per core column
  const uint16_t core_row = aie::tile::current().id().row % 4;
  const uint16_t core_col = aie::tile::current().id().col % 4;

  // PERFORMANCE HINT: % by a run-time value is a slow library call (no
  // divider); factors are powers of 2, use &
  custom_mul_kernel_core<dtype_ifm, dtype_wts, dtype_ofm>(
      (const dtype_ifm __aie_dm_resource_a
           *__restrict)(ifm.data() + t0 * (core_row & (ifm_rows_factor - 1))),
      (const dtype_wts __aie_dm_resource_b
           *__restrict)(wts.data() + t0 * (core_col & (wts_cols_factor - 1))),
      (dtype_ofm __aie_dm_resource_c *__restrict)(ofm.data()), t0 / MUL_VEC);
}

} // namespace custom_ops
