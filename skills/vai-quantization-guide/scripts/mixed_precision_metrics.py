#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""
Mixed-precision metrics and scoring.

Turns the artifacts a mixed-precision exploration leaves on disk -- a VAIML
`compile.log`, the `partition.json` of that compile, and the accuracy numbers
of the quantized model -- into two JSON files:

  <variant>/metrics.json              accuracy + compile statistics of one
                                      compiled model variant
  mixed_precision_variant_metrics.json
                                      every candidate of every variant,
                                      scored and ranked, for the regression
                                      database and for Pareto analysis

This script owns the whole metric definition: the dtype weighting, the
`quant_score` figure of merit and its two factors -- `accuracy_factor` (the
accuracy objective) and `perf_factor` (the post-compilation performance
objective) -- and the rules for which directory counts as a variant. Consumers
(the eval harness, the regression DB, accperf_pareto.py) read the JSON and do
not re-derive any of it.

Usage:
    # After compiling one variant, record its metrics:
    python mixed_precision_metrics.py variant --dir mha_mx9 \
        --accuracy mha_mx9/accuracy.json \
        --accuracy-metric map --cpu-accuracy-result mha_mx9/accuracy_cpu.json

    # After a board run of that variant, add what the board measured:
    python mixed_precision_metrics.py variant --dir mha_mx9 \
        --board-accuracy map=0.981 --board-latency-ms 16.79 \
        --board-latency-source "run.py median of 100 runs"

    # Once every variant is compiled, score them against each other:
    python mixed_precision_metrics.py aggregate --workdir .

    # Gate a candidate on offload: does it put more on the CPU than the
    # all-INT8 baseline? Exit 0 = no regression, 1 = regression, 2 = unknown.
    python mixed_precision_metrics.py compare --candidate cand_dir \
        --baseline vint8_dir

    # Gate a candidate on predicted NPU time: is it more than 10% slower than
    # the FP32 model force-converted to bf16, or a reference INT8 model?
    # Exit 0 = no regression, 1 = regression, 2 = unknown.
    python mixed_precision_metrics.py perf-guard --candidate mixed/final \
        --baseline fp32_forced_bf16 [--baseline reference_int8]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger("mixed_precision_metrics")

METRICS_FILENAME = "metrics.json"
AGGREGATE_FILENAME = "mixed_precision_variant_metrics.json"

METRICS_SCHEMA = "vaiml-mixed-precision-metrics/2"
AGGREGATE_SCHEMA = "vaiml-mixed-precision-variant-metrics/4"


# --------------------------------------------------------------------------
# Accuracy files
# --------------------------------------------------------------------------

# Accuracy files the mixed-precision workflow drops next to each compiled
# variant. `metrics.json` is what this script writes, but runs have also
# written `x86_outputs_metrics.json` and `eval_unified_metrics.json`, so match
# broadly and let the PSNR filter below reject anything that is not an
# accuracy file.
QUANT_METRICS_PATTERNS = ("*metrics.json",)

# The workflow has emitted these fields under more than one name across runs.
PSNR_KEYS = ("psnr_db", "psnr", "psnr_dB")
PASS_RATE_KEYS = ("pass_rate", "pass_rate_pct", "pass_rate_percent")

# Some runs nest the per-output table one level down instead of putting it at
# the top of the file.
PER_OUTPUT_CONTAINER_KEYS = ("metrics", "outputs", "per_output")


