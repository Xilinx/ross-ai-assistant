#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Check that an ONNX model follows the MX6 specification.

Three checks run on the main graph:

1. Every BFP QDQ node is a valid MX6 node.
2. No depthwise Conv is in MX6.
3. The BFP QDQ nodes follow the MX6 kernel and in-core chain rules: every
   operator that can run on an MX6 or C16 kernel has the BFP QDQ nodes it
   needs, and every BFP QDQ casts to the dtype the compiled model uses.

BFP QDQ attributes
------------------

A ``com.amd.quark`` ``BFPQuantizeDequantize`` node is MX6 when it sets all of
these attributes to the configuration the VAIML frontend accepts
(``AMDQuarkBFPQuantizeDequantizeOp::isMX6`` in onnx-mlir):

  bfp_method            to_bfp_prime
  axis                  1, or 0 on a rank-1 input such as a bias
  bit_width             13
  block_size            16
  rounding_mode         2
  sub_block_size        2
  sub_block_shift_bits  1

A missing attribute is rejected, even when the op's default value would match.
The frontend itself gives the BFP QDQ it adds on a Conv bias axis 0
(``no_bias_to_mx6_qdq`` in conv_patterns.pdll).

Depthwise Conv
--------------

A depthwise Conv has no MX6 implementation and must stay BF16, so a depthwise
Conv whose activation or weight comes from a BFP QDQ node is an error.  A
depthwise Conv has ``group > 1`` and one input channel per group (weight
dimension 1 is 1).

Kernel and in-core chain rules
------------------------------

A BFP QDQ on an activation is one of two kinds, set by
``convert_to_bfloat_before_bfp``:

  1   MX6: casts to bf16, then rounds to MX6
  2   bf16-only: casts to bf16

Any other value, or a missing attribute, is an error.  The frontend matches a
kernel on the presence of a BFP QDQ, whatever its kind, so the kind only says
which dtype the CPU reference sees.  BFP QDQ nodes on constants, such as Conv
weights and biases, are not checked for their kind.

The kernels that can read or write MX6:

  Kernel                 Matched when                      Reads MX6 on     Writes MX6
  Conv2dMx6              a non-depthwise Conv whose        its activation   yes
                         activation or weight comes from
                         a BFP QDQ; fuses a Relu, Sigmoid
                         or SiLU Mul(x, Sigmoid(x)) that
                         reads it
  Add/Sub/MulBf16C16     both inputs come from a BFP QDQ,  IFM2, see below  yes
                         rank-4 inputs of the output's
                         shape, a single user, not a SiLU
                         Mul(x, Sigmoid(x)); fuses a Relu,
                         see below
  Maxpool2dbf16C16       its input comes from a BFP QDQ;   its input        yes
                         2x2 stride 2, 3x3 stride 1 or 2,
                         or an odd KxK (K >= 5) stride 1
  AvgPool2dbf16C16       its input and its output have a   nothing          yes
                         BFP QDQ; square kernel
  ResizeNearestMx6Adf    a 2x nearest, asymmetric Resize   always           always
                         (nearest_mode floor or
                         round_prefer_floor) of a batch-1
                         input with a multiple of 16
                         channels; a BFP QDQ on its input
                         and its output, its only user
  PseudoOp:Concat        see below                         all or nothing   if MX6

Every other operator, and the model output, reads and writes bf16.

The single user of an Add/Sub/MulBf16C16 counts every direct user, BFP QDQ
nodes included: a second BFP QDQ on the output takes the operator off its
C16 kernel.  IFM2 is ONNX input 1, with two exceptions: the frontend moves a
constant to IFM2, and it moves a Conv2dMx6 with a single user from IFM2 to
IFM1 of an Add or a Mul when the other input is not such a Conv
(``putSingleUseConvOnIfm1`` in Mx6PromotionPass.cpp).  A Sub keeps its
inputs.

An Add/Sub/MulBf16C16 fuses a Relu with a single user that reads the
operator, or that reads a BFP QDQ with a single user on the operator's
output when the Relu's user is a BFP QDQ.  It then writes the Relu output,
and the frontend drops the BFP QDQ in between: its kind does not matter.
An operator whose single user is a Relu with several users runs on its
bf16 kernel.

An Add/Sub/MulBf16C16 must read an MX6 IFM2: going upstream from IFM2 through
BFP QDQ nodes and layout ops (Slice, Split, Reshape, Transpose, ...), it must
reach a tensor written in MX6 by a kernel or an MX6 Concat, or a constant.
A matched C16 kernel with a bf16 IFM2 is an error, fixed by removing the BFP
QDQ on IFM2.

This rule comes from one board failure, not from a kernel limit: a
(bf16, bf16) AddBf16C16 in the yolo12n attention ``Add(attn @ V, pe(V))``
gave a wrong output, and its root cause is not known.

A Conv2dMx6 writes the output of its fused activation, and the frontend drops
the BFP QDQ nodes between the Conv and the activation: their kind does not
matter.  ResizeNearestMx6Adf also requires one of a few overlays
(rai_1x4x4, aie2_6x4x4_performant, aie2_3x2x4_performant), which the model
does not tell.

In-core chains are assumed to happen whenever they can (latency first).  A
Conv2dMx6 with a single user is chained with that user when it is:

* a Maxpool2dbf16C16 with a kernel of 3 or less: the edge is bf16 (a larger
  stride-1 MaxPool is never chained);
* an AvgPool2dbf16C16: the edge is bf16;
* an Add/Sub/MulBf16C16: the edge is bf16 on IFM1.  When both inputs are
  such Convs, only the IFM1 Conv is chained.  A Conv on IFM2 is chained
  when IFM1 is not such a Conv, which only happens for a Sub; the edge is
  then MX6.

An edge that is not chained goes through L2.  It is MX6 when its producer
writes MX6 and every consumer reads MX6 on that input, bf16 otherwise.  A
consumer that always reads MX6 (Conv2dMx6, ResizeNearestMx6Adf, an MX6
Concat) converts a bf16 tensor, so its input edge is MX6 anyway.  The output
of ResizeNearestMx6Adf and of an MX6 Concat is MX6 for every consumer: a
bf16 consumer reads it through a CastMx6.

From VAIML ``optimize_level`` 3, a Slice is a PseudoOp Slice
(``match-slice-to-pseudo-op-slice``) that can carry MX6
(``Mx6PromotionPass``).  A kernel writes MX6 when every consumer of its
output reads MX6 or is a Slice that keeps whole blocks of 16 channels, and
at least one consumer reads MX6, directly or behind a Slice.  The Slices
then pass MX6 to their consumers that read MX6, and bf16 to the others.  A
bf16-only BFP QDQ does not stop it.  In the C2f block of YOLOv8, the Conv
before the split writes MX6, and the shortcut AddBf16C16 reads the split half
as MX6 on IFM2.  The default level is 3, the level of the MX6 regression
runs; pass ``--optimize-level 2`` for a model compiled at level 2.

A Concat is MX6 (``getMx6TypeIfEligible`` in LegalizationPatterns/Concat.cpp)
when:

* a strict majority of its inputs are in the MX6 datapath: going upstream
  through every operator, bf16 ones included (a LeakyRelu or a Tanh after a
  Conv2dMx6), the input reaches a Conv2dMx6 or a ResizeNearestMx6Adf.  The
  walk stops at a Concat and at an operator with an integer data tensor;
* one of its consumers, through BFP QDQ nodes, reads MX6 or is not an MLLib
  kernel (a Concat, a layout op, a Resize, a model output); a Slice is
  looked through to its consumers.  A rank-3 Concat on axis 2 whose inputs
  are all Reshapes [N,C,H,W] -> [N,C,H*W]
  passes whatever its consumers read: the frontend rewrites it before the
  check, which then sees the Reshape or Transpose the rewrite inserted
  (the class-score Concat of a YOLOv8 head, read by a Sigmoid);
* it does not only feed the model output;
* it is a rank-4 Concat on axis 1 (or a rank-3 one on axis 2) whose inputs
  are not integers and have a multiple of 16 elements on that axis.

