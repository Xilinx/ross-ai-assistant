# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Conservative numeric bounds feeding integer Casts, without float rewrites.

NaNs are not represented by intervals. These bounds may justify an integer Cast
only under the contract that the model will not use unspecified ONNX behavior.
Infinite numeric values remain unbounded until a semantic clamp bounds them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from fractions import Fraction
from typing import Any

import numpy as np
from lattice import Interval
from onnx import TensorProto as T
from onnx import helper

FLOAT_TYPES = {T.FLOAT, T.FLOAT16, T.DOUBLE, T.BFLOAT16}


def directed(value: Any, dtype: Any, upper: Any) -> Any:
    if not isinstance(value, Fraction):
        if math.isinf(value):
            return value
        value = Fraction(value)
    try:
        approx = float(value)
    except OverflowError:
        approx = math.inf if value > 0 else -math.inf
    dt = helper.tensor_dtype_to_np_dtype(dtype)
    with np.errstate(over="ignore", invalid="ignore"):
        rounded = np.asarray(approx, dtype=dt)[()]
        actual = float(rounded)
        if (
            math.isinf(actual)
            and ((actual > 0 and not upper) or (actual < 0 and upper))
            or math.isfinite(actual)
            and ((Fraction(actual) < value) if upper else (Fraction(actual) > value))
        ):
            rounded = np.nextafter(
                rounded, np.asarray(math.inf if upper else -math.inf, dtype=dt)[()]
            )
    return float(rounded)


def arithmetic(op: Any, a: Any, b: Any, dtype: Any) -> Any:
    if not all(math.isfinite(v) for v in [a.lo, a.hi, b.lo, b.hi]):
        return Interval.top()
    aa = [Fraction(a.lo), Fraction(a.hi)]
    bb = [Fraction(b.lo), Fraction(b.hi)]
    if op == "Add":
        vals = [aa[0] + bb[0], aa[1] + bb[1]]
    elif op == "Sub":
        vals = [aa[0] - bb[1], aa[1] - bb[0]]
    elif op == "Mul":
        vals = [x * y for x in aa for y in bb]
    elif op == "Div":
        if b.lo <= 0 <= b.hi:
            return Interval.top()
        vals = [x / y for x in aa for y in bb]
    else:
        return Interval.top()
    return Interval(directed(min(vals), dtype, False), directed(max(vals), dtype, True))


def transfer(g: Any, node: Any, ins: Any) -> Any:
    op = node.op_type
    dtype = g.types.get(node.output[0])
    if dtype not in FLOAT_TYPES:
        return None
    if op in {"Sigmoid", "Softmax", "HardSigmoid"}:
        return Interval(0.0, 1.0)
    if op == "Tanh":
        return Interval(-1.0, 1.0)
    if op == "Exp":
        return Interval(0.0, math.inf)
    if not ins:
        return None
    a = ins[0]
    if op == "Cast":
        return Interval(directed(a.lo, dtype, False), directed(a.hi, dtype, True))
    if op in {
        "Identity",
        "Reshape",
        "Squeeze",
        "Unsqueeze",
        "Transpose",
        "Flatten",
        "Expand",
        "Tile",
        "Gather",
        "GatherElements",
        "GatherND",
        "Slice",
        "TopK",
        "ReduceMin",
        "ReduceMax",
    }:
        return a
    if op in {"Add", "Sub", "Mul", "Div"} and len(ins) >= 2:
        return arithmetic(op, a, ins[1], dtype)
    if op in {"Min", "Max"}:
        fn = min if op == "Min" else max
        return Interval(fn(iv.lo for iv in ins), fn(iv.hi for iv in ins))
    if op in {"Neg", "Abs"}:
        if op == "Neg":
            return Interval(-a.hi, -a.lo)
        return Interval(
            0 if a.lo <= 0 <= a.hi else min(abs(a.lo), abs(a.hi)),
            max(abs(a.lo), abs(a.hi)),
        )
    if op == "Relu":
        return Interval(max(0.0, a.lo), max(0.0, a.hi))
    if op == "Clip":
        attrs = g.attrs(node)
        lo = (
            g.scalar(node.input[1])
            if len(node.input) > 1 and node.input[1]
            else attrs.get("min", -math.inf)
        )
        hi = (
            g.scalar(node.input[2])
            if len(node.input) > 2 and node.input[2]
            else attrs.get("max", math.inf)
        )
        if lo is not None and hi is not None and lo <= hi:
            return Interval(max(lo, min(hi, a.lo)), max(lo, min(hi, a.hi)))
    if op in {"Floor", "Ceil", "Round"}:
        round_functions: dict[str, Callable[[float], int]] = {
            "Floor": math.floor,
            "Ceil": math.ceil,
            "Round": round,
        }
        round_fn = round_functions[op]
        lo = round_fn(a.lo) if math.isfinite(a.lo) else a.lo
        hi = round_fn(a.hi) if math.isfinite(a.hi) else a.hi
        return Interval(directed(lo, dtype, False), directed(hi, dtype, True))
    if op == "Where" and len(ins) >= 3:
        return ins[1].join(ins[2])
    if op == "Concat":
        out = ins[0]
        for v in ins[1:]:
            out = out.join(v)
        return out
    return None


def to_integer(interval: Any, target_bounds: Any) -> Any:
    lo = math.trunc(interval.lo) if math.isfinite(interval.lo) else target_bounds.lo
    hi = math.trunc(interval.hi) if math.isfinite(interval.hi) else target_bounds.hi
    return Interval(lo, hi).meet(target_bounds)