def entry_number(entry: dict, keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = entry.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    return None


def entry_psnr(entry: dict) -> float | None:
    """PSNR of one output tensor's metrics entry, whichever key it used."""
    return entry_number(entry, PSNR_KEYS)


def per_output_table(data: dict) -> dict[str, dict]:
    """The `{<output tensor>: {psnr, pass rate, ...}}` table of a metrics file,
    whether it sits at the top level or under a container key."""
    for source in (data, *(data.get(k) for k in PER_OUTPUT_CONTAINER_KEYS)):
        if not isinstance(source, dict):
            continue
        table = {
            k: v
            for k, v in source.items()
            if isinstance(v, dict) and entry_psnr(v) is not None
        }
        if table:
            return table
    return {}


def worst_output_values(table: dict[str, dict]) -> dict[str, float]:
    """`psnr` and `pass_rate` of a per-output table, governed by the worst output."""
    out: dict[str, float] = {}
    psnrs = [p for v in table.values() if (p := entry_psnr(v)) is not None]
    if psnrs:
        out["psnr"] = min(psnrs)
    rates = [
        r for v in table.values() if (r := entry_number(v, PASS_RATE_KEYS)) is not None
    ]
    if rates:
        out["pass_rate"] = min(rates)
    return out


def parse_named_values(items: list[str]) -> dict[str, float]:
    """`["map=0.98", "top1=76.2"]` -> `{"map": 0.98, "top1": 76.2}`."""
    out: dict[str, float] = {}
    for item in items:
        name, sep, value = item.partition("=")
        try:
            if not sep or not name.strip():
                raise ValueError
            out[name.strip()] = float(value)
        except ValueError:
            raise ValueError(
                f"expected NAME=VALUE with a numeric VALUE, got {item!r}"
            ) from None
    return out


def positive_ms(value: Any) -> float:
    """A latency in ms: finite and > 0, else ValueError (argparse-friendly)."""
    try:
        ms = float(value)
    except (TypeError, ValueError):
        ms = math.nan
    if not math.isfinite(ms) or ms <= 0:
        raise ValueError(
            f"board latency must be a finite number of ms > 0, got {value!r}"
        )
    return ms


# --------------------------------------------------------------------------
# Compile log
# --------------------------------------------------------------------------

# "Partition completed with 3 partitions". Logged once by the capability probe
# and once by the real compile, so only the last match counts.
_PARTITION_RE = re.compile(r"Partition completed with (\d+) partition")

_AIE_STATS_HEADER = "Operation statistics for AIE partitions:"
_AIE_ICC_HEADER = "Incore Chain statistics for AIE partitions:"
# "  kernel:QuantizeLinear3D (bf16) -> (i8)   , 2" -- greedy up to the last comma.
_OP_LINE_RE = re.compile(
    r"^\s+(kernel|templatedGraph|pseudo-op):([A-Za-z0-9_]+)\s*(.*),\s*(\d+)\s*$"
)
# "  InCoreChain{Kernel:Gemm, Kernel:AddBf163D}    , 1"
_ICC_LINE_RE = re.compile(r"^\s+InCoreChain\{(.*)\}\s*,\s*(\d+)\s*$")
_ICC_KERNEL_RE = re.compile(r"Kernel:([A-Za-z0-9_]+)")

# Cost of one element of each type, in bytes: a wider type means fewer vector
# lanes, so the same op count is more work. Applied to the dtypes in a kernel's
# signature; the widest one wins.
DTYPE_MULTIPLIERS = {
    "f32": 4.0,
    "bf16": 2.0,
    "f16": 2.0,
    "fp16": 2.0,
    "i16": 2.0,
    "ui16": 2.0,
    "i8": 1.0,
    "ui8": 1.0,
}

# Block-float formats are named in the kernel, not in its signature (the MX9
# MHA reports `(i8, f32, f32, ...)`). Same bytes-per-element scale as above:
# 6 bits = 0.75 bytes, 9 bits = 1.125 bytes.
MX_MULTIPLIERS = (("mx9", 1.125), ("mx6", 0.75))

DEFAULT_DTYPE_MULTIPLIER = 1.0

# ONNX node types that only move a tensor between precisions. They are the
# bookkeeping of a quantization scheme, not the compute it is applied to, so
# they are excluded from the "work the model actually asks for" count.
QUANT_NODE_TYPES = {
    "quantizelinear",
    "dequantizelinear",
    "extendedquantizelinear",
    "extendeddequantizelinear",
    "bfpquantizedequantize",
}

# Keys parse_compile_log() and parse_partition_ops() produce, i.e. everything
# that describes the compile rather than the accuracy of a variant.
COMPILE_STAT_KEYS = (
    "num_npu_partitions",
    "num_mha_tgs",
    "num_q_kernels",
    "num_dq_kernels",
    "num_tgs",
    "num_iccs",
    "num_pseudo_ops",
    "num_onnx_nodes",
    "num_quant_nodes",
    "num_compute_onnx_nodes",
    "num_weighted_tgs",
    "num_weighted_iccs",
    "num_weighted_pseudo_ops",
    "num_islands_total",
    "num_island_transitions",
    "num_islands",
)


def dtype_multiplier(name: str, signature: str) -> float:
    """Width cost of one `kernel:`/`templatedGraph:` entry.

    Only the **input** operands count -- the part of `(bf16) -> (f32)` before
    the arrow -- since those are what the kernel reads per lane.

    An MX marker in the name wins outright: the MX9 MHA's signature mentions
    f32 but the datapath is 9-bit block float, so reading the operands would
    charge it 4x instead of 8/9.
    """
    lowered = name.lower()
    for marker, mult in MX_MULTIPLIERS:
        if marker in lowered:
            return mult
    operands = signature.split("->", 1)[0]
    mult = DEFAULT_DTYPE_MULTIPLIER
    for token in re.findall(r"[A-Za-z][A-Za-z0-9]*", operands):
        mult = max(mult, DTYPE_MULTIPLIERS.get(token.lower(), 0.0))
    return mult


def _parse_fenced_block(
    lines: list[str], header_idx: int, line_re: re.Pattern
) -> Iterator[re.Match]:
    """Yield regex matches for the entries of one dashed-rule-fenced block.

        INFO: [...] Operation statistics for AIE partitions:
         Operations encountered:
        -----------------------
          kernel:AddBf163D (bf16, bf16) -> (bf16)  , 3
        -----------------------

    Stopping at the closing rule matters: the Incore Chain block is immediately
    followed by an L2 Chain block with the same entry shape.
    """
    inside = False
    for line in lines[header_idx + 1 :]:
        stripped = line.strip()
        if stripped and set(stripped) == {"-"}:
            if inside:
                return
            inside = True
            continue
        if not inside:
            continue
        m = line_re.match(line)
        if m:
            yield m


def parse_aie_op_stats(
    lines: list[str], header_idx: int
) -> list[tuple[str, str, int, float]]:
    """Read one AIE-partition block as (kind, name, count, multiplier) rows.

    One row per logged signature, not per name: `CastFloatToFloat3D` appears as
    both `(bf16) -> (f32)` and `(f32) -> (bf16)` and must keep its own
    multiplier on each, since collapsing them would mis-charge one of the two.
    """
    rows: list[tuple[str, str, int, float]] = []
    for m in _parse_fenced_block(lines, header_idx, _OP_LINE_RE):
        kind, name, signature, count = m.group(1), m.group(2), m.group(3), m.group(4)
        rows.append((kind, name, int(count), dtype_multiplier(name, signature)))
    return rows


def mean_kernel_multipliers(
    rows: list[tuple[str, str, int, float]]
) -> dict[str, float]:
    """Per-kernel-name multiplier for the InCoreChain lookup.

    A chain names its kernels but not their signatures, so a name logged under
    several signatures is represented by its count-weighted mean. That keeps
    the totals honest: `CastFloatToFloat3D` logged once at 2 and once at 4
    averages 3, so its two chains contribute the same 6 as the two kernels do.
    """
    totals: dict[str, list[float]] = {}
    for kind, name, count, mult in rows:
        if kind != "kernel":
            continue
        acc = totals.setdefault(name, [0.0, 0.0])
        acc[0] += count
        acc[1] += count * mult
    return {
        name: weighted / count for name, (count, weighted) in totals.items() if count
    }


def select_aie_stats_block(lines: list[str], headers: list[int]) -> int:
    """Pick the AIE-stats header belonging to the variant's real compile.

    A compile.log can hold several compiles: the capability probe always logs
    its own copy, and reusing one log file for a follow-up probe appends more.
    The real compile is the one that placed the most operations, so take the
    largest block and break ties on the later one.
    """
    best_idx, best_total = headers[-1], -1
    for idx in headers:
        total = sum(
            int(m.group(4)) for m in _parse_fenced_block(lines, idx, _OP_LINE_RE)
        )
        if total >= best_total:
            best_total, best_idx = total, idx
    return best_idx


def parse_compile_log(path: Path) -> dict:
    """Pull the mixed-precision-relevant numbers out of one VAIML compile log.

    All the counts describe *one* compile: the AIE-stats block chosen by
    select_aie_stats_block, the InCoreChain block and partition line that
    follow it. Reading each independently would mix compiles whenever a log
    holds more than one.
    """
    lines = path.read_text(errors="replace").splitlines()

    out: dict = {}
    partitions = [
        (i, int(m.group(1)))
        for i, line in enumerate(lines)
        if (m := _PARTITION_RE.search(line))
    ]

    headers = [i for i, line in enumerate(lines) if _AIE_STATS_HEADER in line]
    if not headers:
        if partitions:
            out["num_npu_partitions"] = partitions[-1][1]
        return out

    stats_idx = select_aie_stats_block(lines, headers)

    after = [n for i, n in partitions if i > stats_idx]
    if after:
        out["num_npu_partitions"] = after[0]
    elif partitions:
        out["num_npu_partitions"] = partitions[-1][1]

    rows = parse_aie_op_stats(lines, stats_idx)
    multipliers = mean_kernel_multipliers(rows)

    def total(kind: str, pred) -> int:
        return sum(n for k, name, n, _ in rows if k == kind and pred(name))

    # Note `DequantizeLinear` ends with `QuantizeLinear`, so both tests are
    # anchored at the start of the kernel name rather than using `in`.
    out["num_mha_tgs"] = total(
        "templatedGraph", lambda n: "MHA" in n and n.endswith("Adf")
    )
    out["num_q_kernels"] = total("kernel", lambda n: n.startswith("Quantize"))
    out["num_dq_kernels"] = total("kernel", lambda n: n.startswith("Dequantize"))
    out["num_tgs"] = total("templatedGraph", lambda n: True)
    # Pseudo-ops are DMA configuration: a data transfer, so its cost scales
    # with element width like any other entry, but it gets no TG factor.
    out["num_pseudo_ops"] = total("pseudo-op", lambda n: True)
    out["num_weighted_pseudo_ops"] = sum(
        n * mult for k, _, n, mult in rows if k == "pseudo-op"
    )
    # Exact: each templated graph is charged at its own signature's multiplier.
    out["num_weighted_tgs"] = sum(
        n * mult for k, _, n, mult in rows if k == "templatedGraph"
    )

    # The InCoreChain block of the same compile is the first one after it.
    icc_headers = [
        i for i, line in enumerate(lines) if _AIE_ICC_HEADER in line and i > stats_idx
    ]
    if icc_headers:
        num_iccs = 0
        weighted = 0.0
        for m in _parse_fenced_block(lines, icc_headers[0], _ICC_LINE_RE):
            count = int(m.group(2))
            kernels = _ICC_KERNEL_RE.findall(m.group(1))
            # A chain is charged at its widest member: the whole chain runs at
            # that lane count. Each member's width is its count-weighted mean
            # across signatures, since the chain does not say which it used.
            mult = max(
                (multipliers.get(k, DEFAULT_DTYPE_MULTIPLIER) for k in kernels),
                default=DEFAULT_DTYPE_MULTIPLIER,
            )
            num_iccs += count
            weighted += count * mult
        out["num_iccs"] = num_iccs
        out["num_weighted_iccs"] = weighted
    return out


# --------------------------------------------------------------------------
# Offload: what the partitioner left on the CPU
# --------------------------------------------------------------------------

_BREAKPOINT_HEADER = "First operation(s) encountered at each partition breakpoint"
_CPU_STATS_HEADER = "Operation statistics for CPU:"
# "  Partition 0 breaks at: CpuBecause("/model.1/conv/Conv")" -- the last
# partition has no break, so the operation list may be empty.
_PARTITION_BREAK_RE = re.compile(r"^\s*Partition\s+(\d+)\s+breaks at:\s*(.*)$")
_CPU_BECAUSE_NODE_RE = re.compile(r'CpuBecause\("([^"]+)"\)')
# "  CpuBecause: <reason, which may contain commas> , 2" -- up to the last comma.
_CPU_BECAUSE_REASON_RE = re.compile(r"^\s*CpuBecause:\s*(.*?)\s*,\s*(\d+)\s*$")


def _collect_offload(
    break_lines: Iterator[re.Match], reason_lines: Iterator[re.Match]
) -> dict:
    partitions: set[int] = set()
    breaks: list[str] = []
    for m in break_lines:
        partitions.add(int(m.group(1)))
        for node in _CPU_BECAUSE_NODE_RE.findall(m.group(2)):
            if node not in breaks:
                breaks.append(node)
    reasons: dict[str, int] = {}
    for m in reason_lines:
        # Max, not sum: a reason must not be counted twice if it is repeated.
        reasons[m.group(1)] = max(reasons.get(m.group(1), 0), int(m.group(2)))
    return {
        "num_partition_breakpoints": len(partitions),
        "partition_breaks": breaks,
        "cpu_because": reasons,
        "num_cpu_because": sum(reasons.values()),
    }


def parse_offload(path: Path) -> dict:
    """What one VAIML compile left on the CPU, and where it cut the graph.

    Read from the partition-breakpoint block and the CPU statistics block
    that follows it:

        First operation(s) encountered at each partition breakpoint: ...
         -----------------------
          Partition 0 breaks at: CpuBecause("/model.1/conv/Conv")
          Partition 1 breaks at:
        -----------------------
        Operation statistics for CPU:
        -----------------------
          CpuBecause: YAML constraints failed [MLLIB]: ... , 2
        -----------------------

    The CpuBecause reasons are also printed in the whole-model statistics, so
    only the CPU block is counted. When a log holds several compiles, the
    breakpoint block belonging to the compile chosen by
    select_aie_stats_block is used. A log without the block (older compiler
    output) falls back to a scan of every line, taking the max per reason.
    """
    lines = Path(path).read_text(errors="replace").splitlines()
    headers = [i for i, line in enumerate(lines) if _BREAKPOINT_HEADER in line]
    if not headers:
        return _collect_offload(
            (m for line in lines if (m := _PARTITION_BREAK_RE.match(line))),
            (m for line in lines if (m := _CPU_BECAUSE_REASON_RE.match(line))),
        )

    idx = headers[-1]
    stats = [i for i, line in enumerate(lines) if _AIE_STATS_HEADER in line]
    if stats:
        chosen = select_aie_stats_block(lines, stats)
        before = [h for h in headers if h < chosen]
        if before:
            idx = before[-1]
    later = [h for h in headers if h > idx]
    end = later[0] if later else len(lines)
    cpu = [i for i in range(idx + 1, end) if _CPU_STATS_HEADER in lines[i]]
    reason_lines: Iterator[re.Match] = (
        _parse_fenced_block(lines, cpu[0], _CPU_BECAUSE_REASON_RE) if cpu else iter(())
    )
    return _collect_offload(
        _parse_fenced_block(lines, idx, _PARTITION_BREAK_RE), reason_lines
    )


def _resolve_compile_source(path: Path) -> tuple[Path | None, dict | None, Path]:
    """Where the figures of one compile live, as (compile log, metrics.json doc, source).

    `path` may be a variant directory, a metrics.json written by `variant`, or
    a compile log. In a directory the compile.log wins over metrics.json, since
    it is the primary artifact and an older metrics.json may predate figures a
    caller needs. `source` is the file the doc came from, or `path` itself.
    Shared by every summary so they resolve a path the same way.
    """
    path = Path(path)
    log: Path | None = None
    doc: dict | None = None
    if path.is_dir():
        if (path / "compile.log").is_file():
            log = path / "compile.log"
        elif (path / METRICS_FILENAME).is_file():
            path = path / METRICS_FILENAME
            doc = _load_json(path)
    elif path.suffix == ".json" and path.is_file():
        doc = _load_json(path)
    elif path.is_file():
        log = path
    return log, doc, path


def _compile_block(doc: dict) -> dict:
    """The `compile` block of a metrics.json, or {}."""
    block = doc.get("compile")
    return block if isinstance(block, dict) else {}


def _recorded_compile_log(block: dict, source: Path) -> Path | None:
    """The compile log a metrics.json recorded, if it still exists.

    Tried as recorded and next to the metrics.json, so a moved variant
    directory still finds its log.
    """
    recorded = block.get("compile_log")
    if not recorded:
        return None
    for candidate in (Path(recorded), source.parent / Path(recorded).name):
        if candidate.is_file():
            return candidate
    return None


def offload_summary(path: Path) -> dict:
    """The offload figures of one compile, from wherever they can be found.

    `path` is resolved by :func:`_resolve_compile_source`. An older metrics.json
    without the offload figures falls back to the compile log it recorded.
    """
    log, doc, path = _resolve_compile_source(path)

    if doc is not None:
        block = _compile_block(doc)
        if isinstance(block.get("offload"), dict):
            return {
                "source": str(path),
                "num_npu_partitions": block.get("num_npu_partitions"),
                **block["offload"],
            }
        log = _recorded_compile_log(block, path)

    if log is None:
        return {
            "source": str(path),
            "error": "no compile.log, and no metrics.json with compile statistics",
        }
    out: dict = {
        "source": str(log),
        "num_npu_partitions": parse_compile_log(log).get("num_npu_partitions"),
    }
    out.update(parse_offload(log))
    return out


def _offload_unusable(summary: dict) -> str | None:
    if summary.get("error"):
        return summary["error"]
    if summary.get("num_npu_partitions") is None and not summary.get(
        "num_partition_breakpoints"
    ):
        return "the compile log has no partition statistics"
    return None


def _partition_count(summary: dict) -> int:
    n = summary.get("num_npu_partitions")
    return n if n is not None else summary.get("num_partition_breakpoints", 0)


def compare_offload(candidate: dict, baseline: dict) -> dict:
    """Does `candidate` offload worse than `baseline`?

    A regression is any of: more NPU partitions, a partition break at a node
    the baseline does not break at, more CpuBecause nodes, or a compile that
    produced no NPU partition at all (`Partition completed with 0 partition`,
    e.g. a failsafe error). The verdict is "unknown" when either side has no
    usable compile, since a missing check must not read as a pass.
    """
    doc: dict = {"candidate": candidate, "baseline": baseline}
    for role, s in (("candidate", candidate), ("baseline", baseline)):
        why = _offload_unusable(s)
        if why:
            return {
                **doc,
                "verdict": "unknown",
                "regression": None,
                "reasons": [f"{role}: {why}"],
            }
    if baseline.get("num_npu_partitions") == 0:
        return {
            **doc,
            "verdict": "unknown",
            "regression": None,
            "reasons": [
                "baseline: the compile produced no NPU partition, "
                "so it is not a valid reference"
            ],
        }

    reasons: list[str] = []
    if candidate.get("num_npu_partitions") == 0:
        reasons.append("candidate: the compile produced no NPU partition")
    cp, bp = _partition_count(candidate), _partition_count(baseline)
    if cp > bp:
        reasons.append(f"NPU partitions: {cp} > baseline {bp}")
    base_breaks = set(baseline.get("partition_breaks", []))
    new_breaks = [
        n for n in candidate.get("partition_breaks", []) if n not in base_breaks
    ]
    if new_breaks:
        reasons.append(f"new partition breaks: {', '.join(new_breaks)}")
    cc = candidate.get("num_cpu_because", 0)
    bc = baseline.get("num_cpu_because", 0)
    if cc > bc:
        reasons.append(f"CpuBecause nodes: {cc} > baseline {bc}")

    return {
        **doc,
        "verdict": "regression" if reasons else "pass",
        "regression": bool(reasons),
        "new_partition_breaks": new_breaks,
        "reasons": reasons,
    }


# --------------------------------------------------------------------------
# Performance guard: is a candidate predicted to be slower than a baseline?
# --------------------------------------------------------------------------

# Largest predicted NPU slowdown against the fastest baseline that a delivered
# model may carry. Above it the board latency regression is likely to exceed
# the same margin (example: +20.9% / +26.6% / +66.8% predicted for board
# NPU-time regressions of +19.5% / +32.6% / +39.1%).
DEFAULT_MAX_PERF_REGRESSION = 0.10


def _npu_locality(rec: dict) -> float | None:
    """The weighted locality count shared by `npu_cost` and `perf_factor`.

        num_weighted_iccs + tg_icc_weight * num_weighted_tgs
        + num_weighted_pseudo_ops

    None when the compile log has no AIE statistics, or the count is not
    positive. The single definition keeps perf-guard (`npu_cost`) and the
    `perf_factor` ranking of `score_candidates` in agreement.
    """
    w_iccs = rec.get("num_weighted_iccs")
    w_tgs = rec.get("num_weighted_tgs")
    if w_iccs is None or w_tgs is None:
        return None
    locality = w_iccs + TG_ICC_WEIGHT * w_tgs + rec.get("num_weighted_pseudo_ops", 0.0)
    return locality if locality > 0 else None


def npu_cost(stats: dict) -> float | None:
    """What the compiler generated to run the model: the `perf_factor` denominator.

        npu_cost = num_npu_partitions * (num_weighted_iccs
                   + tg_icc_weight * num_weighted_tgs + num_weighted_pseudo_ops)

    Two compiles of the same source model are compared on this rather than on
    `perf_factor`, whose `num_compute_onnx_nodes` numerator differs between an
    FP32 graph and its quantized versions (Quark fuses MatMul+Add into Gemm)
    although the work is the same. Needs only the compile log.
    """
    partitions = stats.get("num_npu_partitions")
    locality = _npu_locality(stats)
    if not partitions or locality is None:
        return None
    return partitions * locality


def perf_summary(path: Path) -> dict:
    """The performance figures of one compile, from wherever they can be found.

    `path` is resolved by :func:`_resolve_compile_source`, as in
    offload_summary. A metrics.json that predates the AIE statistics falls back
    to the compile log it recorded. When `npu_cost` cannot be computed the
    summary carries an `error` saying why.

    Only `npu_cost` decides a perf-guard verdict. `perf_factor` also needs the
    compile's partition.json, which is looked up only inside a variant
    directory: a bare log -- e.g. a reference compiled elsewhere -- may sit
    next to unrelated compiles, and searching around it could attach another
    compile's partition.json.
    """
    variant_dir = Path(path) if Path(path).is_dir() else None
    log, doc, source = _resolve_compile_source(path)
    stats: dict = {}
    why: str | None = None
    if doc is not None:
        block = _compile_block(doc)
        if npu_cost(block) is not None:
            stats = block
        else:
            recorded = _recorded_compile_log(block, source)
            if recorded is not None:
                log = recorded
            elif block:
                stats = block
                why = (
                    "metrics.json has no AIE statistics (it predates them) and "
                    "its recorded compile_log was not found"
                )
    if log is not None:
        stats = parse_compile_log(log)
        if variant_dir is not None:
            found_part, _ = find_compile_artifacts(variant_dir)
            if found_part is not None:
                stats.update(parse_partition_ops(found_part))
        stats["performance"] = post_compile_perf(stats)[0] or {}
        why = "the compile log has no AIE operation or InCoreChain statistics"
    if not stats:
        return {
            "source": str(source),
            "error": "no compile.log, and no metrics.json with compile statistics",
        }
    cost = npu_cost(stats)
    summary = {
        "source": str(log or source),
        "num_npu_partitions": stats.get("num_npu_partitions"),
        "num_q_kernels": stats.get("num_q_kernels"),
        "num_dq_kernels": stats.get("num_dq_kernels"),
        "perf_factor": (stats.get("performance") or {}).get("perf_factor"),
        "npu_cost": cost,
    }
    if cost is None:
        summary["error"] = why or "no NPU partitions or AIE statistics"
    return summary


def compare_perf(
    candidate: dict,
    baselines: list[dict],
    max_regression: float = DEFAULT_MAX_PERF_REGRESSION,
) -> dict:
    """Is `candidate` predicted to run more than `max_regression` slower than
    the fastest of `baselines`?

    The prediction is `npu_cost(candidate) / npu_cost(baseline) - 1`. The
    verdict is "unknown" when the candidate or every baseline lacks a usable
    compile, since a missing check must not read as a pass.
    """
    doc: dict = {
        "candidate": candidate,
        "baselines": baselines,
        "max_regression": max_regression,
    }
    if candidate.get("npu_cost") is None:
        why = candidate.get("error") or "the compile log has no AIE statistics"
        return {
            **doc,
            "verdict": "unknown",
            "regression": None,
            "reasons": [f"candidate: {why}"],
        }
    usable = [b for b in baselines if b.get("npu_cost") is not None]
    if not usable:
        return {
            **doc,
            "verdict": "unknown",
            "regression": None,
            "reasons": ["no baseline has a usable compile"],
        }
    fastest = min(usable, key=lambda b: b["npu_cost"])
    predicted = candidate["npu_cost"] / fastest["npu_cost"] - 1.0
    regression = predicted > max_regression
    reasons = (
        [
            f"predicted {predicted:+.1%} slower than {fastest['source']}, "
            f"above the {max_regression:.0%} limit"
        ]
        if regression
        else []
    )
    return {
        **doc,
        "fastest_baseline": fastest["source"],
        "predicted_regression": predicted,
        "verdict": "regression" if regression else "pass",
        "regression": regression,
        "reasons": reasons,
    }


def parse_partition_ops(path: Path) -> dict:
    """Count the ONNX nodes the partitioner saw, from a compile's partition.json.

    `operator_type` is the ONNX op type, so the quantization nodes can be
    separated from the compute the model actually asks for.
    """
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        logger.warning(f"unreadable partition.json {path}: {e}")
        return {}
    ops = ((data or {}).get("flexml_graph_metadata") or {}).get("operators") or []
    # Strip any domain prefix, e.g. com.amd.quark.BFPQuantizeDequantize.
    quant = sum(
        1
        for o in ops
        if str(o.get("operator_type", "")).rsplit(".", 1)[-1].lower()
        in QUANT_NODE_TYPES
    )
    return {
        "num_onnx_nodes": len(ops),
        "num_quant_nodes": quant,
        "num_compute_onnx_nodes": len(ops) - quant,
    }


def compile_search_roots(directory: Path) -> list[Path]:
    """`directory`, then the variant dir it nominates itself for.

    A `final/` is a nomination rather than a compile of its own: the agent
    copies the chosen model and its compile.log into it and routinely leaves
    the compile cache behind in the variant dir. The walk stops at the variant
    so a sibling variant's cache is never picked up.
    """
    roots = [directory]
    if directory.name.lower() == FINAL_VARIANT_DIR and directory.parent != directory:
        roots.append(directory.parent)
    return roots


def find_compile_artifacts(directory: Path) -> tuple[Path | None, list[Path]]:
    """The partition.json and the stitched MLIRs of one compile.

    The two are looked up independently: a `final/` that holds a partition.json
    but no cache must still reach the MLIRs its variant dir kept.

    The MLIRs then anchor the choice of partition.json, because a variant dir
    can hold several -- an exploration probe's as well as the real compile's --
    and the one beside the partitions that were actually built is the compile's
    own. Taking the shallowest match instead would pick the probe.
    """
    roots = compile_search_roots(directory)

    mlirs: list[Path] = []
    for root in roots:
        mlirs = find_stitched_mlirs(root)
        if mlirs:
            break

    if mlirs:
        # <cache>/partition.json sits beside <cache>/vaiml_par_<n>/.
        beside = mlirs[0].parent.parent / "partition.json"
        if beside.is_file():
            return beside, mlirs

    for root in roots:
        direct = root / "partition.json"
        if direct.is_file():
            return direct, mlirs
        found = sorted(root.rglob("partition.json"), key=lambda p: len(p.parts))
        if found:
            return found[0], mlirs
    return None, mlirs


def find_partition_json(directory: Path) -> Path | None:
    """The partition.json belonging to a compile, which may sit in its cache."""
    return find_compile_artifacts(directory)[0]


def find_compile_log(start: Path, workdir: Path) -> Path | None:
    """Walk up from `start` to `workdir` looking for a compile.log.

    Lets a nested evaluation dir (e.g. mixed/iter0_bf16cast/) inherit the
    compile of the variant it belongs to.
    """
    d = start
    while True:
        candidate = d / "compile.log"
        if candidate.is_file():
            return candidate
        if d == workdir or workdir not in d.parents:
            return None
        d = d.parent


def compile_stats(
    compile_log: Path,
    partition_json: Path | None = None,
    stitched_mlir: Path | None = None,
) -> dict:
    """Every compile statistic of one compile, with its provenance."""
    out: dict = {
        "compile_log": str(compile_log),
        "compile_log_sha256": file_sha256(compile_log),
    }
    out.update(parse_compile_log(compile_log))
    out["offload"] = parse_offload(compile_log)
    found_part, mlirs = find_compile_artifacts(compile_log.parent)
    part = partition_json or found_part
    if part is not None:
        out["partition_json"] = str(part)
        out.update(parse_partition_ops(part))
    islands = island_report(compile_log.parent, stitched_mlir, mlirs)
    if islands:
        out["islands"] = islands
        out.update(island_columns(islands))
    perf, reason = post_compile_perf(out)
    out["performance"] = {
        "formula": PERF_FACTOR_FORMULA,
        **(perf or {"perf_factor": None, "reason": reason}),
    }
    return out


# --------------------------------------------------------------------------
# Data-type islands
# --------------------------------------------------------------------------

# Written per partition once partitioning, kernel matching and kernel fusion
# are done, so its subgraphs are the things that actually run and its tensor
# types are the precisions they actually run at. The earlier
# `model.chained_kernel.tosa.mlir` has the same shape but predates fusion.
STITCHED_MLIR_NAME = "model.post.fsp.stitched.mlir"

ISLANDS_SCHEMA = "vaiml-mixed-precision-islands/1"

# MLIR element type -> the name the mixed-precision workflow uses for it.
# Anything unlisted is reported under its MLIR spelling rather than dropped.
DTYPE_NAMES = {
    "i4": "int4",
    "si4": "int4",
    "i8": "int8",
    "si8": "int8",
    "ui8": "uint8",
    "i16": "int16",
    "si16": "int16",
    "ui16": "uint16",
    "i32": "int32",
    "ui32": "uint32",
    "f16": "fp16",
    "bf16": "bf16",
    "f32": "fp32",
    "f64": "fp64",
}

# `Reason` on a stitched-MLIR subgraph -> what the compiler generated for it.
ISLAND_MEMBER_KINDS = {
    "InCoreChain": "num_kernels",
    "TemplatedGraph": "num_tgs",
    "PseudoOp": "num_pseudo_ops",
}

# Island counts stored in a sub-dict that will be promoted to flat DB columns
# from the reader of the generated JSON.
ISLAND_DTYPE_COLUMNS = ("int8", "bf16", "fp16", "fp32")

# Directories under a compile cache that cannot hold a stitched MLIR. The AIE
# compiler's work trees alone are large enough to make an unpruned walk of a
# real model's cache take minutes over NFS.
PRUNED_COMPILE_DIRS = frozenset(
    {
        "claude_home",
        "aiecompiler",
        "Work",
        "tilingEngine",
        "backend",
        "reports",
        "__pycache__",
        ".git",
    }
)

_SUBGRAPH_OPEN = re.compile(r"^ {4}%(\d+) = xten_nn\.subgraph \((.*)$")
_FUNC_OPEN = re.compile(r"^\s*func\.func\s+(?:private\s+)?@([A-Za-z0-9_.$]+)\(")
_SUBGRAPH_CLOSE = re.compile(r"^ {4}\} -> (.*)$")
_OPERAND_BIND = re.compile(r"%arg\d+ = (%[A-Za-z0-9_]+): tensor<[0-9x?]*x([a-z0-9]+)>")
_STR_ATTR = re.compile(r"^ {6}(LayerName|Reason|Specializes|Op) = \"([^\"]*)\"")
_IFM_ATTR = re.compile(r"^ {6}IfmOperands = \[([^\]]*)\]")
_ELEMENT_TYPE = re.compile(r"tensor<[0-9x?]*x([a-z0-9]+)>")


def dtype_name(mlir_type: str | None) -> str | None:
    return None if mlir_type is None else DTYPE_NAMES.get(mlir_type, mlir_type)


def qualified(function: str, value: str) -> str:
    """An SSA value named by the function that scopes it."""
    return f"{function}:{value}" if function else value


def parse_stitched_mlir(path: Path) -> list[dict]:
    """The top-level subgraphs of one partition, in program order.

    Each is one fused unit of work -- an in-core chain, a templated graph or a
    pseudo-op -- carrying the SSA values it consumes, so the list is a
    dataflow graph and not just an inventory.

    A stitched MLIR holds more than one function: the `forward` entry point
    and the `forward_outlined_part_<n>` it calls. SSA numbering restarts in
    each of them, so a node is identified by `<function>:%<value>` -- keying
    on the value alone would let one function's `%0` overwrite another's.
    """
    nodes: list[dict] = []
    cur: dict | None = None
    header = ""
    func = ""
    for line in path.read_text(errors="replace").splitlines():
        if cur is None:
            fn = _FUNC_OPEN.match(line)
            if fn:
                func = fn.group(1)
                continue
            m = _SUBGRAPH_OPEN.match(line)
            if not m:
                continue
            cur = {
                "id": qualified(func, "%" + m.group(1)),
                "ssa": "%" + m.group(1),
                "function": func,
            }
            header = m.group(2)
            # The operand list wraps for subgraphs with many inputs.
            if "attributes" not in header:
                cur["_open"] = True
            continue

        if cur.get("_open"):
            header += " " + line.strip()
            if "attributes" in line:
                cur.pop("_open")
            else:
                continue

        if "operands" not in cur:
            cur["operands"] = [
                {"src": qualified(func, src), "dtype": dtype_name(t)}
                for src, t in _OPERAND_BIND.findall(header)
            ]

        a = _STR_ATTR.match(line)
        if a:
            cur[a.group(1).lower()] = a.group(2)
            continue
        f = _IFM_ATTR.match(line)
        if f:
            cur["ifm"] = [
                int(x.split(":")[0].strip()) for x in f.group(1).split(",") if x.strip()
            ]
            continue
        c = _SUBGRAPH_CLOSE.match(line)
        if c:
            found = _ELEMENT_TYPE.findall(c.group(1))
            cur["out_dtype"] = dtype_name(found[0]) if found else None
            cur.pop("_open", None)
            nodes.append(cur)
            cur = None
    return nodes


def classify_island_nodes(nodes: list[dict]) -> None:
    """Mark each subgraph as a transition or as island material.

    A node whose feature-map input is not the precision of its result is what
    moves the graph between precisions -- a Quantize, a Dequantize or a plain
    cast. Those are the boundaries, so they belong to no island. Weight and
    bias operands are skipped via `IfmOperands`, otherwise an int8 Conv with
    an int16 bias would look like a boundary.
    """
    for n in nodes:
        operands = n.get("operands") or []
        idx = n.get("ifm") or ([0] if operands else [])
        ifm = [operands[i]["dtype"] for i in idx if i < len(operands)]
        n["in_dtypes"] = ifm
        n["kind"] = ISLAND_MEMBER_KINDS.get(n.get("reason", ""), "num_kernels")
        n["transition"] = bool(ifm) and set(ifm) != {n.get("out_dtype")}


def group_islands(nodes: list[dict]) -> list[dict]:
    """Maximal runs of one precision, following the dataflow.

    Two subgraphs share an island when one feeds the other directly and both
    run at the same precision; a transition in between ends the island.
    """
    members = {n["id"]: n for n in nodes if not n["transition"]}
    parent = {nid: nid for nid in members}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for n in members.values():
        for operand in n.get("operands") or []:
            src = operand["src"]
            if src in members and members[src]["out_dtype"] == n["out_dtype"]:
                ra, rb = find(src), find(n["id"])
                if ra != rb:
                    parent[rb] = ra

    order = {n["id"]: i for i, n in enumerate(nodes)}
    groups: dict[str, list[dict]] = {}
    for nid in members:
        groups.setdefault(find(nid), []).append(members[nid])

    islands = []
    for root in sorted(
        groups, key=lambda r: order[min(groups[r], key=lambda m: order[m["id"]])["id"]]
    ):
        group = sorted(groups[root], key=lambda m: order[m["id"]])
        counts = {k: 0 for k in ("num_kernels", "num_tgs", "num_pseudo_ops")}
        for m in group:
            counts[m["kind"]] += 1
        islands.append(
            {
                "id": len(islands),
                "dtype": group[0]["out_dtype"],
                "num_members": len(group),
                **counts,
                "nodes": [m["id"] for m in group],
                "layers": [m.get("layername", m["id"]) for m in group],
                "templated_graphs": [
                    m["specializes"] for m in group if m.get("specializes")
                ],
            }
        )
    return islands


def partition_island_report(path: Path) -> dict:
    """Islands, boundaries and the dataflow graph of one partition."""
    nodes = parse_stitched_mlir(path)
    classify_island_nodes(nodes)
    islands = group_islands(nodes)

    island_of = {nid: isl["id"] for isl in islands for nid in isl["nodes"]}
    ids = {n["id"] for n in nodes}
    graph_nodes = []
    edges = []
    for n in nodes:
        graph_nodes.append(
            {
                "id": n["id"],
                "function": n.get("function"),
                "ssa": n.get("ssa"),
                "layer": n.get("layername", n["id"]),
                "kind": n["kind"],
                "reason": n.get("reason"),
                "specializes": n.get("specializes"),
                "in_dtypes": n["in_dtypes"],
                "out_dtype": n.get("out_dtype"),
                "transition": n["transition"],
                "island": island_of.get(n["id"]),
            }
        )
        for operand in n.get("operands") or []:
            if operand["src"] in ids:
                edges.append([operand["src"], n["id"]])

    transitions = [
        {
            "id": n["id"],
            "function": n.get("function"),
            "layer": n.get("layername", n["id"]),
            "from": n["in_dtypes"][0] if n["in_dtypes"] else None,
            "to": n.get("out_dtype"),
        }
        for n in nodes
        if n["transition"]
    ]
    return {
        "partition": path.parent.name,
        "mlir": str(path),
        "num_islands_total": len(islands),
        "num_islands": islands_by_dtype(islands),
        "num_transitions": len(transitions),
        "islands": islands,
        "transitions": transitions,
        "graph": {"nodes": graph_nodes, "edges": edges},
    }


def islands_by_dtype(islands: list[dict[str, Any]]) -> dict[str, int]:
    """How many islands are associated to each data type/precision."""
    counts = {d: 0 for d in ISLAND_DTYPE_COLUMNS}
    for isl in islands:
        key = isl["dtype"] or "unknown"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def find_stitched_mlirs(directory: Path) -> list[Path]:
    """One stitched MLIR per partition, nearest compile first.

    A compile tree also holds the frontend's own probe under
    `vaiml_partition_fe.flexml/`; only the `vaiml_par_<n>` directories are the
    partitions that were really built. The walk prunes the AIE compiler's work
    trees, which hold hundreds of thousands of files and none of these.
    """
    best: dict[str, Path] = {}
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in PRUNED_COMPILE_DIRS)
        name = Path(root).name
        if not re.fullmatch(r"vaiml_par_\d+", name):
            continue
        # The file sits directly in the partition directory; nothing below it
        # is a partition of its own.
        dirs[:] = []
        if STITCHED_MLIR_NAME not in files:
            continue
        p = Path(root) / STITCHED_MLIR_NAME
        prev = best.get(name)
        if prev is None or len(p.parts) < len(prev.parts):
            best[name] = p
    return [best[k] for k in sorted(best)]


