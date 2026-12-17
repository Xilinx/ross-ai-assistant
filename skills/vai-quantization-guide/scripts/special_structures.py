#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Find the multi-node ONNX structures the VAIML frontend fuses into one op.

The frontend recomposes some decomposed subgraphs (LayerNorm, RMSNorm, GELU,
SiLU, HardSwish, Mish, MatMul + bias Add) into a single op before kernel
matching. A recomposition only matches an unbroken chain of float ops, so a
Q/DQ pair inside the structure leaves the pieces to be matched one by one.
See skills/vai-special-structures/SKILL.md for the rules behind each kind.

Reports, for a float model:
  * every structure found (``structures``);
  * with an exclusion plan (``--config`` and/or ``--fp-nodes``): structures the
    plan splits between INT8 and float (``split``), and fully float norms that
    would sit between a DequantizeLinear and a QuantizeLinear
    (``float_sandwich``); single ops with no INT8 kernel that the plan
    quantizes or leaves between INT8 neighbours (``single_ops``);
  * with ``--quantized``: structures that have a Q/DQ between two of their own
    nodes in the quantized model (``broken``), and single ops wrapped as
    DQ -> op -> Q that have no INT8 kernel (``stays_fp32``);
  * with ``--mlir``: also the kernels a compile of the model really fused.

