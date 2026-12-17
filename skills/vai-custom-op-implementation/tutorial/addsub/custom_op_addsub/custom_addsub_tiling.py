# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Tiling for the addsub op: two inputs x, y and two outputs, sum and diff.

This example shows how a custom op writes several outputs. It is not tuned
for performance.

A core has a single output channel, so the outputs are split by column: the
first half of the columns compute sum = x + y, the other half diff = x - y.
Each half covers all N elements and fills its own L2 buffer, which is written
to its own output.
"""

from pathlib import Path

import tensor_expr


def _numel(shape: list[int]) -> int:
    n = 1
    for d in shape:
        n *= d
    return n


def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    stamp = tiling[0][0]
    ROWS = stamp.aie_core_rows
    COLS = stamp.aie_core_cols

    x, y = opInterface.operandInfo
    # The results follow the PDLL pattern: sum, then diff.
    sum_out, diff_out = opInterface.resultInfo

    N = _numel(x.getShape())
    in_dtype = x.getDType()
    out_dtype = sum_out.getDType()

    HALF = COLS // 2  # columns per output
    COL_CHUNK = N // HALF  # elements per input, per column
    SEG = COL_CHUNK // ROWS  # elements per core
    assert SEG * ROWS * HALF == N, "N must be divisible by ROWS * COLS / 2"

    l3_l2 = stamp.get_l3_to_l2_channels()
    l2_l1 = stamp.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.COLUMNS)
    l1_l2 = stamp.get_l1_to_l2_channels()
    # The outputs' L2 buffers are on mem tile 1; mem tile 2 drains them.
    l2_l3 = [
        ch for ch in stamp.get_l2_to_l3_channels() if ch.mem_tile_port.tile_col == 2
    ]

    # ---- inputs: DDR -> one L2 buffer [2, N], x in row 0 and y in row 1. ----
    xy_l2 = tensor_expr.TensorVar.make(
        locations=[tensor_expr.Location(0, 0, 0x0)], shape=[2, N], type=in_dtype
    )
    for i, info in enumerate((x, y)):
        stamp.set_l3_to_l2_transfer(
            l3_l2[i], info.getTensorVar().Reshape([N]), xy_l2.Slice(0, i, 1)
        )

    # ---- L2 -> L1: column c reads chunk c % HALF of both inputs. ----
    in_l1 = tensor_expr.TensorVar.make(
        [2, COL_CHUNK], in_dtype, tensor_expr.BufferingStrategy.DoubleBuffered
    )
    for col, channel in enumerate(l2_l1):
        chunk = xy_l2.Slice(1, (col % HALF) * COL_CHUNK, COL_CHUNK)
        stamp.set_l2_to_l1_transfer(channel, chunk, [in_l1] * ROWS)

    out_l1 = tensor_expr.TensorVar.make(
        [SEG], out_dtype, tensor_expr.BufferingStrategy.DoubleBuffered
    )
    stamp.set_kernel_arguments([in_l1, out_l1])
    stamp.set_kernel_function_name("addsub_kernel")
    stamp.set_kernel_impl(Path("custom_addsub.cpp"))
    stamp.set_kernel_params([SEG, COL_CHUNK, HALF, COLS])
    stamp.set_kernel_nb_calls(1)

    # ---- L1 -> L2: one buffer per output, filled by its half of the columns.
    out_l2 = [
        tensor_expr.TensorVar.make(
            locations=[tensor_expr.Location(1, 0, addr)],
            shape=[HALF * ROWS, SEG],
            type=out_dtype,
        )
        for addr in (0x0, 0x20000)
    ]
    for col, channel in enumerate(l1_l2):
        dst = out_l2[col // HALF].TileTo(index=0, numTiles=HALF * ROWS)
        first = (col % HALF) * ROWS
        stamp.set_l1_to_l2_transfer(
            channel, [out_l1] * ROWS, [dst[first + row] for row in range(ROWS)]
        )

    # ---- L2 -> DDR: each output from its own L2 buffer, on its own channel. ----
    for channel, buf, out in zip(l2_l3, out_l2, (sum_out, diff_out)):
        stamp.set_l2_to_l3_transfer(
            channel, buf.Reshape([N]), out.getTensorVar().Reshape([N])
        )
