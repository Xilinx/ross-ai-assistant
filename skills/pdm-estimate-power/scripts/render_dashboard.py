#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Render the what-if dashboard from a power_data.json document.

Rendering is a script, not a freehand step, for two reasons a run has already proved:
a hand-written page drifts from the schema, and a half-substituted page looks finished.

Usage:  python3 scripts/render_dashboard.py <power_data.json> <output.html>
"""

import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
TEMPLATE = SKILL_DIR / "assets" / "dashboard-template.html"
SENTINEL = "{{POWER_DATA_JSON}}"

# The template must serve any device. A device, block or family name baked into it is
# how a dashboard silently stops working on the next part.
DEVICE_TOKENS = re.compile(
    r"\b(xc[a-z0-9]{2,}|versal|ultrascale|kria|zynq|artix|kintex|spartan|virtex)\b", re.I)


def fail(msg):
    print("render failed: %s" % msg, file=sys.stderr)
    sys.exit(1)


def main():
    if len(sys.argv) != 3:
        fail("usage: render_dashboard.py <power_data.json> <output.html>")
    data_path, out_path = Path(sys.argv[1]), Path(sys.argv[2])

    if not TEMPLATE.is_file():
        fail("template missing: %s" % TEMPLATE)
    template = TEMPLATE.read_text()

    hits = sorted(set(m.group(0).lower() for m in DEVICE_TOKENS.finditer(template)))
    if hits:
        fail("template names devices %s; panels and labels must come from the data" % hits)

    n = template.count(SENTINEL)
    if n != 1:
        fail("template contains the sentinel %d times, expected exactly 1" % n)

    raw = data_path.read_text()
    data = json.loads(raw)            # parse before substituting: a broken document
                                      # must fail here, not inside a browser

    # </script> inside the payload would close the block early and silently truncate
    # every number after it.
    if "</script" in raw.lower():
        fail("power_data.json contains '</script', which would terminate the embedded "
             "JSON block early")

    html = template.replace(SENTINEL, raw)

    if SENTINEL in html:
        fail("sentinel still present after substitution")
    total = data["baseline"]["total_w"]
    if ("%.3f" % total) not in html and ("%.2f" % total) not in html:
        fail("rendered page does not contain the baseline total %.3f W" % total)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)

    controls = len(data.get("controls") or [])
    grid = sum(len(c.get("grid") or {}) for c in
               (data.get("combination") or {}).get("clusters") or [])
    split = "with" if data["device"]["split_available"] else "without"
    print("rendered %s (%d bytes) | %s %s | %d controls, %d grid cells, %s static/dynamic split"
          % (out_path, len(html), data["device"]["part"], data["device"]["architecture"],
             controls, grid, split))


if __name__ == "__main__":
    main()