An MX6 Concat reads all its inputs as MX6, and casts a bf16 input with a
CastMx6.

The data on its way to a consumer is MX6 when one of the BFP QDQ nodes in
between is MX6.  So a BFP QDQ whose edges are all bf16 must be bf16-only,
and one whose edges are all MX6 must be MX6, unless every path through it
has another MX6 QDQ.  A BFP QDQ that feeds both MX6 and bf16 edges must be
bf16-only, and every MX6 path through it needs an MX6 QDQ after it:

  t -> QDQ (bf16-only) --+-> bf16 consumer
                         +-> QDQ (MX6) -> MX6 consumer

An Add, Sub, Mul, MaxPool or AvgPool that could run on its C16 kernel but
lacks a BFP QDQ is reported when the C16 kernel would make at least one of
its edges MX6 and, for an Add, Sub or Mul, its IFM2 is MX6.  A 2x nearest
Resize must always run on ResizeNearestMx6Adf.  An edge that is MX6 must
have a BFP QDQ.

The rules do not model the rounding differences between a CastMx6 and a BFP
QDQ, the precision inside a kernel, the kernels that depend on the overlay,
the operators that run on the CPU, or the Concat rewrites of tiled
sub-graphs (TSG).

``fix_mx6_spec.py`` changes a model so that it passes this check.

Usage:
    python check_mx6_spec.py model.onnx [--optimize-level N]

The exit code is 0 when every check passes, 1 otherwise.
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterator, Optional, Sequence

import numpy as np
import onnx
from onnx import helper, numpy_helper

QUARK_DOMAIN = "com.amd.quark"
BFP_OP = "BFPQuantizeDequantize"

MX6_SPEC = {
    "bfp_method": "to_bfp_prime",
    "axis": 1,
    "bit_width": 13,
    "block_size": 16,
    "rounding_mode": 2,
    "sub_block_size": 2,
    "sub_block_shift_bits": 1,
}

# The two kinds of BFP QDQ on an activation, by convert_to_bfloat_before_bfp.
MX6 = "mx6"
BF16 = "bf16"
KIND_ATTR = "convert_to_bfloat_before_bfp"
KIND_VALUES = {MX6: 1, BF16: 2}
_KIND_BY_VALUE = {value: kind for kind, value in KIND_VALUES.items()}
_KIND_NAMES = {MX6: "MX6", BF16: "bf16-only"}

CONV_MX6 = "Conv2dMx6"
MAXPOOL_C16 = "Maxpool2dbf16C16"
AVGPOOL_C16 = "AvgPool2dbf16C16"
RESIZE_MX6 = "ResizeNearestMx6Adf"
BINARY_C16 = {"Add": "AddBf16C16", "Sub": "SubBf16C16", "Mul": "MulBf16C16"}

# The MX6 block size: an MX6 Concat input is a multiple of it on the axis.
MX6_BLOCK_SIZE = 16


def is_bfp_qdq(node: onnx.NodeProto) -> bool:
    return node.domain == QUARK_DOMAIN and node.op_type == BFP_OP


def node_name(node: onnx.NodeProto) -> str:
    """The node name, or its first output when the node is unnamed."""
    return node.name or node.output[0]


def bfp_attributes(node: onnx.NodeProto) -> dict:
    """The attributes set on ``node``, strings decoded."""
    attrs = {}
    for attr in node.attribute:
        value = helper.get_attribute_value(attr)
        attrs[attr.name] = value.decode() if isinstance(value, bytes) else value
    return attrs


def qdq_kind(node: onnx.NodeProto) -> Optional[str]:
    """``MX6`` or ``BF16`` for a BFP QDQ; ``None`` when the kind is not set."""
    return _KIND_BY_VALUE.get(bfp_attributes(node).get(KIND_ATTR))


def check_bfp_qdq(node: onnx.NodeProto, rank: Optional[int] = None) -> list[str]:
    """The MX6 violations of one BFP QDQ node; an empty list when it is MX6.

    ``rank`` is the rank of the node's input, needed for axis 0.
    """
    attrs = bfp_attributes(node)
    errors = []
    for name, expected in MX6_SPEC.items():
        if name not in attrs:
            errors.append(f"{name} missing, expected {expected!r}")
            continue
        if name == "axis":
            axis = attrs["axis"]
            if axis == 0 and rank is None:
                errors.append("axis=0 cannot be checked: unknown rank")
            elif axis != expected and not (axis == 0 and rank == 1):
                errors.append(
                    f"axis={axis}, expected {expected} (or 0 on a rank-1 input)"
                )
            continue
        if attrs[name] != expected:
            errors.append(f"{name}={attrs[name]!r}, expected {expected!r}")
    return errors


def tensor_ranks(model: onnx.ModelProto) -> dict[str, int]:
    """Rank of every tensor with a known shape in the main graph."""
    return {name: len(shape) for name, shape in tensor_shapes(model).items()}


def _inferred_graph(model: onnx.ModelProto) -> Optional[onnx.GraphProto]:
    """The main graph after ONNX shape inference, a BFP QDQ taken as an Identity."""
    copy = onnx.ModelProto()
    copy.CopyFrom(model)
    for node in copy.graph.node:
        if is_bfp_qdq(node):
            node.op_type = "Identity"
            node.domain = ""
            del node.attribute[:]
    try:
        copy = onnx.shape_inference.infer_shapes(copy, data_prop=True)
    except Exception:  # pylint: disable=broad-except
        return None
    return copy.graph


def _value_info_shapes(graph: onnx.GraphProto) -> dict[str, list[Optional[int]]]:
    shapes = {}
    for vi in [*graph.input, *graph.value_info, *graph.output]:
        tensor_type = vi.type.tensor_type
        if tensor_type.HasField("shape"):
            shapes[vi.name] = [
                dim.dim_value if dim.HasField("dim_value") else None
                for dim in tensor_type.shape.dim
            ]
    return shapes


def _value_info_types(graph: onnx.GraphProto) -> dict[str, int]:
    return {
        vi.name: vi.type.tensor_type.elem_type
        for vi in [*graph.input, *graph.value_info, *graph.output]
        if vi.type.tensor_type.elem_type
    }


def tensor_shapes(model: onnx.ModelProto) -> dict[str, list[Optional[int]]]:
    """Shape of every tensor with a known rank in the main graph.

    A symbolic or unknown dimension is ``None``.  Shapes come from the
    model's value infos, its initializers and ONNX shape inference.  A BFP
    QDQ node does not change the shape, so its output gets the shape of its
    input.
    """
    return _tensor_info(model)[0]


def _tensor_info(
    model: onnx.ModelProto,
) -> tuple[dict[str, list[Optional[int]]], dict[str, int]]:
    """The shapes (see ``tensor_shapes``) and element types of the main graph."""
    graph = model.graph
    inferred = _inferred_graph(model)
    shapes = {} if inferred is None else _value_info_shapes(inferred)
    types = {} if inferred is None else _value_info_types(inferred)
    shapes.update(_value_info_shapes(graph))
    types.update(_value_info_types(graph))
    for init in graph.initializer:
        shapes[init.name] = list(init.dims)
        types[init.name] = init.data_type
    # graph.node is topologically sorted, so one pass covers chained QDQs.
    for node in graph.node:
        if is_bfp_qdq(node):
            if node.input[0] in shapes:
                shapes.setdefault(node.output[0], shapes[node.input[0]])
            if node.input[0] in types:
                types.setdefault(node.output[0], types[node.input[0]])
    return shapes, types


def check_bfp_attributes(model: onnx.ModelProto) -> dict[str, list[str]]:
    """MX6 attribute violations of every BFP QDQ node, by node name.

    Every BFP QDQ node appears in the result; a valid one maps to an empty
    list.  An unnamed node is keyed by its output tensor name.
    """
    ranks = tensor_ranks(model)
    return {
        node_name(node): check_bfp_qdq(node, ranks.get(node.input[0]))
        for node in model.graph.node
        if is_bfp_qdq(node)
    }


