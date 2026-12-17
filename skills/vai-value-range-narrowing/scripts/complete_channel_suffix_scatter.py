# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Replace an exclusive complete channel-suffix overwrite with Pad/Concat.

Only FLOAT32 rank-four, batch-one, positive-zero seeded chains are considered.
Every index tuple is checked; no input range or defined-behavior contract is used.
"""
from __future__ import annotations

import copy
import hashlib
import math
from typing import Any

import numpy as np
from apply_rewrite_plan import captured_values
from filtered_scatter import _zero
from onnx import TensorProto as T
from onnx import helper, numpy_helper

MAX_BYTES = 64 * 1024**2
MAX_CHANNELS = 256


def _shape(g: Any, value: str) -> tuple[int, ...] | None:
    shape = g.shapes.get(value)
    if shape is None or any(
        not isinstance(d, int) or isinstance(d, bool) or d <= 0 for d in shape
    ):
        return None
    return tuple(shape)


def _scatter(g: Any, index: int) -> bool:
    n = g.nodes[index]
    attrs = g.attrs(n)
    return (
        n.domain in ("", "ai.onnx")
        and n.op_type == "ScatterND"
        and len(n.input) == 3
        and len(n.output) == 1
        and set(attrs) <= {"reduction"}
        and attrs.get("reduction", b"none") in ("none", b"none")
        and (g.opsets.get("", 0) >= 16 or not attrs)
    )


def propose(g: Any) -> list[dict[str, Any]]:
    """Require complete ordered constant grids and exclusive intermediate uses."""
    if not 13 <= g.opsets.get("", 0) <= 18:
        return []
    captures = {v for n in g.nodes for v in captured_values(n)}
    results = []
    for end, last in enumerate(g.nodes):
        if not _scatter(g, end):
            continue
        # Only maximal chains are candidates; never rewrite a shared prefix.
        if any(
            port == 0 and _scatter(g, user)
            for user, port in g.uses.get(last.output[0], [])
        ):
            continue
        shape = _shape(g, last.output[0])
        if (
            shape is None
            or len(shape) != 4
            or shape[0] != 1
            or not 1 <= shape[1] <= min(shape[3], MAX_CHANNELS)
            or math.prod(shape) * 4 > MAX_BYTES
        ):
            continue
        _, channels, height, width = shape
        chain = []
        current = end
        for _ in range(channels):
            if not _scatter(g, current):
                break
            chain.append(current)
            parent = g.producer.get(g.nodes[current].input[0])
            if parent is None:
                break
            current = parent
        if len(chain) != channels:
            continue
        chain.reverse()
        seed = g.nodes[chain[0]].input[0]
        if seed in g.inputs or _shape(g, seed) != shape or g.types.get(seed) != T.FLOAT:
            continue
        if any(
            g.nodes[i].output[0] in g.outputs | captures
            or g.uses.get(g.nodes[i].output[0], []) != [(j, 0)]
            for i, j in zip(chain, chain[1:])
        ):
            continue
        grids = []
        updates = []
        proof_bytes = 0
        for channel, index in enumerate(chain):
            n = g.nodes[index]
            data, indices, update = n.input
            a = g.constants.get(indices)
            wanted = (1, 1, height, width - channel, 4)
            if (
                _shape(g, data) != shape
                or _shape(g, n.output[0]) != shape
                or any(g.types.get(v) != T.FLOAT for v in (data, update, n.output[0]))
                or _shape(g, update) != wanted[:-1]
                or g.types.get(indices) != T.INT64
                or a is None
                or a.dtype != np.dtype(np.int64)
                or a.shape != wanted
                or proof_bytes + a.nbytes > MAX_BYTES
            ):
                break
            # Component equality proves the entire ordered Cartesian grid,
            # including unique destinations and complete row/suffix coverage.
            if not (
                np.all(a[..., 0] == 0)
                and np.all(a[..., 1] == channel)
                and np.all(a[..., 2] == np.arange(height).reshape(1, 1, height, 1))
                and np.all(a[..., 3] == np.arange(channel, width))
            ):
                break
            proof_bytes += a.nbytes
            grids.append(
                {
                    "value": indices,
                    "shape": list(a.shape),
                    "bytes": a.nbytes,
                    "sha256": hashlib.sha256(a.tobytes()).hexdigest(),
                }
            )
            updates.append(update)
        if len(grids) != channels:
            continue
        zero = _zero(g, seed)
        if zero is None:
            continue
        zero = dict(zero, bytes=math.prod(shape) * 4)
        if seed in g.constants:
            zero["sha256"] = hashlib.sha256(g.constants[seed].tobytes()).hexdigest()
        results.append(
            {
                "operation": "complete_channel_suffix_scatter",
                "node": g.identity(end),
                "chain": [g.identity(i) for i in chain],
                "candidate_dead_nodes": chain[:-1],
                "shape": list(shape),
                "dtype": T.FLOAT,
                "seed": seed,
                "seed_proof": zero,
                "grids": grids,
                "grid_proof_bytes": proof_bytes,
                "updates": updates,
                "source_defined_behavior_required": False,
                "native_mapping_obligations": [
                    {
                        "kind": "constant_zero_channel_suffix_pad_concat",
                        "source_payload": "FLOAT32, unchanged",
                        "selected_target_storage": None,
                        "coverage_certified": False,
                        "requirement": "Qualify Pad/Concat geometry, quantized matching and compiler-selected storage on the chosen target; this rule changes no payload precision or Q/DQ parameters.",
                    }
                ],
                "proof": "Every channel is overwritten once over its complete ordered row/suffix grid. The remaining prefix is bitwise positive zero. Concatenate unchanged updates with private positive-zero left pads; no arithmetic or conversion is introduced.",
            }
        )
    return results


def emit(
    g: Any, spec: dict[str, Any], model: Any, nodes: list[Any], fresh: Any
) -> None:
    expected = next((r for r in propose(g) if r["node"] == spec["node"]), None)
    if expected != spec:
        raise ValueError("Complete channel suffix scatter proof or source changed")

    def const(value: Any) -> str:
        name = str(fresh())
        model.graph.initializer.append(numpy_helper.from_array(value, name))
        return name

    zero = const(np.array(0, np.float32))
    channels = []
    for channel, update in enumerate(spec["updates"]):
        if channel == 0:
            channels.append(update)
            continue
        value = str(fresh())
        pads = const(np.array([0, 0, 0, channel, 0, 0, 0, 0], np.int64))
        nodes.append(
            helper.make_node(
                "Pad",
                [update, pads, zero],
                [value],
                name=str(fresh()),
                mode="constant",
            )
        )
        channels.append(value)
    # Retain terminal output names, documentation and metadata properties.
    last = copy.deepcopy(g.nodes[spec["node"]["index"]])
    last.op_type = "Concat"
    last.domain = ""
    last.ClearField("input")
    last.input.extend(channels)
    last.ClearField("attribute")
    last.attribute.append(helper.make_attribute("axis", 1))
    nodes.append(last)
