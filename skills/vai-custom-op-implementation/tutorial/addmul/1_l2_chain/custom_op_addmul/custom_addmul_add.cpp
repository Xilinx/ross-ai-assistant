// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <adf.h>
#include <aie_api/aie.hpp>

namespace custom_ops {

static constexpr int add_kernel_lp_size = 1;

// Phase 0 of the two-phase addmul op: t = A + B.
//
// A arrives on the column broadcast as [ROWS, SEG] -- this core takes row
// `core_row`. B arrives on the row broadcast as [COLS, SEG] -- this core takes
// column `core_col`. Both name the same global elements.
//
// The result is a plain [SEG] tile, which the tiling gathers into an L2 buffer
// that phase 1 reads directly.
template <typename dtype_a, typename dtype_b, typename dtype_ofm>
__attribute__((noinline)) void
add_kernel(adf::input_buffer_conf<dtype_a, adf::bpc_sync_0d> &__restrict a_in,
           adf::input_buffer_conf<dtype_b, adf::bpc_sync_0d> &__restrict b_in,
           adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
           const uint32_t (&lp_params)[add_kernel_lp_size]) {
  // The core's default rounding mode is floor; round the bf16 result to nearest
  // even.
  aie::set_rounding(aie::rounding_mode::conv_even);
  const uint32_t SEG = lp_params[0];

  const uint16_t core_row = aie::tile::current().id().row % 4;
  const uint16_t core_col = aie::tile::current().id().col % 4;

  auto *a = (dtype_a *__restrict)a_in.data() + SEG * core_row;
  auto *b = (dtype_b *__restrict)b_in.data() + SEG * core_col;
  auto *out = (dtype_ofm *__restrict)ofm.data();

  for (unsigned i = 0; i < SEG; ++i)
    out[i] = (dtype_ofm)(a[i] + b[i]);
}

} // namespace custom_ops