def check_model(
    model: onnx.ModelProto, optimize_level: int = 3
) -> dict[str, list[str]]:
    """MX6 violations of the main graph, by node name.

    Every BFP QDQ node appears in the result, with its attribute violations
    (``check_bfp_attributes``) and its kernel and chain rule violations
    (``check_rules``); a valid one maps to an empty list.  A node that breaks
    a kernel or chain rule, such as an operator missing a BFP QDQ, appears
    too.  An unnamed node is keyed by its output tensor name.
    ``optimize_level`` is the VAIML ``optimize_level`` the model compiles with.
    """
    result = check_bfp_attributes(model)
    for name, errors in check_rules(model, optimize_level).items():
        result.setdefault(name, []).extend(errors)
    return result


def is_depthwise_conv(
    node: onnx.NodeProto, shapes: dict[str, list[Optional[int]]]
) -> Optional[bool]:
    """Whether a Conv node is depthwise; ``None`` when its shapes are unknown."""
    group = next((a.i for a in node.attribute if a.name == "group"), 1)
    if group <= 1:
        return False
    weight = shapes.get(node.input[1])
    if weight and len(weight) > 1 and weight[1] is not None:
        return weight[1] == 1
    data = shapes.get(node.input[0])
    if data and len(data) > 1 and data[1] is not None:
        return data[1] == group
    return None


def check_depthwise_convs(model: onnx.ModelProto) -> dict[str, str]:
    """Depthwise Convs of the main graph in MX6, by node name.

    A Conv is in MX6 when its activation or weight is the output of a BFP QDQ
    node.  An MX6 Conv with ``group > 1`` and unknown shapes is reported too:
    it cannot be shown not to be depthwise.  An unnamed node is keyed by its
    output tensor name.
    """
    shapes = tensor_shapes(model)
    bfp_outputs = {
        node.output[0]: node_name(node) for node in model.graph.node if is_bfp_qdq(node)
    }
    errors = {}
    for node in model.graph.node:
        if node.domain not in ("", "ai.onnx") or node.op_type != "Conv":
            continue
        mx6_inputs = [
            bfp_outputs[name] for name in node.input[:2] if name in bfp_outputs
        ]
        if not mx6_inputs:
            continue
        depthwise = is_depthwise_conv(node, shapes)
        if depthwise is False:
            continue
        kind = "depthwise Conv" if depthwise else "grouped Conv of unknown shape"
        errors[node_name(node)] = (
            f"{kind} in MX6 (BFP QDQ input: {', '.join(mx6_inputs)}); "
            "a depthwise Conv must be BF16"
        )
    return errors


# ---------------------------------------------------------------------------
# Kernel and in-core chain rules
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Use:
    """A consumer of a tensor, reached through zero or more BFP QDQ nodes.

    ``consumer`` is ``None`` for a model output, with ``index`` -1.
    """

    consumer: Optional[onnx.NodeProto]
    index: int
    qdqs: tuple


@dataclass
class Kernel:
    """The MX6 or C16 kernel an operator can run on."""

    node: onnx.NodeProto
    name: str
    # The tensor the kernel writes: the activation output when an activation
    # is fused.
    output: str
    # The inputs the kernel can read in MX6.
    mx6_inputs: frozenset = frozenset()
    # Whether the kernel converts a bf16 tensor on those inputs to MX6.
    converts: bool = False
    # The inputs that must come from a BFP QDQ for the kernel to match.
    qdq_inputs: tuple = ()
    # Whether the output must go to a BFP QDQ for the kernel to match.
    output_qdq: bool = False
    # Whether the kernel writes MX6 whatever its consumers read.
    always_mx6: bool = False
    ifm2: Optional[int] = None
    pool_size: int = 0
    # The activation nodes fused into the kernel, and the tensors between the
    # kernel and its output, which never leave the kernel.
    fused: tuple = ()
    internal: frozenset = frozenset()


@dataclass
class Edge:
    """The precision of a tensor on its way to one consumer."""

    tensor: str
    use: Use
    precision: str
    reason: str


class _Graph:
    """The main graph, with producers, consumers, shapes and constants."""

    def __init__(self, model: onnx.ModelProto) -> None:
        graph = model.graph
        self.model = model
        self.nodes = list(graph.node)
        self.shapes, self.types = _tensor_info(model)
        self.values = _constant_values(model)
        self.inputs = [vi.name for vi in graph.input]
        self.outputs = {vi.name for vi in graph.output}
        self.producer: dict[str, onnx.NodeProto] = {}
        self.consumers: dict[str, list] = defaultdict(list)
        self.constants = {init.name for init in graph.initializer}
        for node in self.nodes:
            for out in node.output:
                self.producer[out] = node
            for index, name in enumerate(node.input):
                if name:
                    self.consumers[name].append((node, index))
            if all(name in self.constants for name in node.input if name):
                self.constants.update(node.output)

    def from_qdq(self, tensor: str) -> bool:
        producer = self.producer.get(tensor)
        return producer is not None and is_bfp_qdq(producer)

    def source(self, tensor: str) -> str:
        """The tensor behind a chain of BFP QDQ nodes."""
        while self.from_qdq(tensor):
            tensor = self.producer[tensor].input[0]
        return tensor

    def uses(self, tensor: str, qdqs: tuple = ()) -> Iterator[Use]:
        """The consumers of ``tensor``, looking through BFP QDQ nodes."""
        for node, index in self.consumers[tensor]:
            if is_bfp_qdq(node):
                yield from self.uses(node.output[0], qdqs + (node,))
            else:
                yield Use(node, index, qdqs)
        if tensor in self.outputs:
            yield Use(None, -1, qdqs)

    def direct_users(self, tensor: str) -> int:
        return len(self.consumers[tensor]) + (tensor in self.outputs)

    def is_integer(self, node: onnx.NodeProto) -> bool:
        """Whether the data input or the first output of ``node`` is an integer.

        The frontend stops the MX6 datapath walk at such a node, for instance
        an int8 QuantizeLinear or DequantizeLinear.
        """
        tensors = [*node.input[:1], *node.output[:1]]
        return any(self.types.get(name) in _INTEGER_TYPES for name in tensors)


_INTEGER_TYPES = {
    onnx.TensorProto.BOOL,
    onnx.TensorProto.INT4,
    onnx.TensorProto.INT8,
    onnx.TensorProto.INT16,
    onnx.TensorProto.INT32,
    onnx.TensorProto.INT64,
    onnx.TensorProto.UINT4,
    onnx.TensorProto.UINT8,
    onnx.TensorProto.UINT16,
    onnx.TensorProto.UINT32,
    onnx.TensorProto.UINT64,
}


@dataclass
class Analysis:
    """The kernels, Concats and edge precisions the model compiles to."""

    graph: _Graph
    # The kernel of every operator expected on an MX6 or C16 kernel.
    kernels: dict[str, Kernel]
    # The operators of ``kernels`` that the frontend matches as they are.
    matched: set[str]
    concats: set[str]
    edges: list[Edge] = field(default_factory=list)

    def edge(self, consumer: onnx.NodeProto, index: int) -> Optional[Edge]:
        """The edge to input ``index`` of ``consumer``."""
        return next(
            (
                e
                for e in self.edges
                if e.use.consumer is consumer and e.use.index == index
            ),
            None,
        )

    def expected_kinds(self) -> dict[str, dict[str, str]]:
        """Per activation BFP QDQ, the precisions of its edges, with a reason."""
        kinds: dict[str, dict[str, str]] = defaultdict(dict)
        for edge in self.edges:
            for qdq in edge.use.qdqs:
                kinds[node_name(qdq)].setdefault(edge.precision, edge.reason)
        return kinds

    def qdq_edges(self) -> dict[str, list[Edge]]:
        """The edges that go through every BFP QDQ, by QDQ name."""
        edges: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.edges:
            for qdq in edge.use.qdqs:
                edges[node_name(qdq)].append(edge)
        return edges

    def qdq_needs(self) -> dict[str, "QdqNeed"]:
        """What every BFP QDQ on an activation edge needs, by QDQ name.

        The data on its way to a consumer is MX6 when one BFP QDQ of the path
        is MX6.  So a BFP QDQ whose edges are all bf16 must be bf16-only; one
        whose edges are all MX6 must be MX6, unless every path through it has
        another MX6 QDQ; and one that feeds both kinds must be bf16-only, with
        an MX6 QDQ after it on every MX6 path.
        """
        needs = {}
        for name, edges in self.qdq_edges().items():
            mx6 = [e for e in edges if e.precision == MX6]
            bf16 = [e for e in edges if e.precision == BF16]
            if not mx6:
                needs[name] = QdqNeed(BF16, bf16[0].reason)
                continue
            if not bf16:
                covered = all(_mx6_elsewhere(e.use.qdqs, name) for e in mx6)
                needs[name] = QdqNeed(MX6, mx6[0].reason, optional=covered)
                continue
            uncovered = [e for e in mx6 if not _mx6_after(e.use.qdqs, name)]
            reason = (
                f"{_KIND_NAMES[BF16]}: {bf16[0].reason}; "
                f"{_KIND_NAMES[MX6]}: {mx6[0].reason}"
            )
            needs[name] = QdqNeed(BF16, reason, mixed=True, uncovered=uncovered)
        return needs


