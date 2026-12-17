# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""What the best compiled iteration of a run leaves undone:
``<run_dir>/gap_report.json``.

``write_gap_report`` writes the report that ``build_gap_report`` returns. It
reports on ``Ledger.best(objectives)`` when that record compiled, reading the
compile outputs under ``<run_dir>/iteration_<index>``; without a compiled
iteration it lists only the model's custom ops and the latest compile that
failed with a ``partial``. The schema, version 1, is the
same for every product:

  schema_version    1
  iteration         the index of the iteration reported on, or null
  compile_depth     its depth, "capability" or "full" (a record without a
                    depth counts as full), or null
  offload_gap       {"status", "source", "trace", "entries"}: the ops the
                    compiler left on the CPU, read from the chained-kernel
                    MLIR at source, and the nodes no partition holds, read
                    from the first graph_partition_trace.csv under the
                    iteration's directory, at trace (null when it lists
                    none). status is "ok" when either was read, else
                    "no-mlir" or "no-compiled-iteration"; source is null
                    without the MLIR. One entry per op, the
                    most nodes first, {"op", "count", "layers", "messages"};
                    each message {"message", "count", "route", "source",
                    "action"}, routed by offload_gap.classify_message, the
                    most frequent first
  residual_cpu_ops  the ops of the entries, in the same order
  dtype_gap         {"status", "entries"}: the offload_gap entries that have
                    at least one message for which
                    ``offload_gap.integer_width_cause`` is true, each
                    {"op", "layers", "messages"} (messages filtered to those
                    causes). A node no partition holds is checked by its
                    reasons in the aie_unsupported_original_ops_with_reasons.json
                    files beside the trace and one directory below it,
                    since its trace status names no cause. status mirrors
                    offload_gap when entries come
                    from the compiled graph; with no compiled iteration it
                    is filled from the partial capability result when that
                    carries unsupported-op reasons, else "no-compiled-iteration"
                    with empty entries. Additive: schema_version stays 1
  spills            {"status", "sources", "fm_driven", "other",
                    "unclassified"}: the spilling layers of every
                    DetailedSpillingAnalysis.csv in sources (one per
                    partition, in natural path order), each {"layer",
                    "kernel_type", "reason", "report"}, in report order. A
                    layer is in "fm_driven" or in "other", the spills of a
                    known non-FM cause, or in "unclassified" when its reason
                    is blank or its report has no Layer Spill Reason column;
                    status "reason-column-missing" says a report lacks it.
                    With status "no-report", sources and every list are empty
  custom_ops        {"source": the model, "ops": [{"name", "op_type",
                    "domain", "is_quant"}]}, in graph order
  partial           without a compiled iteration, the latest record whose
                    compile failed with a ``partial``: its numbers, its
                    "iteration", its "config" and "failed_partitions" as
                    [{"name", "nodes": [{"name", "op_type"}]}], the nodes
                    read from the first graph_partition_trace.csv under the
                    iteration's directory, none without one; else null

The spill reports are those under the iteration's directory, else those
under *spill_workdir*.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ledger import GAP_REPORT_FILE, Ledger, depth_class, write_atomic
from model_ops import detect_custom_ops
from offload_gap import (
    GapEntry,
    classify_message,
    find_chained_kernel_mlir,
    integer_width_cause,
    offload_gap,
    unpartitioned_fallbacks,
)
from spill_check import (
    SpillLayer,
    find_spilling_csvs,
    has_spill_reason_column,
    load_spilling_layers,
)

__all__ = ["GAP_REPORT_FILE", "SCHEMA_VERSION", "build_gap_report", "write_gap_report"]

SCHEMA_VERSION = 1
PARTITION_TRACE_FILE = "graph_partition_trace.csv"
UNSUPPORTED_REASONS_FILE = "aie_unsupported_original_ops_with_reasons.json"


def _message(message: str, count: int) -> dict[str, Any]:
    route = classify_message(message)
    return {
        "message": message,
        "count": count,
        "route": route.route,
        "source": route.source,
        "action": route.action,
    }


def _gap_entry(entry: GapEntry) -> dict[str, Any]:
    messages = sorted(entry.messages.items(), key=lambda item: (-item[1], item[0]))
    return {
        "op": entry.op,
        "count": entry.count,
        "layers": list(entry.layers),
        "messages": [_message(message, count) for message, count in messages],
    }


