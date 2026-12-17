#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""
Accuracy-performance Pareto analysis of a mixed-precision exploration.

Reads every candidate a mixed-precision exploration left on disk -- the same
`metrics.json` files `mixed_precision_metrics.py` writes and aggregates -- and
plots each one on an accuracy axis against a performance axis, marking the
Pareto frontier: the candidates no other candidate beats on both axes at once.

Two levels, each optional:

  prediction  (level 1)  CPU accuracy of the candidate, per accuracy metric,
                         against its partitioning-stage compilation performance
                         objective `perf_factor` (mixed_precision_metrics.py),
                         normalized so the reference candidate reads 1.0. Needs
                         a compile, no board.
  validation  (level 2)  Board accuracy against measured board latency.

Outputs, under `<workdir>/accperf_pareto/` unless `-o` says otherwise:

  accperf_pareto.json   every point, frontier and skipped candidate per plot
  accperf_pareto.html   self-contained page: the plots and their tables
  accperf_pareto.md     the same as markdown, linking the images
  <level>_<metric>.png / .svg

Usage:
    python accperf_pareto.py --workdir <exploration_root>
    python accperf_pareto.py --workdir . --level prediction --metric map
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import importlib.util
import json
import logging
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mixed_precision_metrics as mpm

logger = logging.getLogger("accperf_pareto")

SCHEMA = "vaiml-mixed-precision-accperf-pareto/1"
OUT_DIRNAME = "accperf_pareto"
JSON_NAME = "accperf_pareto.json"
HTML_NAME = "accperf_pareto.html"
MD_NAME = "accperf_pareto.md"

LEVELS = ("prediction", "validation")
LEVEL_CHOICES = ("all", *LEVELS)

# The accuracy objective of the figure of merit, offered as one more CPU metric.
ACCURACY_FACTOR = "accuracy_factor"

# Above this many points only the frontier is labelled, to keep plots legible.
MAX_LABELLED_POINTS = 25

PREDICTION_PERF_LABEL = "compile expectation perf_factor, normalized"
VALIDATION_PERF_LABEL = "board latency [ms]"


@dataclass
class Point:
    candidate: str
    variant: str
    x: float
    y: float
    selected: bool = False
    is_best: bool = False
    on_frontier: bool = False


@dataclass
class Plot:
    level: str
    metric: str
    x_label: str
    y_label: str
    x_higher_is_better: bool
    y_higher_is_better: bool
    points: list[Point] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)

    @property
    def frontier(self) -> list[Point]:
        return sorted(
            (p for p in self.points if p.on_frontier),
            key=lambda p: p.x,
            reverse=self.x_higher_is_better,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "metric": self.metric,
            "x_label": self.x_label,
            "y_label": self.y_label,
            "x_higher_is_better": self.x_higher_is_better,
            "y_higher_is_better": self.y_higher_is_better,
            "points": [asdict(p) for p in self.points],
            "frontier": [p.candidate for p in self.frontier],
            "skipped": self.skipped,
            "files": self.files,
        }


# --------------------------------------------------------------------------
# Frontier
# --------------------------------------------------------------------------


def pareto_front(
    xy: list[tuple[float, float]],
    x_higher_is_better: bool = True,
    y_higher_is_better: bool = True,
) -> list[bool]:
    """Which points no other point dominates.

    A point is dominated when another is at least as good on both axes and
    strictly better on one. Identical points do not dominate each other, so
    both stay on the frontier.
    """
    sx = 1.0 if x_higher_is_better else -1.0
    sy = 1.0 if y_higher_is_better else -1.0
    oriented = [(sx * x, sy * y) for x, y in xy]
    order = sorted(range(len(xy)), key=lambda i: oriented[i], reverse=True)
    on = [False] * len(xy)
    best_y = -math.inf
    last: tuple[float, float] | None = None
    for i in order:
        x, y = oriented[i]
        if y > best_y or (y == best_y and (x, y) == last):
            on[i] = True
            best_y = y
            last = (x, y)
    return on