@dataclass
class QdqNeed:
    """The kind an activation BFP QDQ needs.

    ``optional`` is set when every path through the QDQ has another MX6
    QDQ, so the kind does not matter.  A ``mixed`` QDQ feeds both MX6 and
    bf16 edges; ``uncovered`` lists its MX6 edges with no MX6 QDQ after it.
    """

    kind: str
    reason: str
    optional: bool = False
    mixed: bool = False
    uncovered: list = field(default_factory=list)


def _mx6_after(qdqs: tuple, name: str) -> bool:
    """Whether an MX6 QDQ follows the QDQ ``name`` on a path."""
    names = [node_name(q) for q in qdqs]
    after = qdqs[names.index(name) + 1 :]
    return any(qdq_kind(q) == MX6 for q in after)


def _mx6_elsewhere(qdqs: tuple, name: str) -> bool:
    """Whether a path has an MX6 QDQ other than ``name``."""
    return any(qdq_kind(q) == MX6 for q in qdqs if node_name(q) != name)


def _constant_values(model: onnx.ModelProto) -> dict[str, np.ndarray]:
    """The value of every initializer and Constant output of the main graph."""
    values = {
        init.name: numpy_helper.to_array(init) for init in model.graph.initializer
    }
    for node in model.graph.node:
        if node.op_type != "Constant" or node.domain not in ("", "ai.onnx"):
            continue
        for attr in node.attribute:
            if attr.name == "value":
                values[node.output[0]] = numpy_helper.to_array(attr.t)
            elif attr.name in ("value_ints", "value_floats"):
                values[node.output[0]] = np.array(helper.get_attribute_value(attr))
    return values


def _attr(node: onnx.NodeProto, name: str, default=None):
    for attr in node.attribute:
        if attr.name == name:
            value = helper.get_attribute_value(attr)
            return value.decode() if isinstance(value, bytes) else value
    return default


def _is_silu(graph: _Graph, node: onnx.NodeProto) -> bool:
    """Whether ``node`` is the Mul of a SiLU, ``Mul(x, Sigmoid(x))``."""
    sources = [graph.source(name) for name in node.input]
    for this, other in (sources, sources[::-1]):
        producer = graph.producer.get(this)
        if (
            producer is not None
            and producer.op_type == "Sigmoid"
            and graph.source(producer.input[0]) == other
        ):
            return True
    return False


def _binary_kernel(graph: _Graph, node: onnx.NodeProto) -> Optional[Kernel]:
    if len(node.input) != 2:
        return None
    lhs, rhs = node.input
    if lhs in graph.constants and rhs in graph.constants:
        return None
    output = node.output[0]
    out_shape = graph.shapes.get(output)
    if out_shape is not None and len(out_shape) != 4:
        return None
    for name in (lhs, rhs):
        shape = graph.shapes.get(name)
        if shape is not None and out_shape is not None and shape != out_shape:
            return None
    if node.op_type == "Mul" and _is_silu(graph, node):
        return None
    if graph.direct_users(output) != 1 or output in graph.outputs:
        return None
    relu = _binary_relu(graph, output)
    if relu is None:
        return None
    fused, internal, output = relu
    # A constant moves to input 1.  _put_single_use_conv_on_ifm1 may swap the
    # inputs of an Add or a Mul later, once the Conv2dMx6 are known.
    ifm2 = 0 if lhs in graph.constants and rhs not in graph.constants else 1
    return Kernel(
        node,
        BINARY_C16[node.op_type],
        output,
        mx6_inputs=frozenset({ifm2}),
        qdq_inputs=(0, 1),
        ifm2=ifm2,
        fused=fused,
        internal=internal,
    )


def _binary_relu(graph: _Graph, output: str) -> Optional[tuple[tuple, frozenset, str]]:
    """The Relu fused into a C16 binary kernel whose result is ``output``.

    Returns the fused nodes, the tensors inside the kernel and the tensor the
    kernel writes, or ``None`` when the frontend matches no C16 kernel.
    ``output`` has a single user.  The frontend sees a Relu as an
    ``onnx.Clip`` (add_bf16_c16.pdll):

    * ``match_bf16_c16_binary_relu`` fuses a Relu that reads the binary and
      has a single user;
    * the frontend duplicates every BFP QDQ, and
      ``drop_bf16_c16_binary_duplicated_middle_qdq`` drops the pair between
      the binary and a Relu when the BFP QDQ has a single user and the Relu
      a single user that is a BFP QDQ; the Relu is then fused too;
    * ``match_bf16_c16_binary`` refuses a binary with a Clip user, so a
      binary whose Relu has several users matches no C16 kernel.
    """
    unfused: tuple[tuple, frozenset, str] = ((), frozenset(), output)
    user = graph.consumers[output][0][0]
    if user.op_type == "Relu":
        if graph.direct_users(user.output[0]) != 1:
            return None
        return (user,), frozenset({output}), user.output[0]
    if not is_bfp_qdq(user):
        return unfused
    relu = _single_user(graph, user.output[0])
    if relu is None or relu.op_type != "Relu":
        return unfused
    relu_user = _single_user(graph, relu.output[0])
    if relu_user is None or not is_bfp_qdq(relu_user):
        return unfused
    return (user, relu), frozenset({output, user.output[0]}), relu.output[0]


def _put_single_use_conv_on_ifm1(graph: _Graph, kernels: dict[str, Kernel]) -> None:
    """Swap the inputs of an AddBf16C16 or MulBf16C16 as the frontend does.

    Only IFM2 of a C16 binary kernel reads MX6.  When IFM2 is a Conv2dMx6
    with a single user and IFM1 is not, the frontend moves the Conv to IFM1,
    so that the other operand is on IFM2 (``putSingleUseConvOnIfm1`` in
    Mx6PromotionPass.cpp).  A SubBf16C16 keeps its inputs in ONNX order.
    """
    for kernel in kernels.values():
        if kernel.name not in (BINARY_C16["Add"], BINARY_C16["Mul"]):
            continue
        if kernel.ifm2 is None:
            continue
        node = kernel.node
        ifm1 = 1 - kernel.ifm2
        if _chainable_conv(
            graph, kernels, node.input[kernel.ifm2], node
        ) and not _chainable_conv(graph, kernels, node.input[ifm1], node):
            kernel.ifm2 = ifm1
            kernel.mx6_inputs = frozenset({ifm1})


def _single_user(graph: _Graph, tensor: str) -> Optional[onnx.NodeProto]:
    """The only consumer of ``tensor``; ``None`` if it has several or none."""
    if graph.direct_users(tensor) != 1 or tensor in graph.outputs:
        return None
    node: onnx.NodeProto = graph.consumers[tensor][0][0]
    return node