def island_report(
    directory: Path,
    stitched_mlir: Path | None = None,
    mlirs: list[Path] | None = None,
) -> dict:
    """Data-type islands of every partition of one compile."""
    if stitched_mlir:
        mlirs = [Path(stitched_mlir)]
    elif mlirs is None:
        mlirs = find_stitched_mlirs(directory)
    if not mlirs:
        return {}
    partitions = [partition_island_report(p) for p in mlirs]

    return {
        "schema": ISLANDS_SCHEMA,
        "num_islands_total": sum(p["num_islands_total"] for p in partitions),
        "num_islands": islands_by_dtype(
            [isl for p in partitions for isl in p["islands"]]
        ),
        "num_transitions": sum(p["num_transitions"] for p in partitions),
        "partitions": partitions,
    }


def island_columns(islands: dict) -> dict:
    """The island figures the database stores for a variant."""
    return {
        "num_islands_total": islands.get("num_islands_total"),
        "num_island_transitions": islands.get("num_transitions"),
        "num_islands": islands.get("num_islands") or {},
    }


# --------------------------------------------------------------------------
# Variant identity
# --------------------------------------------------------------------------

# PSNR is unbounded (+Inf for a bit-exact variant), so cap it before it enters
# the figure of merit, otherwise one near-lossless variant dominates the rank.
PSNR_CLIP_DB = 500.0