def spearman(a: list[float], b: list[float]) -> float | None:
    """Rank correlation of two equally long series, ties ranked by mean."""
    n = len(a)
    if n < 3 or n != len(b):
        return None

    def ranks(v: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2.0
            i = j + 1
        return r

    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = math.sqrt(sum((x - ma) ** 2 for x in ra))
    vb = math.sqrt(sum((y - mb) ** 2 for y in rb))
    if va == 0 or vb == 0:
        return None
    return cov / (va * vb)


# --------------------------------------------------------------------------
# Candidates
# --------------------------------------------------------------------------


def load_candidates(workdir: Path) -> list[dict]:
    """Every quantized candidate, scored by mixed_precision_metrics.py."""
    candidates = mpm.collect_candidates(workdir)
    if not candidates:
        return []
    _, _, scores = mpm.score_candidates(candidates)
    best = scores.get("quant_best_candidate")
    for rec in candidates:
        rec["is_best"] = rec["candidate"] == best
    return [
        r
        for r in candidates
        if not any(
            p.lower() in mpm.UNQUANTIZED_VARIANT_DIRS for p in Path(r["variant"]).parts
        )
    ]


def finite(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def cpu_accuracy(rec: dict) -> dict[str, float]:
    """CPU accuracy of a candidate, by metric name.

    The worst-output `psnr`/`pass_rate` of its accuracy table, its
    `accuracy_factor`, then every value recorded with `--cpu-accuracy`, which
    win over the derived ones of the same name.
    """
    out: dict[str, float] = {}
    psnr = mpm.clipped_psnr(rec) if rec.get("psnr_db") is not None else None
    if psnr is not None:
        out["psnr"] = psnr
    for name, value in (
        ("pass_rate", rec.get("pass_rate")),
        (ACCURACY_FACTOR, rec.get("accuracy_factor")),
    ):
        if (v := finite(value)) is not None:
            out[name] = v
    for name, value in (rec.get("cpu_accuracy") or {}).items():
        if (v := finite(value)) is not None:
            out[name] = min(v, mpm.PSNR_CLIP_DB) if name == "psnr" else v
    return out


def board_accuracy(rec: dict) -> dict[str, float]:
    return {
        name: v
        for name, value in (rec.get("board_accuracy") or {}).items()
        if (v := finite(value)) is not None
    }


def board_latency(rec: dict) -> tuple[float | None, str | None]:
    """The board latency in ms, or (None, why it cannot be plotted)."""
    raw = rec.get("board_latency_ms")
    if raw is None:
        return None, "no board latency recorded"
    value = finite(raw)
    if value is None or value <= 0:
        return None, f"board latency {raw!r} ms is not a positive number"
    return value, None


def order_metrics(found: set[str], selected: list[str]) -> list[str]:
    """The selected metric(s) first, the accuracy objective last."""
    head = [m for m in selected if m in found]
    tail = [ACCURACY_FACTOR] if ACCURACY_FACTOR in found else []
    rest = sorted(found - set(head) - set(tail))
    return head + rest + [m for m in tail if m not in head]


def perf_reference(
    candidates: list[dict], reference: str | None
) -> tuple[str | None, float | None]:
    """The candidate whose perf_factor reads 1.0 on the prediction axis.

    `reference` names a candidate or a variant (its selected candidate); by
    default the highest perf_factor is the reference, so the axis tops at 1.0.
    """
    rated = [r for r in candidates if finite(r.get("perf_factor"))]
    if not rated:
        return None, None
    if reference:
        match = [r for r in rated if r["candidate"] == reference] or [
            r for r in rated if r["variant"] == reference and r.get("selected")
        ]
        if not match:
            raise ValueError(
                f"--perf-reference {reference!r} names no candidate or variant "
                "with a perf_factor"
            )
        ref = match[0]
    else:
        ref = max(rated, key=lambda r: r["perf_factor"])
    return ref["candidate"], float(ref["perf_factor"])


# --------------------------------------------------------------------------
# Plots
# --------------------------------------------------------------------------


def build_plot(
    level: str,
    metric: str,
    candidates: list[dict],
    lower_is_better: set[str],
    perf_ref: tuple[str | None, float | None],
) -> Plot:
    if level == "prediction":
        ref_name, ref_value = perf_ref
        x_label = PREDICTION_PERF_LABEL + (f" to {ref_name}" if ref_name else "")
        y_label = f"CPU {metric}"
        x_higher = True
    else:
        x_label = VALIDATION_PERF_LABEL
        y_label = f"board {metric}"
        x_higher = False
    plot = Plot(
        level=level,
        metric=metric,
        x_label=x_label,
        y_label=y_label,
        x_higher_is_better=x_higher,
        y_higher_is_better=metric not in lower_is_better,
    )

    for rec in candidates:
        if level == "prediction":
            y = cpu_accuracy(rec).get(metric)
            perf = finite(rec.get("perf_factor"))
            x = perf / ref_value if perf is not None and ref_value else None
            missing_x = mpm.post_compile_perf(rec)[1] or "no perf_factor"
        else:
            y = board_accuracy(rec).get(metric)
            x, missing_x = board_latency(rec)
        if y is None:
            plot.skipped.append(
                {"candidate": rec["candidate"], "reason": f"no {y_label} recorded"}
            )
            continue
        if x is None:
            plot.skipped.append({"candidate": rec["candidate"], "reason": missing_x})
            continue
        plot.points.append(
            Point(
                candidate=rec["candidate"],
                variant=rec["variant"],
                x=x,
                y=y,
                selected=bool(rec.get("selected")),
                is_best=bool(rec.get("is_best")),
            )
        )

    flags = pareto_front(
        [(p.x, p.y) for p in plot.points],
        plot.x_higher_is_better,
        plot.y_higher_is_better,
    )
    for p, on in zip(plot.points, flags):
        p.on_frontier = on
    return plot


def build_plots(
    candidates: list[dict],
    levels: list[str],
    metrics: list[str],
    lower_is_better: set[str],
    perf_ref: tuple[str | None, float | None],
) -> list[Plot]:
    selected = sorted(
        {r["selected_metric"] for r in candidates if r.get("selected_metric")}
    )
    plots = []
    for level in levels:
        found: set[str] = set()
        for rec in candidates:
            found |= set(
                cpu_accuracy(rec) if level == "prediction" else board_accuracy(rec)
            )
        wanted = metrics or order_metrics(found, selected)
        for metric in wanted:
            plots.append(
                build_plot(level, metric, candidates, lower_is_better, perf_ref)
            )
    return plots


def prediction_agreement(candidates: list[dict]) -> dict[str, Any] | None:
    """How well perf_factor ranks the candidates the way the board does."""
    pairs = [
        (float(r["perf_factor"]), lat, r["candidate"])
        for r in candidates
        if finite(r.get("perf_factor")) and (lat := board_latency(r)[0]) is not None
    ]
    if not pairs:
        return None
    # Faster is better, so rank perf_factor against negated latency.
    rho = spearman([p for p, _, _ in pairs], [-lat for _, lat, _ in pairs])
    return {
        "num_candidates": len(pairs),
        "candidates": [c for _, _, c in pairs],
        "spearman_perf_factor_vs_board_speed": rho,
        "note": (
            "needs at least 3 candidates with both a perf_factor and a board "
            "latency, and some spread in each"
            if rho is None
            else "+1: perf_factor ranks the candidates as the board does; "
            "0: no relation; -1: reversed"
        ),
    }


def _safe(name: str) -> str:
    """A filename part for `name`, distinct for distinct names.

    Names that are already lowercase and filename-safe are kept as they are.
    Any other name is sanitized and suffixed with `~<hash>`; `~` never survives
    sanitization, so the two forms cannot meet, and the hash keeps `error/a`
    apart from `error:a` (and `MAP` from `map` on case-insensitive filesystems).
    """
    safe = re.sub(r"[^a-z0-9_.-]+", "_", name)
    if safe == name:
        return name
    return f"{safe}~{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def render(plot: Plot, out_dir: Path, formats: tuple[str, ...]) -> None:
    """Draw one plot into `<level>_<metric>.<fmt>` for each format."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 5.5))
    others = [p for p in plot.points if not p.on_frontier]
    ax.scatter(
        [p.x for p in others],
        [p.y for p in others],
        c="0.6",
        edgecolors=["tab:blue" if p.selected else "0.4" for p in others],
        linewidths=[1.5 if p.selected else 0.5 for p in others],
        s=40,
        label="dominated",
        zorder=2,
    )
    front = plot.frontier
    ax.plot(
        [p.x for p in front],
        [p.y for p in front],
        "o--",
        color="tab:red",
        markersize=7,
        label="Pareto frontier",
        zorder=3,
    )
    best = [p for p in plot.points if p.is_best]
    if best:
        ax.scatter(
            [p.x for p in best],
            [p.y for p in best],
            marker="*",
            s=260,
            facecolors="none",
            edgecolors="goldenrod",
            linewidths=1.5,
            label="best quant_score",
            zorder=4,
        )
    labelled = plot.points if len(plot.points) <= MAX_LABELLED_POINTS else front
    for p in labelled:
        ax.annotate(
            p.candidate,
            (p.x, p.y),
            textcoords="offset points",
            xytext=(5, 4),
            fontsize=7,
        )

    better_x = (
        "higher is better"
        if plot.x_higher_is_better
        else "lower is better, axis reversed"
    )
    better_y = (
        "higher is better"
        if plot.y_higher_is_better
        else "lower is better, axis reversed"
    )
    ax.set_xlabel(f"{plot.x_label} ({better_x})")
    ax.set_ylabel(f"{plot.y_label} ({better_y})")
    # Orient both axes so the frontier always bulges to the upper right.
    if not plot.x_higher_is_better:
        ax.invert_xaxis()
    if not plot.y_higher_is_better:
        ax.invert_yaxis()
    ax.set_title(
        f"{plot.level.capitalize()}: {plot.y_label} vs {plot.x_label}", fontsize=10
    )
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8, loc="best")
    fig.tight_layout()

    stem = f"{plot.level}_{_safe(plot.metric)}"
    for fmt in formats:
        path = out_dir / f"{stem}.{fmt}"
        fig.savefig(path, dpi=150)
        plot.files[fmt] = path.name
    plt.close(fig)


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------


def _fmt(v: float) -> str:
    return f"{v:.4g}"


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|")


def markdown_report(doc: dict, plots: list[Plot]) -> str:
    lines = [
        "# Accuracy-performance Pareto analysis",
        "",
        f"- workdir: `{doc['workdir']}`",
        f"- performance objective (prediction): `{mpm.PERF_FACTOR_FORMULA}`, "
        f"normalized to `{doc['perf_reference']['candidate']}`",
        f"- accuracy objective: `{mpm.ACCURACY_FACTOR_FORMULA}`",
        "",
    ]
    for plot in plots:
        lines += [f"## {plot.level}: {plot.y_label} vs {plot.x_label}", ""]
        if plot.files.get("png"):
            lines += [f"![{plot.level} {plot.metric}]({plot.files['png']})", ""]
        if plot.points:
            lines += [
                "| candidate | variant | accuracy | performance | frontier | selected | best |",
                "|---|---|---|---|---|---|---|",
            ]
            for p in sorted(
                plot.points, key=lambda p: (not p.on_frontier, p.candidate)
            ):
                lines.append(
                    f"| {_md_cell(p.candidate)} | {_md_cell(p.variant)} | {_fmt(p.y)} "
                    f"| {_fmt(p.x)} | {'yes' if p.on_frontier else ''} "
                    f"| {'yes' if p.selected else ''} | {'yes' if p.is_best else ''} |"
                )
        else:
            lines.append("No candidate has both axes recorded.")
        if plot.skipped:
            lines += ["", "Not plotted:"]
            lines += [
                f"- {_md_cell(s['candidate'])}: {_md_cell(s['reason'])}"
                for s in plot.skipped
            ]
        lines.append("")
    agreement = doc.get("prediction_agreement")
    if agreement:
        rho = agreement["spearman_perf_factor_vs_board_speed"]
        lines += [
            "## Prediction vs validation",
            "",
            f"Spearman rank correlation of perf_factor against board speed over "
            f"{agreement['num_candidates']} candidate(s): "
            f"{'n/a' if rho is None else _fmt(rho)} -- {agreement['note']}",
            "",
        ]
    for note in doc.get("notes", []):
        lines.append(f"> {note}")
    return "\n".join(lines) + "\n"


def html_report(doc: dict, plots: list[Plot], out_dir: Path) -> str:
    e = html.escape
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>Accuracy-performance Pareto analysis</title><style>",
        "body{font-family:sans-serif;margin:2em;max-width:70em}",
        "table{border-collapse:collapse;margin:.5em 0 1.5em}",
        "td,th{border:1px solid #ccc;padding:.25em .6em;font-size:.9em}",
        "tr.front{background:#fde8e8}img{max-width:100%;border:1px solid #eee}",
        "</style></head><body>",
        "<h1>Accuracy-performance Pareto analysis</h1>",
        f"<p>workdir: <code>{e(doc['workdir'])}</code><br>",
        f"performance objective (prediction): <code>{e(mpm.PERF_FACTOR_FORMULA)}</code>, "
        f"normalized to <code>{e(str(doc['perf_reference']['candidate']))}</code><br>",
        f"accuracy objective: <code>{e(mpm.ACCURACY_FACTOR_FORMULA)}</code></p>",
    ]
    for plot in plots:
        parts.append(
            f"<h2>{e(plot.level)}: {e(plot.y_label)} vs {e(plot.x_label)}</h2>"
        )
        png = plot.files.get("png")
        if png:
            data = base64.b64encode((out_dir / png).read_bytes()).decode("ascii")
            parts.append(
                f"<img alt='{e(plot.level)} {e(plot.metric)}' src='data:image/png;base64,{data}'>"
            )
        if plot.points:
            parts.append(
                "<table><tr><th>candidate</th><th>variant</th><th>accuracy</th>"
                "<th>performance</th><th>frontier</th><th>selected</th><th>best</th></tr>"
            )
            for p in sorted(
                plot.points, key=lambda p: (not p.on_frontier, p.candidate)
            ):
                parts.append(
                    f"<tr class='{'front' if p.on_frontier else ''}'><td>{e(p.candidate)}</td>"
                    f"<td>{e(p.variant)}</td><td>{_fmt(p.y)}</td><td>{_fmt(p.x)}</td>"
                    f"<td>{'&#10003;' if p.on_frontier else ''}</td>"
                    f"<td>{'&#10003;' if p.selected else ''}</td>"
                    f"<td>{'&#9733;' if p.is_best else ''}</td></tr>"
                )
            parts.append("</table>")
        else:
            parts.append("<p>No candidate has both axes recorded.</p>")
        if plot.skipped:
            parts.append("<details><summary>Not plotted</summary><ul>")
            parts += [
                f"<li>{e(s['candidate'])}: {e(s['reason'])}</li>" for s in plot.skipped
            ]
            parts.append("</ul></details>")
    agreement = doc.get("prediction_agreement")
    if agreement:
        rho = agreement["spearman_perf_factor_vs_board_speed"]
        parts.append(
            "<h2>Prediction vs validation</h2><p>Spearman rank correlation of "
            f"perf_factor against board speed over {agreement['num_candidates']} "
            f"candidate(s): {'n/a' if rho is None else _fmt(rho)} &mdash; "
            f"{e(agreement['note'])}</p>"
        )
    for note in doc.get("notes", []):
        parts.append(f"<p><em>{e(note)}</em></p>")
    parts.append("</body></html>")
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def analyze(
    workdir: Path,
    out_dir: Path | None = None,
    level: str = "all",
    metrics: list[str] | None = None,
    lower_is_better: set[str] | None = None,
    perf_reference_name: str | None = None,
    selected_only: bool = False,
    formats: tuple[str, ...] = ("png", "svg"),
    draw: bool = True,
) -> dict[str, Any]:
    """Build every requested plot, write the reports, and return the JSON doc."""
    workdir = Path(workdir)
    out_dir = Path(out_dir) if out_dir else workdir / OUT_DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates = load_candidates(workdir)
    if selected_only:
        candidates = [r for r in candidates if r.get("selected")]
    perf_ref = perf_reference(candidates, perf_reference_name)

    notes: list[str] = []
    levels = list(LEVELS) if level == "all" else [level]
    if level == "all" and not any(
        board_accuracy(r) and board_latency(r)[0] is not None for r in candidates
    ):
        levels.remove("validation")
        notes.append(
            "Validation (level 2) skipped: no candidate has both a board accuracy "
            "and a board latency recorded."
        )
    plots = build_plots(
        candidates, levels, metrics or [], lower_is_better or set(), perf_ref
    )

    if draw:
        for plot in plots:
            if plot.points:
                render(plot, out_dir, formats)

    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "workdir": str(workdir),
        "objectives": {
            "accuracy_factor": mpm.ACCURACY_FACTOR_FORMULA,
            "perf_factor": mpm.PERF_FACTOR_FORMULA,
            "prediction": "CPU accuracy per metric vs perf_factor / perf_factor(reference)",
            "validation": "board accuracy per metric vs board latency in ms",
        },
        "perf_reference": {"candidate": perf_ref[0], "perf_factor": perf_ref[1]},
        "num_candidates": len(candidates),
        "plots": [p.to_json() for p in plots],
        "prediction_agreement": prediction_agreement(candidates),
        "notes": notes,
    }
    (out_dir / JSON_NAME).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    (out_dir / MD_NAME).write_text(markdown_report(doc, plots), encoding="utf-8")
    (out_dir / HTML_NAME).write_text(html_report(doc, plots, out_dir), encoding="utf-8")
    doc["output_dir"] = str(out_dir)
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--workdir", default=".", help="root holding the variant dirs")
    ap.add_argument("-o", "--output-dir", help=f"defaults to <workdir>/{OUT_DIRNAME}")
    ap.add_argument(
        "--level",
        choices=LEVEL_CHOICES,
        default="all",
        help="'all' (default) always plots the prediction and adds the "
        "validation when board results are recorded",
    )
    ap.add_argument(
        "--metric",
        action="append",
        default=[],
        help="accuracy metric to plot (repeatable). Default: every metric "
        "recorded, the run's selected metric first",
    )
    ap.add_argument(
        "--lower-is-better",
        action="append",
        default=[],
        metavar="METRIC",
        help="an accuracy metric where lower is better, e.g. an error or a drop",
    )
    ap.add_argument(
        "--perf-reference",
        help="candidate or variant whose perf_factor reads 1.0 on the prediction "
        "axis. Default: the highest perf_factor",
    )
    ap.add_argument(
        "--selected-only",
        action="store_true",
        help="plot only each variant's selected candidate, not the exploration",
    )
    ap.add_argument(
        "--format",
        action="append",
        choices=("png", "svg", "pdf"),
        help="image formats (repeatable). Default: png and svg",
    )
    ap.add_argument("--no-plots", action="store_true", help="write tables only")
    args = ap.parse_args(argv)
    logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)

    if not args.no_plots and importlib.util.find_spec("matplotlib") is None:
        logger.error(
            "matplotlib is required for the PNG/SVG plots: install it "
            "(pip install matplotlib) or pass --no-plots for the tables only"
        )
        return 1

    workdir = Path(args.workdir)
    try:
        doc = analyze(
            workdir,
            Path(args.output_dir) if args.output_dir else None,
            level=args.level,
            metrics=args.metric,
            lower_is_better=set(args.lower_is_better),
            perf_reference_name=args.perf_reference,
            selected_only=args.selected_only,
            formats=tuple(args.format or ("png", "svg")),
            draw=not args.no_plots,
        )
    except ValueError as e:
        logger.error(str(e))
        return 1
    out_dir = Path(doc["output_dir"])
    print((out_dir / MD_NAME).read_text(encoding="utf-8"))
    print(f"Wrote {out_dir / JSON_NAME}, {out_dir / HTML_NAME}, {out_dir / MD_NAME}")
    if not any(p["points"] for p in doc["plots"]):
        logger.error(f"no candidate under {workdir} has both axes of any plot recorded")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