def _conv_activation(graph: _Graph, output: str) -> tuple[tuple, frozenset, str]:
    """The activation fused into a Conv2dMx6 whose result is ``output``.

    Returns the fused nodes, the tensors inside the kernel and the tensor the
    kernel writes.  The kernel fuses a Relu, a Sigmoid or a SiLU
    ``Mul(x, Sigmoid(x))``, and drops the BFP QDQ nodes between the Conv and
    the activation (it computes the activation in a higher precision).
    """
    nothing: tuple[tuple, frozenset, str] = ((), frozenset(), output)
    fused: list = []
    internal = {output}
    tensor = output
    user = _single_user(graph, tensor)
    if user is not None and is_bfp_qdq(user):
        fused.append(user)
        tensor = user.output[0]
        internal.add(tensor)
    if tensor in graph.outputs:
        return nothing
    users = [node for node, _ in graph.consumers[tensor]]
    if len(users) == 1 and users[0].op_type in ("Relu", "Sigmoid"):
        return (*fused, users[0]), frozenset(internal), users[0].output[0]
    if len(users) != 2:
        return nothing
    sigmoid = next((n for n in users if n.op_type == "Sigmoid"), None)
    mul = next((n for n in users if n.op_type == "Mul"), None)
    if sigmoid is None or mul is None:
        return nothing
    middle = sigmoid.output[0]
    internal.add(middle)
    fused.append(sigmoid)
    # The SiLU may have BFP QDQ nodes between the Sigmoid and the Mul.
    while (next_user := _single_user(graph, middle)) is not None and is_bfp_qdq(
        next_user
    ):
        fused.append(next_user)
        middle = next_user.output[0]
        internal.add(middle)
    if _single_user(graph, middle) is not mul or set(mul.input) != {tensor, middle}:
        return nothing
    return (*fused, mul), frozenset(internal), mul.output[0]


def _square_pool(node: onnx.NodeProto) -> Optional[tuple[int, int]]:
    """``(kernel, stride)`` of a square 2D pool; ``None`` otherwise."""
    kernel = list(_attr(node, "kernel_shape", []))
    strides = list(_attr(node, "strides", [1] * len(kernel)))
    dilations = list(_attr(node, "dilations", [1] * len(kernel)))
    if len(kernel) != 2 or len(set(kernel)) != 1 or len(set(strides)) != 1:
        return None
    if any(d != 1 for d in dilations):
        return None
    return kernel[0], strides[0]


def _maxpool_kernel(node: onnx.NodeProto) -> Optional[Kernel]:
    pool = _square_pool(node)
    if pool is None:
        return None
    size, stride = pool
    supported = (
        (size == 2 and stride == 2)
        or (size == 3 and stride in (1, 2))
        or (size >= 5 and size % 2 == 1 and stride == 1)
    )
    if not supported:
        return None
    return Kernel(
        node,
        MAXPOOL_C16,
        node.output[0],
        mx6_inputs=frozenset({0}),
        qdq_inputs=(0,),
        pool_size=size,
    )


def _avgpool_kernel(node: onnx.NodeProto) -> Optional[Kernel]:
    pool = _square_pool(node)
    if pool is None:
        return None
    size, stride = pool
    if stride & (stride - 1):
        return None
    return Kernel(
        node,
        AVGPOOL_C16,
        node.output[0],
        qdq_inputs=(0,),
        output_qdq=True,
        pool_size=size,
    )


def _resize_scales(graph: _Graph, node: onnx.NodeProto) -> Optional[list[float]]:
    in_shape = graph.shapes.get(node.input[0])
    if len(node.input) > 2 and node.input[2] in graph.values:
        scales = graph.values[node.input[2]]
        if scales.size:
            return [float(s) for s in scales.flatten()]
    sizes = None
    if len(node.input) > 3 and node.input[3] in graph.values:
        sizes = [int(s) for s in graph.values[node.input[3]].flatten()]
    elif node.output[0] in graph.shapes:
        sizes = graph.shapes[node.output[0]]
    if sizes is None or in_shape is None or len(sizes) != len(in_shape):
        return None
    if any(s is None or i in (None, 0) for s, i in zip(sizes, in_shape)):
        return None
    return [s / i for s, i in zip(sizes, in_shape)]


def _resize_kernel(graph: _Graph, node: onnx.NodeProto) -> Optional[Kernel]:
    """ResizeNearestMx6Adf, as its metadata allows it (ResizeNearestMx6Adf.yaml).

    The kernel also requires one of a few overlays, which the model does not
    tell.
    """
    if _attr(node, "mode", "nearest") != "nearest":
        return None
    if _attr(node, "coordinate_transformation_mode", "half_pixel") != "asymmetric":
        return None
    if _attr(node, "nearest_mode", "round_prefer_floor") not in (
        "floor",
        "round_prefer_floor",
    ):
        return None
    shape = graph.shapes.get(node.input[0])
    if shape is not None:
        if len(shape) != 4 or shape[0] not in (1, None):
            return None
        if shape[1] is not None and shape[1] % MX6_BLOCK_SIZE:
            return None
    if _resize_scales(graph, node) != [1.0, 1.0, 2.0, 2.0]:
        return None
    return Kernel(
        node,
        RESIZE_MX6,
        node.output[0],
        mx6_inputs=frozenset({0}),
        converts=True,
        qdq_inputs=(0,),
        output_qdq=True,
        always_mx6=True,
    )


def candidate_kernel(graph: _Graph, node: onnx.NodeProto) -> Optional[Kernel]:
    """The MX6 or C16 kernel ``node`` can run on, whatever its BFP QDQs.

    A Conv is an exception: it is MX6 only when its activation or weight
    already comes from a BFP QDQ; any other Conv is an intended BF16 Conv.
    """
    if node.domain not in ("", "ai.onnx"):
        return None
    if node.op_type == "Conv":
        if is_depthwise_conv(node, graph.shapes):
            return None
        if not any(graph.from_qdq(name) for name in node.input[:2]):
            return None
        fused, internal, output = _conv_activation(graph, node.output[0])
        return Kernel(
            node,
            CONV_MX6,
            output,
            mx6_inputs=frozenset({0}),
            converts=True,
            fused=fused,
            internal=internal,
        )
    if node.op_type in BINARY_C16:
        return _binary_kernel(graph, node)
    if node.op_type == "MaxPool":
        return _maxpool_kernel(node)
    if node.op_type == "AveragePool":
        return _avgpool_kernel(node)
    if node.op_type == "Resize":
        return _resize_kernel(graph, node)
    return None


def missing_qdqs(graph: _Graph, kernel: Kernel) -> list[str]:
    """What ``kernel`` lacks to be matched by the frontend."""
    missing = [
        f"a BFP QDQ on input {index}"
        for index in kernel.qdq_inputs
        if not graph.from_qdq(kernel.node.input[index])
    ]
    if kernel.output_qdq:
        users = graph.consumers[kernel.output]
        if not any(is_bfp_qdq(user) for user, _ in users):
            missing.append("a BFP QDQ on its output")
        elif kernel.name == RESIZE_MX6 and graph.direct_users(kernel.output) != 1:
            missing.append("its output BFP QDQ as its only user")
    return missing


def _reads_mx6(use: Use, kernels: dict[str, Kernel], concats: set[str]) -> bool:
    if use.consumer is None:
        return False
    name = node_name(use.consumer)
    if use.consumer.op_type == "Concat":
        return name in concats
    kernel = kernels.get(name)
    return kernel is not None and use.index in kernel.mx6_inputs


def _converts(use: Use, kernels: dict[str, Kernel], concats: set[str]) -> bool:
    """Whether the consumer reads ``use`` as MX6 whatever the stored dtype."""
    if use.consumer is None:
        return False
    name = node_name(use.consumer)
    if use.consumer.op_type == "Concat":
        return name in concats
    kernel = kernels.get(name)
    return kernel is not None and kernel.converts and use.index in kernel.mx6_inputs


def _consumer_text(use: Use, kernels: dict[str, Kernel], concats: set[str]) -> str:
    if use.consumer is None:
        return "the model output"
    name = node_name(use.consumer)
    kernel = kernels.get(name)
    if kernel is not None:
        what = kernel.name
    elif use.consumer.op_type == "Concat":
        what = "MX6 Concat" if name in concats else "bf16 Concat"
    else:
        what = use.consumer.op_type
    return f"{name} ({what}) input {use.index}"