# The FP32 reference is not a quantized variant and must never be reported as
# the best one, even if it leaves a metrics file behind.
UNQUANTIZED_VARIANT_DIRS = {"fp32"}

# Directory names that mark a candidate produced while exploring a variant
# rather than the variant's own directory. Matched as substrings of any path
# component, so `probes`, `iter0_superseded` and `bf16_emulation` are all
# covered. Such a candidate still competes for the variant, but only on its own
# compile: a metrics file under one of these that has no `compile.log` beside
# it is a probe, and the parent's compile is not its own.
EXCLUDED_VARIANT_MARKERS = (
    "superseded",
    "probe",
    "sweep",
    "explore",
    "combo",
    "group",
    "emulation",
)

# The deliverable a variant nominates as its own best. Like the exploration
# markers it names its parent, not itself, so `mha_mx9/final` is a candidate of
# the `mha_mx9` variant -- the nomination only breaks ties, since a better
# exploration candidate should not be thrown away.
FINAL_VARIANT_DIR = "final"


def split_candidate(rel_dir: Path) -> tuple[Path, bool]:
    """Map a metrics directory to (the variant it belongs to, did it nominate
    itself as that variant's deliverable)."""
    for i, part in enumerate(rel_dir.parts):
        low = part.lower()
        if low == FINAL_VARIANT_DIR or any(m in low for m in EXCLUDED_VARIANT_MARKERS):
            head = rel_dir.parts[:i]
            return (Path(*head) if head else Path(".")), low == FINAL_VARIANT_DIR
    return rel_dir, False


