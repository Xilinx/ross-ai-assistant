#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Did a lite-path change stay inside its declared scope?

usage: lite_scope.py --baseline baseline.tsv --current current.tsv [--touch CELL ...] [--out lite_changes.json]

Both files hold the design rows ipiasm::_design_rows writes, one per line, tab-separated:

  CELL <cell> <vlnv>                     CFG <cell> <CONFIG.prop> <value>
  INTF <net> <end,end,...>               NET <net> <end,end,...>
  ADDR <space> <mapped seg> <slave seg> <offset> <range> <excluded>

baseline.tsv is the design when ipiasm::lite_begin ran; current.tsv is the design now. --touch
names the existing cells the change may extend (a hierarchy covers the cells inside it).

A lite change adds to the design. Anything else is outside the scope unless it is on a touched
cell: an existing cell removed or replaced, an existing cell's CONFIG changed, an existing net
losing an end, or an existing address mapping moved or removed. New cells, new nets, new ends on
existing nets (a new cell joining a clock or reset net) and new address mappings are the change.

Prints LITE_SCOPE:OK with counts, or LITE_SCOPE_FAIL naming each change outside the scope.
Writes the change record (what was added and what touched cells changed) to --out: with the
exported block design Tcl it is the lite path's record of what was built.
"""
import argparse
import json
import sys


def canonical(number):
    """One spelling per address: Vivado pads OFFSET and RANGE to a different width after the
    project is reopened (0x00800000000 vs 0x0000000800000000)."""
    try:
        return hex(int(number, 0))
    except ValueError:
        return number


def read_rows(path):
    design = {"cells": {}, "config": {}, "nets": {}, "addr": {}}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            kind = fields[0]
            if kind == "CELL" and len(fields) >= 3:
                design["cells"][fields[1]] = fields[2]
            elif kind == "CFG" and len(fields) >= 4:
                design["config"].setdefault(fields[1], {})[fields[2]] = fields[3]
            elif kind in ("INTF", "NET") and len(fields) >= 3:
                design["nets"][(kind, fields[1])] = set(filter(None, fields[2].split(",")))
            elif kind == "ADDR" and len(fields) >= 7:
                target, offset, size, excluded = fields[3:7]
                design["addr"][(fields[1], fields[2])] = (target, canonical(offset), canonical(size), excluded)
    return design


def under(path, cells):
    return any(path == cell or path.startswith(cell.rstrip("/") + "/") for cell in cells)


def pin_cell(end):
    return end.rsplit("/", 1)[0]


def segment_cell(segment):
    # /<cell path>/<interface>/<segment>
    return segment.rsplit("/", 2)[0]


def compare(base, now, touch):
    outside, record = [], {"added_cells": [], "touched_cells": {}, "removed_cells": [],
                           "added_nets": [], "extended_nets": [], "added_addresses": []}
    for cell, vlnv in sorted(base["cells"].items()):
        touched = under(cell, touch)
        if cell not in now["cells"]:
            (record["removed_cells"].append(cell) if touched
             else outside.append(f"existing cell {cell} was removed"))
            continue
        if now["cells"][cell] != vlnv:
            (record["touched_cells"].setdefault(cell, {}).update({"VLNV": [vlnv, now["cells"][cell]]}) if touched
             else outside.append(f"existing cell {cell} changed IP {vlnv} -> {now['cells'][cell]}"))
        old, new = base["config"].get(cell, {}), now["config"].get(cell, {})
        changed = {prop: [old.get(prop), new.get(prop)] for prop in sorted(set(old) | set(new))
                   if old.get(prop) != new.get(prop)}
        if not changed:
            continue
        if touched:
            record["touched_cells"].setdefault(cell, {}).update(changed)
        else:
            shown = ", ".join(f"{prop} {a} -> {b}" for prop, (a, b) in list(changed.items())[:3])
            more = f" (+{len(changed) - 3} more)" if len(changed) > 3 else ""
            outside.append(f"existing cell {cell} changed {shown}{more}")
    for cell in sorted(set(now["cells"]) - set(base["cells"])):
        # Settings stay out: a processing system alone carries ~100 KB of CONFIG, and the exported
        # block design Tcl records every value.
        record["added_cells"].append({"path": cell, "vlnv": now["cells"][cell]})
    for key, ends in sorted(base["nets"].items()):
        kind, net = key
        # A pin end is /<cell path>/<pin>; a port end is /<port>, covered by naming the port.
        lost = sorted(end for end in ends - now["nets"].get(key, set())
                      if not under(pin_cell(end), touch) and not under(end, touch))
        if lost:
            outside.append(f"existing {'interface net' if kind == 'INTF' else 'net'} {net} lost {' '.join(lost)}")
        added = sorted(now["nets"].get(key, set()) - ends)
        if added:
            record["extended_nets"].append({"net": net, "kind": kind, "added_ends": added})
    for key in sorted(set(now["nets"]) - set(base["nets"])):
        record["added_nets"].append({"net": key[1], "kind": key[0], "ends": sorted(now["nets"][key])})
    for key, value in sorted(base["addr"].items()):
        space, mapped = key
        if now["addr"].get(key) == value or under(segment_cell(value[0]), touch):
            continue
        if key not in now["addr"]:
            outside.append(f"existing address mapping {mapped} in {space} was removed")
        else:
            outside.append(f"existing address mapping {mapped} in {space} moved"
                           f" {value[1]}/{value[2]} -> {now['addr'][key][1]}/{now['addr'][key][2]}")
    for key in sorted(set(now["addr"]) - set(base["addr"])):
        target, offset, size, excluded = now["addr"][key]
        record["added_addresses"].append({"space": key[0], "segment": key[1], "target": target,
                                          "offset": offset, "range": size, "excluded": excluded})
    return outside, record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--touch", nargs="*", default=[])
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        base, now = read_rows(args.baseline), read_rows(args.current)
    except OSError as error:
        print(f"LITE_SCOPE_FAIL:{error}")
        return 1
    touch = [cell if cell.startswith("/") else "/" + cell for cell in args.touch]
    outside, record = compare(base, now, touch)
    record.update({"touch": touch, "outside_scope": outside})
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=1)
            handle.write("\n")
    counts = (f"added_cells={len(record['added_cells'])} touched_cells={len(record['touched_cells'])}"
              f" added_nets={len(record['added_nets'])} extended_nets={len(record['extended_nets'])}"
              f" added_addresses={len(record['added_addresses'])}")
    if outside:
        print(f"LITE_SCOPE_FAIL:{len(outside)} change(s) outside the declared scope: "
              + " | ".join(outside[:8]) + (f" | +{len(outside) - 8} more" if len(outside) > 8 else "")
              + " -> undo the change, or, when the request asks to change that cell, add it to the"
                " touch list with ipiasm::lite_begin <out> <reason> {<cells>}")
        return 1
    print(f"LITE_SCOPE:OK {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