class _Writers:
    """Which tensors are written in MX6 by a kernel or an MX6 Concat."""

    def __init__(
        self, graph: _Graph, kernels: dict[str, Kernel], concats: set[str]
    ) -> None:
        self.graph = graph
        self.kernels = kernels
        self.concats = concats
        self.by_tensor = {kernel.output: kernel for kernel in kernels.values()}

    def writes_mx6(self, tensor: str) -> bool:
        if tensor in self.by_tensor:
            return True
        return self.mx6_concat(tensor) is not None

    def mx6_concat(self, tensor: str) -> Optional[onnx.NodeProto]:
        """The MX6 Concat that writes ``tensor``, if any."""
        producer = self.graph.producer.get(tensor)
        if (
            producer is not None
            and producer.op_type == "Concat"
            and node_name(producer) in self.concats
        ):
            return producer
        return None


# The layout ops the frontend walks through: PseudoOp Slice, Split, Reshape
# and Transpose, and the raw Reshape and Transpose before legalization.
_LAYOUT_OPS = {
    "Slice",
    "Split",
    "Reshape",
    "Transpose",
    "Squeeze",
    "Unsqueeze",
    "Flatten",
}
# The Concat consumers that are not MLLib kernels.  The frontend takes such a
# consumer as able to read MX6 (hasMx6CapableConsumer in Concat.cpp).  A
# Resize is a templated graph, never an MLLib kernel.
_NON_KERNEL_OPS = {
    "Concat",
    "Reshape",
    "Transpose",
    "Squeeze",
    "Unsqueeze",
    "Flatten",
    "Split",
    "Identity",
    "Resize",
}


def _kernel_owners(kernels: dict[str, Kernel]) -> dict[str, Kernel]:
    """The kernel of every operator and fused activation, by node name."""
    owners = {}
    for kernel in kernels.values():
        for node in (kernel.node, *kernel.fused):
            owners[node_name(node)] = kernel
    return owners


def in_mx6_datapath(graph: _Graph, kernels: dict[str, Kernel], tensor: str) -> bool:
    """Whether a Concat input counts as MX6 (isProducerInMx6Datapath).

    The walk goes upstream from ``tensor`` and succeeds at a Conv2dMx6 or a
    ResizeNearestMx6Adf.  The frontend crosses the BFP QDQ nodes, the
    PseudoOps, every MLLib kernel and every templated graph, whatever its
    dtype, so a bf16 activation such as a LeakyReluBf16 or a TanhTemplated
    is crossed too.  The walk stops at a Concat, at an operator with an
    integer data tensor and at a model input.  An operator that runs on the
    CPU stops the frontend walk too, but is not modeled: it is crossed.
    """
    owners = _kernel_owners(kernels)
    stack, seen = [tensor], set()
    while stack:
        name = stack.pop()
        if name in seen or name in graph.constants:
            continue
        seen.add(name)
        node = graph.producer.get(name)
        if node is None:
            continue
        if is_bfp_qdq(node):
            stack.append(node.input[0])
            continue
        kernel = owners.get(node_name(node))
        if kernel is not None and kernel.name in (CONV_MX6, RESIZE_MX6):
            return True
        if node.op_type == "Concat" or graph.is_integer(node):
            continue
        stack.extend(i for i in node.input if i)
    return False


def _mx6_capable_consumer(
    graph: _Graph, kernels: dict[str, Kernel], concats: set[str], tensor: str
) -> bool:
    """Whether a consumer of ``tensor`` may read it as MX6 (hasMx6CapableConsumer).

    The BFP QDQ nodes are looked through.  A consumer that reads MX6, a
    model output and an operator that is not an MLLib kernel (a Concat, a
    layout op, a Resize) count.  A Slice is looked through to its consumers.
    """
    for use in graph.uses(tensor):
        consumer = use.consumer
        if consumer is None:
            return True
        if consumer.op_type == "Slice" and use.index == 0:
            if _mx6_capable_consumer(graph, kernels, concats, consumer.output[0]):
                return True
            continue
        if consumer.op_type in _NON_KERNEL_OPS:
            return True
        if _reads_mx6(use, kernels, concats):
            return True
    return False


def _is_hw_flattening_reshape(graph: _Graph, node: onnx.NodeProto) -> bool:
    """Whether ``node`` reshapes [N,C,H,W] to [N,C,H*W]."""
    if node.op_type != "Reshape":
        return False
    before = graph.shapes.get(node.input[0])
    after = graph.shapes.get(node.output[0])
    if not before or not after or None in before or None in after:
        return False
    if len(before) != 4:
        return False
    n, c, h, w = before
    return after == [n, c, h * w]


def _flattened_spatial_concat(graph: _Graph, node: onnx.NodeProto) -> bool:
    """Whether the frontend makes a channel-innermost copy of the Concat.

    A rank-3 Concat on axis 2 whose inputs are all Reshapes that flatten H
    and W, such as the class-score head of YOLOv8 and later, is rewritten
    before its MX6 type is decided: by
    ``sink-ops-through-concat`` into a Concat followed by a Reshape, or by
    ``ChannelVectorizedFeedingFlattenConcatLegalization`` into a
    channel-innermost Concat followed by a Transpose.  The consumer check
    (``hasMx6CapableConsumer``) then sees that Reshape or Transpose, takes it
    as able to read MX6, and the Concat is MX6 whatever its real consumers
    read.  A rank-2 Concat is never MX6 (``getMx6TypeIfEligible`` only
    accepts rank 4 on axis 1 and rank 3 on axis 2), so it is not modeled.
    """
    shape = graph.shapes.get(node.output[0])
    if shape is None or len(shape) != 3:
        return False
    if _attr(node, "axis", 0) % 3 != 2:
        return False
    for name in node.input:
        producer = graph.producer.get(graph.source(name))
        if producer is None or not _is_hw_flattening_reshape(graph, producer):
            return False
    return True


def _concat_is_mx6(
    graph: _Graph, kernels: dict[str, Kernel], concats: set[str], node: onnx.NodeProto
) -> bool:
    """Whether a Concat is MX6, as ``getMx6PseudoOpConcatType`` in Concat.cpp.

    The Concat does not only feed the model output, one of its consumers may
    read MX6 (or the frontend hides its consumers, see
    ``_flattened_spatial_concat``), a strict majority of its inputs are in
    the MX6 datapath, and it is a rank-4 Concat on axis 1 (or a rank-3 one
    on axis 2) whose inputs have a multiple of 16 elements on that axis.
    """
    output = node.output[0]
    shape = graph.shapes.get(output)
    if shape is not None:
        axis = _attr(node, "axis", 0) % len(shape)
        if not ((len(shape) == 4 and axis == 1) or (len(shape) == 3 and axis == 2)):
            return False
        for name in node.input:
            dims = graph.shapes.get(name)
            if dims and dims[axis] is not None and dims[axis] % MX6_BLOCK_SIZE:
                return False
    uses = list(graph.uses(output))
    if all(use.consumer is None for use in uses):
        return False
    if not _mx6_capable_consumer(
        graph, kernels, concats, output
    ) and not _flattened_spatial_concat(graph, node):
        return False
    # An integer input cannot be cast to MX6.
    if any(graph.types.get(name) in _INTEGER_TYPES for name in node.input):
        return False
    mx6_producers = sum(in_mx6_datapath(graph, kernels, name) for name in node.input)
    return 2 * mx6_producers > len(node.input)


def _decide_concats(graph: _Graph, kernels: dict[str, Kernel]) -> set[str]:
    """The Concats that are MX6, iterated until the decision is stable."""
    concat_nodes = [
        n for n in graph.nodes if n.op_type == "Concat" and n.domain in ("", "ai.onnx")
    ]
    concats: set[str] = set()
    for _ in range(len(concat_nodes) + 1):
        decided = {
            node_name(node)
            for node in concat_nodes
            if _concat_is_mx6(graph, kernels, concats, node)
        }
        if decided == concats:
            break
        concats = decided
    return concats