def _under(rel_dir: Path, root: Path) -> bool:
    return rel_dir.parts[: len(root.parts)] == root.parts


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

# The BF16 variant is the NPU accuracy ceiling; every other variant's PSNR is
# expressed relative to it.
BF16_REFERENCE_DIRS = {"bf16"}

# Templated graphs stream through L2/L3 while in-core chains stay in L1, so a
# TG costs this many ICCs' worth of locality in the `icc_ratio` term.
TG_ICC_WEIGHT = 2

# The figure of merit, stored verbatim in the variant-metrics artifact and the
# single source of truth for it. Keep this ONE top-level equation: a term that
# would otherwise make it multi-line goes in QUANT_SCORE_DEFINITIONS, and any
# literal goes in QUANT_SCORE_CONSTANTS, so the formula stays presentable.
QUANT_SCORE_FORMULA = "accuracy_factor * perf_factor"

# The two objectives the figure of merit multiplies, kept apart so an
# accuracy-performance Pareto analysis can put each on its own axis.
ACCURACY_FACTOR_FORMULA = "scaled_psnr * pass_rate"
PERF_FACTOR_FORMULA = "icc_ratio / num_npu_partitions"

QUANT_SCORE_DEFINITIONS = {
    "accuracy_factor": f"{ACCURACY_FACTOR_FORMULA} -- the accuracy objective",
    "perf_factor": f"{PERF_FACTOR_FORMULA} -- the post-compilation performance objective; needs no accuracy",
    "scaled_psnr": "min(psnr_variant, psnr_clip_db) / min(psnr_bf16, psnr_clip_db)",
    "icc_ratio": "num_compute_onnx_nodes / (num_weighted_iccs + tg_icc_weight * num_weighted_tgs + num_weighted_pseudo_ops)",
    "num_compute_onnx_nodes": "num_onnx_nodes - num_quant_nodes",
    "num_quant_nodes": "ONNX nodes of type QuantizeLinear, DequantizeLinear, ExtendedQuantizeLinear, ExtendedDequantizeLinear or BFPQuantizeDequantize",
    "num_weighted_iccs": "sum over InCoreChains of count * max(mean dtype_multiplier of its kernels)",
    "num_weighted_tgs": "sum over templatedGraphs of count * dtype_multiplier",
    "num_weighted_pseudo_ops": "sum over pseudo-ops of count * dtype_multiplier; DMA configuration, so it scales with element width but takes no tg_icc_weight",
    "dtype_multiplier": "bytes per element of the widest input operand, or the mx_multiplier when the name carries an MX marker",
}

