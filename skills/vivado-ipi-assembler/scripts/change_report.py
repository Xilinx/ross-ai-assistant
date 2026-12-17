"""Print one entry for assembly-changes.md from two saved Vivado BD snapshots."""
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

import argparse
import json
from pathlib import Path


def load(path):
    design = json.loads(path.read_text(encoding="utf-8"))["design"]
    identity = tuple(design["design_info"][key] for key in ("device", "name"))
    # design_tree duplicates components; design_info also contains volatile output paths.
    return identity, {k: v for k, v in design.items() if k not in ("design_info", "design_tree")}


ABSENT = object()


def changes(before, after, path=()):
    if before == after:
        return
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            yield from changes(before.get(key, ABSENT), after.get(key, ABSENT), (*path, key))
        return
    action = "Added" if before is ABSENT else "Removed" if after is ABSENT else "Changed"
    name = "/".join(path)
    # Capture a newly inserted instance as an IP, not a wall of generated XCI metadata.
    value = before if after is ABSENT else after
    if len(path) >= 2 and path[-2] == "components" and isinstance(value, dict) and action != "Changed":
        yield f"{action} cell {name}: {value.get('vlnv', 'hierarchy')}"
        for key in sorted(value.keys() & {"parameters", "components", "nets", "interface_nets", "addressing"}):
            sub = value[key]
            yield from changes({} if before is ABSENT else sub, {} if after is ABSENT else sub, (*path, key))
        return
    values = [json.dumps(v, sort_keys=True, ensure_ascii=False) for v in (before, after) if v is not ABSENT]
    yield f"{action} {name}: {' -> '.join(values)}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--operation", required=True, help="plan operation ID or exact automation rule and target")
    parser.add_argument("--reason", required=True, help="why this operation was needed; quote the requirement")
    args = parser.parse_args()
    if args.before.resolve() == args.after.resolve() or not all(s.strip() for s in (args.operation, args.reason)):
        parser.error("use distinct snapshots and a nonempty operation and reason")
    try:
        base_id, base = load(args.before)
        final_id, final = load(args.after)
        if base_id != final_id:
            raise ValueError(f"not the same BD and device: {base_id} vs {final_id}")
        # Missing top-level design sections on an empty BD are empty maps, not a single added blob.
        rows = []
        for key in sorted(base.keys() | final.keys()):
            rows.extend(changes(base.get(key, {}), final.get(key, {}), (key,)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"CHANGE_REPORT_FAIL:{error}\n")
    print(f"\n### {args.operation}\n\nReason: {args.reason}\n")
    for row in rows or ["No saved design changes."]:
        print(f"- {row}")


if __name__ == "__main__":
    main()