Usage:
    python special_structures.py --model model.onnx [--config quark.json]
        [--fp-nodes NAME ...] [--quantized model_quant.onnx]
        [--mlir COMPILE_DIR ...] [--format json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import onnx
from onnx import numpy_helper

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mixed_precision_quantize import (  # noqa: E402
    DEQUANT_OP_TYPES,
    QUANT_OP_TYPES,
    exclusion_names,
    first_computing_consumers,
    graph_maps,
    is_float_only_config,
    is_value_preserving,
    load_model,
    match_node_names,
    no_int8_kernel,
    nodes_with_op_types,
    pulled_back_bias_adds,
    resolve_excludes,
)

#: kind -> (what the frontend makes of it, where, fully-INT8 outcome).
#: "fused": an INT8 form of the whole structure exists; "per-op": a fully INT8
#: structure is only matched op by op (more kernels, more rounding).
KINDS: dict[str, tuple[str, str, str]] = {
    "layernorm": (
        "LayerNormalization",
        "onnx-mlir RecomposeLayerNormFromDivPattern + PropagateBiasOrScaleIntoLayerNorm",
        "per-op",
    ),
    "rmsnorm": (
        # Internal recomposition result, distinct from standard RMSNormalization.
        "RMSLayerNormalization",
        "onnx-mlir RecomposeLayerNormFromDivPattern (RMS variant)",
        "per-op",
    ),
    "gelu_erf": (
        "Gelu",
        "onnx-mlir RecomposeGeluFromMulPattern; PDLL gelu_recomposition_erf_version[_qdq_i8]",
        "fused",
    ),
    "gelu_tanh": (
        "Gelu(approximate=tanh)",
        "onnx-mlir RecomposeGeluFromMulPattern; PDLL gelu_recomposition_tanh_version",
        "per-op",
    ),
    "silu": ("SiLU kernel", "PDLL silu / silu_i8 / silu_i8_qdq", "fused"),
    "hardswish": (
        "HardSwish",
        "onnx-mlir RecomposeHardSwishFromMulPattern / RecomposeHardSigmoid*",
        "per-op",
    ),
    "mish": ("Mish", "onnx-mlir RecomposeMishFromMulPattern", "per-op"),
    "matmul_bias": (
        "Gemm",
        "flexmlir ConvertMatmulAddToGemm (enable-matmul-add-transform-to-gemm)",
        "fused",
    ),
}

#: Kinds whose fused op needs quantized parameters to be an INT8 kernel, so a
#: float structure between a DQ and a Q falls back to the CPU.
NORM_KINDS = frozenset({"layernorm", "rmsnorm"})

#: Kinds whose INT8 pattern takes a Q/DQ on every internal edge
#: (PDLL silu_i8_qdq, gelu_recomposition_erf_version_qdq_i8).
FUSED_INT8_KINDS = frozenset({"silu", "gelu_erf"})


class _Graph:
    def __init__(self, model: onnx.ModelProto) -> None:
        self.producers, self.consumers = graph_maps(model)
        self.consts = {i.name: i for i in model.graph.initializer}
        for node in model.graph.node:
            if node.op_type == "Constant" and node.output:
                attr = next((a for a in node.attribute if a.name == "value"), None)
                if attr is not None:
                    self.consts[node.output[0]] = attr.t

    def const(self, name: str) -> float | None:
        """Scalar value of a constant tensor, ``None`` otherwise."""
        tensor = self.consts.get(name)
        if tensor is None:
            return None
        array = numpy_helper.to_array(tensor)
        return float(array.reshape(-1)[0]) if array.size == 1 else None

    def is_const(self, name: str) -> bool:
        return name in self.consts

    def prod(self, tensor: str, *op_types: str) -> onnx.NodeProto | None:
        node = self.producers.get(tensor)
        return node if node is not None and node.op_type in op_types else None

    def only_user(self, node: onnx.NodeProto, *op_types: str) -> onnx.NodeProto | None:
        users = self.consumers.get(node.output[0], []) if node.output else []
        if len(users) == 1 and users[0].op_type in op_types:
            return users[0]
        return None

    def other_input(self, node: onnx.NodeProto, tensor: str) -> str | None:
        others = [i for i in node.input if i != tensor]
        return others[0] if len(others) == 1 else None

    def const_operand(self, node: onnx.NodeProto) -> tuple[str, float] | None:
        """(non-constant input, scalar constant) of a binary op, else None."""
        if len(node.input) != 2:
            return None
        for data, c in (node.input, node.input[::-1]):
            value = self.const(c)
            if value is not None and not self.is_const(data):
                return data, value
        return None


def _gelu_tail(g: _Graph, x: str, add: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    """``0.5 * x * (1 + f)`` after ``add = 1 + f``, in the orders onnx-mlir accepts."""
    mul1 = g.only_user(add, "Mul")
    if mul1 is None:
        return None
    other = g.other_input(mul1, add.output[0]) or ""
    if other == x:
        half = g.only_user(mul1, "Mul")
        if half is not None and g.const_operand(half) == (mul1.output[0], 0.5):
            return [mul1, half]
        return None
    if g.const(other) == 0.5:
        outer = g.only_user(mul1, "Mul")
        if outer is not None and g.other_input(outer, mul1.output[0]) == x:
            return [mul1, outer]
        return None
    half = g.prod(other, "Mul")
    if half is not None and g.const_operand(half) == (x, 0.5):
        return [half, mul1]
    return None


def _match_gelu_erf(g: _Graph, erf: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    pre = g.prod(erf.input[0], "Div", "Mul")
    if pre is None or g.const_operand(pre) is None:
        return None
    x = g.const_operand(pre)[0]
    add = g.only_user(erf, "Add")
    if add is None or g.const_operand(add) is None:
        return None
    tail = _gelu_tail(g, x, add)
    return [pre, erf, add, *tail] if tail else None


def _cube(g: _Graph, tensor: str) -> tuple[str, list[onnx.NodeProto]] | None:
    """``Pow(x, 3)``; returns (x, nodes). A Mul chain is not recomposed."""
    pow_ = g.prod(tensor, "Pow")
    if pow_ is not None and g.const(pow_.input[1]) == 3.0:
        return pow_.input[0], [pow_]
    return None


def _match_gelu_tanh(g: _Graph, tanh: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    scale = g.prod(tanh.input[0], "Mul")
    if scale is None or g.const_operand(scale) is None:
        return None
    inner_add = g.prod(g.const_operand(scale)[0], "Add")
    if inner_add is None:
        return None
    for x, cubic in (inner_add.input, inner_add.input[::-1]):
        coef = g.prod(cubic, "Mul")
        if coef is None or g.const_operand(coef) is None:
            continue
        cube = _cube(g, g.const_operand(coef)[0])
        if cube is None or cube[0] != x:
            continue
        add = g.only_user(tanh, "Add")
        if add is None or g.const_operand(add) is None:
            return None
        tail = _gelu_tail(g, x, add)
        if tail:
            return [*cube[1], coef, inner_add, scale, tanh, add, *tail]
    return None


def _match_mish(g: _Graph, tanh: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    softplus = g.prod(tanh.input[0], "Softplus")
    mul = g.only_user(tanh, "Mul")
    if softplus is None or mul is None:
        return None
    if g.other_input(mul, tanh.output[0]) != softplus.input[0]:
        return None
    return [softplus, tanh, mul]


def _match_sigmoid(
    g: _Graph, sig: onnx.NodeProto
) -> tuple[str, list[onnx.NodeProto]] | None:
    """SiLU ``x * Sigmoid(x)``.

    QuickGelu ``x * Sigmoid(k * x)`` is not fused: it stays Mul, Sigmoid, Mul.
    """
    for mul in g.consumers.get(sig.output[0], []):
        if mul.op_type != "Mul":
            continue
        if g.other_input(mul, sig.output[0]) == sig.input[0]:
            return "silu", [sig, mul]
    return None


def _match_hardswish(g: _Graph, mul: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    """``x * HardSigmoid(x)`` or ``x * (Clip(x + 3, 0, 6) / 6)``."""
    for x, gate in (mul.input, mul.input[::-1]):
        hs = g.prod(gate, "HardSigmoid")
        if hs is not None and hs.input[0] == x:
            return [hs, mul]
        div = g.prod(gate, "Div", "Mul")
        clip = g.prod(div.input[0], "Clip") if div is not None else None
        add = g.prod(clip.input[0], "Add") if clip is not None else None
        if add is not None and g.const_operand(add) == (x, 3.0):
            return [add, clip, div, mul]
    return None


def _norm_core(
    g: _Graph, var_mean: onnx.NodeProto
) -> tuple[str, str, list[onnx.NodeProto], onnx.NodeProto] | None:
    """Match ``D / sqrt(mean(D*D) + eps)`` around the variance ReduceMean.

    Returns (D, kind, nodes, normalizing op); D is ``X - mean(X)`` for a
    LayerNorm and ``X`` itself for an RMSNorm.
    """
    square = g.prod(var_mean.input[0], "Pow", "Mul")
    if square is None:
        return None
    if square.op_type == "Pow" and g.const(square.input[1]) != 2.0:
        return None
    if square.op_type == "Mul" and square.input[0] != square.input[1]:
        return None
    d = square.input[0]
    add_eps = g.only_user(var_mean, "Add")
    if add_eps is None or g.const_operand(add_eps) is None:
        return None
    nodes = [square, var_mean, add_eps]
    sqrt = g.only_user(add_eps, "Sqrt")
    if sqrt is not None:
        nodes.append(sqrt)
        recip = g.only_user(sqrt, "Reciprocal")
        one_over = g.only_user(sqrt, "Div")
        if recip is None and one_over is not None and g.const(one_over.input[0]) == 1.0:
            recip = one_over
        if recip is not None:
            nodes.append(recip)
        last = recip or sqrt
        norm = next(
            (
                u
                for u in g.consumers.get(last.output[0], [])
                if u.op_type in ("Div", "Mul") and d in u.input
            ),
            None,
        )
    else:
        inv = g.only_user(add_eps, "Pow")
        if inv is None or g.const(inv.input[1]) != -0.5:
            return None
        nodes.append(inv)
        norm = next(
            (
                u
                for u in g.consumers.get(inv.output[0], [])
                if u.op_type == "Mul" and d in u.input
            ),
            None,
        )
    if norm is None:
        return None
    nodes.append(norm)
    sub = g.prod(d, "Sub")
    mean = g.prod(sub.input[1], "ReduceMean") if sub is not None else None
    if mean is not None and mean.input[0] == sub.input[0]:
        return d, "layernorm", [mean, sub, *nodes], norm
    return d, "rmsnorm", nodes, norm


def _match_norm(
    g: _Graph, var_mean: onnx.NodeProto
) -> tuple[str, list[onnx.NodeProto]] | None:
    core = _norm_core(g, var_mean)
    if core is None:
        return None
    _, kind, nodes, last = core
    # The scale Mul and bias Add are folded into the fused op afterwards.
    for op_type in ("Mul", "Add"):
        nxt = g.only_user(last, op_type)
        if nxt is None or not any(g.is_const(i) for i in nxt.input):
            continue
        nodes.append(nxt)
        last = nxt
    return kind, nodes


def _match_matmul_bias(g: _Graph, mm: onnx.NodeProto) -> list[onnx.NodeProto] | None:
    if len(mm.input) != 2 or not g.is_const(mm.input[1]):
        return None
    add = g.only_user(mm, "Add")
    if add is None or not any(g.is_const(i) for i in add.input):
        return None
    return [mm, add]


def find_structures(model: onnx.ModelProto) -> list[dict[str, Any]]:
    """Every special structure in ``model``, one entry per match."""
    g = _Graph(model)
    found: list[tuple[str, list[onnx.NodeProto]]] = []
    for node in model.graph.node:
        match: tuple[str, list[onnx.NodeProto]] | None = None
        if node.op_type == "Erf":
            nodes = _match_gelu_erf(g, node)
            match = ("gelu_erf", nodes) if nodes else None
        elif node.op_type == "Tanh":
            nodes = _match_mish(g, node)
            if nodes:
                match = ("mish", nodes)
            else:
                nodes = _match_gelu_tanh(g, node)
                match = ("gelu_tanh", nodes) if nodes else None
        elif node.op_type == "Sigmoid":
            match = _match_sigmoid(g, node)
        elif node.op_type == "Mul":
            nodes = _match_hardswish(g, node)
            match = ("hardswish", nodes) if nodes else None
        elif node.op_type == "ReduceMean":
            match = _match_norm(g, node)
        elif node.op_type == "MatMul":
            nodes = _match_matmul_bias(g, node)
            match = ("matmul_bias", nodes) if nodes else None
        if match is not None:
            found.append(match)

    structures = []
    for kind, nodes in found:
        fused_as, where, int8 = KINDS[kind]
        names = [n.name or n.output[0] for n in nodes]
        structures.append(
            {
                "kind": kind,
                "anchor": names[0],
                "nodes": names,
                "fused_as": fused_as,
                "recomposed_by": where,
                "fully_int8": int8,
                "input": next(i for i in nodes[0].input if not g.is_const(i)),
            }
        )
    return structures


_LOC_DEF = re.compile(r"^(#loc\d+) = loc\((.*)\)\s*$")
#: An imported ONNX node is located by its name, or by "=<op type>-><output>"
#: when it has none.
_ONNX_LOC = re.compile(r'"([^"]+)"')
_UNNAMED_LOC = re.compile(r"=\w+->(.+)")
_LOC_REF = re.compile(r"#loc\d+")
_KERNEL = re.compile(r'Specializes = "([^"]+)"')
_REGION_END = re.compile(r"^\s*\} -> .*loc\((#loc\d+)\)")


#: Per-partition MLIR with fused kernels, best first: a full compile writes the
#: first, a partition-mlir compile (vai-partition-analysis) only the second.
_MLIR_NAMES = ("model.post.fsp.stitched.mlir", "model.chained_kernel.tosa.mlir")
# Whole-model kernel matching, written before partitioning: it still lists the
# fusions of ops that later fell back to the CPU.
_FE_MLIR = "vaiml_partition_fe.flexml/model.chained_kernel.tosa.mlir"


def _mlir_files(paths: Iterable[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        if not p.exists():
            raise ValueError(f"--mlir path does not exist: {p}")
        if not p.is_dir():
            files.append(p)
            continue
        fe = sorted(p.rglob(_FE_MLIR))
        if fe:
            files.extend(fe)
            continue
        found_any = False
        for part in sorted(d for d in p.rglob("vaiml_par_*") if d.is_dir()):
            found = next((part / n for n in _MLIR_NAMES if (part / n).is_file()), None)
            if found is not None:
                files.append(found)
                found_any = True
        if not found_any:
            raise ValueError(
                f"--mlir {p}: no {_FE_MLIR} and no vaiml_par_*/{' or '.join(_MLIR_NAMES)}"
                " (wrong directory, or a failed compile)"
            )
    return files


def compiled_structures(
    paths: Iterable[str], model: onnx.ModelProto
) -> list[dict[str, Any]]:
    """Kernels of a compile that cover more than one ONNX compute node.

    Reads the whole-model ``vaiml_partition_fe.flexml/model.chained_kernel.tosa.mlir``
    when present, else ``vaiml_par_*/model.post.fsp.stitched.mlir`` (or
    ``model.chained_kernel.tosa.mlir``): each kernel subgraph
    (``Specializes = "<kernel>"``) carries a fused location that lists the ONNX
    nodes folded into it. This is the compiler's own answer, so it also covers
    fusions the pattern matchers above do not know.
    """
    by_output = {n.output[0]: n for n in model.graph.node if n.output}
    by_name = {n.name: n for n in model.graph.node if n.name}
    qdq = QUANT_OP_TYPES | DEQUANT_OP_TYPES
    structures = []
    for path in _mlir_files(paths):
        lines = path.read_text().splitlines()
        defs = {m.group(1): m.group(2) for m in map(_LOC_DEF.match, lines) if m}

        def members(ref: str, seen: set[str]) -> list[str]:
            if ref in seen or ref not in defs:
                return []
            seen.add(ref)
            found = _ONNX_LOC.findall(defs[ref])
            for sub in _LOC_REF.findall(defs[ref]):
                found += members(sub, seen)
            return found

        def onnx_node(loc: str) -> onnx.NodeProto | None:
            unnamed = _UNNAMED_LOC.fullmatch(loc)
            return by_output.get(unnamed.group(1)) if unnamed else by_name.get(loc)

        stack: list[str | None] = []
        for line in lines:
            if "xten_nn.subgraph" in line:
                stack.append(None)
            elif stack and (kernel := _KERNEL.search(line)):
                stack[-1] = kernel.group(1)
            elif stack and (end := _REGION_END.match(line)):
                kernel_name = stack.pop()
                if kernel_name is None:
                    continue
                nodes: dict[str, onnx.NodeProto] = {}
                for loc in members(end.group(1), set()):
                    node = onnx_node(loc)
                    if node is None or node.op_type in qdq:
                        continue
                    # Layout kernels inherit the location of the op they serve.
                    if is_value_preserving(node):
                        continue
                    nodes.setdefault(node.name or node.output[0], node)
                if len(nodes) > 1:
                    first = next(iter(nodes.values()))
                    structures.append(
                        {
                            "kind": f"compiled:{kernel_name}",
                            "anchor": next(iter(nodes)),
                            "nodes": list(nodes),
                            "fused_as": kernel_name,
                            "recomposed_by": f"{path.parent.name}/{path.name}",
                            "fully_int8": "check",
                            "input": first.input[0] if first.input else "",
                        }
                    )
    return structures


def _value_sources(node: onnx.NodeProto) -> list[str]:
    """Inputs whose values a value-preserving op passes on (all of a Concat's)."""
    return list(node.input) if node.op_type == "Concat" else list(node.input[:1])


def _quantized_producers(g: _Graph, tensor: str, excluded: set[str]) -> list[str]:
    """Nearest computing producers of ``tensor`` that are not excluded."""
    found, stack, seen = set(), [tensor], set()
    while stack:
        current = stack.pop()
        node = g.producers.get(current)
        if node is None or current in seen or node.op_type == "Constant":
            continue
        seen.add(current)
        if is_value_preserving(node):
            stack.extend(_value_sources(node))
        elif node.name and node.name not in excluded:
            found.add(node.name)
    return sorted(found)


def _fused_members(structures: Iterable[dict[str, Any]]) -> set[str]:
    """Nodes that a fused INT8 pattern takes into one kernel, Q/DQ included."""
    return {n for s in structures if s["kind"] in FUSED_INT8_KINDS for n in s["nodes"]}


def _single_op_kind(g: _Graph, node: onnx.NodeProto, fused: set[str]) -> str | None:
    if node.name in fused:
        return None
    return no_int8_kernel(node, g.producers, g.consts)


def _dq_fed(g: _Graph, tensor: str) -> bool:
    """``tensor`` comes from a DequantizeLinear through value-preserving ops."""
    stack, seen = [tensor], set()
    while stack:
        current = stack.pop()
        node = g.producers.get(current)
        if node is None or current in seen:
            continue
        seen.add(current)
        if node.op_type in DEQUANT_OP_TYPES:
            if not g.is_const(node.input[0]):
                return True
        elif is_value_preserving(node):
            stack.extend(_value_sources(node))
    return False


def _reaches_quantize(g: _Graph, node: onnx.NodeProto) -> bool:
    """An output of ``node`` reaches a QuantizeLinear through value-preserving ops."""
    stack, seen = list(node.output), set()
    while stack:
        tensor = stack.pop()
        if tensor in seen:
            continue
        seen.add(tensor)
        for user in g.consumers.get(tensor, []):
            if user.op_type in QUANT_OP_TYPES:
                return True
            if is_value_preserving(user):
                stack.extend(user.output)
    return False


def check_single_ops(
    model: onnx.ModelProto,
    excluded: set[str],
    structures: Iterable[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Ops with no INT8 kernel that a plan quantizes or leaves between INT8 ops."""
    g = _Graph(model)
    fused = _fused_members(structures)
    findings = []
    for node in model.graph.node:
        kind = _single_op_kind(g, node, fused)
        if kind is None or not node.name:
            continue
        if node.name not in excluded:
            findings.append(
                {
                    "kind": kind,
                    "node": node.name,
                    "op_type": node.op_type,
                    "problem": "quantized",
                    "suggest_exclude": [node.name],
                }
            )
            continue
        producers = sorted(
            {
                p
                for tensor in node.input
                if tensor and not g.is_const(tensor)
                for p in _quantized_producers(g, tensor, excluded)
            }
        )
        consumers = sorted(
            n for n in first_computing_consumers(node, g.consumers) if n not in excluded
        )
        if producers and consumers:
            findings.append(
                {
                    "kind": kind,
                    "node": node.name,
                    "op_type": node.op_type,
                    "problem": "float_sandwich",
                    "quantized_producers": producers,
                    "quantized_consumers": consumers,
                }
            )
    return findings


def check_plan(
    model: onnx.ModelProto, structures: list[dict[str, Any]], excluded: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(split, float_sandwich) findings of an exclusion plan."""
    g = _Graph(model)
    by_name = {n.name: n for n in model.graph.node if n.name}
    split, sandwich = [], []
    for s in structures:
        inside = [n for n in s["nodes"] if n in excluded]
        outside = [n for n in s["nodes"] if n not in excluded]
        if inside and outside:
            split.append(
                {
                    "kind": s["kind"],
                    "anchor": s["anchor"],
                    "excluded": inside,
                    "quantized": outside,
                    "suggest_exclude": outside,
                }
            )
            continue
        if outside or s["kind"] not in NORM_KINDS:
            continue
        last = by_name.get(s["nodes"][-1])
        producers = _quantized_producers(g, s["input"], excluded)
        consumers = (
            sorted(
                n
                for n in first_computing_consumers(last, g.consumers)
                if n not in excluded
            )
            if last is not None
            else []
        )
        if producers and consumers:
            sandwich.append(
                {
                    "kind": s["kind"],
                    "anchor": s["anchor"],
                    "quantized_producers": producers,
                    "quantized_consumers": consumers,
                }
            )
    return split, sandwich


def _requantized_member(g: _Graph, tensor: str, members: set[str]) -> str | None:
    """The member that ``tensor`` comes from through a Q -> DQ pair, if any."""
    dq = g.prod(tensor, *DEQUANT_OP_TYPES)
    q = g.prod(dq.input[0], *QUANT_OP_TYPES) if dq is not None else None
    src = g.producers.get(q.input[0]) if q is not None else None
    return src.name if src is not None and src.name in members else None


def _fully_int8(
    g: _Graph, by_name: dict[str, onnx.NodeProto], members: set[str], feeding: set[str]
) -> bool:
    """Every input from outside the structure is dequantized, every internal
    edge goes through a Q/DQ, and the outputs reach a Q."""
    for name in members:
        node = by_name.get(name)
        if node is None:
            return False
        for tensor in node.input:
            if not tensor or g.is_const(tensor):
                continue
            dq = g.prod(tensor, *DEQUANT_OP_TYPES)
            if dq is not None and g.is_const(dq.input[0]):
                continue
            if _requantized_member(g, tensor, members) is None and not _dq_fed(
                g, tensor
            ):
                return False
        if name not in feeding and not _reaches_quantize(g, node):
            return False
    return True


def check_quantized(
    quantized: onnx.ModelProto, structures: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Structures with a Q/DQ between two of their own nodes.

    A fully INT8 form of a :data:`FUSED_INT8_KINDS` structure is matched as one
    INT8 kernel, so only a split one is reported.
    """
    g = _Graph(quantized)
    by_name = {n.name: n for n in quantized.graph.node if n.name}
    broken = []
    for s in structures:
        members = set(s["nodes"])
        pairs = []
        for name in s["nodes"]:
            node = by_name.get(name)
            if node is None:
                continue
            for tensor in node.input:
                src = _requantized_member(g, tensor, members)
                if src is not None:
                    pairs.append([src, name])
        if pairs and s["kind"] in FUSED_INT8_KINDS:
            if _fully_int8(g, by_name, members, {src for src, _ in pairs}):
                continue
        if pairs:
            broken.append(
                {"kind": s["kind"], "anchor": s["anchor"], "qdq_between": pairs}
            )
    return broken


def check_quantized_single_ops(
    quantized: onnx.ModelProto, structures: Iterable[dict[str, Any]] = ()
) -> list[dict[str, Any]]:
    """Ops with no INT8 kernel that sit between a DQ and a Q (rules R3, R5)."""
    g = _Graph(quantized)
    fused = _fused_members(structures)
    return [
        {"kind": kind, "node": node.name, "op_type": node.op_type}
        for node in quantized.graph.node
        if (kind := _single_op_kind(g, node, fused)) is not None
        and any(_dq_fed(g, t) for t in node.input if t)
        and _reaches_quantize(g, node)
    ]


def excluded_names(
    model: onnx.ModelProto,
    config_path: str | None,
    fp_nodes: Iterable[str],
    fp_op_types: Iterable[str] = (),
) -> set[str]:
    """Nodes mixed_precision_quantize.py keeps float (its default fp32 mode)."""
    patterns = list(fp_nodes)
    if config_path:
        config = json.loads(Path(config_path).read_text())
        patterns += list((config.get("exclude") or {}).get("node_names") or [])
        for entry in config.get("specific_layer_config", []):
            if is_float_only_config(entry.get("layer_config")):
                patterns += list(entry.get("target_node_names", []))
    if fp_op_types:
        patterns += exclusion_names(nodes_with_op_types(model, list(fp_op_types)))
    return match_node_names(model, patterns)


def report(result: dict[str, Any]) -> str:
    lines = [f"Special structures: {len(result['structures'])}"]
    counts: dict[str, int] = {}
    for s in result["structures"]:
        counts[s["kind"]] = counts.get(s["kind"], 0) + 1
    lines += [
        f"  {kind}: {n}  -> {KINDS[kind][0] if kind in KINDS else 'one kernel'}"
        for kind, n in sorted(counts.items())
    ]
    if result.get("pulled_back"):
        lines.append(
            f"PULLED BACK into INT8 by the quantizer (shared input tensor): "
            f"{result['pulled_back']}"
        )
    if result.get("bias_pulled_back"):
        lines.append(
            f"PULLED BACK into INT8 with their MatMul (bias Add): "
            f"{result['bias_pulled_back']}"
        )
    if result.get("pushed_float"):
        lines.append(
            f"EXCLUDED by the quantizer with their MatMul/bias-Add partner: "
            f"{result['pushed_float']}"
        )
    for f in result.get("split", []):
        lines.append(
            f"SPLIT {f['kind']} at {f['anchor']}: excluded {f['excluded']}, "
            f"still INT8 {f['quantized']} -> exclude those too"
        )
    for f in result.get("float_sandwich", []):
        lines.append(
            f"FLOAT SANDWICH {f['kind']} at {f['anchor']}: DQ from {f['quantized_producers']}, "
            f"Q to {f['quantized_consumers']} -> keep one side float as well"
        )
    for f in result.get("single_ops", []):
        if f["problem"] == "quantized":
            lines.append(
                f"NO INT8 KERNEL {f['kind']} {f['op_type']} {f['node']}: quantized "
                f"-> exclude it, with a float neighbour (R3)"
            )
        else:
            lines.append(
                f"FLOAT SANDWICH {f['kind']} {f['op_type']} {f['node']}: DQ from "
                f"{f['quantized_producers']}, Q to {f['quantized_consumers']} "
                f"-> keep one side float as well"
            )
    for f in result.get("stays_fp32", []):
        lines.append(
            f"STAYS FP32 {f['kind']} {f['op_type']} {f['node']}: DQ -> op -> Q, "
            f"no INT8 kernel -> CPU"
        )
    for f in result.get("broken", []):
        lines.append(
            f"BROKEN {f['kind']} at {f['anchor']}: Q/DQ between {f['qdq_between']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, help="float ONNX model")
    parser.add_argument("--config", help="Quark JSON config with exclude.node_names")
    parser.add_argument(
        "--fp-nodes", nargs="*", default=[], help="extra excluded nodes"
    )
    parser.add_argument(
        "--fp-op-types",
        help="comma-separated op types kept float, as for mixed_precision_quantize.py",
    )
    parser.add_argument(
        "--quantized", help="quantized model to check for broken structures"
    )
    parser.add_argument(
        "--mlir",
        nargs="*",
        default=[],
        help="compile directories (or MLIR files) of a compile of --model; "
        "adds the kernels it fused",
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    model = load_model(args.model)
    try:
        compiled = compiled_structures(args.mlir, model)
    except ValueError as e:
        parser.error(str(e))
    structures = find_structures(model) + compiled
    result: dict[str, Any] = {"structures": structures}
    fp_op_types = args.fp_op_types.split(",") if args.fp_op_types else []
    if args.config or args.fp_nodes or fp_op_types:
        excluded = excluded_names(model, args.config, args.fp_nodes, fp_op_types)
        # Check what mixed_precision_quantize.py will really exclude (rule R6).
        resolved = resolve_excludes(model, excluded)
        bias_adds = pulled_back_bias_adds(model, excluded, resolved)
        result["pulled_back"] = sorted(excluded - resolved - bias_adds)
        result["bias_pulled_back"] = sorted(bias_adds)
        result["pushed_float"] = sorted(resolved - excluded)
        result["split"], result["float_sandwich"] = check_plan(
            model, structures, resolved
        )
        result["single_ops"] = check_single_ops(model, resolved, structures)
    if args.quantized:
        quantized = load_model(args.quantized)
        result["broken"] = check_quantized(quantized, structures)
        result["stays_fp32"] = check_quantized_single_ops(quantized, structures)
    print(json.dumps(result, indent=2) if args.format == "json" else report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
