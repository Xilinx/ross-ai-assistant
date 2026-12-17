# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import tensor_expr

# ============================================================================
# What this tiling does
# ============================================================================
#
#   out = (A + B) * C   in two phases, with the intermediate kept in L2:
#
#     phase 0:  A, B (DDR) -> L2 -> L1 -> add_kernel -> L1 -> mid_l2 (L2)
#     phase 1:  mid_l2 (L2), C (DDR) -> L1 -> mul_kernel -> L1 -> L2 -> out (DDR)
#
# Same op and streaming as 0_l3_scratch, but A + B never goes to DDR.
#
# Streaming: every tensor is cut into ITERS chunks and each phase makes ITERS
# kernel calls, one chunk per call. A, B, C and out pass through small ping/pong
# "slabs" in L2 (one chunk each). A chunk is split over the 4 columns of cores
# and then over the 4 rows, so each core handles SEG values per call.
#
# The phase boundary: mid_l2 holds the WHOLE intermediate (768 KB here), because
# phase 1 starts only after phase 0 has finished. Using the same TensorVar in
# both phases makes it one L2 buffer shared by them; L2 keeps it across the
# boundary. It is filled once per run, so it is single-buffered and has no
# setTemporalIterations(); its leading ITERS dimension gives one transfer per call.
#
# L2 placement (512 KB per memory tile):
#   mem tile 0-1 : mid_l2 (768 KB: all of tile 0 and the first 256 KB of tile 1)
#   mem tile 1   : A slab, right after the end of mid_l2
#   mem tile 2   : B, C and out slabs
# A buffer may run on into the next memory tile; every DMA channel that touches a
# buffer must reach the tiles holding the part it accesses (see "DMA channels" below).

DIM = tensor_expr.DimensionSliceValue

ITERS = 48  # kernel calls per phase = chunks per tensor
MEMTILE_BYTES = 512 * 1024
SLOT = 0x4000  # bytes of one half of a ping/pong slab


