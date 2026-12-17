# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""dataflow.py — a small generic bidirectional monotone worklist solver.

This is a domain-agnostic fixpoint engine over a DAG of `Node`s connected by
named values (SSA edges: each value has ONE producer node and zero-or-more
consumer nodes). It computes a single `ValueFact` per value by combining:

  * FORWARD transfers  — a node maps its input facts to its output facts
    (information flowing WITH dataflow: producer -> consumers).
  * BACKWARD transfers — a node maps its output facts (and sibling input facts)
    to refined input facts (information flowing AGAINST dataflow: a consumer's
    requirement pushed back onto the value).

Both directions only ever `meet` (narrow) the stored fact, so the solve is
monotone and terminates. The engine is intentionally tiny and has NO onnx
dependency — the ONNX-specific transfer functions live in `range_analysis.py`, and
the tests drive it with hand-built toy graphs (see test_dataflow.py).

Design notes
------------
* SEEDS: callers seed facts on values (e.g. a graph input's dtype interval, or a
  Gather's enabled legal-index constraint on its index input). Seeds are applied by meet.
* TWO WORKLISTS: forward and backward node queues are kept separate so a value
  update re-schedules producers (backward) and consumers (forward)
  independently; this avoids a single queue oscillating / deadlocking between
  the two directions.
* ORDERING: nodes are visited in topological order forward and reverse-topo
  backward, which makes most graphs converge in one sweep each with few
  re-visits. A DAG is REQUIRED — `topo_order` raises on a cycle so callers can
  fall back to a conservative result for `Loop`/`Scan`/`If` back-edges.
* JOIN AT FAN-OUT/FAN-IN is handled by the transfer functions + meet-on-store:
  when several consumers constrain one value, each backward transfer writes its
  requirement and the stored fact is the meet (intersection) of all of them
  (== the tightest / `min(s_i)` for Gather bounds). When a value can arrive from
  several producers (not typical in SSA, but Concat/Where model it inside a
  single node's transfer), the node's own transfer performs the join.
"""

from __future__ import annotations

import dataclasses
from collections import deque
from collections.abc import Callable
from typing import Any

from lattice import ValueFact


@dataclasses.dataclass
class Node:
    """A dataflow node. `inputs`/`outputs` are value NAMES (strings). The
    transfer callbacks are optional; a node with neither is a pure pass value
    boundary (e.g. a model input / constant seed).

    fwd(in_facts: list[ValueFact]) -> dict[out_name, ValueFact]
        Produce output facts from input facts. Omit outputs it cannot refine.

    bwd(out_facts: list[ValueFact], in_facts: list[ValueFact])
            -> dict[in_name, ValueFact]
        Produce refined INPUT facts from the output facts and the current
        sibling input facts (this is where relational reasoning lives, e.g.
        Add: given out and one input, constrain the other). Omit inputs it
        cannot refine.
    """

    id: str
    op: str
    inputs: list[str] = dataclasses.field(default_factory=list)
    outputs: list[str] = dataclasses.field(default_factory=list)
    fwd: Callable[[list[ValueFact]], dict[str, ValueFact]] | None = None
    bwd: Callable[
        [list[ValueFact], list[ValueFact]], dict[str, ValueFact]
    ] | None = None


class CycleError(ValueError):
    """Raised when the node graph is not a DAG (e.g. an onnx.Loop back-edge)."""


class DataflowGraph:
    def __init__(self, nodes: list[Node]) -> None:
        self.nodes: list[Node] = list(nodes)
        if len({n.id for n in nodes}) != len(nodes):
            raise ValueError("duplicate node identifiers")
        self.node_by_id: dict[str, Node] = {n.id: n for n in self.nodes}
        # value -> producer node id (SSA: at most one)
        self.producer: dict[str, str] = {}
        # value -> list of consumer node ids
        self.consumers: dict[str, list[str]] = {}
        for n in self.nodes:
            for o in n.outputs:
                if o:
                    if o in self.producer:
                        raise ValueError(f"multiple producers for {o}")
                    self.producer[o] = n.id
            for i in n.inputs:
                if i:
                    self.consumers.setdefault(i, []).append(n.id)
        self.fact: dict[str, ValueFact] = {}

    # ---- fact access --------------------------------------------------
    def get(self, name: str | None) -> ValueFact:
        if name is None:
            return ValueFact.top()
        return self.fact.get(name, ValueFact.top())

    def seed(self, name: str, fact: ValueFact) -> None:
        """Meet a seed fact onto a value (used before solving)."""
        if name:
            self.fact[name] = self.get(name).meet(fact)

    def _store(self, name: str, fact: ValueFact) -> bool:
        """Meet `fact` into value `name`; return True iff it strictly narrowed."""
        old = self.get(name)
        new = old.meet(fact)
        if not old.le(new):  # new is strictly below old (learned something)
            self.fact[name] = new
            return True
        return False

    # ---- ordering -----------------------------------------------------
    def topo_order(self) -> list[str]:
        """Kahn topological order of node ids. Raises CycleError on a cycle."""
        indeg: dict[str, int] = {n.id: 0 for n in self.nodes}
        succ: dict[str, list[str]] = {n.id: [] for n in self.nodes}
        for n in self.nodes:
            preds = set()
            for i in n.inputs:
                pid = self.producer.get(i)
                if pid is not None:
                    preds.add(pid)
            indeg[n.id] = len(preds)
            for p in preds:
                succ[p].append(n.id)
        q = deque([nid for nid, d in indeg.items() if d == 0])
        order: list[str] = []
        while q:
            nid = q.popleft()
            order.append(nid)
            for s in succ[nid]:
                indeg[s] -= 1
                if indeg[s] == 0:
                    q.append(s)
        if len(order) != len(self.nodes):
            raise CycleError("dataflow graph is not a DAG (cycle detected)")
        return order

    # ---- solve --------------------------------------------------------
    def solve(self, max_rounds: int = 10_000) -> None:
        """Run FWD and BWD transfers to a fixpoint.

        Uses separate forward and backward worklists seeded in (reverse-)topo
        order. A value change enqueues its producer on the backward list and its
        consumers on the forward list, so the two directions interleave until
        neither can narrow any fact further.
        """
        order = self.topo_order()  # forward order
        rorder = list(reversed(order))  # backward order

        fwd_q: deque[str] = deque(order)
        bwd_q: deque[str] = deque(rorder)
        in_fwd = set(order)
        in_bwd = set(rorder)

        rounds = 0
        while fwd_q or bwd_q:
            rounds += 1
            if rounds > max_rounds:
                raise RuntimeError("dataflow solve did not converge")

            if fwd_q:
                nid = fwd_q.popleft()
                in_fwd.discard(nid)
                self._run_fwd(nid, fwd_q, in_fwd, bwd_q, in_bwd)

            if bwd_q:
                nid = bwd_q.popleft()
                in_bwd.discard(nid)
                self._run_bwd(nid, fwd_q, in_fwd, bwd_q, in_bwd)

    def _enqueue_consumers(self, value: str, fwd_q: Any, in_fwd: Any) -> Any:
        for cid in self.consumers.get(value, ()):
            if cid not in in_fwd:
                in_fwd.add(cid)
                fwd_q.append(cid)

    def _enqueue_producer(self, value: str, bwd_q: Any, in_bwd: Any) -> Any:
        pid = self.producer.get(value)
        if pid is not None and pid not in in_bwd:
            in_bwd.add(pid)
            bwd_q.append(pid)

    def _run_fwd(
        self, nid: Any, fwd_q: Any, in_fwd: Any, bwd_q: Any, in_bwd: Any
    ) -> Any:
        n = self.node_by_id[nid]
        if n.fwd is None:
            return
        in_facts = [self.get(i) for i in n.inputs]
        produced = n.fwd(in_facts) or {}
        for name, fact in produced.items():
            if self._store(name, fact):
                # forward change: its consumers may refine; its producer (self)
                # already fixed; but backward reasoning at this node's consumers
                # can now push new requirements, so also wake the producer chain.
                self._enqueue_consumers(name, fwd_q, in_fwd)
                # Backward transfers read sibling inputs too. Refining one input
                # must wake the consumer's backward transfer, not just its
                # forward transfer and the value's producer.
                for cid in self.consumers.get(name, ()):
                    if cid not in in_bwd:
                        in_bwd.add(cid)
                        bwd_q.append(cid)
                self._enqueue_producer(name, bwd_q, in_bwd)

    def _run_bwd(
        self, nid: Any, fwd_q: Any, in_fwd: Any, bwd_q: Any, in_bwd: Any
    ) -> Any:
        n = self.node_by_id[nid]
        if n.bwd is None:
            return
        out_facts = [self.get(o) for o in n.outputs]
        in_facts = [self.get(i) for i in n.inputs]
        refined = n.bwd(out_facts, in_facts) or {}
        for name, fact in refined.items():
            if self._store(name, fact):
                # backward change on an input value: its producer must be
                # re-evaluated (backward), and its OTHER consumers may benefit
                # (forward), so wake both.
                self._enqueue_producer(name, bwd_q, in_bwd)
                self._enqueue_consumers(name, fwd_q, in_fwd)
                # Backward transfers read sibling inputs too. Refining one input
                # must wake the consumer's backward transfer, not just its
                # forward transfer and the value's producer.
                for cid in self.consumers.get(name, ()):
                    if cid not in in_bwd:
                        in_bwd.add(cid)
                        bwd_q.append(cid)
