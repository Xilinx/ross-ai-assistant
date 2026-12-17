#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Verify that a compile/probe log selected the MX6 (not MX9) MHA templated graphs.

MX6 and MX9 attention are distinguished only by which templated graph the
frontend instantiated, so the check is simply which `*MHAAdf` / `*MHAMx9Adf`
names appear in the AIE operation statistics.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MX6_TGS = ("SelfAttnMHAAdf", "CrossAttnMHAAdf", "CrossAttnVariantMHAAdf")
MX9_TGS = ("SelfAttnMHAMx9Adf", "CrossAttnMHAMx9Adf", "CrossAttnVariantMHAMx9Adf")

RE_TG = re.compile(
    r"templatedGraph:([A-Za-z0-9_]+)\s*\([^)]*\)\s*->\s*\([^)]*\)\s*,\s*(\d+)"
)


def counts_from_stats(text: str) -> dict[str, int]:
    """Read the last 'Operation statistics for AIE partitions' block."""
    marker = "Operation statistics for AIE partitions"
    idx = text.rfind(marker)
    if idx < 0:
        return {}
    block = text[idx : idx + 8000]
    out: dict[str, int] = {}
    for name, n in RE_TG.findall(block):
        out[name] = out.get(name, 0) + int(n)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--expect", choices=["mx6", "mx9"], default="mx6")
    ap.add_argument("--json-out")
    a = ap.parse_args()

    text = Path(a.log).read_text(errors="replace")
    tgs = counts_from_stats(text)
    mx6 = {k: v for k, v in tgs.items() if k in MX6_TGS}
    mx9 = {k: v for k, v in tgs.items() if k in MX9_TGS}

    report = {
        "log": a.log,
        "expect": a.expect,
        "mx6_mha_tgs": mx6,
        "mx9_mha_tgs": mx9,
        "mx6_total": sum(mx6.values()),
        "mx9_total": sum(mx9.values()),
        "all_templated_graphs": tgs,
    }
    want_mx6 = a.expect == "mx6"
    got, other = (
        (report["mx6_total"], report["mx9_total"])
        if want_mx6
        else (report["mx9_total"], report["mx6_total"])
    )
    report["pass"] = got > 0 and other == 0

    print(json.dumps(report, indent=2))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(report, indent=2))

    if not report["pass"]:
        print(
            f"FAIL: expected {a.expect} MHA TGs (got mx6={report['mx6_total']} "
            f"mx9={report['mx9_total']})",
            file=sys.stderr,
        )
        return 1
    print(
        f"PASS: {a.expect} MHA templated graphs selected "
        f"({got} instances, none of the other variant)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