def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    stamp = tiling[0]
    ROWS = stamp.get_overlay_info().aie_core_rows
    COLS = stamp.get_overlay_info().aie_core_cols
    stamp.create_phase()
    add_phase, mul_phase = stamp[0], stamp[1]

    a, b, c = opInterface.operandInfo
    out = opInterface.getResultInfo()
    dtype, out_dtype = a.getDType(), out.getDType()
    elem_bytes = tensor_expr.getOperandTypeSize(dtype)

    N = 1
    for d in a.getShape():
        N *= d
    CHUNK = N // ITERS  # values per kernel call, whole array
    SEG = CHUNK // (COLS * ROWS)  # values per kernel call, per core
    assert CHUNK * ITERS == N and SEG * COLS * ROWS == CHUNK

    # ------------------------------------------------------------------------
    # L1 (per core): two inputs and one output, ping/pong at fixed addresses
    # ------------------------------------------------------------------------
    def l1(ping, pong, shape, dt):
        return tensor_expr.TensorVar.make(
            locations=[tensor_expr.Location(ping), tensor_expr.Location(pong)],
            shape=shape,
            type=dt,
        )

    col_l1 = l1(0x0000, 0x2000, [ROWS, SEG], dtype)  # from the column broadcast
    row_l1 = l1(0x4000, 0x6000, [COLS, SEG], dtype)  # from the row broadcast
    out_l1 = l1(0x8000, 0x9000, [SEG], out_dtype)

    # ------------------------------------------------------------------------
    # L2: one slab per streamed tensor, plus mid_l2
    # ------------------------------------------------------------------------
    def slab(memtile, offset, dt):
        """One chunk of a streamed tensor, ping/pong, re-armed once per kernel call."""
        var = tensor_expr.TensorVar.make(
            locations=[
                tensor_expr.Location(memtile, 0, offset),
                tensor_expr.Location(memtile, 0, offset + SLOT),
            ],
            shape=[COLS, ROWS, SEG],
            type=dt,
        )
        var.setTemporalIterations(ITERS)
        return var

    mid_bytes = N * elem_bytes
    a_offset = mid_bytes - MEMTILE_BYTES  # mid_l2 ends here inside mem tile 1

    a_l2 = slab(1, a_offset, dtype)
    b_l2 = slab(2, 0 * 2 * SLOT, dtype)
    c_l2 = slab(2, 1 * 2 * SLOT, dtype)
    out_l2 = slab(2, 2 * 2 * SLOT, out_dtype)
    mid_l2 = tensor_expr.TensorVar.make(
        locations=[tensor_expr.Location(0, 0, 0)],
        shape=[ITERS, COLS, ROWS, SEG],
        type=dtype,
    )

    # ------------------------------------------------------------------------
    # DMA channels: a channel sits on one memory tile and reaches only that tile
    # and its neighbours. The broadcast and gather channels are fixed by the
    # overlay, so mid_l2 and the slabs are placed where those reach.
    # ------------------------------------------------------------------------
    def channel_on(channels, memtile):
        """The DMA channel on `memtile` (pick by location, never by list position)."""
        return [ch for ch in channels if ch.mem_tile_port.tile_col == memtile][0]

    # ------------------------------------------------------------------------
    # Transfers
    # ------------------------------------------------------------------------
    def load(phase, tensor, dst, memtile):
        """DDR -> dst through the channel on `memtile`, one chunk per kernel call."""
        ch = channel_on(phase.get_l3_to_l2_channels(), memtile)
        phase.set_l3_to_l2_transfer(
            ch, tensor.getTensorVar().Reshape([N]).TileBy([CHUNK]), dst.Reshape([CHUNK])
        )

    def broadcast(phase, col_src, row_src):
        """Column c gets col_src(c) into col_l1; row r gets row r of row_src into row_l1."""
        col_chs = phase.get_l2_to_l1_channels(
            broadcast=tensor_expr.broadcast_on.COLUMNS
        )
        row_chs = phase.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.ROWS)
        for col, ch in enumerate(col_chs):
            phase.set_l2_to_l1_transfer(ch, col_src(col), [col_l1] * ROWS)
        for row, ch in enumerate(row_chs):
            phase.set_l2_to_l1_transfer(ch, row_src.Slice(1, row, 1), [row_l1] * COLS)

    def gather(phase, dst_for):
        """Core (col, row) writes its out_l1 to dst_for(col, row)."""
        for col, ch in enumerate(phase.get_l1_to_l2_channels()):
            phase.set_l1_to_l2_transfer(
                ch, [out_l1] * ROWS, [dst_for(col, row) for row in range(ROWS)]
            )

    def kernel(phase, name, impl):
        phase.set_kernel_arguments([col_l1, row_l1, out_l1])
        phase.set_kernel_function_name(name)
        phase.set_kernel_impl(impl)
        phase.set_kernel_params([SEG])
        phase.set_kernel_nb_calls(ITERS)

    # ------------------------------------------------------------------------
    # Phase 0: mid = A + B. Call `it` writes chunk `it` of mid_l2.
    # ------------------------------------------------------------------------
    load(
        add_phase, a, a_l2, 0
    )  # a_l2 is in mem tile 1: no DDR channel there, tile 0's reaches it
    load(add_phase, b, b_l2, 2)
    broadcast(add_phase, lambda col: a_l2.Slice(index=0, offset=col, length=1), b_l2)
    kernel(add_phase, "add_kernel", "custom_addmul_add.cpp")
    gather(add_phase, lambda col, row: mid_l2.Slice({1: DIM(col, 1), 2: DIM(row, 1)}))

    # ------------------------------------------------------------------------
    # Phase 1: out = mid * C. Call `it` reads chunk `it` of mid_l2 back from L2.
    # ------------------------------------------------------------------------
    load(mul_phase, c, c_l2, 2)
    broadcast(mul_phase, lambda col: mid_l2.Slice(index=1, offset=col, length=1), c_l2)
    kernel(mul_phase, "mul_kernel", "custom_addmul_mul.cpp")
    gather(mul_phase, lambda col, row: out_l2.Slice({0: DIM(col, 1), 1: DIM(row, 1)}))
    mul_phase.set_l2_to_l3_transfer(
        channel_on(mul_phase.get_l2_to_l3_channels(), 2),
        out_l2.Reshape([CHUNK]),
        out.getTensorVar().Reshape([N]).TileBy([CHUNK]),
    )
