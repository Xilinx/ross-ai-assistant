#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT
"""Read the II-violation data that Vitis HLS stores in a module's .adb file.

Per module with a recorded II violation:
  - the violation records (one per failed II attempt);
  - the array inventory (bound core, ports, accesses);
  - the port table of the failed II attempt (which op holds which port slot, which op failed);
  - the constraint graph around the failed op, its zero-slack cycles, and the op that holds
    the failed op's port slot.
The last three exist only for .adb files written by Vitis HLS 2026.2 or later.

Edge convention of the constraint graph: an edge a -> b with weight w means
sv(a) - sv(b) <= w, i.e. sv(b) >= sv(a) - w (sv = the cycle of the op).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import xml.etree.ElementTree as ET

from hls_common.file_path_util import join_and_normalize
from hls_common.file_util import read_file
from hls_common.xml_util import parse_xml, xml_child_text, xml_find_all, xml_find_child
from .ii_violation_model import (
    ArrayInfo,
    FailedArray,
    FailedOpSlot,
    GraphCycle,
    GraphEdge,
    GraphNode,
    ModuleIIViolationInfo,
    PortOp,
    RegionInfo,
    SlotHolder,
    SnapshotFormat,
    ViolationInfo,
    ViolationNode,
)

VIOLATION_TYPE = {
    "0": "DEPENDENCE",
    "1": "RESOURCE",
    "2": "LOOP_EXIT_DEPENDENCE",
    "-1": "UNKNOWN",
}

CORE_PORTS = {
    "RAM_1P": "1",
    "RAM_2P": "2",
    "RAM_T2P": "2",
    "RAM_S2P": "1R+1W",
    "RAM_1WNR": "1W+NR",
    "ROM_1P": "1",
    "ROM_2P": "2",
    "ROM_NP": "N",
}

REUSE_EDGE_TYPES = ("fail_reuse_edge", "success_reuse_edge")


def get_ii_violation_infos(
    solution_folder: str, loop_label: str = ""
) -> list[ModuleIIViolationInfo]:
    """Every module under the solution folder whose .adb records an II violation."""
    infos: list[ModuleIIViolationInfo] = []
    for adb_path in _module_adb_paths(solution_folder):
        info = _parse_module(adb_path, loop_label)
        if info is not None:
            infos.append(info)
    return infos


def has_module_adb(solution_folder: str) -> bool:
    return bool(_module_adb_paths(solution_folder))


def _module_adb_paths(solution_folder: str) -> list[str]:
    try:
        db = Path(join_and_normalize(solution_folder, ".autopilot", "db"))
        if not db.exists():
            return []
        return sorted(
            str(p)
            for p in db.iterdir()
            if p.is_file()
            and p.name.endswith(".adb")
            and not p.name.endswith((".bind.adb", ".sched.adb"))
        )
    except OSError:
        return []


def _parse_module(adb_path: str, loop_label: str) -> Optional[ModuleIIViolationInfo]:
    root = parse_xml(read_file(adb_path))
    if root is None:
        return None
    objs = _object_map(root)
    regions = _regions(root, objs, loop_label)
    if not regions:
        return None

    info = ModuleIIViolationInfo(module=Path(adb_path).name[: -len(".adb")], regions=regions)
    sched_res = root.find(".//sched_res")
    actual = xml_find_child(sched_res, "ResourceTableActual")
    failed = xml_find_child(sched_res, "ResourceTableFailed")
    info.snapshot_format = _snapshot_format(actual, failed)
    if info.snapshot_format != SnapshotFormat.SUPPORTED:
        return info

    info.arrays = _arrays(actual, objs)
    info.failed_ii = _to_int(xml_child_text(failed, "II"), -1)
    if info.failed_ii <= 0:
        return info
    info.failed_arrays = _failed_arrays(failed, objs)

    graph = root.find(".//partial_sched/IIFailed")
    graph_op_ids: set[str] = set()
    if graph is not None:
        info.has_graph = True
        info.graph_ii = xml_child_text(graph, "II")
        info.graph_nodes = _graph_nodes(graph, objs)
        graph_op_ids = {n.op_id for n in info.graph_nodes}
        sdc_names = {
            xml_child_text(n, "SDCID"): xml_child_text(n, "Name")
            for n in xml_find_all(xml_find_child(graph, "Nodes"), "obj")
        }
        raw_edges = [
            (
                xml_child_text(e, "from"),
                xml_child_text(e, "to"),
                _to_int(xml_child_text(e, "weight"), 0),
                xml_child_text(e, "type"),
            )
            for e in xml_find_all(xml_find_child(graph, "Edges"), "edge")
        ]
        info.graph_edges = [
            GraphEdge(sdc_names.get(a, a), sdc_names.get(b, b), w, t)
            for a, b, w, t in raw_edges
        ]
        info.graph_cycles = _tight_cycles(raw_edges, sdc_names)
    info.failed_op_slots = _failed_op_slots(info, graph_op_ids)
    return info


# ---------------------------------------------------------------- objects


def _object_map(root: ET.Element) -> dict[str, dict[str, str]]:
    """id -> name / opcode / source line for every object of the module."""
    objs: dict[str, dict[str, str]] = {}
    for item in root.iter("item"):
        value = item.find("Value")
        obj = value.find("Obj") if value is not None else item.find("Obj")
        if obj is None:
            continue
        oid = xml_child_text(obj, "id")
        if not oid:
            continue
        objs[oid] = {
            "name": xml_child_text(obj, "name"),
            "line": xml_child_text(obj, "lineNumber"),
            "opcode": xml_child_text(item, "opcode"),
        }
    return objs


def _label(objs: dict[str, dict[str, str]], oid: str) -> str:
    """'name [opcode Lline]' of an object id."""
    o = objs.get(str(oid))
    if not o:
        return f"#{oid}"
    s = o["name"]
    if o["opcode"]:
        s += f" [{o['opcode']}"
        if o["line"] and o["line"] != "0":
            s += f" L{o['line']}"
        s += "]"
    return s


def _to_int(text: str, default: int) -> int:
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------- violations


def _regions(
    root: ET.Element, objs: dict[str, dict[str, str]], loop_label: str
) -> list[RegionInfo]:
    regions: list[RegionInfo] = []
    for reg in root.iter("regions"):
        for item in xml_find_all(reg, "item"):
            name = xml_child_text(item, "region_name")
            if loop_label and name != loop_label:
                continue
            vec = xml_find_child(item, "mDBIIViolationVec")
            if vec is None or xml_child_text(vec, "count") in ("", "0"):
                continue
            region = RegionInfo(
                name=name,
                achieved_ii=xml_child_text(item, "interval"),
                depth=xml_child_text(item, "pipe_depth"),
            )
            for v in xml_find_all(vec, "item"):
                mtype = xml_child_text(v, "mType")
                violation = ViolationInfo(
                    type=VIOLATION_TYPE.get(mtype, mtype),
                    failed_ii=xml_child_text(v, "mFailedII"),
                    dependence_distance=xml_child_text(v, "mDependenceDistance"),
                    num_ports=xml_child_text(v, "mNumPorts"),
                    limited_resource="",
                )
                resource_id = xml_child_text(xml_find_child(v, "mLimitedResource"), "second")
                if resource_id not in ("", "0"):
                    violation.limited_resource = _label(objs, resource_id)
                for n in xml_find_all(xml_find_child(v, "mNodesInfo"), "item"):
                    violation.nodes.append(
                        ViolationNode(
                            label=_label(objs, xml_child_text(n, "second")),
                            core=xml_child_text(xml_find_child(n, "first"), "second"),
                        )
                    )
                region.violations.append(violation)
            regions.append(region)
    return regions


# ------------------------------------------------------------ port tables


def _snapshot_format(actual: Optional[ET.Element], failed: Optional[ET.Element]) -> str:
    """The port tables changed layout in 2026.2; only that layout is read."""
    resources = xml_find_all(actual, "Resource") + xml_find_all(failed, "Resource")
    if not resources:
        return SnapshotFormat.NONE
    for res in resources:
        if res.find("BindIDs") is not None:
            return SnapshotFormat.SUPPORTED
        for op in res.iter("Op"):
            if op.find("ResourceStatus") is not None:
                return SnapshotFormat.SUPPORTED
    return SnapshotFormat.OLD


def _arrays(actual: Optional[ET.Element], objs: dict[str, dict[str, str]]) -> list[ArrayInfo]:
    """Bound core and accesses per array. Cycles are left out on purpose: this table is the
    schedule at the achieved II and says nothing about the failure."""
    arrays: list[ArrayInfo] = []
    for res in xml_find_all(actual, "Resource"):
        core = xml_child_text(res, "ResourceType")
        accesses: list[tuple[str, str]] = []
        for sub in xml_find_all(res, "SubResources"):
            for op in xml_find_all(xml_find_child(sub, "Ops"), "Op"):
                oid = xml_child_text(op, "source_obj")
                if oid not in [a[0] for a in accesses]:  # one op may sit on two ports
                    accesses.append((oid, xml_child_text(op, "type")))
        names = [objs.get(oid, {}).get("name") for oid, _ in accesses]
        shown = []
        for oid, access in accesses:  # ops that share a name (e.g. one per branch arm) get '#id'
            tag = f"#{oid}" if names.count(objs.get(oid, {}).get("name")) > 1 else ""
            shown.append(f"{_label(objs, oid)}{tag} {access}")
        arrays.append(
            ArrayInfo(
                name=xml_child_text(res, "Name"),
                core=core,
                ports=CORE_PORTS.get(core, "?"),
                accesses=shown,
            )
        )
    return arrays


def _port_op(op: ET.Element, port: str, objs: dict[str, dict[str, str]]) -> PortOp:
    oid = xml_child_text(op, "source_obj")
    cycle_text = xml_child_text(op, "cycle")
    return PortOp(
        op_id=oid,
        label=_label(objs, oid),
        port=port,
        cycle=_to_int(cycle_text, 0),
        cycle_text=cycle_text,
        access=xml_child_text(op, "type"),
        status=xml_child_text(op, "ResourceStatus"),
    )


def _failed_arrays(
    failed: Optional[ET.Element], objs: dict[str, dict[str, str]]
) -> list[FailedArray]:
    arrays: list[FailedArray] = []
    for res in xml_find_all(failed, "Resource"):
        array = FailedArray(name=xml_child_text(res, "Name"))
        for sub in xml_find_all(res, "SubResources"):
            port = xml_child_text(sub, "PortName")
            ops = [_port_op(op, port, objs) for op in xml_find_all(xml_find_child(sub, "Ops"), "Op")]
            array.ops.extend(sorted(ops, key=lambda o: (o.cycle, o.access, o.label, o.status)))
        for op in xml_find_all(xml_find_child(res, "UnscheduledOps"), "Op"):
            array.unscheduled.append(_port_op(op, "", objs))
        arrays.append(array)
    return arrays


# ------------------------------------------------------- constraint graph


def _graph_nodes(graph: ET.Element, objs: dict[str, dict[str, str]]) -> list[GraphNode]:
    nodes: list[GraphNode] = []
    for n in xml_find_all(xml_find_child(graph, "Nodes"), "obj"):
        op_id = xml_child_text(n, "CDFGID")
        mutex = [
            _label(objs, (c.text or "").strip())
            for c in xml_find_all(xml_find_child(n, "mutual_exclusive"), "CDFGID")
        ]
        nodes.append(
            GraphNode(
                name=xml_child_text(n, "Name"),
                type=xml_child_text(n, "type"),
                op_id=op_id,
                label=_label(objs, op_id),
                window_begin=xml_child_text(n, "sv_begin"),
                window_end=xml_child_text(n, "sv_end"),
                sv_final=xml_child_text(n, "sv_final"),
                mutual_exclusive=mutex,
            )
        )
    return nodes


def _tight_cycles(
    edges: list[tuple[str, str, int, str]], sdc_names: dict[str, str]
) -> list[GraphCycle]:
    """The distinct cycles of the graph with their total weight (0 = no slack, < 0 = infeasible).

    For every edge, the minimum-weight path back to its source closes one cycle. An op's own
    latency pair and a same-cycle sharing pair are not used as closing edges, and the path back
    may not take a shortcut through the edges that insert the failed op. A loop-carried edge may
    have any sign, so no weight-based filter is used.
    """
    if not edges:
        return []
    inf = float("inf")
    vertices = sorted({x for e in edges for x in e[:2]})
    weights = {(a, b): w for a, b, w, _ in edges}

    def shortest(src: str, dst: str, banned: set[tuple[str, str]]) -> tuple[float, list[str]]:
        # Bellman-Ford shortest path src -> dst that skips the banned edges
        dist = {v: inf for v in vertices}
        prev: dict[str, str] = {}
        dist[src] = 0
        for _ in range(len(vertices)):
            changed = False
            for a, b, w, _ in edges:
                if (a, b) in banned or dist[a] == inf:
                    continue
                if dist[a] + w < dist[b]:
                    dist[b] = dist[a] + w
                    prev[b] = a
                    changed = True
            if not changed:
                break
        if dist[dst] == inf:
            return inf, []
        path, x = [dst], dst
        while x != src and x in prev and len(path) <= len(vertices):
            x = prev[x]
            path.append(x)
        return dist[dst], path[::-1]

    def is_latency_pair(a: str, b: str) -> bool:
        # x_end -> x_begin (+L) is the op's own latency, not a closing edge
        na, nb = sdc_names.get(a, ""), sdc_names.get(b, "")
        return na.endswith("_end") and nb.endswith("_begin") and na[:-4] == nb[:-6]

    def is_share_pair(a: str, b: str) -> bool:
        # a -> b and b -> a, both with weight 0: two ops sharing a port in the same cycle
        return weights.get((a, b)) == 0 and weights.get((b, a)) == 0

    fail_edges = {(a, b) for a, b, _, t in edges if t == "fail_reuse_edge"}
    seen: set[frozenset[str]] = set()
    cycles: list[GraphCycle] = []
    for a, b, w, t in edges:
        if t == "fail_reuse_edge":
            continue  # its partner reuse edge closes the same cycle
        if is_latency_pair(a, b) or is_latency_pair(b, a) or is_share_pair(a, b):
            continue
        banned = set(fail_edges) | {(a, b)}
        if t in REUSE_EDGE_TYPES and (b, a) in weights:
            banned.add((b, a))
        back, path = shortest(b, a, banned)
        if back == inf:
            continue
        key = frozenset(path)
        if key in seen:
            continue
        seen.add(key)
        hops = [(a, b)] + list(zip([a] + path[:-1], path))
        has_reuse = any(
            t2 in REUSE_EDGE_TYPES for a2, b2, _, t2 in edges if (a2, b2) in hops
        )
        cycles.append(
            GraphCycle(
                total=int(w + back),
                kind="with reuse edge" if has_reuse else "dependences only",
                names=[sdc_names.get(a, a)] + [sdc_names.get(x, x) for x in path],
            )
        )
    return sorted(cycles, key=lambda c: (c.total, c.kind))


def _failed_op_slots(info: ModuleIIViolationInfo, graph_op_ids: set[str]) -> list[FailedOpSlot]:
    """For each failed op: the ops that hold its port slot (cycle mod II) on the same array,
    and whether each of them is inside the constraint graph."""
    ii = info.failed_ii
    slots: list[FailedOpSlot] = []
    if ii <= 0:
        return slots
    for array in info.failed_arrays:
        for failed in array.ops:
            if failed.status != "Failed":
                continue
            slot = FailedOpSlot(
                label=failed.label, array=array.name, cycle=failed.cycle, slot=failed.cycle % ii
            )
            for op in array.ops:
                if (
                    op.status == "Assigned"
                    and op.cycle % ii == failed.cycle % ii
                    and op.op_id != failed.op_id
                ):
                    slot.holders.append(
                        SlotHolder(label=op.label, cycle=op.cycle, in_graph=op.op_id in graph_op_ids)
                    )
            slots.append(slot)
    return slots