def _reason_rows(rows: Any) -> list[tuple[str, str]]:
    """The (operation, reason) pairs of an unsupported-ops-with-reasons list,
    whichever key spelling a row uses; rows without both are skipped."""
    if not isinstance(rows, list):
        return []
    pairs: list[tuple[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        op = row.get("Operation") or row.get("op") or ""
        message = row.get("Reason") or row.get("reason") or row.get("message") or ""
        if op and isinstance(op, str) and isinstance(message, str) and message:
            pairs.append((op, message))
    return pairs


def _unsupported_reasons(cache_dir: Path) -> dict[str, list[str]]:
    """The frontend's reasons for each node it did not support, by node name,
    from the ``aie_unsupported_original_ops_with_reasons.json`` files in
    *cache_dir*, the partition trace's directory, and its subdirectories one
    level down (the frontend's and each partition's); none without one.

    Not a recursive search: a compile cache is large, and on a network disk
    an ``rglob`` of it takes tens of seconds."""
    reasons: dict[str, list[str]] = {}
    paths = [
        *cache_dir.glob(UNSUPPORTED_REASONS_FILE),
        *cache_dir.glob(f"*/{UNSUPPORTED_REASONS_FILE}"),
    ]
    for path in sorted(paths):
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for node, message in _reason_rows(rows):
            known = reasons.setdefault(node, [])
            if message not in known:
                known.append(message)
    return reasons


def _dtype_entry(
    entry: GapEntry, unpartitioned: dict[str, list[str]]
) -> dict[str, Any] | None:
    """The dtype_gap shape of *entry*, or None when no message is an integer-
    width cause. A layer in *unpartitioned* has only the partition trace's
    generic status, so its reasons there are checked instead."""
    width = Counter(
        {
            message: count
            for message, count in entry.messages.items()
            if integer_width_cause(message)
        }
    )
    for layer in entry.layers:
        for message in unpartitioned.get(layer, ()):
            if integer_width_cause(message):
                width[message] += 1
    if not width:
        return None
    ordered = sorted(width.items(), key=lambda item: (-item[1], item[0]))
    return {
        "op": entry.op,
        "layers": list(entry.layers),
        "messages": [_message(message, count) for message, count in ordered],
    }


def _dtype_gap_from_entries(
    gap: list[GapEntry], status: str, unpartitioned: dict[str, list[str]]
) -> dict[str, Any]:
    """``dtype_gap`` from compiled offload_gap *gap* entries; *unpartitioned*
    holds the reasons of the nodes no partition holds."""
    entries = [
        built
        for entry in gap
        if (built := _dtype_entry(entry, unpartitioned)) is not None
    ]
    return {"status": status, "entries": entries}


def _dtype_gap_from_partial(partial: dict[str, Any] | None) -> dict[str, Any]:
    """``dtype_gap`` from a capability ``partial`` when nothing compiled.

    Reads ``unsupported_ops_with_reasons`` or ``aie_unsupported_original_ops_with_reasons``
    when present (capability probe shapes). Without those, returns an empty
    gap with status ``no-compiled-iteration``.
    """
    empty = {"status": "no-compiled-iteration", "entries": []}
    if not partial:
        return empty
    reasons = (
        partial.get("unsupported_ops_with_reasons")
        or partial.get("aie_unsupported_original_ops_with_reasons")
        or []
    )
    if not isinstance(reasons, list):
        return empty
    by_op: dict[str, dict[str, Any]] = {}
    for op, message in _reason_rows(reasons):
        if not integer_width_cause(message):
            continue
        slot = by_op.setdefault(op, {"op": op, "layers": [], "messages": {}})
        messages: dict[str, int] = slot["messages"]
        messages[message] = messages.get(message, 0) + 1
    entries = [
        {
            "op": slot["op"],
            "layers": list(slot["layers"]),
            "messages": [
                _message(message, count)
                for message, count in sorted(
                    slot["messages"].items(), key=lambda item: (-item[1], item[0])
                )
            ],
        }
        for slot in by_op.values()
    ]
    return {
        "status": "ok" if entries else "no-compiled-iteration",
        "entries": entries,
    }


def _spill(layer: SpillLayer, report: Path) -> dict[str, str]:
    return {
        "layer": layer.name,
        "kernel_type": layer.kernel_type,
        "reason": layer.spill_reason,
        "report": str(report),
    }


def _spills(iteration_dir: Path | None, spill_workdir: Path | None) -> dict[str, Any]:
    """The spills of the iteration in *iteration_dir*, from every report
    under it (one per partition), else from those under *spill_workdir*;
    none without an iteration. A spill whose report has no reason column, or
    whose reason is blank, is unclassified."""
    reports: list[Path] = []
    if iteration_dir is not None:
        reports = find_spilling_csvs(iteration_dir)
        if not reports and spill_workdir is not None:
            reports = find_spilling_csvs(spill_workdir)
    spills: dict[str, list[dict[str, str]]] = {
        "fm_driven": [],
        "other": [],
        "unclassified": [],
    }
    missing_reason = False
    for report in reports:
        with_reason = has_spill_reason_column(report)
        missing_reason = missing_reason or not with_reason
        for layer in load_spilling_layers(report):
            if not with_reason or not layer.spill_reason.strip():
                kind = "unclassified"
            else:
                kind = "fm_driven" if layer.is_fm_driven else "other"
            spills[kind].append(_spill(layer, report))
    if not reports:
        status = "no-report"
    elif missing_reason:
        status = "reason-column-missing"
    else:
        status = "ok"
    return {"status": status, "sources": [str(r) for r in reports], **spills}


def _partition_trace(iteration_dir: Path) -> Path | None:
    """The first graph_partition_trace.csv under *iteration_dir*, if any."""
    return next(iter(sorted(iteration_dir.rglob(PARTITION_TRACE_FILE))), None)


def _partition_nodes(iteration_dir: Path) -> dict[str, list[dict[str, str]]]:
    """The nodes of each partition, in trace order, that the first
    graph_partition_trace.csv under *iteration_dir* lists; none without
    one."""
    trace = _partition_trace(iteration_dir)
    nodes: dict[str, list[dict[str, str]]] = {}
    if trace is None:
        return nodes
    with trace.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            name, subgraph = row.get("Node"), row.get("Subgraph")
            if name and subgraph:
                nodes.setdefault(subgraph, []).append(
                    {"name": name, "op_type": row.get("Type") or ""}
                )
    return nodes


def _partial(run_dir: Path, ledger: Ledger, config_file: str) -> dict[str, Any] | None:
    """The ``partial`` section: the latest record with a ``partial``, none
    when no record has one."""
    record = next((r for r in reversed(ledger.records) if r.partial), None)
    if record is None or record.partial is None:
        return None
    iteration_dir = run_dir / f"iteration_{record.index}"
    nodes = _partition_nodes(iteration_dir)
    return {
        **record.partial,
        "iteration": record.index,
        "config": str(iteration_dir / config_file),
        "failed_partitions": [
            {"name": name, "nodes": nodes.get(name, [])}
            for name in record.partial.get("failed_partitions") or ()
        ],
    }


def build_gap_report(
    *,
    run_dir: Path,
    ledger: Ledger,
    objectives: Sequence[str],
    model: Path,
    spill_workdir: Path | None,
    config_file: str,
) -> dict[str, Any]:
    """The gap report of the run in *run_dir*, whose records *ledger* holds;
    *config_file* is the name of each iteration's config (the profile's
    ``CONFIG_FILE``)."""
    best = ledger.best(list(objectives))
    reported = best if best is not None and best.compiled else None
    iteration_dir = (
        None if reported is None else run_dir / f"iteration_{reported.index}"
    )
    mlir = None if iteration_dir is None else find_chained_kernel_mlir(iteration_dir)
    trace = None if iteration_dir is None else _partition_trace(iteration_dir)
    unpartitioned = [] if trace is None else unpartitioned_fallbacks(trace)
    gap = [] if mlir is None and trace is None else offload_gap(mlir, unpartitioned)
    if iteration_dir is None:
        gap_status = "no-compiled-iteration"
    elif mlir is None and trace is None:
        gap_status = "no-mlir"
    else:
        gap_status = "ok"
    custom_ops = [
        {
            "name": op.name,
            "op_type": op.op_type,
            "domain": op.domain,
            "is_quant": op.is_quant,
        }
        for op in detect_custom_ops(model)
    ]
    partial = None if reported is not None else _partial(run_dir, ledger, config_file)
    if iteration_dir is not None:
        reasons = (
            _unsupported_reasons(trace.parent)
            if trace is not None and unpartitioned
            else {}
        )
        unpartitioned_reasons = {
            fallback.layer: reasons[fallback.layer]
            for fallback in unpartitioned
            if fallback.layer in reasons
        }
        dtype_gap = _dtype_gap_from_entries(gap, gap_status, unpartitioned_reasons)
    else:
        dtype_gap = _dtype_gap_from_partial(partial)
    return {
        "schema_version": SCHEMA_VERSION,
        "iteration": None if reported is None else reported.index,
        "compile_depth": None if reported is None else depth_class(reported),
        "offload_gap": {
            "status": gap_status,
            "source": None if mlir is None else str(mlir),
            "trace": str(trace) if unpartitioned else None,
            "entries": [_gap_entry(entry) for entry in gap],
        },
        "residual_cpu_ops": [entry.op for entry in gap],
        "dtype_gap": dtype_gap,
        "spills": _spills(iteration_dir, spill_workdir),
        "custom_ops": {"source": str(model), "ops": custom_ops},
        "partial": partial,
    }


def write_gap_report(
    *,
    run_dir: Path,
    ledger: Ledger,
    objectives: Sequence[str],
    model: Path,
    spill_workdir: Path | None,
    config_file: str,
) -> Path:
    """Write ``run_dir / GAP_REPORT_FILE``, the report ``build_gap_report``
    returns, and return its path."""
    report = build_gap_report(
        run_dir=run_dir,
        ledger=ledger,
        objectives=objectives,
        model=model,
        spill_workdir=spill_workdir,
        config_file=config_file,
    )
    path = run_dir / GAP_REPORT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps(report, indent=2))
    return path
