# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Census a model's operator types and match them to catalog flags.

Used at startup so the first flag proposal is grounded in the operator types the
model actually contains (e.g. Conv-heavy -> conv<->gemm flags).
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from math import prod
from pathlib import Path
from typing import Any

import onnx
from flag_catalog import FlagSpec
from onnx import shape_inference

# Element-wise ops split by arity. These are guidance so the census can steer
# the agent toward the relevant compile flags; the list only needs to be broadly
# representative -- a missing op just means the agent may iterate more. Keep it in
# sync as new ops become supported.
_ELEMENTWISE_UNARY = [
    "LeakyRelu",
    "Tanh",
    "Clip",
    "Cast",
    "Floor",
    "Relu",
    "Sigmoid",
    "Exp",
    "Abs",
    "Acos",
    "Acosh",
    "Asin",
    "Asinh",
    "Atan",
    "Atanh",
    "Ceil",
    "Cos",
    "Cosh",
    "DequantizeLinear",
    "Erf",
    "Hardmax",
    "Log",
    "Neg",
    "NonZero",
    "Not",
    "Optional",
    "OptionalGetElement",
    "OptionalHasElement",
    "QuantizeLinear",
    "Reciprocal",
    "Sign",
    "Sin",
    "Sinh",
    "Size",
    "StringNormalizer",
    "Tan",
    "Celu",
    "Elu",
    "HardSigmoid",
    "HardSwish",
    "Selu",
    "Shrink",
    "Softplus",
    "Softsign",
    "ThresholdedRelu",
]
_ELEMENTWISE_BINARY = [
    "Add",
    "Mul",
    "Equal",
    "Where",
    "Div",
    "Min",
    "Max",
    "Sub",
    "Less",
    "Greater",
    "Pow",
    "And",
    "BitShift",
    "Mean",
    "Mod",
    "Sum",
    "Xor",
    "CastLike",
    "GreaterOrEqual",
    "LessOrEqual",
    "PRelu",
]

# op type -> keywords to look for in a flag's name/description (lower-cased);
# a keyword matches where a word starts, so a stem such as "quantiz" matches
# "quantization" but not "dequantize". MatMul lowers to Gemm, so it also
# names the Gemm flags.
OP_KEYWORDS: dict[str, list[str]] = {
    "Conv": ["conv"],
    "ConvTranspose": ["convtranspose", "conv"],
    "Gemm": ["gemm"],
    "MatMul": ["matmul", "gemm"],
    "LSTM": ["lstm"],
    "Softmax": ["softmax"],
    "MaxPool": ["maxpool", "pool"],
    "AveragePool": ["averagepool", "avgpool", "pool"],
    "GlobalAveragePool": ["averagepool", "avgpool", "pool"],
    "Gather": ["gather"],
    "Slice": ["slice"],
    "Concat": ["concat"],
    "Transpose": ["transpose"],
    "Reshape": ["reshape"],
    **{op: ["elementwise", "unary"] for op in _ELEMENTWISE_UNARY},
    **{op: ["elementwise", "binary"] for op in _ELEMENTWISE_BINARY},
    # Ops whose flags are named after a *pattern* rather than the op, so plain
    # substring matching never reaches them. These entries come last on purpose:
    # they override (and extend) the element-wise defaults above for the ops
    # that appear in both, e.g. Quantize/DequantizeLinear are element-wise unary
    # AND the subject of quant/dequant matcher flags. These entries come last on
    # purpose: they override (and extend) the element-wise defaults above.
    "QuantizeLinear": ["elementwise", "unary", "qdq", "quantiz"],
    "DequantizeLinear": ["elementwise", "unary", "qdq", "dequantiz"],
    "RotaryEmbedding": ["rope", "rotary"],
    "GroupQueryAttention": ["gqa", "groupquery", "attention"],
    "MultiHeadAttention": ["mha", "attention"],
    "Attention": ["mha", "attention"],
    "MatMulNBits": ["matmulnbits", "matmul", "gemm"],
    "GridSample": ["gridsample"],
    "ScatterElements": ["scatter"],
    "LpNormalization": ["lpnorm", "normalization"],
    "InstanceNormalization": ["instancenorm", "normalization"],
    "LayerNormalization": ["layernorm", "normalization"],
    "Tile": ["tile"],
    "GatherElements": ["gather"],
    "Resize": ["resize"],
    "Pad": ["pad"],
    "TopK": ["topk"],
    # Trigonometric ops share one tag; they are also element-wise unary,
    # hence both tags.
    **{
        op: ["elementwise", "unary", "trig"]
        for op in ("Cos", "Tan", "Sinh", "Cosh", "Asinh", "Acosh", "Atanh")
    },
}


