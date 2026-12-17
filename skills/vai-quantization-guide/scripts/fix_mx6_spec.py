#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Fix the BFP QDQ nodes of an MX6 ONNX model to follow the MX6 rules.

``check_mx6_spec.py`` defines the rules.  This script changes the BFP QDQ
nodes on activations, never the operators:

* it sets ``convert_to_bfloat_before_bfp`` of every BFP QDQ to the kind its
  edges need: 1 (MX6) or 2 (bf16-only);
* a BFP QDQ that feeds both MX6 and bf16 edges becomes bf16-only, and the
  consumers of its MX6 edges get an MX6 copy of it.  The copy reads the
  output of the bf16-only QDQ when that QDQ is on the output of an Add, Sub
  or Mul that can run on its C16 kernel: the C16 kernel requires a single
  user.  Elsewhere the copy reads the same tensor;
* it inserts the BFP QDQ nodes an operator needs to run on its C16 or MX6
  kernel, and a BFP QDQ on every MX6 edge that has none;
* it takes an Add, Sub or Mul off its C16 kernel when its IFM2 is bf16: the
  operator reads IFM2 from the tensor before its BFP QDQ nodes, and a BFP QDQ
  left without a user is removed.  A (bf16, bf16) AddBf16C16 gave a wrong
  board output on yolo12n; the rule is empirical (see ``check_mx6_spec.py``).

An inserted node has the MX6 attributes of ``check_mx6_spec.MX6_SPEC`` and
``convert_to_bfloat_with_rounding_mode=0`` (round half away from zero).  It is
named ``<tensor>_qdq`` and writes ``<tensor>_qdq_output``, after the tensor it
reads.  The changes are repeated until the model passes the rules, because a
new BFP QDQ can let the frontend match another kernel.  The attribute and
depthwise Conv checks are not fixed.

Usage:
    python fix_mx6_spec.py input.onnx output.onnx [--optimize-level N]

``--optimize-level`` is the VAIML ``optimize_level`` the model compiles with
(default 3); the rules change from level 3 (see ``check_mx6_spec.py``).