QUANT_SCORE_CONSTANTS = {
    "psnr_clip_db": PSNR_CLIP_DB,
    "tg_icc_weight": TG_ICC_WEIGHT,
    "dtype_multipliers": DTYPE_MULTIPLIERS,
    "mx_multipliers": dict(MX_MULTIPLIERS),
}


def clipped_psnr(rec: dict) -> float | None:
    psnr = rec.get("psnr_db")
    if psnr is None:
        return None
    psnr = float(psnr)
    # +Inf means the outputs matched bit for bit, which against an FP32
    # reference means the variant was compared against itself. Reject it rather
    # than let the clip turn a broken evaluation into the best scaled_psnr.
    if not math.isfinite(psnr) or psnr <= 0.0:
        return None
    return min(psnr, PSNR_CLIP_DB)


def reference_psnr(table: list[dict]) -> float | None:
    """PSNR of the BF16 variant, the denominator of `scaled_psnr`.

    The best BF16 candidate sets the ceiling, so exploration that improved it
    is not thrown away. Falls back to the highest PSNR among quantized
    candidates when the run has no bf16/ directory, since that is what the
    BF16 baseline stands for.
    """
    quantized = [
        r
        for r in table
        if not any(
            p.lower() in UNQUANTIZED_VARIANT_DIRS for p in Path(r["variant"]).parts
        )
    ]
    bf16 = [
        r
        for r in quantized
        if any(p.lower() in BF16_REFERENCE_DIRS for p in Path(r["variant"]).parts)
    ]
    for group in (bf16, quantized):
        candidates = [p for p in (clipped_psnr(r) for r in group) if p is not None]
        if candidates:
            return max(candidates)
    return None


def post_compile_perf(rec: dict) -> tuple[dict | None, str | None]:
    """The performance objective of one compile: `icc_ratio / num_npu_partitions`.

    `rec` is anything holding the compile statistics -- a candidate record or
    the `compile` block of a metrics.json. Returns ({icc_ratio, perf_factor},
    None), or (None, why it cannot be computed). It needs no accuracy, so it is
    available right after a compile.
    """
    partitions = rec.get("num_npu_partitions")
    if not partitions:
        return None, "no compile.log, or 0 NPU partitions"
    if rec.get("num_weighted_iccs") is None or rec.get("num_weighted_tgs") is None:
        return None, "compile log has no AIE operation or InCoreChain statistics"
    compute_nodes = rec.get("num_compute_onnx_nodes")
    if not compute_nodes:
        return None, "no partition.json, or it has no non-quantization ONNX nodes"
    locality = _npu_locality(rec)
    if locality is None:
        return None, (
            "compile log reported no InCoreChains, templated graphs or pseudo-ops"
        )
    icc_ratio = compute_nodes / locality
    return {"icc_ratio": icc_ratio, "perf_factor": icc_ratio / partitions}, None


def accuracy_factor(
    rec: dict, psnr_ref: float | None
) -> tuple[dict | None, str | None]:
    """The accuracy objective of one candidate: `scaled_psnr * pass_rate`.

    Returns ({psnr_db_clipped, scaled_psnr, accuracy_factor}, None), or
    (None, why it cannot be computed). Needs no compile.
    """
    if any(p.lower() in UNQUANTIZED_VARIANT_DIRS for p in Path(rec["variant"]).parts):
        return None, "not a quantized variant"
    psnr = clipped_psnr(rec)
    if psnr is None:
        return None, (
            "psnr_db missing, NaN, <= 0, or +Inf (compared against itself "
            "rather than the FP32 reference)"
        )
    if psnr_ref is None:
        return None, "no bf16 reference PSNR for the run"
    pass_rate = rec.get("pass_rate")
    if pass_rate is None:
        return None, "pass_rate missing"
    scaled = psnr / psnr_ref
    return {
        "psnr_db_clipped": psnr,
        "scaled_psnr": scaled,
        "accuracy_factor": scaled * float(pass_rate),
    }, None


def variant_score(rec: dict, psnr_ref: float | None) -> float | None:
    """Figure of merit used to pick `quant_best_variant`.

        quant_score = accuracy_factor * perf_factor

        accuracy_factor = scaled_psnr * pass_rate
        perf_factor     = icc_ratio / num_partitions

    with `scaled_psnr = psnr_variant / psnr_bf16`, so the BF16 ceiling scores
    1.0 and a variant that gave accuracy away scores below it. In
    `perf_factor`, partition splits divide it down, and `icc_ratio` is the compute the
    ONNX model asks for (its nodes, less the quantization ones) over what the
    compiler generated to run it -- dtype-weighted in-core chains, templated
    graphs and pseudo-ops, the last being DMA configuration whose transfer cost
    scales with element width but takes no TG factor. It rises as the generated
    code gets closer to the model's own op count and falls as the datapath
    widens. The TG weight makes a templated graph cost double an in-core chain
    because a TG streams through L2/L3 while an ICC stays in L1.
    A matched MHA templated graph needs no bonus of its own: collapsing
    attention into one cheap TG already shows up in `icc_ratio`. Q/DQ kernels
    likewise carry no penalty -- the dtype weighting already prices the
    precision changes they mark. `pass_rate` is on its native 0-100
    scale. Returns None when the variant cannot be scored, recording why in
    `rec["unscorable_reason"]`.
    """
    return score_record(rec, psnr_ref)


def score_record(rec: dict, psnr_ref: float | None) -> float | None:
    """Record each objective that can be computed, and their product if both can.

    The accuracy reason wins over the performance one in `unscorable_reason`.
    """
    acc, acc_reason = accuracy_factor(rec, psnr_ref)
    perf, perf_reason = post_compile_perf(rec)
    rec.update(acc or {})
    rec.update(perf or {})
    if acc is None or perf is None:
        rec["unscorable_reason"] = acc_reason or perf_reason
        return None
    rec["quant_score"] = acc["accuracy_factor"] * perf["perf_factor"]
    return rec["quant_score"]


# --------------------------------------------------------------------------
# Per-variant metrics.json
# --------------------------------------------------------------------------


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text()) or {}
    except (OSError, json.JSONDecodeError) as e:
        logger.warning(f"unreadable JSON {path}: {e}")
        return {}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _model_sha256(model: str | None, directory: Path) -> str | None:
    if not model:
        return None
    for p in (Path(model), directory / model):
        if p.is_file():
            return file_sha256(p)
    return None