class ModelLoadError(ValueError):
    """A model file that cannot be read or parsed as ONNX."""


def load_model(path: str | Path) -> onnx.ModelProto:
    """The graph of the ONNX model at *path*, without its external data,
    which nothing here needs. Raises ``ModelLoadError`` naming *path* for a
    file that cannot be read or is not an ONNX model."""
    try:
        return onnx.load(str(Path(path)), load_external_data=False)
    except Exception as exc:  # noqa: BLE001
        # onnx raises DecodeError, ValidationError and OSError subclasses.
        raise ModelLoadError(
            f"{path}: the model cannot be loaded: {type(exc).__name__}: {exc}"
        ) from exc


def op_type_counts(model: onnx.ModelProto | str | Path) -> dict[str, int]:
    proto = _load(model)
    return dict(Counter(node.op_type for node in proto.graph.node))


# --------------------------------------------------------------------------
# Custom-op detection
# --------------------------------------------------------------------------
# Standard ONNX operator domains -- anything else is a custom op that needs a
# `custom_ops` op_config entry in the EP config file.
_STANDARD_ONNX_DOMAINS = {
    "",
    "ai.onnx",
    "ai.onnx.ml",
    "ai.onnx.training",
    "ai.onnx.preview.training",
}
# Quark quantization custom ops that must be supported (MX6 BFP QDQ, EQ/EDQ).
_QUARK_DOMAIN_PREFIX = "com.amd.quark"
_QUANT_CUSTOM_OP_TYPES = {"ExtendedQuantizeLinear", "ExtendedDequantizeLinear"}


@dataclass
class CustomOp:
    name: str  # node name
    op_type: str
    domain: str
    is_quant: bool  # a Quark quantization custom op (MX6 BFP QDQ / EQ-EDQ)


def detect_custom_ops(model: onnx.ModelProto | str | Path) -> list[CustomOp]:
    """Nodes using a non-standard operator domain.

    ``is_quant`` marks the Quark quantization custom ops (MX6 BFP QDQ,
    Extended[De]QuantizeLinear) that must be integrated via a `custom_ops`
    op_config; other non-standard-domain nodes are general custom ops.
    """
    proto = _load(model)
    found: list[CustomOp] = []
    for node in proto.graph.node:
        domain = node.domain or ""
        is_quant = (
            domain.startswith(_QUARK_DOMAIN_PREFIX)
            or node.op_type in _QUANT_CUSTOM_OP_TYPES
        )
        if domain not in _STANDARD_ONNX_DOMAINS or is_quant:
            found.append(
                CustomOp(
                    name=node.name,
                    op_type=node.op_type,
                    domain=domain,
                    is_quant=is_quant,
                )
            )
    return found


_WORD = re.compile(r"[a-z0-9]+")
# The compiler can name an op by its dialect op name (``onnx.Cast``).
_DIALECT_PREFIXES = ("onnx.", "tosa.", "xten_nn.")


def bare_op_type(op: str) -> str:
    """*op* without a dialect prefix: ``onnx.Cast`` is ``Cast``."""
    for prefix in _DIALECT_PREFIXES:
        if op.startswith(prefix):
            return op[len(prefix) :]
    return op