The script prints every change, then runs the three checks of
``check_mx6_spec.py`` on the output model: the BFP QDQ attributes, the
depthwise Convs and the kernel and chain rules.  The exit code is 0 when the
output model passes them, 1 otherwise.
"""

import argparse
from collections import defaultdict
from typing import Optional, Sequence

import onnx
from check_mx6_spec import (
    BF16,
    BFP_OP,
    BINARY_C16,
    KIND_ATTR,
    KIND_VALUES,
    MX6,
    MX6_SPEC,
    QUARK_DOMAIN,
    analyze,
    bf16_ifm2_kernels,
    candidate_kernel,
    check_depthwise_convs,
    check_model,
    is_bfp_qdq,
    missing_qdqs,
    node_name,
    qdq_kind,
)
from onnx import helper

MAX_ROUNDS = 10
# The bf16 rounding of an inserted node: round half away from zero.
ROUNDING_ATTR = "convert_to_bfloat_with_rounding_mode"
ROUNDING_MODE = 0


def make_qdq(name: str, inp: str, out: str, kind: str) -> onnx.NodeProto:
    """An MX6 BFP QDQ node of the given kind."""
    return helper.make_node(
        BFP_OP,
        [inp],
        [out],
        name=name,
        domain=QUARK_DOMAIN,
        **MX6_SPEC,
        **{KIND_ATTR: KIND_VALUES[kind], ROUNDING_ATTR: ROUNDING_MODE},
    )


def set_kind(node: onnx.NodeProto, kind: str) -> None:
    for attr in node.attribute:
        if attr.name == KIND_ATTR:
            node.attribute.remove(attr)
            break
    node.attribute.append(helper.make_attribute(KIND_ATTR, KIND_VALUES[kind]))


def _through(edge, qdq: onnx.NodeProto, user: onnx.NodeProto, index: int) -> bool:
    """Whether ``edge`` goes through ``qdq`` and then input ``index`` of ``user``."""
    qdqs = edge.use.qdqs
    for i, node in enumerate(qdqs):
        if node is not qdq:
            continue
        if i + 1 < len(qdqs):
            return qdqs[i + 1] is user
        return edge.use.consumer is user and edge.use.index == index
    return False


def _is_c16_binary_output(graph, tensor: str) -> bool:
    """Whether ``tensor`` is written by an Add, Sub or Mul C16 candidate.

    Such a kernel requires a single user, so a BFP QDQ on its output must
    stay its only user.  The kernel may have fused a Relu, with a BFP QDQ
    between the binary and the Relu.
    """
    producer = graph.producer.get(tensor)
    if producer is None:
        return False
    nodes = [producer]
    if producer.op_type == "Relu":
        source = producer.input[0]
        if graph.from_qdq(source):
            source = graph.producer[source].input[0]
        if source in graph.producer:
            nodes.append(graph.producer[source])
    for node in nodes:
        kernel = candidate_kernel(graph, node)
        if (
            kernel is not None
            and kernel.name in BINARY_C16.values()
            and kernel.output == tensor
        ):
            return True
    return False


class _Round:
    """One round of changes, applied to the model at the end."""

    def __init__(self, model: onnx.ModelProto, optimize_level: int = 3) -> None:
        self.model = model
        self.analysis = analyze(model, optimize_level)
        self.graph = self.analysis.graph
        self.changes: list[str] = []
        self.before: dict[int, list] = defaultdict(list)
        self.after: dict[int, list] = defaultdict(list)
        self.position = {id(node): i for i, node in enumerate(self.graph.nodes)}
        self.names = {n.name for n in self.graph.nodes} | set(self.graph.producer)
        self.names |= set(self.graph.inputs) | set(self.graph.outputs)
        # The outputs of the BFP QDQ nodes inserted in this round.
        self.qdq_outputs: set[str] = set()
        # The BFP QDQ nodes bypassed in this round, removed if left unused.
        self.maybe_unused: list[onnx.NodeProto] = []

    def unique(self, base: str) -> str:
        name, i = base, 1
        while name in self.names:
            name, i = f"{base}_{i}", i + 1
        self.names.add(name)
        return name

    def new_qdq(self, tensor: str, kind: str) -> onnx.NodeProto:
        """A BFP QDQ reading ``tensor``, named after it."""
        name = self.unique(f"{tensor}_qdq")
        return make_qdq(name, tensor, self.unique(f"{name}_output"), kind)

    def insert_on_input(self, consumer: onnx.NodeProto, index: int, kind: str) -> None:
        qdq = self.new_qdq(consumer.input[index], kind)
        out = qdq.output[0]
        consumer.input[index] = out
        self.qdq_outputs.add(out)
        self.before[self.position[id(consumer)]].append(qdq)
        self.changes.append(
            f"{node_name(consumer)}: inserted {kind} BFP QDQ {qdq.name} on input {index}"
        )

    def insert_on_output(
        self, producer: onnx.NodeProto, tensor: str, kind: str
    ) -> None:
        qdq = self.new_qdq(tensor, kind)
        out = qdq.output[0]
        for node, index in self.graph.consumers[tensor]:
            node.input[index] = out
        self.qdq_outputs.add(out)
        self.after[self.position[id(producer)]].append(qdq)
        self.changes.append(
            f"{node_name(producer)}: inserted {kind} BFP QDQ {qdq.name} on its output"
        )

    def fix_kinds(self) -> None:
        needs = self.analysis.qdq_needs()
        for node in self.graph.nodes:
            if not is_bfp_qdq(node) or node.input[0] in self.graph.constants:
                continue
            need = needs.get(node_name(node))
            if need is None:
                continue
            if need.uncovered:
                self.split(node)
            elif qdq_kind(node) != need.kind and not need.optional:
                self.set_kind(node, need.kind)

    def set_kind(self, node: onnx.NodeProto, kind: str) -> None:
        set_kind(node, kind)
        self.changes.append(f"{node_name(node)}: set {KIND_ATTR}={KIND_VALUES[kind]}")

    def split(self, qdq: onnx.NodeProto) -> None:
        """Make ``qdq`` bf16-only and give its MX6 consumers an MX6 copy.

        A direct user of ``qdq`` moves to the copy when all its edges are
        MX6 and need it: an MX6 BFP QDQ user stays on ``qdq``.
        """
        moved = []
        for user, index in self.graph.consumers[qdq.output[0]]:
            if is_bfp_qdq(user) and qdq_kind(user) == MX6:
                continue
            precisions = {
                edge.precision
                for edge in self.analysis.edges
                if _through(edge, qdq, user, index)
            }
            if precisions == {MX6}:
                moved.append((user, index))
        if qdq_kind(qdq) != BF16:
            self.set_kind(qdq, BF16)
        if not moved:
            return
        # A copy of the node, with its other attributes.
        clone = onnx.NodeProto()
        clone.CopyFrom(qdq)
        clone.name = self.unique(f"{node_name(qdq)}_{MX6}")
        out = self.unique(f"{qdq.output[0]}_{MX6}")
        clone.output[0] = out
        set_kind(clone, MX6)
        chained = _is_c16_binary_output(self.graph, qdq.input[0])
        if chained:
            clone.input[0] = qdq.output[0]
        for user, index in moved:
            user.input[index] = out
        self.after[self.position[id(qdq)]].append(clone)
        how = "after it" if chained else "next to it"
        self.changes.append(
            f"{node_name(qdq)}: split, {clone.name} {how} feeds the MX6 edges"
        )

    def add_missing_qdqs(self) -> None:
        analysis, graph = self.analysis, self.graph
        for name, kernel in analysis.kernels.items():
            if name in analysis.matched or not missing_qdqs(graph, kernel):
                continue
            if kernel.output_qdq and kernel.output not in graph.outputs:
                if not any(is_bfp_qdq(n) for n, _ in graph.consumers[kernel.output]):
                    kinds = {
                        e.precision for e in analysis.edges if e.tensor == kernel.output
                    }
                    kind = MX6 if kinds == {MX6} else BF16
                    producer = graph.producer[kernel.output]
                    self.insert_on_output(producer, kernel.output, kind)
        for name, kernel in analysis.kernels.items():
            if name in analysis.matched:
                continue
            for index in kernel.qdq_inputs:
                self.ensure_input_qdq(kernel.node, index)
        for edge in analysis.edges:
            use = edge.use
            if edge.precision == MX6 and not use.qdqs and use.consumer is not None:
                self.ensure_input_qdq(use.consumer, use.index)

    def ensure_input_qdq(self, consumer: onnx.NodeProto, index: int) -> None:
        tensor = consumer.input[index]
        if self.graph.from_qdq(tensor) or tensor in self.qdq_outputs:
            return
        edge = self.analysis.edge(consumer, index)
        kind = edge.precision if edge is not None else BF16
        self.insert_on_input(consumer, index, kind)

    def drop_bf16_ifm2_qdqs(self) -> None:
        """Take the C16 binary kernels with a bf16 IFM2 off their kernel.

        IFM2 then reads the tensor before its BFP QDQ nodes: without a BFP
        QDQ on both inputs, the frontend runs the operator on its bf16 kernel.
        """
        for name, reason in bf16_ifm2_kernels(self.analysis).items():
            kernel = self.analysis.kernels[name]
            node, index = kernel.node, kernel.ifm2
            qdqs = []
            tensor = node.input[index]
            while self.graph.from_qdq(tensor):
                qdqs.append(self.graph.producer[tensor])
                tensor = self.graph.producer[tensor].input[0]
            node.input[index] = tensor
            self.maybe_unused.extend(qdqs)
            self.changes.append(
                f"{name}: input {index} reads {tensor}, bypassing "
                f"{', '.join(node_name(q) for q in qdqs)}: a bf16 IFM2 is rejected "
                f"on {kernel.name} ({reason})"
            )

    def apply(self) -> None:
        nodes = []
        for i, node in enumerate(self.graph.nodes):
            nodes.extend(self.before[i])
            nodes.append(node)
            nodes.extend(self.after[i])
        nodes = self.without_unused(nodes)
        new_nodes = [onnx.NodeProto() for _ in nodes]
        for new, old in zip(new_nodes, nodes):
            new.CopyFrom(old)
        del self.model.graph.node[:]
        self.model.graph.node.extend(new_nodes)

    def without_unused(self, nodes: list) -> list:
        """``nodes`` without the bypassed BFP QDQ nodes left with no user."""
        candidates = {id(q) for q in self.maybe_unused}
        outputs = {vi.name for vi in self.model.graph.output}
        while True:
            used = {name for node in nodes for name in node.input}
            unused = [
                node
                for node in nodes
                if id(node) in candidates
                and node.output[0] not in used
                and node.output[0] not in outputs
            ]
            if not unused:
                return nodes
            for node in unused:
                self.changes.append(f"{node_name(node)}: removed, it has no user")
            dropped = {id(node) for node in unused}
            nodes = [node for node in nodes if id(node) not in dropped]


def fix_model(
    model: onnx.ModelProto, optimize_level: int = 3
) -> tuple[onnx.ModelProto, list[str]]:
    """A copy of ``model`` that follows the MX6 rules, and the changes made.

    ``optimize_level`` is the VAIML ``optimize_level`` the model compiles with.
    """
    fixed = onnx.ModelProto()
    fixed.CopyFrom(model)
    changes: list[str] = []
    for _ in range(MAX_ROUNDS):
        round_ = _Round(fixed, optimize_level)
        round_.drop_bf16_ifm2_qdqs()
        round_.fix_kinds()
        round_.add_missing_qdqs()
        if not round_.changes:
            break
        round_.apply()
        changes.extend(round_.changes)
    return fixed, changes


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("input", help="ONNX model to fix")
    parser.add_argument("output", help="Where to write the fixed model")
    parser.add_argument(
        "--optimize-level",
        type=int,
        default=3,
        help="the VAIML optimize_level the model compiles with (default: 3)",
    )
    args = parser.parse_args(argv)

    fixed, changes = fix_model(onnx.load(args.input), args.optimize_level)
    for change in changes:
        print(change)
    print(f"{len(changes)} change(s)")
    onnx.save(fixed, args.output)

    errors = {
        name: e for name, e in check_model(fixed, args.optimize_level).items() if e
    }
    for name, error in check_depthwise_convs(fixed).items():
        errors.setdefault(name, []).append(error)
    for name, node_errors in errors.items():
        for error in node_errors:
            print(f"ERROR: {name}: {error}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
