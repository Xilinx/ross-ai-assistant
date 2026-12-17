# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
from pathlib import Path

import tensor_expr

# ============================================================================
# What this tiling does
# ============================================================================
#
#   Y[M, N] = MX6( MX6(X)[M, K] . MX6(W)[N, K]^T + bias[N] )
#
# on one 4x4 stamp, in a single kernel call per core (everything fits in L1).
# Same tiling as 1_mx9_gemm except one thing: an X tile is 8 rows high, because
# one native MX6 load is 128 values = 8 rows x 16 (aie::mmul<8,16,16,mx6,mx6>).
#
# Operands (bf16 at the custom op boundary; the kernel converts to MX6 in L1):
#   ifm = X      [M, K]
#   wts = W_aug  [N, K + 16]   W in columns [0, K), bias in column K, zeros after
#   ofm = Y      [M, N]
#
# Work split: core (col c, row r) computes the Y block
#   rows    MC * c .. MC * (c + 1)   (MC = M / 4, split over the 4 columns)
#   columns 16 * r .. 16 * (r + 1)   (N = 4 x 16, split over the 4 rows)
# so it needs
#   * rows MC*c.. of X  -> the column broadcast: every core of column c gets them
#   * rows 16*r.. of W  -> the row broadcast: every core of row r gets them
#
# L1 layouts the kernel expects (see gemm13.cpp):
#   ifm [MC/8][K/16][8][16]  X as 8-row x 16-value tiles, one row group after another
#   wts [K/16 + 1][16][16]   W as 16-column x 16-value tiles, one K block after another
#   ofm [MC][16]
# The L2 -> L1 transfers below produce these layouts with Reshape + Transpose.

BLOCK = 16  # values sharing one MX exponent, along K
MMUL_ROWS = 8  # rows of X per MX6 matrix instruction (aie::mmul<8,16,16,mx6,mx6>)
MMUL_COLS = 16  # output columns per instruction


def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    phase = tiling[0][0]
    ROWS = phase.aie_core_rows
    COLS = phase.aie_core_cols

    ifm, wts, ofm = opInterface
    M, K = ifm.getPaddedShape()
    N, K_aug = wts.getPaddedShape()
    assert list(ofm.getPaddedShape()) == [M, N]
    assert (
        K % BLOCK == 0 and K_aug == K + BLOCK
    ), "W_aug is W plus one 16-wide bias block"
    assert M % (COLS * MMUL_ROWS) == 0 and N == ROWS * MMUL_COLS

    MC = M // COLS  # Y rows per core
    ROW_GROUPS = MC // MMUL_ROWS
    K_BLOCKS = K // BLOCK
    W_BLOCKS = K_aug // BLOCK

    def l2_buffer(memtile, shape, dtype):
        """A whole tensor in L2, single-buffered, at the start of `memtile`."""
        return tensor_expr.TensorVar.make(
            locations=[tensor_expr.Location(memtile, 0, 0)], shape=shape, type=dtype
        )

    def l1_buffer(shape, dtype):
        return tensor_expr.TensorVar.make(
            shape, dtype, tensor_expr.BufferingStrategy.SingleBuffered
        )

    def channel_on(channels, memtile):
        """The DMA channel on `memtile` (pick by location, never by list position)."""
        return [ch for ch in channels if ch.mem_tile_port.tile_col == memtile][0]

    # Memory tiles: X in 1 (fastest column-broadcast source), W in 3 (fastest
    # row-broadcast source), Y in 2. A channel reaches its own tile and the neighbours.
    ifm_l2 = l2_buffer(1, [M, K], ifm.getDType())
    wts_l2 = l2_buffer(3, [N, K_aug], wts.getDType())
    ofm_l2 = l2_buffer(2, [M, N], ofm.getDType())

    ifm_l1 = l1_buffer([ROW_GROUPS, K_BLOCKS, MMUL_ROWS, BLOCK], ifm.getDType())
    wts_l1 = l1_buffer([W_BLOCKS, MMUL_COLS, BLOCK], wts.getDType())
    ofm_l1 = l1_buffer([MC, MMUL_COLS], ofm.getDType())

    # 1. DDR -> L2: X and W, whole.
    l3_to_l2 = phase.get_l3_to_l2_channels()
    phase.set_l3_to_l2_transfer(channel_on(l3_to_l2, 0), ifm.getTensorVar(), ifm_l2)
    phase.set_l3_to_l2_transfer(channel_on(l3_to_l2, 2), wts.getTensorVar(), wts_l2)

    # 2. X -> column c: its MC rows, regrouped into 8-row x 16-value tiles.
    #    X[c, group, row, kblock, k] -> [c][group][kblock][row][k]
    x_tiles = ifm_l2.Reshape([COLS, ROW_GROUPS, MMUL_ROWS, K_BLOCKS, BLOCK]).Transpose(
        [0, 1, 3, 2, 4]
    )
    x_for_col = x_tiles.SpatialDistribute(dimension=0, tileCount=COLS)
    for col, ch in enumerate(
        phase.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.COLUMNS)
    ):
        phase.set_l2_to_l1_transfer(ch, x_for_col[col], ifm_l1)

    # 3. W -> row r: its 16 rows, regrouped into one 16x16 tile per K block.
    #    W[r, n, kblock, k] -> [r][kblock][n][k]
    w_tiles = wts_l2.Reshape([ROWS, MMUL_COLS, W_BLOCKS, BLOCK]).Transpose([0, 2, 1, 3])
    w_for_row = w_tiles.SpatialDistribute(dimension=0, tileCount=ROWS)
    for row, ch in enumerate(
        phase.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.ROWS)
    ):
        phase.set_l2_to_l1_transfer(ch, w_for_row[row], wts_l1)

    # 4. One kernel call per core.
    phase.set_kernel_arguments([ifm_l1, wts_l1, ofm_l1])
    phase.set_kernel_function_name("gemm13_kernel")
    phase.set_kernel_impl(Path("gemm13.cpp"))
    phase.set_kernel_params([MC, MMUL_COLS, K])
    phase.set_kernel_nb_calls(1)

    # 5. Each core's Y block -> its place in Y (in L2), then Y -> DDR.
    y_blocks = ofm_l2.SpatialDistribute2D(
        dimA=0, dimB=1, tileACount=COLS, tileBCount=ROWS
    )
    for col, ch in enumerate(phase.get_l1_to_l2_channels()):
        phase.set_l1_to_l2_transfer(ch, ofm_l1, y_blocks[col])
    phase.set_l2_to_l3_transfer(
        channel_on(phase.get_l2_to_l3_channels(), 2), ofm_l2, ofm.getTensorVar()
    )