def keyword_hits(spec: FlagSpec, op_types: Iterable[str]) -> dict[str, set[str]]:
    """The keywords of *op_types* that the flag *spec* names, each with the op
    types it stands for.

    An op type's keywords are those of its name without a dialect prefix
    (``bare_op_type``): its ``OP_KEYWORDS`` entry, else that name in lower
    case. The flag names a keyword when a word of its name or
    description, in lower case, starts with it; words are the runs of
    letters and digits.
    """
    words = _WORD.findall(f"{spec.name} {spec.description}".lower())
    hits: dict[str, set[str]] = {}
    for op in op_types:
        bare = bare_op_type(op)
        for keyword in OP_KEYWORDS.get(bare, [bare.lower()]):
            if any(word.startswith(keyword) for word in words):
                hits.setdefault(keyword, set()).add(op)
    return hits


def match_flags_to_ops(
    op_counts: dict[str, int], catalog: list[FlagSpec]
) -> list[tuple[FlagSpec, str]]:
    matches: list[tuple[FlagSpec, str]] = []
    for spec in catalog:
        hit_ops = {op for ops in keyword_hits(spec, op_counts).values() for op in ops}
        if hit_ops:
            reason = (
                f"model contains {sorted(hit_ops)}; flag {spec.name} "
                f"({spec.path}) targets it"
            )
            matches.append((spec, reason))
    return matches


# --------------------------------------------------------------------------
# Pre-compile shape / size inspection
# --------------------------------------------------------------------------


@dataclass
class LargeLayer:
    name: str  # node name
    op_type: str
    output: str  # produced tensor name
    elements: int  # product of the known output dims


def _load(model: onnx.ModelProto | str | Path) -> onnx.ModelProto:
    return model if isinstance(model, onnx.ModelProto) else load_model(model)


def _dims(value_info: onnx.ValueInfoProto) -> list[int | None]:
    dims: list[int | None] = []
    for d in value_info.type.tensor_type.shape.dim:
        # A concrete dimension has dim_value > 0; symbolic/unknown dims -> None.
        dims.append(
            d.dim_value if d.HasField("dim_value") and d.dim_value > 0 else None
        )
    return dims


def input_shapes(model: onnx.ModelProto | str | Path) -> dict[str, list[int | None]]:
    """Declared shapes of the graph inputs (excluding initializers)."""
    proto = _load(model)
    initializers = {init.name for init in proto.graph.initializer}
    return {
        vi.name: _dims(vi) for vi in proto.graph.input if vi.name not in initializers
    }


def has_dynamic_inputs(model: onnx.ModelProto | str | Path) -> bool:
    """Whether a graph input of *model* is not fully static: a dimension that
    is symbolic or unnamed (a dynamic batch, say), a declared shape that is
    missing, or a type that is not a tensor. An initializer that the graph
    also lists as an input does not count.

    The compiler front end (``get_capability_v5``) rejects every op of such a
    model as having a "non-static shape", so the fast probe cannot estimate
    its offload; a full compile resolves the dimensions. A *model* that
    cannot be loaded is not called dynamic: the run's own checks report it.
    """
    try:
        proto = _load(model)
    except ModelLoadError:
        return False
    initializers = {init.name for init in proto.graph.initializer}
    for value_info in proto.graph.input:
        if value_info.name in initializers:
            continue
        if not value_info.type.HasField("tensor_type"):
            return True
        tensor_type = value_info.type.tensor_type
        if not tensor_type.HasField("shape"):
            return True
        if any(
            not (dim.HasField("dim_value") and dim.dim_value > 0)
            for dim in tensor_type.shape.dim
        ):
            return True
    return False


def output_shapes(model: onnx.ModelProto | str | Path) -> dict[str, list[int | None]]:
    """Per-tensor shapes after ONNX shape inference (value_info + graph outputs)."""
    inferred = shape_inference.infer_shapes(_load(model))
    shapes: dict[str, list[int | None]] = {}
    for vi in list(inferred.graph.value_info) + list(inferred.graph.output):
        shapes[vi.name] = _dims(vi)
    return shapes


def _element_count(dims: list[int | None]) -> int:
    known = [d for d in dims if d is not None]
    return int(prod(known)) if known else 0


