#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT
from __future__ import annotations

from dataclasses import dataclass, field


class SnapshotFormat:
    """How much of the failed-II snapshot a module's .adb carries."""

    SUPPORTED = "supported"  # written by Vitis HLS 2026.2 or later
    OLD = "old"  # port tables written by an older release (different layout)
    NONE = "none"  # no port tables at all (e.g. no memory on the loop)


@dataclass
class ViolationNode:
    label: str
    core: str


@dataclass
class ViolationInfo:
    type: str  # DEPENDENCE / RESOURCE / LOOP_EXIT_DEPENDENCE
    failed_ii: str
    dependence_distance: str
    num_ports: str
    limited_resource: str
    nodes: list[ViolationNode] = field(default_factory=list)


@dataclass
class RegionInfo:
    name: str
    achieved_ii: str
    depth: str
    violations: list[ViolationInfo] = field(default_factory=list)


@dataclass
class ArrayInfo:
    name: str
    core: str
    ports: str
    accesses: list[str] = field(default_factory=list)


@dataclass
class PortOp:
    op_id: str
    label: str
    port: str
    cycle: int
    cycle_text: str
    access: str  # R / W
    status: str  # Assigned / Failed / Unassigned


@dataclass
class FailedArray:
    name: str
    ops: list[PortOp] = field(default_factory=list)
    unscheduled: list[PortOp] = field(default_factory=list)


@dataclass
class GraphNode:
    name: str
    type: str
    op_id: str
    label: str
    window_begin: str
    window_end: str
    sv_final: str
    mutual_exclusive: list[str] = field(default_factory=list)


@dataclass
class GraphEdge:
    src: str
    dst: str
    weight: int
    type: str


@dataclass
class GraphCycle:
    total: int
    kind: str  # "with reuse edge" / "dependences only"
    names: list[str] = field(default_factory=list)


@dataclass
class SlotHolder:
    label: str
    cycle: int
    in_graph: bool


@dataclass
class FailedOpSlot:
    label: str
    array: str
    cycle: int
    slot: int
    holders: list[SlotHolder] = field(default_factory=list)


@dataclass
class ModuleIIViolationInfo:
    module: str
    regions: list[RegionInfo] = field(default_factory=list)
    snapshot_format: str = SnapshotFormat.NONE
    arrays: list[ArrayInfo] = field(default_factory=list)
    failed_ii: int = -1
    failed_arrays: list[FailedArray] = field(default_factory=list)
    graph_ii: str = ""
    has_graph: bool = False
    graph_nodes: list[GraphNode] = field(default_factory=list)
    graph_edges: list[GraphEdge] = field(default_factory=list)
    graph_cycles: list[GraphCycle] = field(default_factory=list)
    failed_op_slots: list[FailedOpSlot] = field(default_factory=list)
