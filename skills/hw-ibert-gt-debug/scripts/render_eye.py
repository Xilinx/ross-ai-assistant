#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Draw the eye diagram of a Vivado 2D eye scan CSV, with the standard library only.

The Vivado MCP path of this skill exports scans with `write_hw_sio_scan`, which
writes data but no picture. This script turns that CSV into:

  <stem>.png  heatmap of log10(BER), one block per scan point (any viewer)
  <stem>.svg  the same heatmap with axes, colour bar, title and the scan's
              own Open/Horizontal/Vertical figures (any browser)

usage:
  render_eye.py SCAN.csv [SCAN2.csv ...] [--out-dir DIR]

Reads only the CSVs named; writes the two files next to each CSV, or in
--out-dir. Prints one line per CSV with the files written. No numpy or
matplotlib: the agent environments do not have them.
"""
import argparse
import math
import struct
import sys
import zlib
from pathlib import Path

# Colour ramp from open eye (low BER, dark blue) to closed (BER near 0.5, red),
# indexed by position 0..1 along log10(BER) between FLOOR and 0.
RAMP = [(0.00, (13, 8, 135)), (0.25, (36, 104, 180)), (0.50, (51, 183, 120)),
        (0.75, (243, 211, 49)), (1.00, (200, 30, 30))]
FLOOR = -8.0  # log10 BER shown as fully open; IBERT's floor at 1e-5 dwell is ~5e-7


def parse_scan(path):
    """Return (header dict, horizontal codes, vertical codes, BER rows) of a 2D scan CSV.

    Raises ValueError when the file is not a Vivado 2D statistical scan.
    """
    header, h_codes, v_codes, rows = {}, None, [], []
    for line in Path(path).read_text(errors="replace").splitlines():
        cells = [c.strip() for c in line.split(",")]
        if not cells or not cells[0]:
            continue
        if h_codes is None:
            if cells[0].lower().startswith("2d statistical"):
                h_codes = [int(float(c)) for c in cells[1:] if c]
            elif cells[0] != "Scan Start":
                header[cells[0]] = ",".join(cells[1:])
            continue
        if cells[0].lower() == "scan end":
            break
        v_codes.append(int(float(cells[0])))
        rows.append([float(c) for c in cells[1:1 + len(h_codes)]])
    if not h_codes or not rows:
        raise ValueError("no '2d statistical' grid in %s" % path)
    return header, h_codes, v_codes, rows


def colour(ber):
    """RGB for one BER value on RAMP."""
    x = 0.0 if ber <= 0 else min(1.0, max(0.0, (math.log10(ber) - FLOOR) / -FLOOR))
    for (x0, c0), (x1, c1) in zip(RAMP, RAMP[1:]):
        if x <= x1:
            t = (x - x0) / (x1 - x0)
            return tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
    return RAMP[-1][1]


def write_png(path, rows, cell_w=40, cell_h=10):
    """Write the BER grid as an RGB PNG, one cell_w x cell_h block per point."""
    width, height = len(rows[0]) * cell_w, len(rows) * cell_h
    raw = bytearray()
    for r in rows:
        line = b"".join(bytes(colour(b)) * cell_w for b in r)
        for _ in range(cell_h):
            raw += b"\x00" + line

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n"
                           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
                           + chunk(b"IEND", b""))


def write_svg(path, header, h_codes, v_codes, rows, title):
    """Write the labelled SVG: heatmap, UI and code axes, colour bar, scan figures."""
    cw, ch, left, top = 48, 12, 70, 74
    w, h = len(h_codes) * cw, len(rows) * ch
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
           'font-family="sans-serif" font-size="11">' % (left + w + 110, top + h + 50),
           '<rect width="100%" height="100%" fill="white"/>',
           '<text x="%d" y="20" font-size="14" font-weight="bold">%s</text>' % (left, esc(title))]
    figures = "Open area %s, horizontal %s%%, vertical %s%%, dwell BER %s" % (
        header.get("Open Area", "?"), header.get("Horizontal Percentage", "?"),
        header.get("Vertical Percentage", "?"), header.get("Dwell BER", "?"))
    out.append('<text x="%d" y="38">%s</text>' % (left, esc(figures)))
    out.append('<text x="%d" y="54" fill="#555">%s, started %s</text>' % (
        left, esc(header.get("SW Version", "") and "Vivado " + header["SW Version"]),
        esc(header.get("Date and Time Started", "?"))))
    for i, r in enumerate(rows):
        for j, b in enumerate(r):
            out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="rgb%s">'
                       '<title>h %d, v %d: BER %.3g</title></rect>'
                       % (left + j * cw, top + i * ch, cw, ch, colour(b), h_codes[j], v_codes[i], b))
    span = (max(h_codes) - min(h_codes)) or 1
    for j, code in enumerate(h_codes):
        ui = -0.5 + (code - min(h_codes)) / span
        out.append('<text x="%d" y="%d" text-anchor="middle">%.2f</text>'
                   % (left + j * cw + cw / 2, top + h + 14, ui))
    out.append('<text x="%d" y="%d" text-anchor="middle">horizontal offset (UI)</text>'
               % (left + w / 2, top + h + 32))
    for i, code in enumerate(v_codes):
        if i % 4 == 0:
            out.append('<text x="%d" y="%d" text-anchor="end">%d</text>'
                       % (left - 6, top + i * ch + ch - 2, code))
    out.append('<text transform="translate(18,%d) rotate(-90)" text-anchor="middle">'
               'vertical offset (code)</text>' % (top + h / 2))
    bx = left + w + 24
    for k in range(40):
        ber = 10 ** (FLOOR * (1 - k / 39.0))
        out.append('<rect x="%d" y="%.1f" width="16" height="%.1f" fill="rgb%s"/>'
                   % (bx, top + h - (k + 1) * h / 40.0, h / 40.0 + 0.5, colour(ber)))
    for e in range(int(FLOOR), 1, 2):
        y = top + h - (e - FLOOR) / -FLOOR * h
        out.append('<text x="%d" y="%.1f">1e%d</text>' % (bx + 20, y + 4, e))
    out.append('<text x="%d" y="%d">BER</text>' % (bx, top - 6))
    out.append("</svg>")
    Path(path).write_text("\n".join(out))


def esc(text):
    """XML-escape text for the SVG."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+", help="CSV written by write_hw_sio_scan")
    ap.add_argument("--out-dir", help="write the images here instead of next to each CSV")
    args = ap.parse_args()
    status = 0
    for name in args.csv:
        src = Path(name)
        try:
            header, h_codes, v_codes, rows = parse_scan(src)
        except (OSError, ValueError) as exc:
            print("%s: not drawn: %s" % (src, exc), file=sys.stderr)
            status = 1
            continue
        out = Path(args.out_dir) if args.out_dir else src.parent
        out.mkdir(parents=True, exist_ok=True)
        png, svg = out / (src.stem + ".png"), out / (src.stem + ".svg")
        write_png(png, rows)
        write_svg(svg, header, h_codes, v_codes, rows, header.get("Scan Name") or src.stem)
        print("%s -> %s, %s" % (src, png, svg))
    return status


if __name__ == "__main__":
    sys.exit(main())