def large_layers(
    model: onnx.ModelProto | str | Path, min_elements: int = 1_000_000
) -> list[LargeLayer]:
    """Nodes whose (inferred) output tensor has >= min_elements, largest first.

    Uses ONNX shape inference so the result is available BEFORE any compile. A
    layer whose output shape cannot be inferred (element count 0) is skipped.
    """
    proto = _load(model)
    shapes = output_shapes(proto)
    layers: list[LargeLayer] = []
    for node in proto.graph.node:
        for out in node.output:
            elements = _element_count(shapes.get(out, []))
            if elements >= min_elements:
                layers.append(
                    LargeLayer(
                        name=node.name,
                        op_type=node.op_type,
                        output=out,
                        elements=elements,
                    )
                )
    layers.sort(key=lambda layer: layer.elements, reverse=True)
    return layers


# --------------------------------------------------------------------------
# Pre-compile FM-spill proxy (heuristic fallback)
# --------------------------------------------------------------------------
# When no backend `DetailedSpillingAnalysis.csv` is available, this gives a
# rough, on-host estimate of which layers are likely to spill to L3.
# It is NOT a substitute for the report: it
# ignores tiling/layout and simply assumes a whole output feature map must fit
# in one column's L2. Any recommendation derived from it must be labelled as a
# heuristic, not as a fact from the spilling report.

# ONNX elem_type -> bytes per element.
_ELEM_BYTES: dict[int, int] = {
    onnx.TensorProto.FLOAT: 4,
    onnx.TensorProto.FLOAT16: 2,
    onnx.TensorProto.BFLOAT16: 2,
    onnx.TensorProto.DOUBLE: 8,
    onnx.TensorProto.INT8: 1,
    onnx.TensorProto.UINT8: 1,
    onnx.TensorProto.INT16: 2,
    onnx.TensorProto.UINT16: 2,
    onnx.TensorProto.INT32: 4,
    onnx.TensorProto.UINT32: 4,
    onnx.TensorProto.INT64: 8,
    onnx.TensorProto.UINT64: 8,
    onnx.TensorProto.BOOL: 1,
}
_DEFAULT_ELEM_BYTES = 4  # conservative when the dtype is unknown


@dataclass
class FmSpillEstimate:
    name: str  # node name
    op_type: str
    output: str  # produced tensor name
    elements: int
    bytes: int  # estimated footprint = elements * dtype size


def estimate_fm_spill_candidates(
    model: onnx.ModelProto | str | Path,
    l2_bytes: int,
) -> list[FmSpillEstimate]:
    """Heuristic: output FMs whose estimated footprint exceeds L2, largest first.

    *l2_bytes* is one column's L2, the product profile's
    ``l2_bytes_per_column``.

    Available BEFORE any compile (uses ONNX shape inference), so it is the
    fallback signal when a `DetailedSpillingAnalysis.csv` does not exist. Callers
    must present its output as a heuristic estimate, not a report fact.
    """
    inferred = shape_inference.infer_shapes(_load(model))
    elem_bytes: dict[str, int] = {}
    for vi in (
        list(inferred.graph.value_info)
        + list(inferred.graph.output)
        + list(inferred.graph.input)
    ):
        elem_bytes[vi.name] = _ELEM_BYTES.get(
            vi.type.tensor_type.elem_type, _DEFAULT_ELEM_BYTES
        )
    shapes = {
        vi.name: _dims(vi)
        for vi in list(inferred.graph.value_info) + list(inferred.graph.output)
    }
    out: list[FmSpillEstimate] = []
    for node in inferred.graph.node:
        for tensor in node.output:
            elements = _element_count(shapes.get(tensor, []))
            if elements <= 0:
                continue
            nbytes = elements * elem_bytes.get(tensor, _DEFAULT_ELEM_BYTES)
            if nbytes > l2_bytes:
                out.append(
                    FmSpillEstimate(
                        name=node.name,
                        op_type=node.op_type,
                        output=tensor,
                        elements=elements,
                        bytes=nbytes,
                    )
                )
    out.sort(key=lambda e: e.bytes, reverse=True)
    return out


