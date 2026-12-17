#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Scan a Versal PLM log and report the boot evidence it holds, with line numbers.

Reads a PLM log captured over UART or with XSDB `plm log` and prints what the
boot triage checklist needs: whether the PLM banner is present, the boot mode,
the last image and partition that started to load, every failed mask poll with
the bits that differ, the PLM error status codes, whether boot finished, and
signs that the log is truncated. Each finding names the log line it rests on.

Boot finished means `Boot PDI Load: Done` or `Total PLM Boot Time`, which only
the boot PDI load prints. `SBI PDI Load: Done` and `Subsystem PDI Load: Done`
end a later partial PDI load and are listed apart. A log with more than one PLM
banner holds more than one PLM start: the report describes the last start, and
lists the earlier ones under `earlier_plm_starts`.

It does not decode error codes. Pass the codes it prints to
`pdi_dbg_util decode -c plm -a <arch> <code>`.

Usage:
  scan_plm_log.py LOG            # text report
  scan_plm_log.py --json LOG     # JSON report
  scan_plm_log.py -              # read the log from stdin

Exit code: 0 when the log was read, 2 when it could not be read.
"""

import argparse
import json
import re
import sys

# CRP BOOT_MODE_USER values, from the boot mode table in the Versal TRM (AM011).
# The board decides the mode with its mode pins; this maps only the value the
# PLM printed. Always report the raw value next to the name.
BOOT_MODES = {
    0x0: "JTAG",
    0x1: "QSPI24",
    0x2: "QSPI32",
    0x3: "SD0 (2.0)",
    0x5: "SD1 (2.0)",
    0x6: "eMMC1 (4.51)",
    0x7: "USB0 (2.0)",
    0x8: "OSPI",
    0xA: "SelectMAP",
    0xE: "SD1 LS (3.0)",
}

# Failure signatures with a documented source. Anything else is reported as
# an observation without a domain, and the agent marks the domain unconfirmed.
DOCUMENTED_POLLS = [
    {
        "id": "DDR-CAL-CALDONE",
        "addr": 0xF6110008,
        "mask": 0x10,
        "block": "DDRMC_UB_0",
        "field": "bit 4 CALDONE",
        "domain": "ddr_calibration",
        "handoff": "hw-ddrmc-debug",
        "note": "possible DDR calibration failure; the checklist lists it as one possible reason",
    },
]

# Versal NPI register space. A poll here is a block configured through NPI
# (DDRMC, NoC, GT, XPIO and others); name the block from the device register
# reference before choosing a handoff.
NPI_LOW, NPI_HIGH = 0xF6000000, 0xF7FFFFFF

TS = r"(?:\[\s*\d+\.\d+\s*\])?\s*"
RE_BANNER = re.compile(r"Platform Loader and Manager")
RE_RELEASE = re.compile(TS + r"Release\s+(\S+)")
RE_PLATFORM = re.compile(TS + r"Platform Version:\s*(.+)")
RE_BOOTMODE = re.compile(TS + r"BOOTMODE:\s*0x([0-9a-fA-F]+),\s*MULTIBOOT:\s*0x([0-9a-fA-F]+)")
RE_PDI_SRC = re.compile(TS + r"Loading PDI from\s+(.+)")
RE_IMAGE = re.compile(TS + r"\+\+\+Loading Image#:\s*0x([0-9a-fA-F]+),\s*Name:\s*(\S*),\s*Id:\s*0x([0-9a-fA-F]+)")
RE_PRTN = re.compile(TS + r"-+Loading Partition#:\s*0x([0-9a-fA-F]+),\s*Id:\s*0x([0-9a-fA-F]+)")
RE_MASKPOLL = re.compile(
    r"MaskPoll:\s*Addr:\s*0x([0-9a-fA-F]+),\s*Mask:\s*0x([0-9a-fA-F]+),\s*"
    r"ExpVal:\s*0x([0-9a-fA-F]+),\s*Timeout:\s*(\d+)"
    r"(?:,\s*RegVal:\s*0x([0-9a-fA-F]+))?\s*\.\.\.(ERROR|DONE)"
)
RE_ERR = re.compile(r"(?:Error occurred in SLR(\d),\s*)?PLM Error Status:\s*0x([0-9a-fA-F]+)")
RE_WARN = re.compile(r"PLM Warning Status:\s*0x([0-9a-fA-F]+)")
# Printed only by the boot PDI load (versal_plm xplm_loader.c, XPlm_LoadBootPdi).
RE_BOOT_DONE = re.compile(r"Boot PDI Load: Done|Total PLM Boot Time")
# Printed at the end of a partial PDI load (xilloader xloader_intr.c, xloader_cmd.c).
RE_LOAD_DONE = re.compile(r"(?:SBI|Subsystem) PDI Load: Done")
RE_IDCODE_FAIL = re.compile(r"IDCODE Checks failed")
RE_LINE_START = re.compile(r"^\s*\[\s*\d+\.\d+\s*\]")

# `plm log` reads the log location from the RTCA area, or asks the PLM over IPI.
# When neither works it prints XSDB_DEFAULT_WARNING and reads 1024 bytes from
# 0xf2019000. `plm log -handle` then adds one newline, so the file can be 1025
# bytes.
DEFAULT_LOG_SIZE = 1024
XSDB_DEFAULT_WARNING = "cannot retrive log buffer information"


def hexs(v):
    return f"0x{v:08X}"


def classify_poll(addr, mask, exp, reg):
    """The signature of a failed poll. A documented signature needs its bit to be
    expected set and to be the bit that failed: a register value shows the bits
    that differ; without one, the poll mask must hold only the signature bit."""
    for sig in DOCUMENTED_POLLS:
        if sig["addr"] != addr:
            continue
        bit = sig["mask"] & mask & exp
        failed = (exp ^ reg) & mask if reg is not None else mask
        if bit and failed & bit and (reg is not None or not mask & ~sig["mask"]):
            return sig
        return {
            "id": "NPI-POLL" if NPI_LOW <= addr <= NPI_HIGH else "POLL",
            "block": sig["block"],
            "domain": None,
            "handoff": None,
            "note": f"the failed bits are not shown to be {sig['field']}; the domain is unconfirmed",
        }
    if NPI_LOW <= addr <= NPI_HIGH:
        return {
            "id": "NPI-POLL",
            "block": "NPI block (name it from the device register reference)",
            "domain": None,
            "handoff": None,
            "note": "poll on an NPI-configured block; the domain is unconfirmed until the block is named",
        }
    return {"id": "POLL", "block": None, "domain": None, "handoff": None,
            "note": "no documented signature for this address"}


def new_attempt(first_line):
    """The evidence of one PLM start, from its banner (or line 1) to the next banner."""
    return {
        "first_line": first_line,
        "banner": None,
        "release": None,
        "platform": None,
        "boot_mode": None,
        "pdi_source": None,
        "last_image": None,
        "last_partition": None,
        "mask_poll_failures": [],
        "plm_errors": [],
        "plm_warnings": [],
        "idcode_check_failed": None,
        "boot_done": None,
        "partial_pdi_loads_done": [],
    }


def has_evidence(att):
    return any(v for k, v in att.items() if k != "first_line")


def scan(text):
    # A full-size read of a buffer that is not full ends in NUL bytes.
    text = text.replace("\x00", "")
    lines = text.splitlines()
    attempts = [new_attempt(1)]
    for n, raw in enumerate(lines, start=1):
        line = raw.strip()
        if RE_BANNER.search(line):
            # A banner after evidence is a new PLM start (a reboot in the same capture).
            if has_evidence(attempts[-1]):
                attempts.append(new_attempt(n))
            attempts[-1]["banner"] = {"line": n, "text": line}
        rep = attempts[-1]
        m = RE_RELEASE.match(line)
        if m and rep["release"] is None:
            rep["release"] = {"line": n, "value": m.group(1)}
        m = RE_PLATFORM.match(line)
        if m and rep["platform"] is None:
            rep["platform"] = {"line": n, "value": m.group(1).strip()}
        m = RE_BOOTMODE.match(line)
        if m:
            mode = int(m.group(1), 16)
            rep["boot_mode"] = {
                "line": n,
                "raw": f"0x{mode:X}",
                "name": BOOT_MODES.get(mode, "not in the TRM table; check AM011"),
                "multiboot": f"0x{int(m.group(2), 16):X}",
            }
        m = RE_PDI_SRC.match(line)
        if m:
            src = m.group(1).strip()
            rep["pdi_source"] = {"line": n, "value": src}
            if src == "SBI":
                # Versal PLM names boot mode 0x0 (JTAG) and 0x9 "SBI".
                rep["pdi_source"]["note"] = "SBI: the PDI came over JTAG or the slave boot interface"
        m = RE_IMAGE.match(line)
        if m:
            rep["last_image"] = {"line": n, "num": f"0x{int(m.group(1), 16):X}",
                                 "name": m.group(2), "id": hexs(int(m.group(3), 16))}
            rep["last_partition"] = None
        m = RE_PRTN.match(line)
        if m:
            rep["last_partition"] = {"line": n, "num": f"0x{int(m.group(1), 16):X}",
                                     "id": f"0x{int(m.group(2), 16):X}"}
        m = RE_MASKPOLL.search(line)
        if m and m.group(6) == "ERROR":
            addr = int(m.group(1), 16)
            mask = int(m.group(2), 16)
            exp = int(m.group(3), 16)
            reg = int(m.group(5), 16) if m.group(5) else None
            diff = None if reg is None else ((exp ^ reg) & mask)
            bits = [] if diff is None else [b for b in range(64) if diff >> b & 1]
            sig = classify_poll(addr, mask, exp, reg)
            rep["mask_poll_failures"].append({
                "line": n, "text": line, "addr": hexs(addr), "mask": f"0x{mask:X}",
                "expected": f"0x{exp:X}", "regval": None if reg is None else f"0x{reg:X}",
                "timeout_us": int(m.group(4)),
                "differing_bits": bits, "signature": sig["id"], "block": sig["block"],
                "domain": sig["domain"], "handoff": sig["handoff"], "note": sig["note"],
                "image": rep["last_image"], "partition": rep["last_partition"],
            })
        m = RE_ERR.search(line)
        if m:
            code = int(m.group(2), 16)
            rep["plm_errors"].append({
                "line": n, "code": hexs(code), "major": f"0x{code >> 16 & 0xFFFF:04X}",
                "minor": f"0x{code & 0xFFFF:04X}",
                "slr": None if m.group(1) is None else int(m.group(1)),
                "decode": f"pdi_dbg_util decode -c plm -a <arch> {hexs(code)}",
            })
        m = RE_WARN.search(line)
        if m:
            rep["plm_warnings"].append({"line": n, "code": hexs(int(m.group(1), 16))})
        if rep["idcode_check_failed"] is None and RE_IDCODE_FAIL.search(line):
            rep["idcode_check_failed"] = {"line": n, "text": line}
        if RE_BOOT_DONE.search(line):
            rep["boot_done"] = {"line": n, "text": line}
        if RE_LOAD_DONE.search(line):
            rep["partial_pdi_loads_done"].append({"line": n, "text": line})

    last = attempts[-1]
    rep = {
        "bytes": len(text.encode("utf-8", errors="replace")),
        "lines": len(lines),
        "plm_starts": len(attempts),
        **last,
        "earlier_plm_starts": attempts[:-1],
        "truncation": [],
    }
    if lines and not RE_LINE_START.match(lines[0]) and not lines[0].strip().startswith("*"):
        rep["truncation"].append("line 1 does not start with a PLM timestamp; the start of the log is missing")
    if not any(a["banner"] for a in attempts):
        rep["truncation"].append("no PLM banner; the start of the log is missing, or the PLM did not start")
    if len(attempts) > 1:
        starts = ", ".join(str(a["first_line"]) for a in attempts)
        rep["truncation"].append(
            f"the log holds {len(attempts)} PLM starts (from lines {starts}); this report is "
            f"the last one, from line {last['first_line']}; the earlier ones are under earlier_plm_starts")
    if XSDB_DEFAULT_WARNING in text:
        rep["truncation"].append(
            "XSDB could not get the log location and read only the 1024-byte default; "
            "read again with -log-mem-addr and -log-size, or capture UART")
    if DEFAULT_LOG_SIZE - 64 <= rep["bytes"] <= DEFAULT_LOG_SIZE + 2:
        rep["truncation"].append(
            f"log is {rep['bytes']} bytes, at the {DEFAULT_LOG_SIZE}-byte default of `plm log`; "
            "read again with -log-size, or capture UART")
    if text and not text.endswith(("\n", "\r")):
        rep["truncation"].append("last line has no line ending; the end of the log may be cut")
    if not rep["plm_errors"] and rep["boot_done"] is None:
        what = "the last PLM start has " if len(attempts) > 1 else ""
        rep["truncation"].append(
            f"{what}no PLM error status and no boot-done line; the log ends before the outcome")
    return rep


def text_report(rep):
    out = [f"PLM log: {rep['lines']} lines, {rep['bytes']} bytes"]

    def at(item):
        return f"(line {item['line']})"

    for i, a in enumerate(rep["earlier_plm_starts"], start=1):
        done = f"yes {at(a['boot_done'])}" if a["boot_done"] else "no"
        errs = ", ".join(f"{e['code']} {at(e)}" for e in a["plm_errors"]) or "none"
        out.append(f"Earlier PLM start {i} (from line {a['first_line']}): boot done {done}; "
                   f"PLM errors {errs}; failed mask polls {len(a['mask_poll_failures'])}")
    if rep["earlier_plm_starts"]:
        out.append(f"Last PLM start (from line {rep['first_line']}), described below:")
    out.append("Banner: " + (f"present {at(rep['banner'])}" if rep["banner"] else "MISSING"))
    if rep["release"]:
        out.append(f"Release: {rep['release']['value']} {at(rep['release'])}")
    if rep["platform"]:
        out.append(f"Platform: {rep['platform']['value']} {at(rep['platform'])}")
    bm = rep["boot_mode"]
    out.append("Boot mode: " + (f"{bm['raw']} = {bm['name']}, MULTIBOOT {bm['multiboot']} {at(bm)}"
                                if bm else "not in log"))
    if rep["pdi_source"]:
        note = rep["pdi_source"].get("note")
        out.append(f"PDI source: {rep['pdi_source']['value']} {at(rep['pdi_source'])}"
                   + (f"\n  {note}" if note else ""))
    li, lp = rep["last_image"], rep["last_partition"]
    if li:
        out.append(f"Last image started: #{li['num']} {li['name']} id {li['id']} {at(li)}")
    if lp:
        out.append(f"Last partition started: #{lp['num']} id {lp['id']} {at(lp)}")
    for p in rep["mask_poll_failures"]:
        out.append(f"MaskPoll FAILED {at(p)}: addr {p['addr']} mask {p['mask']} expected {p['expected']} "
                   f"read {p['regval']} differing bits {p['differing_bits']}")
        out.append(f"  signature {p['signature']}: block {p['block']}; {p['note']}"
                   + (f"; handoff {p['handoff']}" if p["handoff"] else ""))
    for e in rep["plm_errors"]:
        slr = f" SLR{e['slr']}" if e["slr"] is not None else ""
        out.append(f"PLM Error Status{slr}: {e['code']} (major {e['major']}, minor {e['minor']}) {at(e)}")
        out.append(f"  decode with: {e['decode']}")
    for w in rep["plm_warnings"]:
        out.append(f"PLM Warning Status: {w['code']} {at(w)}")
    if rep["idcode_check_failed"]:
        out.append(f"IDCODE check failed {at(rep['idcode_check_failed'])}")
    out.append("Boot done: " + (f"yes, {rep['boot_done']['text']} {at(rep['boot_done'])}"
                                if rep["boot_done"] else "no"))
    for d in rep["partial_pdi_loads_done"]:
        out.append(f"Partial PDI load done (not boot completion): {d['text']} {at(d)}")
    if rep["truncation"]:
        out.append("Log limitations:")
        out.extend(f"  - {t}" for t in rep["truncation"])
    else:
        out.append("Log limitations: none detected")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("log", help="PLM log file, or - for stdin")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args()
    try:
        if args.log == "-":
            text = sys.stdin.read()
        else:
            with open(args.log, encoding="utf-8", errors="replace", newline="") as fh:
                text = fh.read()
    except OSError as exc:
        print(f"cannot read {args.log}: {exc}", file=sys.stderr)
        return 2
    rep = scan(text)
    print(json.dumps(rep, indent=2) if args.json else text_report(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