def _chainable_conv(
    graph: _Graph, kernels: dict[str, Kernel], tensor: str, user: onnx.NodeProto
) -> bool:
    """Whether ``tensor`` is written by a Conv2dMx6 whose only user is ``user``."""
    source = graph.source(tensor)
    kernel = next(
        (k for k in kernels.values() if k.name == CONV_MX6 and k.output == source),
        None,
    )
    if kernel is None:
        return False
    uses = list(graph.uses(kernel.output))
    return len(uses) == 1 and uses[0].consumer is user


def _chained_precision(
    graph: _Graph, kernels: dict[str, Kernel], conv: Kernel
) -> Optional[tuple[str, str]]:
    """``(precision, reason)`` of the edge of a chained Conv2dMx6, else None."""
    uses = list(graph.uses(conv.output))
    if len(uses) != 1 or uses[0].consumer is None:
        return None
    use = uses[0]
    user = kernels.get(node_name(use.consumer))
    if user is None:
        return None
    if user.name == MAXPOOL_C16:
        if user.pool_size > 3:
            return None
        return BF16, f"{CONV_MX6} -> {MAXPOOL_C16} is chained, the chained edge is bf16"
    if user.name == AVGPOOL_C16:
        return BF16, f"{CONV_MX6} -> {AVGPOOL_C16} is chained, the chained edge is bf16"
    if user.name in BINARY_C16.values():
        binary = use.consumer
        ifm1 = 1 - user.ifm2
        if use.index == ifm1:
            return BF16, (
                f"{CONV_MX6} -> {user.name} IFM1 is chained, the chained edge is bf16"
            )
        # The Conv is on IFM2.  It is chained only when the IFM1 operand is not
        # a single-use Conv2dMx6 too, otherwise that Conv is chained and this
        # edge goes through L2.  An Add or a Mul only keeps a single-use Conv
        # on IFM2 in that case (_put_single_use_conv_on_ifm1), so a chained
        # IFM2 is always a Sub.  The Conv writes MX6 to IFM2.
        if _chainable_conv(graph, kernels, binary.input[ifm1], binary):
            return None
        return MX6, f"{CONV_MX6} -> {user.name} IFM2 is chained, IFM2 reads MX6"
    return None


def _slice_keeps_mx6_blocks(graph: _Graph, node: onnx.NodeProto) -> bool:
    """Whether a Slice keeps whole MX6 blocks of 16 channels.

    As ``slicePreservesMx6Blocks`` in Mx6PromotionPass.cpp: the steps are 1,
    the input and the output have a multiple of 16 channels (axis 1), and a
    slice of the channel axis starts on a block boundary.
    """
    if node.op_type != "Slice" or node.domain not in ("", "ai.onnx"):
        return False
    before = graph.shapes.get(node.input[0])
    after = graph.shapes.get(node.output[0])
    if not before or not after or len(before) < 2 or len(before) != len(after):
        return False
    if before[1] is None or after[1] is None:
        return False
    if before[1] % MX6_BLOCK_SIZE or after[1] % MX6_BLOCK_SIZE:
        return False
    inputs = list(node.input) + [""] * (5 - len(node.input))
    starts = graph.values.get(inputs[1])
    axes = graph.values.get(inputs[3]) if inputs[3] else None
    steps = graph.values.get(inputs[4]) if inputs[4] else None
    if starts is None or (inputs[3] and axes is None) or (inputs[4] and steps is None):
        return False
    starts = [int(v) for v in np.ravel(starts)]
    axes = (
        [int(v) % len(before) for v in np.ravel(axes)]
        if axes is not None
        else list(range(len(starts)))
    )
    if steps is not None and any(int(v) != 1 for v in np.ravel(steps)):
        return False
    for axis, start in zip(axes, starts):
        if axis == 1 and start % MX6_BLOCK_SIZE:
            return False
    return True


def _mx6_slices(
    graph: _Graph,
    kernels: dict[str, Kernel],
    concats: set[str],
    tensor: str,
    uses: list[Use],
) -> Optional[list[onnx.NodeProto]]:
    """The Slices that carry the MX6 output of a kernel at optimize level 3.

    From optimize level 3 (``match-slice-to-pseudo-op-slice``) a Slice is a
    PseudoOp Slice.  ``Mx6PromotionPass`` writes a kernel output in MX6 when
    every user reads MX6 or is a Slice that keeps whole MX6 blocks, and at
    least one MX6 reader is found, directly or behind a Slice.  The Slices
    then carry MX6 to their users that read MX6 and dequantize it for the
    others.  A bf16-only BFP QDQ in the ONNX does not stop it: the frontend
    drops it.  Returns ``None`` when the output is not promoted this way.
    """
    slices = []
    useful = False
    for use in uses:
        if _reads_mx6(use, kernels, concats):
            useful = True
            continue
        node = use.consumer
        if node is None or use.index != 0 or not _slice_keeps_mx6_blocks(graph, node):
            return None
        slices.append(node)
        useful |= any(
            _reads_mx6(slice_use, kernels, concats)
            for slice_use in graph.uses(node.output[0])
        )
    if not slices or not useful:
        return None
    return slices


def _edges(
    graph: _Graph,
    kernels: dict[str, Kernel],
    concats: set[str],
    optimize_level: int = 3,
) -> list[Edge]:
    writers = _Writers(graph, kernels, concats)
    # The edges to a fused activation stay in the kernel.
    internal = set().union(*(kernel.internal for kernel in kernels.values()))
    tensors = list(graph.inputs)
    for node in graph.nodes:
        if not is_bfp_qdq(node):
            tensors.extend(node.output)
    # The Slice outputs that carry MX6, and the kernel outputs they come from.
    carried: dict[str, str] = {}
    promoted: set[str] = set()
    if optimize_level >= 3:
        for tensor in tensors:
            writer = writers.by_tensor.get(tensor)
            if writer is None or writer.always_mx6:
                continue
            slices = _mx6_slices(
                graph, kernels, concats, tensor, list(graph.uses(tensor))
            )
            if slices is None:
                continue
            promoted.add(tensor)
            for node in slices:
                carried[node.output[0]] = node_name(node)
    edges = []
    for tensor in tensors:
        if tensor in graph.constants or tensor in internal:
            continue
        uses = list(graph.uses(tensor))
        if not uses:
            continue
        if tensor in promoted:
            reason = (
                "its producer writes MX6 to readers of MX6 and to PseudoOp "
                "Slices that carry it (optimize level 3)"
            )
            edges.extend(Edge(tensor, use, MX6, reason) for use in uses)
            continue
        if tensor in carried:
            for use in uses:
                consumer = _consumer_text(use, kernels, concats)
                if _reads_mx6(use, kernels, concats):
                    reason = f"the PseudoOp Slice {carried[tensor]} carries MX6"
                    edges.append(Edge(tensor, use, MX6, reason))
                else:
                    reason = f"its consumer {consumer} cannot read MX6"
                    edges.append(Edge(tensor, use, BF16, reason))
            continue
        writer = writers.by_tensor.get(tensor)
        if writer is not None and writer.always_mx6:
            reason = f"{writer.name} always writes MX6"
            edges.extend(Edge(tensor, use, MX6, reason) for use in uses)
            continue
        concat = writers.mx6_concat(tensor)
        if concat is not None:
            # A bf16 consumer reads the MX6 result through a CastMx6.
            reason = f"the MX6 Concat {node_name(concat)} writes MX6"
            edges.extend(Edge(tensor, use, MX6, reason) for use in uses)
            continue
        if writer is not None and writer.name == CONV_MX6:
            chained = _chained_precision(graph, kernels, writer)
            if chained is not None:
                edges.append(Edge(tensor, uses[0], *chained))
                continue
        writes = writers.writes_mx6(tensor)
        bf16_reader = next(
            (use for use in uses if not _reads_mx6(use, kernels, concats)), None
        )
        for use in uses:
            consumer = _consumer_text(use, kernels, concats)
            if writes and bf16_reader is None:
                edges.append(
                    Edge(
                        tensor,
                        use,
                        MX6,
                        "its producer writes MX6 and every consumer reads MX6",
                    )
                )
            elif _converts(use, kernels, concats):
                edges.append(Edge(tensor, use, MX6, f"{consumer} always reads MX6"))
            elif not writes:
                producer = graph.producer.get(tensor)
                reason = (
                    "it is a model input, in bf16"
                    if producer is None
                    else f"its producer {node_name(producer)} writes bf16"
                )
                edges.append(Edge(tensor, use, BF16, reason))
            else:
                reader = _consumer_text(bf16_reader, kernels, concats)
                edges.append(
                    Edge(tensor, use, BF16, f"its consumer {reader} cannot read MX6")
                )
    return edges


