#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Look up a Versal PS/PMC register by name in the Vivado install's own register data.

Turns a register name into the absolute address, width and bit fields an xsdb
read needs, and decodes a value read back, so the address never has to be
copied out of a document. The data is the register file Vivado's PS
configuration flow itself uses, `data/versal/<ps>/hiw/registers.cfg` (JSON:
name, absolute address, width, fields with bit range and reset), so it matches
the release that is installed:

    Gen 2 AI Edge / Prime (xc2ve*, xc2vm*)   ps11    (the ps_wizard IP)
    Gen 1 (xcv*, no '2' before the series)   pmcps   (the CIPS IP)

Any other part has no register file in the install: the script says so and the
register comes from the part's register reference through vivado_doc_search.
The file is partial (it holds what the PS flow configures, not every block),
so "not found" means "look it up in the register reference", never "absent".

usage:
  reglookup.py --part xc2ve3558 find GEM_CLK_CTRL       # name, glob or substring
  reglookup.py --part xc2ve3558 find 'LPD_IOU_SLCR.*CLK*'
  reglookup.py --part xc2ve3558 decode GEM_CLK_CTRL 0x00300000

Reads: the registers.cfg of the active Vivado ($XILINX_VIVADO, else `vivado`
on PATH, else --vivado). Writes nothing.
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import sys

PART_RE = re.compile(r"\b(?:xc|xa|xq)(2?)v([ecmphr])\d+", re.IGNORECASE)


def ps_folder(part):
    """The install's PS data folder for `part` (ps11 or pmcps), or None."""
    m = PART_RE.search(part or "")
    if not m:
        return None
    gen2, series = m.group(1) == "2", m.group(2).lower()
    if gen2:
        return "ps11" if series in ("e", "m") else None
    return "pmcps"


def vivado_root(explicit=None):
    """The Vivado install folder (the one holding data/), or None."""
    if explicit:
        exe = explicit
    elif os.environ.get("XILINX_VIVADO"):
        return os.environ["XILINX_VIVADO"]
    else:
        exe = shutil.which("vivado")
    if not exe:
        return None
    # <root>/bin/vivado; follow a link to the real install.
    return os.path.dirname(os.path.dirname(os.path.realpath(exe)))


def load(root, folder):
    """{register name: entry} from <root>/data/versal/<folder>/hiw/registers.cfg."""
    path = os.path.join(root, "data", "versal", folder, "hiw", "registers.cfg")
    with open(path) as handle:
        info = json.load(handle)["reginfo"]
    regs = {}
    for entry in info:
        for name, reg in entry.items():
            regs[name] = reg
    return regs, path


def find(regs, pattern):
    """Registers whose full name (BLOCK.REG) or short name matches `pattern`.

    A pattern without wildcards matches a whole short name first (GEM_CLK_CTRL),
    and only if nothing does, any name containing it. Case-insensitive."""
    pat = pattern.upper()
    if any(c in pat for c in "*?["):
        return [n for n in regs if fnmatch.fnmatchcase(n.upper(), pat)
                or fnmatch.fnmatchcase(n.split(".", 1)[-1].upper(), pat)]
    exact = [n for n in regs if n.upper() == pat or n.split(".", 1)[-1].upper() == pat]
    return exact or [n for n in regs if pat in n.upper()]


def fields(reg):
    """[(name, high bit, low bit, reset)] sorted from the high bit down."""
    out = []
    for name, f in (reg.get("bitfields") or {}).items():
        lo, hi = int(f["start_bit"]), int(f["end_bit"])
        out.append((name, max(lo, hi), min(lo, hi), f.get("value", "")))
    return sorted(out, key=lambda f: -f[1])


def describe(name, reg):
    """Lines describing one register, with the xsdb read for it."""
    addr = int(reg["address"], 16)
    width = int(reg.get("width") or 32)
    words = max(1, width // 32)
    lines = ["%s  0x%010X  %d-bit" % (name, addr, width),
             "  xsdb read: mrd -force 0x%X %d" % (addr, words)]
    if words == 2:
        lines.append("  mrd prints the low word (0x%X) first, then the high word (0x%X)"
                     % (addr, addr + 4))
    for fname, hi, lo, reset in fields(reg):
        bits = "%d" % lo if hi == lo else "%d:%d" % (hi, lo)
        lines.append("  [%5s] %-28s reset %s" % (bits, fname, reset or "?"))
    return lines


def decode(reg, value):
    """Lines giving each field's value in `value`, marking those that differ from reset."""
    lines = []
    for fname, hi, lo, reset in fields(reg):
        got = (value >> lo) & ((1 << (hi - lo + 1)) - 1)
        try:
            changed = reset != "" and int(reset, 2) != got
        except ValueError:
            changed = False
        bits = "%d" % lo if hi == lo else "%d:%d" % (hi, lo)
        lines.append("  [%5s] %-28s = %d (0x%X)%s" % (bits, fname, got, got,
                                                    "   <- differs from reset" if changed else ""))
    return lines


def main(argv=None):
    """Command-line entry: find or decode; returns the exit code (2 on a usage or lookup problem)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", required=True, help="part number, e.g. xc2ve3558-sfva1440-2MP-e-S")
    ap.add_argument("--vivado", help="vivado binary (default $XILINX_VIVADO, then PATH)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="registers by name, glob or substring")
    f.add_argument("pattern")
    d = sub.add_parser("decode", help="field values of a value read from one register")
    d.add_argument("name")
    d.add_argument("value", help="the value as mrd printed it, e.g. 0x00300000 (64-bit: 0x<high><low>)")
    args = ap.parse_args(argv)

    folder = ps_folder(args.part)
    if not folder:
        print("No register file in the Vivado install for part %s. Look the register up in the "
              "part's register reference with vivado_doc_search." % args.part)
        return 2
    root = vivado_root(args.vivado)
    if not root:
        print("Vivado not found ($XILINX_VIVADO, PATH); pass --vivado <path to bin/vivado>.")
        return 2
    try:
        regs, path = load(root, folder)
    except (OSError, ValueError, KeyError) as exc:
        print("Could not read the register file for %s: %s" % (folder, exc))
        return 2
    names = find(regs, args.pattern if args.cmd == "find" else args.name)
    print("register data: %s" % path)
    if not names:
        print("No register named like %r in this file. It holds the registers the PS "
              "configuration flow sets, not every block: look the register up in the part's "
              "register reference with vivado_doc_search." % (args.pattern if args.cmd == "find" else args.name))
        return 2
    if args.cmd == "find":
        for name in sorted(names)[:20]:
            print("\n".join(describe(name, regs[name])))
        if len(names) > 20:
            print("... %d more; narrow the pattern" % (len(names) - 20))
        return 0
    if len(names) > 1:
        print("%r names %d registers; give the full name: %s"
              % (args.name, len(names), ", ".join(sorted(names)[:10])))
        return 2
    try:
        value = int(args.value.replace("_", ""), 16)
    except ValueError:
        print("value %r is not hex" % args.value)
        return 2
    print("\n".join(describe(names[0], regs[names[0]])[:1]))
    print("\n".join(decode(regs[names[0]], value)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