def write_variant_metrics(
    directory: Path,
    accuracy: dict[str, dict] | None = None,
    compile_log: Path | None = None,
    partition_json: Path | None = None,
    model: str | None = None,
    variant: str | None = None,
    stitched_mlir: Path | None = None,
    selected_metric: str | None = None,
    cpu_accuracy: dict[str, float] | None = None,
    board_accuracy: dict[str, float] | None = None,
    board_performance: dict[str, Any] | None = None,
) -> Path:
    """Write `<directory>/metrics.json` for one compiled model variant.

    The accuracy table, the named accuracy values and the board measurements
    are preserved across calls -- new values are merged over the recorded ones
    -- so the skill can record the compile statistics after a re-compilation,
    or the board results after a board run, without re-supplying the rest.

    Measurements are bound to what they measured: the board results to the
    compile.log they ran, the named CPU values to the model file. When either
    changes, the values recorded against the old one are dropped with a
    warning rather than paired with the new build. Returns the path written.
    """
    directory = Path(directory)
    out = directory / METRICS_FILENAME
    existing = _load_json(out) if out.is_file() else {}

    table = accuracy if accuracy is not None else per_output_table(existing)

    log = compile_log
    if log is None:
        candidate = directory / "compile.log"
        log = candidate if candidate.is_file() else None

    doc: dict[str, Any] = {
        "schema": METRICS_SCHEMA,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "variant": variant or directory.name,
        "model": model or existing.get("model"),
        "metrics": table,
    }
    if log is not None:
        doc["compile"] = compile_stats(log, partition_json, stitched_mlir)
    elif existing.get("compile"):
        doc["compile"] = existing["compile"]
    else:
        logger.warning(f"{out}: no compile.log found under {directory}")

    basis = {
        "compile_log_sha256": (doc.get("compile") or {}).get("compile_log_sha256"),
        "model_sha256": _model_sha256(doc["model"], directory),
    }
    old_basis = existing.get("measured_on") or {}

    def stale(key: str) -> bool:
        return bool(old_basis.get(key) and basis[key] and old_basis[key] != basis[key])

    named = dict(existing.get("accuracy") or {})
    board_perf = dict(existing.get("board_performance") or {})
    if (named.get("board") or board_perf) and stale("compile_log_sha256"):
        logger.warning(
            f"{out}: compile changed since the board run; dropping its board "
            "accuracy and latency -- re-run the board to record them again"
        )
        named.pop("board", None)
        board_perf = {}
    if named.get("cpu") and stale("model_sha256"):
        logger.warning(
            f"{out}: model changed since its CPU accuracy was recorded; "
            "dropping the named CPU values -- re-evaluate to record them again"
        )
        named.pop("cpu")

    for side, values in (("cpu", cpu_accuracy), ("board", board_accuracy)):
        if values:
            named[side] = {**(named.get(side) or {}), **values}
    if selected_metric:
        named["selected_metric"] = selected_metric
    if board_performance and "latency_ms" in board_performance:
        board_performance = {
            **board_performance,
            "latency_ms": positive_ms(board_performance["latency_ms"]),
        }
    board_perf.update(board_performance or {})
    if not table:
        logger.warning(
            f"{out}: no per-output PSNR table; the variant has no quant_score "
            "until one is recorded"
            + ("" if named.get("cpu") else ", and no CPU accuracy to plot")
        )

    if named:
        doc["accuracy"] = named
    if board_perf:
        doc["board_performance"] = board_perf
    bound = {
        "compile_log_sha256": bool(named.get("board") or board_perf),
        "model_sha256": bool(named.get("cpu")),
    }
    measured_on = {k: basis[k] or old_basis.get(k) for k, has in bound.items() if has}
    measured_on = {k: v for k, v in measured_on.items() if v}
    if measured_on:
        doc["measured_on"] = measured_on

    out.write_text(json.dumps(doc, indent=2))
    return out


# --------------------------------------------------------------------------
# Aggregation across variants
# --------------------------------------------------------------------------


def collect_candidates(workdir: Path) -> list[dict]:
    """One record per directory that holds accuracy numbers.

    Every directory a variant left behind -- its own, its `final/` nomination
    and each of its exploration candidates -- becomes its own record, so the
    variant can later be represented by its best-scoring one and exploration
    that found something better is not thrown away. An exploration candidate
    must own its `compile.log` to compete; without one it is a probe, and the
    parent's compile is not its own.
    """
    workdir = Path(workdir)
    found = []  # (dir relative to workdir, metrics file, variant, nominated)
    for pattern in QUANT_METRICS_PATTERNS:
        for path in sorted(workdir.rglob(pattern)):
            if "claude_home" in path.parts:
                continue
            rel_dir = path.parent.relative_to(workdir)
            root, nominated = split_candidate(rel_dir)
            found.append((rel_dir, path, root, nominated))

    # A directory that named a variant above it establishes that variant, which
    # claims every other directory inside it: `mha_mx9/final` makes
    # `mha_mx9/try_MinMSE_lni8` a candidate of mha_mx9 rather than a variant.
    known_roots = sorted(
        {root for rel_dir, _, root, _ in found if root != rel_dir},
        key=lambda p: len(p.parts),
        reverse=True,
    )

    candidates: dict[str, dict] = {}
    for rel_dir, path, root, nominated in found:
        if root == rel_dir:
            root = next(
                (r for r in known_roots if rel_dir != r and _under(rel_dir, r)),
                rel_dir,
            )
        own_log = path.parent / "compile.log"
        if root != rel_dir and not own_log.is_file():
            continue
        data = _load_json(path)
        table = per_output_table(data)
        named = data.get("accuracy") if isinstance(data.get("accuracy"), dict) else {}
        named_sides = {
            side: named[side]
            for side in ("cpu", "board")
            if isinstance(named.get(side), dict) and named[side]
        }
        # A candidate scored only by an external eval has no PSNR table, but
        # its named accuracy still places it on the Pareto plots.
        if not table and not named_sides:
            continue

        key = rel_dir.as_posix()
        rec = candidates.setdefault(
            key,
            {
                "variant": root.as_posix(),
                "candidate": key,
                "nominated": nominated,
                "metrics_files": [],
            },
        )
        rec["metrics_files"].append(path.relative_to(workdir).as_posix())
        if table:
            # The worst output governs the candidate.
            psnr = min(entry_psnr(v) for v in table.values())
            rates = [
                r
                for v in table.values()
                if (r := entry_number(v, PASS_RATE_KEYS)) is not None
            ]
            # Several evaluations of one model can land in one dir (e.g.
            # patched vs unpatched); keep the weakest so it is not flattered.
            if "psnr_db" not in rec or psnr < rec["psnr_db"]:
                rec["psnr_db"] = psnr
                rec["pass_rate"] = min(rates) if rates else None

        for side, values in named_sides.items():
            rec.setdefault(f"{side}_accuracy", {}).update(values)
        if named.get("selected_metric"):
            rec["selected_metric"] = named["selected_metric"]
        board_perf = data.get("board_performance")
        if isinstance(board_perf, dict) and board_perf.get("latency_ms") is not None:
            rec["board_latency_ms"] = board_perf["latency_ms"]
            rec["board_latency_source"] = board_perf.get("source")

        if "compile_log" in rec:
            continue
        # The compile block this script already recorded is authoritative; fall
        # back to parsing for runs that predate it or wrote their own file.
        embedded = (
            data.get("compile") if isinstance(data.get("compile"), dict) else None
        )
        if embedded:
            rec.update({k: v for k, v in embedded.items() if k in COMPILE_STAT_KEYS})
            rec["compile_log"] = embedded.get("compile_log", "")
            if embedded.get("partition_json"):
                rec["partition_json"] = embedded["partition_json"]
            continue
        log = own_log if own_log.is_file() else find_compile_log(path.parent, workdir)
        if log is None:
            continue
        # compile_stats() rather than the parsers alone: it is what computes
        # the data-type islands, which a run recovered from disk needs too.
        stats = compile_stats(log)
        rec["compile_log"] = log.relative_to(workdir).as_posix()
        rec.update({k: v for k, v in stats.items() if k in COMPILE_STAT_KEYS})
        part = stats.get("partition_json")
        if part:
            rec["partition_json"] = Path(part).relative_to(workdir).as_posix()

    return sorted(candidates.values(), key=lambda r: r["candidate"])


def _candidate_row(rec: dict, best: str | None) -> dict:
    """One self-describing row, raw dimensions kept apart from derived ones so
    a future multi-objective analysis can re-weight without re-parsing logs."""
    row = {
        "variant": rec["variant"],
        "candidate": rec["candidate"],
        "nominated": rec["nominated"],
        "selected": rec.get("selected", False),
        "scorable": "quant_score" in rec,
        "unscorable_reason": rec.get("unscorable_reason"),
        "is_best": rec.get("selected", False) and rec["variant"] == best,
        # Raw dimensions -- the Pareto axes.
        "psnr_db": rec.get("psnr_db"),
        "psnr_db_clipped": rec.get("psnr_db_clipped"),
        "pass_rate": rec.get("pass_rate"),
    }
    row.update({k: rec.get(k) for k in COMPILE_STAT_KEYS})
    row.update(
        {
            # Derived.
            "icc_ratio": rec.get("icc_ratio"),
            "scaled_psnr": rec.get("scaled_psnr"),
            "accuracy_factor": rec.get("accuracy_factor"),
            "perf_factor": rec.get("perf_factor"),
            "quant_score": rec.get("quant_score"),
            # Named accuracy and board measurements -- the Pareto inputs.
            "selected_metric": rec.get("selected_metric"),
            "cpu_accuracy": rec.get("cpu_accuracy") or {},
            "board_accuracy": rec.get("board_accuracy") or {},
            "board_latency_ms": rec.get("board_latency_ms"),
            "board_latency_source": rec.get("board_latency_source"),
            # Provenance.
            "metrics_files": rec.get("metrics_files", []),
            "compile_log": rec.get("compile_log"),
            "partition_json": rec.get("partition_json"),
        }
    )
    return row


def score_candidates(candidates: list[dict]) -> tuple[list[dict], float | None, dict]:
    """Score every candidate, pick one winner per variant, then the best overall.

    Returns (per-variant winners, reference PSNR, flat scores for the DB).
    """
    psnr_ref = reference_psnr(candidates)
    for rec in candidates:
        score_record(rec, psnr_ref)

    # One winner per variant: best score, the nomination breaking ties. A
    # variant with no scorable candidate still gets a row carrying the reason.
    table: list[dict] = []
    for name in sorted({r["variant"] for r in candidates}):
        group = [r for r in candidates if r["variant"] == name]
        scorable = [r for r in group if "quant_score" in r]
        pool = scorable or group
        winner = max(pool, key=lambda r: (r.get("quant_score", 0.0), r["nominated"]))
        winner["selected"] = True
        table.append(winner)

    scores: dict = {"quant_per_variant": table}
    ranked = [r for r in table if "quant_score" in r]
    if not ranked:
        reasons = sorted(
            {r["unscorable_reason"] for r in table if r.get("unscorable_reason")}
        )
        scores["quant_note"] = "; ".join(["no variant was scorable"] + reasons)
        return table, psnr_ref, scores

    best = max(ranked, key=lambda r: r["quant_score"])
    scores["quant_best_variant"] = best["variant"]
    scores["quant_best_candidate"] = best["candidate"]
    scores["quant_score"] = best["quant_score"]
    scores["quant_psnr_db"] = best["psnr_db"]
    scores["quant_scaled_psnr"] = best["scaled_psnr"]
    scores["quant_pass_rate"] = best["pass_rate"]
    scores["quant_icc_ratio"] = best["icc_ratio"]
    scores["quant_accuracy_factor"] = best["accuracy_factor"]
    scores["quant_perf_factor"] = best["perf_factor"]
    for key in COMPILE_STAT_KEYS:
        if key in best:
            scores[key] = best[key]
    return table, psnr_ref, scores


