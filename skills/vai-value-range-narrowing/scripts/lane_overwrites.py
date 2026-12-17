# ruff: noqa: E721
# Exact type checks exclude bool from integer shape and range proofs.
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Prove full-column ScatterND overwrites without loading large index tensors."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import numpy as np
from onnx import TensorProto as T


def discover(g: Any) -> Any:
    results = {}
    budget = 512 * 1024**2
    initializers = {t.name: t for t in g.model.graph.initializer}
    for idx, n in enumerate(g.nodes):
        if n.domain not in ("", "ai.onnx") or n.op_type != "ScatterND":
            continue
        mode = g.attrs(n).get("reduction", b"none")
        if mode not in ("none", b"none"):
            continue
        shape = g.shapes.get(n.input[0])
        ishape = g.shapes.get(n.input[1])
        ushape = g.shapes.get(n.input[2])
        if (
            not shape
            or not ishape
            or not ushape
            or any(type(d) is not int or d <= 0 for d in (*shape, *ishape, *ushape))
        ):
            continue
        rank = len(shape)
        rows = math.prod(shape[:-1])
        if (
            shape[-1] > 16
            or ishape[-1] != rank
            or math.prod(ishape[:-1]) != rows
            or math.prod(ushape) != rows
        ):
            continue
        dt = g.types.get(n.input[1])
        tensor = initializers.get(n.input[1])
        external = None
        if dt not in {T.INT32, T.INT64}:
            continue
        if n.input[1] in g.constants:
            array = g.constants[n.input[1]].reshape(rows, rank)
        elif (
            tensor is not None
            and tensor.data_location == T.EXTERNAL
            and g.external_base
        ):
            spec = {p.key: p.value for p in tensor.external_data}
            loc = spec.get("location", "")
            base = Path(g.external_base).resolve()
            path = (base / loc).resolve()
            if (
                not loc
                or Path(loc).is_absolute()
                or ".." in Path(loc).parts
                or not path.is_relative_to(base)
                or not path.is_file()
            ):
                continue
            dtype = np.dtype("<i8" if dt == T.INT64 else "<i4")
            size = rows * rank * dtype.itemsize
            offset = int(spec.get("offset", 0))
            if (
                size > budget
                or offset < 0
                or int(spec.get("length", size)) < size
                or path.stat().st_size < offset + size
            ):
                continue
            array = np.memmap(
                path, dtype=dtype, mode="r", offset=offset, shape=(rows, rank)
            )
            external = {
                "tensor": n.input[1],
                "location": loc,
                "offset": offset,
                "length": size,
            }
        else:
            continue
        first = int(array[0, -1])
        lane = first + shape[-1] if first < 0 else first
        if not 0 <= lane < shape[-1]:
            continue
        digest = hashlib.sha256()
        lo = None
        hi = None
        valid = True
        strides = [math.prod(shape[j + 1 : -1]) for j in range(rank - 1)]
        for start in range(0, rows, 4096):
            chunk = np.asarray(array[start : start + 4096])
            linear = np.arange(start, start + len(chunk), dtype=np.int64)
            for axis, extent in enumerate(shape):
                normalized = np.where(
                    chunk[:, axis] < 0, chunk[:, axis] + extent, chunk[:, axis]
                )
                expected = (
                    (linear // strides[axis]) % extent if axis < rank - 1 else lane
                )
                if not np.all(normalized == expected):
                    valid = False
                    break
            if not valid:
                break
            lo = int(chunk.min()) if lo is None else min(lo, int(chunk.min()))
            hi = int(chunk.max()) if hi is None else max(hi, int(chunk.max()))
            digest.update(chunk.tobytes())
        if not valid:
            continue
        if external:
            budget -= external["length"]
            external["sha256"] = digest.hexdigest()
            if external not in g.external_proofs:
                g.external_proofs.append(external)
        results[idx] = {
            "lane": lane,
            "shape": list(shape),
            "rows": rows,
            "index_range": [lo, hi],
        }
    return results


def lane_source(g: Any, value: Any, lane: Any, seen: Any = None) -> Any:
    """Return an equal ordered column, following only order-preserving views."""
    seen = set() if seen is None else seen
    if value in seen:
        return None
    shape = g.shapes.get(value)
    if (
        not shape
        or not all(isinstance(d, int) and d > 0 for d in shape)
        or not 0 <= lane < shape[-1]
    ):
        return None
    idx = g.producer.get(value)
    if idx is not None:
        n = g.nodes[idx]
        seen = seen | {value}
        if n.domain in ("", "ai.onnx"):
            if idx in g.lane_overwrites:
                proof = g.lane_overwrites[idx]
                if proof["lane"] == lane:
                    return {"value": n.input[2], "lane": 0, "width": 1, "changed": True}
                inner = lane_source(g, n.input[0], lane, seen)
                if inner:
                    inner["changed"] = True
                return inner
            if (
                n.op_type == "Concat"
                and g.attrs(n).get("axis", 0) % len(shape) == len(shape) - 1
            ):
                offset = 0
                for part in n.input:
                    ps = g.shapes.get(part)
                    if not ps or not all(type(d) is int and d > 0 for d in ps):
                        return None
                    if lane < offset + ps[-1]:
                        return lane_source(g, part, lane - offset, seen)
                    offset += ps[-1]
            parent = g.shapes.get(n.input[0]) if n.input else None
            transparent = n.op_type in {
                "Identity",
                "Reshape",
                "Flatten",
                "Squeeze",
                "Unsqueeze",
            }
            if n.op_type == "Gather" and parent:
                axis = g.attrs(n).get("axis", 0) % len(parent)
                transparent = (
                    axis < len(parent) - 1
                    and parent[axis] == 1
                    and g.scalar(n.input[1]) in (0, -1)
                )
            if (
                transparent
                and parent
                and all(type(d) is int and d > 0 for d in parent)
                and parent[-1] == shape[-1]
                and math.prod(parent) == math.prod(shape)
            ):
                return lane_source(g, n.input[0], lane, seen)
    return {"value": value, "lane": lane, "width": shape[-1], "changed": False}
