# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

import math
from pathlib import Path

import tensor_expr


# DDR is viewed as [stamp, rotation, core_col, core_row, tile]; each L2 rotation is broadcast down the core columns.
def getTiling(
    opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
) -> None:
    ifm, ofm = opInterface

    assert ifm.getPaddedShape() == ofm.getPaddedShape(), "Operand/result mismatch"

    # Overlay geometry: all stamps have the same core grid.
    n_stamps = len(tiling)
    n_rows = tiling[0][0].aie_core_rows
    n_cols = tiling[0][0].aie_core_cols
    n_cores = n_rows * n_cols
    assert (
        n_rows & (n_rows - 1) == 0
    ), "The kernel finds its row tile with & (n_rows - 1)"

    elem_bytes = tensor_expr.getOperandTypeSize(ifm.getDType())
    assert elem_bytes == 2, "The kernel negates bfloat16 vectors"
    assert (
        tensor_expr.getOperandTypeSize(ofm.getDType()) == elem_bytes
    ), "IFM/OFM type mismatch"

    # Every core of every stamp gets the same share of the elements.
    size = math.prod(ifm.getPaddedShape())
    per_stamp = size // n_stamps
    per_core = per_stamp // n_cores
    assert (
        per_core * n_cores * n_stamps == size
    ), f"{size} elements do not divide over {n_stamps} stamps x {n_cores} cores"

    # Tiles are whole 32-lane (64 B) vectors, at least 8 of them (the kernel loop is declared to run >= 8 times).
    VEC = 32
    MIN_TILE = 8 * VEC
    L1_BANK_BYTES = 0x4000
    L2_BUDGET_BYTES = 0x40000  # per L2 buffer, ping + pong
    # The op is DDR bound: ~16 small L2 rotations per stamp keep the DMA pipeline fill and drain short (measured).
    TARGET_ROTATIONS = 16
    ALIGN = 64  # AIE2PS buffer address alignment (77-6653)

    def align_up(nbytes: int) -> int:
        return -(-nbytes // ALIGN) * ALIGN

    def fits(tile_size: int) -> bool:
        tile_bytes = tile_size * elem_bytes
        return (
            2 * align_up(n_rows * tile_bytes) <= L1_BANK_BYTES
            and 2 * align_up(tile_bytes) <= L1_BANK_BYTES
            and 2 * align_up(n_cores * tile_bytes) <= L2_BUDGET_BYTES
        )

    # Largest tile up to per_core / TARGET_ROTATIONS that divides the per-core share and fits L1/L2.
    upper = max(MIN_TILE, per_core // TARGET_ROTATIONS)
    candidates = [
        t
        for t in range(MIN_TILE, min(upper, per_core) + 1, VEC)
        if per_core % t == 0 and fits(t)
    ]
    assert candidates, f"No tile size for {per_core} elements per core"
    tile_size = max(candidates)
    rotations = per_core // tile_size
    tile_bytes = tile_size * elem_bytes
    l2_bytes = align_up(n_cores * tile_bytes)  # ping-to-pong stride

    # L2 memtiles (stamp-relative): IFM at the column broadcast (1), OFM next to its L2->DDR channels (2).
    ifm_memtile, ofm_memtile = 1, 2

    # A memtile DMA channel reaches its own memtile and its neighbours (tile_col is stamp-relative).
    def reaching(channels, memtile: int) -> list:
        reach = [ch for ch in channels if abs(ch.mem_tile_port.tile_col - memtile) <= 1]
        return sorted(reach, key=lambda ch: abs(ch.mem_tile_port.tile_col - memtile))

    # DDR views: this stamp's slice as [rotation, core_col, core_row, tile].
    def stamp_slice(operand, stamp_idx: int) -> tensor_expr.TensorExpr:
        ddr = operand.getTensorVar().Reshape(
            [n_stamps, rotations, n_cols, n_rows, tile_size]
        )
        return ddr[stamp_idx]

    # Ping/pong buffers: L2 back to back in a memtile, L1 back to back from the start of a bank; pongs 64 B aligned.
    def l2_buffer(memtile: int, operand) -> tensor_expr.TensorVar:
        buf = tensor_expr.TensorVar.make(
            locations=[
                tensor_expr.Location(memtile, 0, 0),
                tensor_expr.Location(memtile, 0, l2_bytes),
            ],
            shape=[n_cols, n_rows, tile_size],
            type=operand.getDType(),
        )
        buf.setTemporalIterations(rotations)
        return buf

    def l1_buffer(bank: int, nb_tiles: int, operand) -> tensor_expr.TensorVar:
        base = bank * L1_BANK_BYTES
        return tensor_expr.TensorVar.make(
            [
                tensor_expr.Location(base),
                tensor_expr.Location(base + align_up(nb_tiles * tile_bytes)),
            ],
            [nb_tiles * tile_size],
            operand.getDType(),
        )

    for stamp_idx in range(n_stamps):
        phase = tiling[stamp_idx][0]

        ifm_l2 = l2_buffer(ifm_memtile, ifm)
        ofm_l2 = l2_buffer(ofm_memtile, ofm)

        # L1: the column's n_rows IFM tiles (bank A, each core uses its row's), the core's OFM tile (bank B).
        ifm_l1 = l1_buffer(0, n_rows, ifm)
        ofm_l1 = l1_buffer(1, 1, ofm)

        # DDR -> L2: one channel per core column, each moving its column block (6 channels measured slower).
        ifm_ddr = stamp_slice(ifm, stamp_idx)
        in_channels = reaching(phase.get_l3_to_l2_channels(), ifm_memtile)[:n_cols]
        assert (
            len(in_channels) == n_cols
        ), f"{n_cols} DDR->L2 channels must reach memtile {ifm_memtile}"
        for col, channel in enumerate(in_channels):
            phase.set_l3_to_l2_transfer(
                channel, ifm_ddr.Slice(1, col, 1), ifm_l2.Slice(0, col, 1)
            )

        # L2 -> L1: column c gets block c, broadcast to the cores of the column.
        for channel in phase.get_l2_to_l1_channels(
            broadcast=tensor_expr.broadcast_on.COLUMNS
        ):
            col = channel.core_tile_ports[0].tile_col
            phase.set_l2_to_l1_transfer(channel, ifm_l2[col], ifm_l1)

        # Kernel: tile size, then how many row tiles share the IFM L1 buffer.
        phase.set_kernel_arguments([ifm_l1, ofm_l1])
        phase.set_kernel_function_name("custom_negate_kernel")
        phase.set_kernel_impl(Path("custom_negate.cpp"))
        phase.set_kernel_params([tile_size, n_rows])
        phase.set_kernel_nb_calls(rotations)

        # L1 -> L2: core (col, row) writes its tile into L2 [col, row].
        ofm_per_core = ofm_l2.SpatialDistribute2D(
            dimA=0, dimB=1, tileACount=n_cols, tileBCount=n_rows
        )
        for channel in phase.get_l1_to_l2_channels():
            ports = channel.core_tile_ports
            phase.set_l1_to_l2_transfer(
                channel,
                [ofm_l1] * len(ports),
                [ofm_per_core[p.tile_col][p.tile_row] for p in ports],
            )

        # L2 -> DDR: every channel reaching the OFM memtile drains an equal run of core columns.
        ofm_ddr = stamp_slice(ofm, stamp_idx)
        out_channels = reaching(phase.get_l2_to_l3_channels(), ofm_memtile)
        cols_per_channel = n_cols // len(out_channels)
        assert (
            cols_per_channel * len(out_channels) == n_cols
        ), "Core columns do not divide over the L2->DDR channels"
        for i, channel in enumerate(out_channels):
            first = i * cols_per_channel
            phase.set_l2_to_l3_transfer(
                channel,
                ofm_l2.Slice(0, first, cols_per_channel),
                ofm_ddr.Slice(1, first, cols_per_channel),
            )
