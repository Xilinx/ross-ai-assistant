#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT
"""Print the II-violation data of a synthesized Vitis HLS component in readable form.

Usage: python3 -m hls_ii_violation.ii_violation_print <component_location> [loop_label]
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from hls_common.file_path_util import join_and_normalize
from hls_common.solution_folder_getter import get_solution_folder
from .ii_violation_getter import get_ii_violation_infos, has_module_adb
from .ii_violation_model import ModuleIIViolationInfo, SnapshotFormat


def _solution_folder(component_location: str) -> Optional[str]:
    """The folder that holds .autopilot/db: the component's solution folder, or
    <component_location>/hls when the component files do not say where it is."""
    candidates = [
        get_solution_folder(component_location),
        join_and_normalize(component_location, "hls"),
        component_location,
    ]
    for folder in candidates:
        if folder and Path(join_and_normalize(folder, ".autopilot", "db")).is_dir():
            return folder
    return None


def format_module(info: ModuleIIViolationInfo) -> str:
    out: list[str] = [f"######## module {info.module}"]

    for region in info.regions:
        out.append(
            f"== Region '{region.name}': achieved II={region.achieved_ii}, depth={region.depth}"
        )
        for v in region.violations:
            line = f"   violation type={v.type}  failedII={v.failed_ii}"
            if v.type != "LOOP_EXIT_DEPENDENCE":  # distance and ports do not apply to it
                line += f"  depDistance={v.dependence_distance}  numPorts={v.num_ports}"
            out.append(line)
            if v.limited_resource:
                out.append(f"     limited resource: {v.limited_resource}")
            for n in v.nodes:
                out.append(f"     node: {n.label}" + (f"  ({n.core})" if n.core else ""))

    if info.snapshot_format == SnapshotFormat.OLD:
        out.append(
            "== Failed-II snapshot: not shown. This .adb was written by a Vitis HLS release "
            "older than 2026.2, which stores it in a different layout."
        )
        return "\n".join(out)

    if info.arrays:
        out.append("== Arrays (bound cores, from the achieved-II binding)")
        for a in info.arrays:
            n = len(a.accesses)
            out.append(
                f"   {a.name:8s} {a.core:8s} ports={a.ports:5s} "
                f"{n} access{'' if n == 1 else 'es'}: {', '.join(a.accesses)}"
            )

    if info.failed_ii <= 0:
        out.append("== Failed-II snapshot: none recorded for this violation.")
        return "\n".join(out)

    out.append(f"== Failed port table (failed II): II={info.failed_ii}")
    for array in info.failed_arrays:
        out.append(f"   {array.name}")
        for op in array.ops:
            out.append(
                f"     port {op.port:6s} cycle {op.cycle:3d}  {op.access}  {op.label:40s} {op.status}"
            )
        for op in array.unscheduled:
            out.append(
                f"     (unscheduled) cycle {op.cycle_text:>3s}  {op.access}  {op.label}  {op.status}"
            )

    if info.has_graph:
        out.append(f"== Failed-II constraint graph (zero-slack part): II={info.graph_ii}")
        for n in info.graph_nodes:
            if n.type == "normal_node":
                out.append(f"   {n.name:28s} normal   sv_final={n.sv_final:>3s}  ({n.label})")
            else:
                out.append(
                    f"   {n.name:28s} {n.type:16s} window=[{n.window_begin},{n.window_end}) "
                    f"sv_final={n.sv_final:>3s}  ({n.label})"
                    + (f"  mutex_with={n.mutual_exclusive}" if n.mutual_exclusive else "")
                )
        out.append("   edges (a -> b, w  means  sv(b) >= sv(a) - w):")
        for e in info.graph_edges:
            note = "" if e.type == "normal_edge" else "   <-- " + e.type
            out.append(
                f"     {e.src:28s} -> {e.dst:28s} w={e.weight:3d}   "
                f"sv({e.dst}) >= sv({e.src}) {-e.weight:+d}{note}"
            )
        if info.graph_cycles:
            out.append("   cycles in the graph (total 0 = no slack, < 0 = infeasible):")
            for c in info.graph_cycles:
                out.append(f"     total {c.total:+d}  {c.kind}: " + " -> ".join(c.names))

    if info.failed_op_slots:
        out.append("== Slot holder of the failed op")
        for s in info.failed_op_slots:
            out.append(f"   failed {s.label} on {s.array} at cycle {s.cycle} (slot {s.slot})")
            if not s.holders:
                out.append("     slot holder: none recorded (no op assigned to that slot)")
            for h in s.holders:
                out.append(
                    f"     slot holder: {h.label} at cycle {h.cycle}   "
                    f"in constraint graph: {'yes' if h.in_graph else 'no'}"
                )
            if s.holders and info.has_graph and not any(h.in_graph for h in s.holders):
                out.append(
                    "     note: slot holder is not fixed relative to the failed op "
                    "(not in the constraint graph)"
                )
    return "\n".join(out)


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(f"Usage: {sys.argv[0]} <component_location> [loop_label]", file=sys.stderr)
        return 2
    component_location = sys.argv[1]
    loop_label = sys.argv[2] if len(sys.argv) == 3 else ""
    solution_folder = _solution_folder(component_location)
    if not solution_folder:
        print(f"No synthesis database (.autopilot/db) found under {component_location}")
        return 1
    if not has_module_adb(solution_folder):
        print(f"No module .adb file found under {solution_folder}; the violation records are not available.")
        return 1
    infos = get_ii_violation_infos(solution_folder, loop_label)
    if not infos:
        suffix = f" for loop '{loop_label}'" if loop_label else ""
        print(
            f"The .adb files record no II violation{suffix}. Only failed dependence, "
            "resource and loop-exit constraints are recorded there; check the log for other causes."
        )
        return 0
    print("\n\n".join(format_module(info) for info in infos))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