# --------------------------------------------------------------------------
# Capability-probe offload estimate
# --------------------------------------------------------------------------
# A capability probe lists the nodes the compiler cannot offload, but writes no
# GOPs. These weigh each node by an estimate of its arithmetic ops from the
# ONNX shapes: 2 per multiply-add of a Conv, ConvTranspose, MatMul or Gemm,
# none for a node that only moves data, and one per output element for any
# other.

_DATA_MOVEMENT = frozenset(
    {
        "Cast",
        "Concat",
        "Constant",
        "Expand",
        "Flatten",
        "Gather",
        "Identity",
        "Pad",
        "Reshape",
        "Shape",
        "Slice",
        "Split",
        "Squeeze",
        "Tile",
        "Transpose",
        "Unsqueeze",
    }
)


def _shaped(proto: onnx.ModelProto) -> dict[str, list[int | None]]:
    """The shape of each tensor whose shape ONNX inference knows, initializers
    included."""
    inferred = shape_inference.infer_shapes(proto)
    shapes = {
        vi.name: _dims(vi)
        for vi in (
            list(inferred.graph.input)
            + list(inferred.graph.value_info)
            + list(inferred.graph.output)
        )
        if vi.type.tensor_type.HasField("shape")
    }
    shapes.update({init.name: list(init.dims) for init in proto.graph.initializer})
    return shapes


def _ops(node: onnx.NodeProto, shapes: dict[str, list[int | None]]) -> int | None:
    if node.op_type in _DATA_MOVEMENT:
        return 0
    out = shapes.get(node.output[0]) if node.output else None
    if out is None:
        return None
    elements = _element_count(out)
    if node.op_type in ("Conv", "ConvTranspose"):
        weight = shapes.get(node.input[1]) if len(node.input) > 1 else None
        if weight is None or len(weight) < 2:
            return None
        per_element = _element_count(weight[1:])
        if node.op_type == "Conv":
            return 2 * elements * per_element
        x = shapes.get(node.input[0])
        return None if x is None else 2 * _element_count(x) * per_element
    if node.op_type in ("MatMul", "Gemm"):
        a = shapes.get(node.input[0])
        if not a or a[-1] is None:
            return None
        trans_a = any(attr.name == "transA" and attr.i for attr in node.attribute)
        inner = a[0] if node.op_type == "Gemm" and trans_a else a[-1]
        return None if inner is None else 2 * elements * inner
    return elements


def node_ops(model: onnx.ModelProto | str | Path) -> dict[str, int | None]:
    """The estimated arithmetic ops of each node by name, ``None`` for a node
    whose shapes ONNX inference leaves unknown."""
    proto = _load(model)
    shapes = _shaped(proto)
    return {node.name: _ops(node, shapes) for node in proto.graph.node}


def capability_offload_estimate(
    model: onnx.ModelProto | str | Path, unsupported: Iterable[str]
) -> dict[str, Any]:
    """What a capability probe that rejected the nodes named *unsupported*
    leaves to offload: ``gops_pct``, the share of the model's estimated ops in
    the other nodes, and ``ops_pct``, the share of nodes. A name that is no
    node of *model* does not count. ``gops_pct`` is ``None``, and
    ``gops_unknown`` lists the nodes it lacks, when shape inference leaves
    any node's ops unknown.

    The compiler's offload can be lower: a capability probe neither applies
    the GOPs threshold nor compiles the partitions.
    """
    ops = node_ops(model)
    rejected = set(unsupported) & set(ops)
    estimate: dict[str, Any] = {
        "gops_pct": None,
        "ops_pct": round(100.0 * (1 - len(rejected) / len(ops)), 3) if ops else None,
        "unsupported_nodes": len(rejected),
        "model_nodes": len(ops),
    }
    unknown = sorted(name for name, value in ops.items() if value is None)
    if unknown:
        estimate["gops_unknown"] = unknown
        return estimate
    total = sum(value or 0 for value in ops.values())
    if total > 0:
        lost = sum(ops[name] or 0 for name in rejected)
        estimate["gops_pct"] = round(100.0 * (1 - lost / total), 3)
    return estimate
