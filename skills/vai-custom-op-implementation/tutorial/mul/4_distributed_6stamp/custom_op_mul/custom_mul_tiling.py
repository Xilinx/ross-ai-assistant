# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import math
from pathlib import Path

import tensor_expr


# DDR is viewed as [stamp, rotation, core_col, core_row, tile]: a broadcast down core columns, b along rows.
def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    ifm, wts, ofm = opInterface

    assert ifm.getPaddedShape() == wts.getPaddedShape(), "Operands shapes mismatch"
    assert ifm.getPaddedShape() == ofm.getPaddedShape(), "Operand/result mismatch"

    # Overlay geometry: all stamps have the same core grid.
    n_stamps = len(tiling)
    n_rows = tiling[0][0].aie_core_rows
    n_cols = tiling[0][0].aie_core_cols
    n_cores = n_rows * n_cols

    dtype = ifm.getDType()
    elem_bytes = tensor_expr.getOperandTypeSize(dtype)
    assert elem_bytes == 2, "The kernel multiplies bfloat16 vectors"

    # Every core of every stamp gets the same share of the elements.
    size = math.prod(ifm.getPaddedShape())
    per_stamp = size // n_stamps
    per_core = per_stamp // n_cores
    assert (
        per_core * n_cores * n_stamps == size
    ), f"{size} elements do not divide over {n_stamps} stamps x {n_cores} cores"

    # Tiles are whole 32-lane (64 B) vectors; each L1 buffer gets its own 16 KB bank to avoid bank conflicts.
    VEC = 32
    L1_BANK_BYTES = 0x4000
    L1_OFM_BYTES = 0x2000  # bank C up to the stack/heap region at 0xA000
    L2_BUDGET_BYTES = 0x40000  # per L2 buffer, ping + pong
    ALIGN = 64  # AIE2PS buffer address alignment (77-6653)

    def align_up(nbytes: int) -> int:
        return -(-nbytes // ALIGN) * ALIGN

    def fits(tile_size: int) -> bool:
        tile_bytes = tile_size * elem_bytes
        return (
            2 * align_up(max(n_rows, n_cols) * tile_bytes) <= L1_BANK_BYTES
            and 2 * align_up(tile_bytes) <= L1_OFM_BYTES
            and 2 * align_up(n_cores * tile_bytes) <= L2_BUDGET_BYTES
        )

    # Largest fitting tile that leaves >= 2 rotations, so DMA of one overlaps compute of the other.
    candidates = [
        t for t in range(VEC, per_core // 2 + 1, VEC) if per_core % t == 0 and fits(t)
    ]
    assert candidates, f"No tile size for {per_core} elements per core"
    tile_size = max(candidates)
    rotations = per_core // tile_size
    l2_size = n_cores * tile_size
    l2_bytes = align_up(l2_size * elem_bytes)  # ping-to-pong stride

    # L2 memtiles (stamp-relative): a and the result on 1 (column broadcast, reached by every L2->DDR DMA), b on 3.
    a_memtile, b_memtile, out_memtile = 1, 3, 1

    # A memtile DMA port reaches its own memtile and its neighbours (tile_col is stamp-relative).
    def reaching(channels, memtile: int) -> list:
        return [ch for ch in channels if abs(ch.mem_tile_port.tile_col - memtile) <= 1]

    # Each channel moves an equal share of the core columns, so use the largest count dividing n_cols.
    def usable(channels: list) -> list:
        return channels[
            : max(k for k in range(1, len(channels) + 1) if n_cols % k == 0)
        ]

    # DDR views: this stamp's slice as [rotation, core_col, core_row * tile]; channel c moves its columns.
    def stamp_piece(operand, stamp_idx: int, c: int, n_pieces: int):
        width = n_cols // n_pieces
        ddr = operand.getTensorVar().Reshape(
            [n_stamps, rotations, n_cols, n_rows * tile_size]
        )
        return ddr[stamp_idx].Slice(1, c * width, width)

    def l2_piece(buf, c: int, n_pieces: int):
        width = n_cols // n_pieces
        return buf.Slice(0, c * width, width)

    # Ping/pong buffers: L2 back to back from a memtile offset, L1 at the start of a bank; pongs 64 B aligned.
    def l2_buffer(memtile: int, operand, base: int = 0) -> tensor_expr.TensorVar:
        buf = tensor_expr.TensorVar.make(
            locations=[
                tensor_expr.Location(memtile, 0, base),
                tensor_expr.Location(memtile, 0, base + l2_bytes),
            ],
            shape=[n_cols, n_rows, tile_size],
            type=operand.getDType(),
        )
        buf.setTemporalIterations(rotations)
        return buf

    def l1_buffer(bank: int, nb_tiles: int, operand) -> tensor_expr.TensorVar:
        base = bank * L1_BANK_BYTES
        stride = align_up(nb_tiles * tile_size * elem_bytes)
        return tensor_expr.TensorVar.make(
            [tensor_expr.Location(base), tensor_expr.Location(base + stride)],
            [nb_tiles * tile_size],
            operand.getDType(),
        )

    for stamp_idx in range(n_stamps):
        phase = tiling[stamp_idx][0]

        ifm_l2 = l2_buffer(a_memtile, ifm)
        wts_l2 = l2_buffer(b_memtile, wts)
        ofm_l2 = l2_buffer(out_memtile, ofm, 2 * l2_bytes)

        # L1: a column of a tiles (bank A), a row of b tiles (bank B), the core's result tile (bank C).
        ifm_l1 = l1_buffer(0, n_rows, ifm)
        wts_l1 = l1_buffer(1, n_cols, wts)
        ofm_l1 = l1_buffer(2, 1, ofm)

        # DDR -> L2 over every channel: b takes those reaching its memtile, a the remaining ones reaching its own.
        l3_l2 = phase.get_l3_to_l2_channels()
        b_chs = usable(reaching(l3_l2, b_memtile))
        a_chs = usable([ch for ch in reaching(l3_l2, a_memtile) if ch not in b_chs])
        for operand, buf, chs in ((ifm, ifm_l2, a_chs), (wts, wts_l2, b_chs)):
            for c, ch in enumerate(chs):
                phase.set_l3_to_l2_transfer(
                    ch,
                    stamp_piece(operand, stamp_idx, c, len(chs)),
                    l2_piece(buf, c, len(chs)),
                )

        # L2 -> L1: column c gets a's block c; row r gets b's block r via the [n_rows, n_cols, tile] view.
        ifm_per_col = ifm_l2.TileTo(index=0, numTiles=n_cols)
        cols = phase.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.COLUMNS)
        for col, channel in enumerate(cols):
            phase.set_l2_to_l1_transfer(channel, ifm_per_col[col], ifm_l1)
        wts_per_row = wts_l2.Transpose([1, 0, 2]).TileTo(index=0, numTiles=n_rows)
        rows = phase.get_l2_to_l1_channels(broadcast=tensor_expr.broadcast_on.ROWS)
        for row, channel in enumerate(rows):
            phase.set_l2_to_l1_transfer(channel, wts_per_row[row], wts_l1)

        # Kernel: tile size, then how many cores share a's and b's L1 buffer.
        phase.set_kernel_arguments([ifm_l1, wts_l1, ofm_l1])
        phase.set_kernel_function_name("custom_mul_kernel")
        phase.set_kernel_impl(Path("custom_mul.cpp"))
        phase.set_kernel_params([tile_size, n_rows, n_cols])
        phase.set_kernel_nb_calls(rotations)

        # L1 -> L2: core (col, row) writes its tile into slot col * n_rows + row.
        ofm_per_core = ofm_l2.Reshape([n_cores, tile_size]).TileTo(
            index=0, numTiles=n_cores
        )
        for col, channel in enumerate(phase.get_l1_to_l2_channels()):
            phase.set_l1_to_l2_transfer(
                channel,
                [ofm_l1] * n_rows,
                [ofm_per_core[col * n_rows + row] for row in range(n_rows)],
            )

        # L2 -> DDR: every channel reaching the result's memtile moves its share of the columns.
        out_chs = usable(reaching(phase.get_l2_to_l3_channels(), out_memtile))
        for c, ch in enumerate(out_chs):
            phase.set_l2_to_l3_transfer(
                ch,
                l2_piece(ofm_l2, c, len(out_chs)),
                stamp_piece(ofm, stamp_idx, c, len(out_chs)),
            )
