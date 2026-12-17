// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

// The cores of the first half of the columns compute sum = x + y, the others
// diff = x - y. Each core gets its column's chunk of both inputs as
// [2, COL_CHUNK] (x then y) and writes SEG results for its row.

#include <adf.h>
#include <aie_api/aie.hpp>

namespace custom_ops {

static constexpr int addsub_kernel_lp_size = 4;

template <typename dtype_ifm, typename dtype_ofm>
__attribute__((noinline)) void addsub_kernel(
    adf::input_buffer_conf<dtype_ifm, adf::bpc_sync_0d> &__restrict ifm,
    adf::output_buffer_conf<dtype_ofm, adf::bpc_sync_0d> &__restrict ofm,
    const uint32_t (&lp_params)[addsub_kernel_lp_size]) {
  const uint32_t SEG = lp_params[0];       // elements this core produces
  const uint32_t COL_CHUNK = lp_params[1]; // elements per input, per column
  const uint32_t HALF = lp_params[2];      // number of sum columns
  const uint32_t COLS = lp_params[3];      // columns in the stamp

  const uint16_t row = aie::tile::current().id().row;
  const uint16_t col = (uint16_t)(aie::tile::current().id().col % COLS);
  const dtype_ifm *__restrict x = ifm.data() + SEG * row;
  const dtype_ifm *__restrict y = ifm.data() + COL_CHUNK + SEG * row;
  dtype_ofm *__restrict out = ofm.data();

  if (col < HALF) {
    for (uint32_t i = 0; i < SEG; ++i)
      out[i] = x[i] + y[i];
  } else {
    for (uint32_t i = 0; i < SEG; ++i)
      out[i] = x[i] - y[i];
  }
}

} // namespace custom_ops