def _bf16_ifm2(
    graph: _Graph, kernels: dict[str, Kernel], concats: set[str], kernel: Kernel
) -> Optional[str]:
    """Why IFM2 of a C16 binary kernel is bf16, or ``None`` when it is MX6.

    A C16 binary kernel with a bf16 IFM2 is rejected because of one board
    failure: the yolo12n attention ``Add(attn @ V, pe(V))``, whose operands
    come from a Transpose and a depthwise Conv, gave a wrong output on a
    (bf16, bf16) AddBf16C16.  The kernel metadata has a bf16 IFM2 path, so
    the rule is empirical (see the module docstring).

    IFM2 is MX6 when, going upstream through BFP QDQ nodes and layout ops,
    it reaches a tensor written in MX6 by a kernel or an MX6 Concat: the
    frontend keeps MX6 through the Slice, Split, Reshape and Transpose
    PseudoOps.  A constant IFM2 is accepted.
    """
    if kernel.name not in BINARY_C16.values() or kernel.ifm2 is None:
        return None
    writers = _Writers(graph, kernels, concats)
    tensor = kernel.node.input[kernel.ifm2]
    while True:
        if tensor in graph.constants or writers.writes_mx6(tensor):
            return None
        producer = graph.producer.get(tensor)
        if producer is None:
            return f"IFM2 {tensor} is a model input, in bf16"
        if is_bfp_qdq(producer) or producer.op_type in _LAYOUT_OPS:
            tensor = producer.input[0]
            continue
        return f"IFM2 comes from {node_name(producer)} ({producer.op_type}), in bf16"


def bf16_ifm2_kernels(analysis: "Analysis") -> dict[str, str]:
    """The matched C16 binary kernels with a bf16 IFM2, and why it is bf16.

    The frontend matches them because both inputs come from a BFP QDQ, but
    IFM2 is bf16.  ``fix_mx6_spec.py`` takes them off their C16 kernel.
    """
    found = {}
    for name in analysis.matched:
        kernel = analysis.kernels.get(name)
        if kernel is None:
            continue
        reason = _bf16_ifm2(analysis.graph, analysis.kernels, analysis.concats, kernel)
        if reason is not None:
            found[name] = reason
    return found


def analyze(model: onnx.ModelProto, optimize_level: int = 3) -> Analysis:
    """The kernels, Concats and edge precisions ``model`` should compile to.

    Every operator starts on its MX6 or C16 kernel when it has one.  An
    operator the frontend would not match as it is (a BFP QDQ is missing),
    and whose kernel makes none of its edges MX6 or is a C16 binary kernel
    with a bf16 IFM2, is then taken off its kernel, until no more is.  A 2x
    nearest Resize always stays on its kernel.

    ``optimize_level`` is the VAIML ``optimize_level``: from 3, a Slice can
    carry MX6 (``_mx6_slices``).
    """
    graph = _Graph(model)
    candidates = {}
    for node in graph.nodes:
        kernel = candidate_kernel(graph, node)
        if kernel is not None:
            candidates[node_name(node)] = kernel
    matched = {
        name for name, kernel in candidates.items() if not missing_qdqs(graph, kernel)
    }
    _put_single_use_conv_on_ifm1(graph, candidates)
    kernels = dict(candidates)
    while True:
        concats = _decide_concats(graph, kernels)
        edges = _edges(graph, kernels, concats, optimize_level)
        mx6_nodes = set()
        for edge in edges:
            if edge.precision != MX6:
                continue
            if edge.use.consumer is not None:
                mx6_nodes.add(node_name(edge.use.consumer))
            writer = graph.producer.get(edge.tensor)
            if writer is not None:
                mx6_nodes.add(node_name(writer))
        useless = [
            name
            for name, kernel in kernels.items()
            if name not in matched
            and kernel.name != RESIZE_MX6
            and name not in mx6_nodes
            and not any(node_name(node) in mx6_nodes for node in kernel.fused)
        ]
        useless += [
            name
            for name, kernel in kernels.items()
            if name not in matched
            and name not in useless
            and _bf16_ifm2(graph, kernels, concats, kernel) is not None
        ]
        if not useless:
            return Analysis(graph, kernels, matched, concats, edges)
        for name in useless:
            del kernels[name]


def check_rules(
    model: onnx.ModelProto, optimize_level: int = 3
) -> dict[str, list[str]]:
    """Kernel and in-core chain rule violations of the main graph, by node name.

    Only nodes with a violation appear in the result.
    """
    analysis = analyze(model, optimize_level)
    graph = analysis.graph
    errors: dict[str, list[str]] = defaultdict(list)

    for name, kernel in analysis.kernels.items():
        if name not in analysis.matched:
            missing = ", ".join(missing_qdqs(graph, kernel))
            errors[name].append(f"should be {kernel.name} but needs {missing}")

    for name, reason in bf16_ifm2_kernels(analysis).items():
        kernel = analysis.kernels[name]
        errors[name].append(
            f"runs on {kernel.name} with a bf16 IFM2 on input {kernel.ifm2} "
            f"({reason}); a bf16 IFM2 is rejected (yolo12n board failure): "
            f"remove the BFP QDQ on input {kernel.ifm2}"
        )

    needs = analysis.qdq_needs()
    for node in graph.nodes:
        if not is_bfp_qdq(node) or node.input[0] in graph.constants:
            continue
        name = node_name(node)
        kind = qdq_kind(node)
        if kind is None:
            value = bfp_attributes(node).get(KIND_ATTR)
            errors[name].append(
                f"{KIND_ATTR}={value!r}, expected 1 (MX6) or 2 (bf16-only)"
            )
            continue
        need = needs.get(name)
        if need is None:
            continue
        if need.mixed:
            problems = []
            if kind != BF16:
                problems.append("it must be bf16-only")
            problems += [
                f"the MX6 edge to {_consumer_text(e.use, analysis.kernels, analysis.concats)} "
                "needs an MX6 BFP QDQ after it"
                for e in need.uncovered
            ]
            if problems:
                errors[name].append(
                    f"feeds both MX6 and bf16 edges ({need.reason}): "
                    + "; ".join(problems)
                )
        elif kind != need.kind and not need.optional:
            errors[name].append(f"should be {_KIND_NAMES[need.kind]}: {need.reason}")

    for edge in analysis.edges:
        if (
            edge.precision == MX6
            and not edge.use.qdqs
            and edge.use.consumer is not None
        ):
            errors[node_name(edge.use.consumer)].append(
                f"input {edge.use.index} ({edge.tensor}) is MX6 but has no BFP QDQ: "
                f"{edge.reason}"
            )
    return dict(errors)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("model", help="ONNX model to check")
    parser.add_argument(
        "--optimize-level",
        type=int,
        default=3,
        help="the VAIML optimize_level the model compiles with (default: 3)",
    )
    args = parser.parse_args(argv)

    model = onnx.load(args.model)
    results = check_bfp_attributes(model)
    invalid = {name: errors for name, errors in results.items() if errors}
    for name, errors in invalid.items():
        print(f"{name}: " + "; ".join(errors))
    print(f"{len(results) - len(invalid)}/{len(results)} BFP QDQ node(s) are MX6")

    depthwise_errors = check_depthwise_convs(model)
    for name, error in depthwise_errors.items():
        print(f"ERROR: {name}: {error}")
    print(f"{len(depthwise_errors)} depthwise Conv(s) in MX6")

    rule_errors = check_rules(model, args.optimize_level)
    for name, errors in rule_errors.items():
        for error in errors:
            print(f"ERROR: {name}: {error}")
    count = sum(len(errors) for errors in rule_errors.values())
    print(f"{count} MX6 kernel or chain rule violation(s)")
    return 1 if invalid or depthwise_errors or rule_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