def aggregate(workdir: Path, out_path: Path | None = None) -> dict:
    """Score every variant under `workdir` and write the aggregate artifact.

    Returns the flat score dict the regression database stores; it is also
    embedded in the artifact under `scores`, so a consumer never has to
    re-derive it.
    """
    workdir = Path(workdir)
    # Candidates with only named accuracy serve the Pareto plots, not the DB.
    candidates = [r for r in collect_candidates(workdir) if "psnr_db" in r]
    if not candidates:
        logger.warning(f"no mixed-precision metrics files under {workdir}")
        return {}

    table, psnr_ref, scores = score_candidates(candidates)
    best = scores.get("quant_best_variant")

    out = Path(out_path) if out_path else workdir / AGGREGATE_FILENAME
    doc = {
        "schema": AGGREGATE_SCHEMA,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "workdir": str(workdir),
        "scoring": {
            "formula": QUANT_SCORE_FORMULA,
            "accuracy_objective": ACCURACY_FACTOR_FORMULA,
            "performance_objective": PERF_FACTOR_FORMULA,
            "definitions": QUANT_SCORE_DEFINITIONS,
            "constants": QUANT_SCORE_CONSTANTS,
            "reference_psnr_db": psnr_ref,
            "best_variant": best,
        },
        # Flat, DB-ready. `quant_per_variant` is dropped: the rows below carry
        # the same data with their provenance attached.
        "scores": {k: v for k, v in scores.items() if k != "quant_per_variant"},
        "candidates": [_candidate_row(r, best) for r in candidates],
    }
    # psnr_db may be +Inf, which json writes as the non-standard `Infinity`
    # literal; psnr_db_clipped is always finite for consumers needing strict JSON.
    out.write_text(json.dumps(doc, indent=2))
    scores["quant_variant_metrics_json"] = str(out)
    return scores


def scores_from_artifact(path: Path) -> dict:
    """Read the flat score dict back out of an aggregate artifact."""
    doc = _load_json(Path(path))
    scores = dict(doc.get("scores") or {})
    if scores:
        scores["quant_variant_metrics_json"] = str(path)
    scores["quant_per_variant"] = [
        c for c in (doc.get("candidates") or []) if c.get("selected")
    ]
    return scores


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)

    v = sub.add_parser(
        "variant", help=f"write {METRICS_FILENAME} for one compiled variant"
    )
    v.add_argument("--dir", required=True, help="the variant's directory")
    v.add_argument(
        "--accuracy",
        help="JSON holding the per-output accuracy table (psnr_db, pass_rate). "
        f"Defaults to whatever the variant's {METRICS_FILENAME} already holds",
    )
    v.add_argument("--compile-log", help="defaults to <dir>/compile.log")
    v.add_argument("--partition-json", help="defaults to the one in the compile cache")
    v.add_argument(
        "--stitched-mlir",
        help=f"the partition's {STITCHED_MLIR_NAME}; defaults to every one "
        "found in the compile cache",
    )
    v.add_argument("--model", help="the ONNX model this variant compiled")
    v.add_argument("--variant-name", help="defaults to the directory name")
    v.add_argument(
        "--accuracy-metric",
        help="the accuracy metric the vai-quantization-guide run gates on "
        "(map, f1, pass_rate, psnr, or a task metric of an external eval)",
    )
    v.add_argument(
        "--cpu-accuracy",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a CPU accuracy value of this variant, e.g. map=0.987; repeatable",
    )
    v.add_argument(
        "--cpu-accuracy-result",
        help="JSON written by mixed_precision_quantize.py --evaluate "
        "--accuracy-json; records its metric and value as a CPU accuracy",
    )
    v.add_argument(
        "--board-accuracy",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="an accuracy value measured from the board outputs; repeatable",
    )
    v.add_argument(
        "--board-accuracy-table",
        help="per-output psnr_db/pass_rate table of the board outputs against "
        "the FP32 reference; records the worst output as board psnr/pass_rate",
    )
    v.add_argument(
        "--board-latency-ms",
        type=positive_ms,
        help="measured board latency in ms (finite, > 0)",
    )
    v.add_argument(
        "--board-latency-source",
        help="how the latency was measured, e.g. 'run.py median of 100 runs'",
    )

    a = sub.add_parser(
        "aggregate", help=f"score every variant and write {AGGREGATE_FILENAME}"
    )
    a.add_argument("--workdir", default=".", help="root holding the variant dirs")
    a.add_argument("-o", "--output", help=f"defaults to <workdir>/{AGGREGATE_FILENAME}")

    c = sub.add_parser(
        "compare",
        help="offload gate: exit 1 if the candidate puts more on the CPU than "
        "the baseline (more partitions, new breaks, more CpuBecause), 2 if "
        "either compile is missing or unusable, 0 otherwise",
    )
    c.add_argument(
        "--candidate",
        required=True,
        help=f"variant dir, its {METRICS_FILENAME}, or a compile.log",
    )
    c.add_argument(
        "--baseline",
        required=True,
        help="the all-INT8 reference, in the same forms as --candidate",
    )
    c.add_argument("--json", help="also write the verdict to this file")

    g = sub.add_parser(
        "perf-guard",
        help="performance gate: exit 1 if the candidate is predicted to run "
        "more than --max-regression slower than the fastest baseline, 2 if "
        "the candidate or every baseline has no usable compile, 0 otherwise",
    )
    g.add_argument(
        "--candidate",
        required=True,
        help=f"variant dir, its {METRICS_FILENAME}, or a compile log",
    )
    g.add_argument(
        "--baseline",
        required=True,
        action="append",
        help="a model the candidate must not be slower than: the FP32 model "
        "compiled with fp32-to-bf16/fp16 conversion, or a reference INT8 "
        "model; same forms as --candidate; repeatable",
    )
    g.add_argument(
        "--max-regression",
        type=float,
        default=DEFAULT_MAX_PERF_REGRESSION,
        help="largest acceptable predicted slowdown, as a fraction "
        f"(default: {DEFAULT_MAX_PERF_REGRESSION})",
    )
    g.add_argument("--json", help="also write the verdict to this file")

    args = ap.parse_args(argv)
    logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)

    if args.command == "perf-guard":
        verdict = compare_perf(
            perf_summary(Path(args.candidate)),
            [perf_summary(Path(b)) for b in args.baseline],
            args.max_regression,
        )
        text = json.dumps(verdict, indent=2)
        if args.json:
            Path(args.json).write_text(text)
        print(text)
        return {"pass": 0, "regression": 1}.get(verdict["verdict"], 2)

    if args.command == "compare":
        verdict = compare_offload(
            offload_summary(Path(args.candidate)), offload_summary(Path(args.baseline))
        )
        text = json.dumps(verdict, indent=2)
        if args.json:
            Path(args.json).write_text(text)
        print(text)
        return {"pass": 0, "regression": 1}.get(verdict["verdict"], 2)

    if args.command == "variant":
        accuracy = None
        if args.accuracy:
            accuracy = per_output_table(_load_json(Path(args.accuracy)))
            if not accuracy:
                logger.error(f"no accuracy entries in {args.accuracy}")
                return 1
        try:
            cpu = parse_named_values(args.cpu_accuracy)
            board = parse_named_values(args.board_accuracy)
        except ValueError as e:
            logger.error(str(e))
            return 1
        if args.cpu_accuracy_result:
            result = _load_json(Path(args.cpu_accuracy_result))
            try:
                value = float(result["value"])
            except (TypeError, ValueError):
                logger.error(
                    f"{args.cpu_accuracy_result}: 'value' is not a number: {result['value']!r}"
                )
                return 1
            cpu.setdefault(str(result["metric"]), value)
            # A combined metric (topk) also records each of its parts.
            per_metric = (result.get("details") or {}).get("per_metric") or {}
            for name, scored in per_metric.items():
                if isinstance(scored, dict) and scored.get("value") is not None:
                    cpu.setdefault(str(name), float(scored["value"]))
        if args.board_accuracy_table:
            table = per_output_table(_load_json(Path(args.board_accuracy_table)))
            if not table:
                logger.error(f"no accuracy entries in {args.board_accuracy_table}")
                return 1
            for name, value in worst_output_values(table).items():
                board.setdefault(name, value)
        board_perf: dict[str, Any] = {}
        if args.board_latency_ms is not None:
            board_perf["latency_ms"] = args.board_latency_ms
        if args.board_latency_source:
            board_perf["source"] = args.board_latency_source
        out = write_variant_metrics(
            Path(args.dir),
            accuracy=accuracy,
            compile_log=Path(args.compile_log) if args.compile_log else None,
            partition_json=(Path(args.partition_json) if args.partition_json else None),
            stitched_mlir=(Path(args.stitched_mlir) if args.stitched_mlir else None),
            model=args.model,
            variant=args.variant_name,
            selected_metric=args.accuracy_metric,
            cpu_accuracy=cpu,
            board_accuracy=board,
            board_performance=board_perf,
        )
        print(out)
        return 0

    scores = aggregate(Path(args.workdir), Path(args.output) if args.output else None)
    if not scores:
        return 1
    print(
        json.dumps(
            {k: v for k, v in scores.items() if k != "quant_per_variant"}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
