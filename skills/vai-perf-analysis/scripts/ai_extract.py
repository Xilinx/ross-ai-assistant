#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Extract performance data from a VAIML run directory using the AI Analyzer SDK.

Requires the product virtual environment to be sourced before running.

Usable both as a CLI tool and as a library.

CLI usage:
    python3 ai_extract.py <run_dir> [--compact] [--query PAT] [--top N]
                          [--boundness] [--human] [-o FILE]

CLI examples:
    # Human-readable full summary
    python3 ai_extract.py /path/to/run --compact --human

    # Top 20 slowest individual nodes
    python3 ai_extract.py /path/to/run --top 20 --human

    # Custom ops only
    python3 ai_extract.py /path/to/run --query "mydomain" --human

    # Compute-bound or I/O-bound per layer (needs a control-instrumentation run)
    python3 ai_extract.py /path/to/run --boundness --human

    # Human to terminal + JSON to file
    python3 ai_extract.py /path/to/run --compact --human -o /tmp/perf.json
"""

import argparse
import json
import os
import random
import sys
import traceback

# ---------------------------------------------------------------------------
# SDK extraction
# ---------------------------------------------------------------------------

# Fields pulled off each PerformanceSummary, as (name, default). The name is
# both the output key and the suffix of the SDK getter (get_<name>()).
SUMMARY_FIELDS = [
    ("model_name", ""),
    ("inference_count", 0),
    ("batch_count", 0),
    ("clock_freq_mhz", 0),
    ("average_inference_time_usec", 0),
    ("min_inference_time_usec", 0),
    ("max_inference_time_usec", 0),
    ("average_npu_time_usec", 0),
    ("average_execution_provider_time_usec", 0),
    ("npu_running_percent", 0),
    ("total_gmacs", 0),
]


def resolve_run_dir(run_dir):
    """Point at the merged report when the caller passed the capture directory.

    The enhanced-profiling tables are only populated for
    `analyze_multiple_runs/merged_results`, which `vaiprofile
    --generate-profile-report` produces. Asking for them anywhere else returns
    empty frames rather than an error, which reads as "no stalls" instead of
    "wrong directory".
    """
    merged = os.path.join(run_dir, "analyze_multiple_runs", "merged_results")
    if os.path.isdir(merged):
        return merged
    return run_dir


def extract_performance_data(run_dir):
    """Extract all available performance data from run_dir using dlanalyzer SDK.

    Raises ImportError if the dlanalyzer SDK is not available, i.e. if the
    product virtual environment is not sourced.
    """
    from dlanalyzer import sdk

    result = {
        "run_dir": os.path.abspath(run_dir),
        "status": "ok",
        "errors": [],
    }

    # Start the SDK server on a random high port. Try two port ranges in case
    # the first is in use; surface a clear error if both fail so the caller
    # doesn't get a confusing downstream open_folder failure.
    sdk_started = False
    last_err = None
    for lo, hi in [(18200, 19200), (19201, 20200)]:
        try:
            sdk.open(port=random.randint(lo, hi))
            sdk_started = True
            break
        except Exception as e:
            last_err = e
    if not sdk_started:
        result["errors"].append(f"sdk.open failed in both port ranges: {last_err}")
        result["status"] = "error"
        return result

    try:
        resp = sdk.open_folder(run_dir)
        if not resp.success:
            result["errors"].append(f"open_folder failed: {resp.status_message}")
            result["status"] = "error"
            return result
    except Exception as e:
        result["errors"].append(f"open_folder failed: {e}")
        result["status"] = "error"
        return result

    # 1. Total execution time
    try:
        resp = sdk.get_total_execution_time(run_dir)
        if resp.success and resp.data is not None:
            result["total_execution_time_us"] = resp.data.total_seconds() * 1e6
        else:
            result["errors"].append(f"get_total_execution_time: {resp.status_message}")
    except Exception as e:
        result["errors"].append(f"get_total_execution_time: {e}")

    # 2. Performance metrics (summary + operators)
    try:
        # Renamed in dlanalyzer: get_performance_metrics -> get_performance_summary.
        # Same SdkResponse[PerformanceMetricsResult] (.summary / .operators).
        resp = sdk.get_performance_summary(run_dir)
        if resp.success and resp.data is not None:
            metrics = resp.data
            if hasattr(metrics, "summary") and metrics.summary is not None:
                recs = metrics.summary.to_dict(orient="records")
                for r in recs:
                    r.pop("report_id", None)
                result["performance_summary"] = recs
            if hasattr(metrics, "operators") and metrics.operators is not None:
                recs = metrics.operators.to_dict(orient="records")
                for r in recs:
                    r.pop("report_id", None)
                result["operator_metrics"] = recs
        else:
            result["errors"].append(f"get_performance_summary: {resp.status_message}")
    except Exception as e:
        result["errors"].append(f"get_performance_summary: {e}")

    # 3. Timing dataframe (per-layer/per-op timing)
    try:
        resp = sdk.get_timing_dataframe(run_dir)
        if resp.success and resp.data is not None:
            df = resp.data
            for col in [
                "Execution Time.us",
                "Start Time (us)",
                "End Time (us)",
                "Execution Time.Cycles",
                "Start Cycle",
                "End Cycle",
            ]:
                if col in df.columns:
                    df[col] = df[col].apply(
                        lambda x: float(x) if x and str(x).strip() else 0.0
                    )
            records = df.to_dict(orient="records")
            for r in records:
                r.pop("folder_path", None)
                r.pop("report_id", None)
            result["timing_data"] = records
        else:
            result["errors"].append(f"get_timing_dataframe: {resp.status_message}")
    except Exception as e:
        result["errors"].append(f"get_timing_dataframe: {e}")

    # 4. Per-model summary. The old sdk.get_summary_data(run_dir) is gone;
    #    the replacement is a *view accessor* that takes the response from
    #    get_performance_summary and returns PerformanceSummary objects whose
    #    fields are getter methods (get_average_npu_time_usec(), ...).
    try:
        resp = sdk.get_performance_summary(run_dir)
        if resp.success:
            summaries = sdk.get_performance_summaries(resp)

            def g(s, name, default):
                fn = getattr(s, f"get_{name}", None)
                if fn is None:
                    return default
                try:
                    v = fn()
                except Exception:
                    return default
                return default if v is None else v

            result["summary_data"] = [
                {f: g(s, f, d) for f, d in SUMMARY_FIELDS}
                for s in summaries.get_summaries()
            ]
        else:
            result["errors"].append(f"get_performance_summaries: {resp.status_message}")
    except Exception as e:
        result["errors"].append(f"get_performance_summaries: {e}")

    # Cleanup
    try:
        sdk.close_folder(run_dir)
    except Exception:
        pass
    try:
        sdk.close()
    except Exception:
        pass

    if not result["errors"]:
        del result["errors"]

    return result


# ---------------------------------------------------------------------------
# Output modes
# ---------------------------------------------------------------------------


def compact_output(data):
    """Compact summary without per-layer timing_data."""
    compact = {
        "run_dir": data.get("run_dir", ""),
        "status": data.get("status", ""),
        "total_execution_time_us": data.get("total_execution_time_us"),
    }
    if "errors" in data:
        compact["errors"] = data["errors"]
    if "performance_summary" in data:
        compact["performance_summary"] = data["performance_summary"]
    if "operator_metrics" in data:
        compact["operator_metrics"] = data["operator_metrics"]
    if "summary_data" in data:
        stripped = []
        for s in data["summary_data"]:
            stripped.append({k: v for k, v in s.items() if k != "npuOperatorBreakdown"})
        compact["summary_data"] = stripped
    if "timing_data" in data:
        td = data["timing_data"]
        npu = [t for t in td if t.get("timeline") != "CPU"]
        compact["timing_data_summary"] = {
            "total_entries": len(td),
            "npu_entries": len(npu),
            "cpu_entries": len(td) - len(npu),
        }
    return compact


# Report files `vaiprofile --generate-profile-report` writes into merged_results/.
CAUSE_CSV = "model_performance_cause.csv"
GIST_CSV = "model_performance_gist.csv"

# Report column -> output key; the keys match the MCP tool get_compute_io_bound.
CAUSE_COLUMNS = {
    "AIE Layer ID": "layer_id",
    "Kernels": "kernel",
    "Boundness": "boundness",
    "IFM/WTS": "limiting_tensor",
    "Cause": "cause",
    "% of Core Stalls over Total NPU Cycles": "core_stall_pct",
}
GIST_COLUMNS = {
    "Layer Cycles": "layer_cycles",
    "Compute Cycles": "compute_cycles",
    "Core Stalls": "core_stalls",
    "Memory Stalls": "memory_stalls",
    "IFM Strv": "ifm_starvation",
    "WTS Strv": "wts_starvation",
}


def _make_report(run_dir):
    """Turn a raw board run into the profiling artifacts. None on success, else why.

    A board run only drops dtrace dumps. Two host-side commands decode them,
    and both write relative to the current directory, so cwd is set to run_dir.
    """
    import glob
    import subprocess

    def sh(cmd):
        """Run it; return None on success or the last line of output on failure."""
        p = subprocess.run(
            cmd, cwd=run_dir, capture_output=True, text=True, check=False
        )
        if p.returncode == 0:
            return None
        tail = (p.stderr or p.stdout or "").strip().splitlines()
        return f"{cmd[0]}: {tail[-1] if tail else 'failed'}"

    zips = sorted(glob.glob(os.path.join(run_dir, "vai_profile*.zip")))
    if not zips:
        # Only proceed when control instrumentation actually ran. Both commands
        # below MOVE files around, so on a run without dtrace dumps they cannot
        # help and would reorganize the directory for nothing.
        if not glob.glob(os.path.join(run_dir, "dtrace_dump_*")):
            return "no dtrace_dump_* in this run: it was not instrumented"
        err = sh(["vaiprofile-collect-data", run_dir])
        if err:
            return err
        zips = sorted(glob.glob(os.path.join(run_dir, "vai_profile*.zip")))
    if not zips:
        return "vaiprofile-collect-data produced no vai_profile*.zip"
    return sh(["vaiprofile", "--generate-profile-report", run_dir] + zips)


def _find_report(run_dir):
    """Directory holding the merged boundness report under run_dir, or None.

    Usually <run_dir>/analyze_multiple_runs/merged_results; some capture
    pipelines nest it one level deeper, so search for it.
    """
    import glob

    hits = glob.glob(
        os.path.join(glob.escape(run_dir), "**", "merged_results", CAUSE_CSV),
        recursive=True,
    )
    return os.path.dirname(min(hits, key=len)) if hits else None


def _number(text):
    """int or float of a report cell; None when blank or not a number."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return int(value) if value.is_integer() else value


def _read_report_csv(path, columns):
    """Rows of a model_performance_*.csv, keyed by output name.

    The header spans three rows (group, stamp, column name); data rows start
    with the integer layer ID. A gist's "Total NPU Cycles" row is returned
    under the None key.
    """
    import csv

    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if len(rows) < 3:
        return [], None
    names = [
        (low or top).strip() for top, low in zip(rows[0] + [""] * len(rows[2]), rows[2])
    ]
    index = {}
    for i, name in enumerate(names):
        if name in columns and columns[name] not in index:
            index[columns[name]] = i  # first stamp when a column repeats
    layers, total = [], None
    for row in rows[3:]:
        if not row or not row[0].strip():
            continue
        if row[0].strip() == "Total NPU Cycles":
            total = (
                _number(row[index["layer_cycles"]]) if "layer_cycles" in index else None
            )
            continue
        if _number(row[0]) is None:
            continue
        rec = {}
        for key, i in index.items():
            cell = row[i].strip() if i < len(row) else ""
            num = _number(cell)
            rec[key] = num if num is not None else (cell or None)
        layers.append(rec)
    return layers, total


def _count(layers, key):
    counts = {}
    for x in layers:
        if x.get(key):
            counts[x[key]] = counts.get(x[key], 0) + 1
    return counts


def _read_boundness(report_dir):
    """Per-layer verdict from the cause report, joined with the gist cycles."""
    layers, _ = _read_report_csv(os.path.join(report_dir, CAUSE_CSV), CAUSE_COLUMNS)
    gist_path = os.path.join(report_dir, GIST_CSV)
    total = None
    if os.path.isfile(gist_path):
        gist, total = _read_report_csv(
            gist_path, {"AIE Layer ID": "layer_id", **GIST_COLUMNS}
        )
        by_id = {g["layer_id"]: g for g in gist}
        for x in layers:
            x.update(
                {
                    k: v
                    for k, v in by_id.get(x["layer_id"], {}).items()
                    if k != "layer_id"
                }
            )
        if total is None:
            total = sum(x.get("layer_cycles") or 0 for x in layers) or None
    for x in layers:
        if total and isinstance(x.get("layer_cycles"), (int, float)):
            x["cycles_pct"] = round(100.0 * x["layer_cycles"] / total, 4)
    return {
        "report": report_dir,
        "total_count": len(layers),
        "boundness_counts": _count(layers, "boundness"),
        "cause_counts": _count(layers, "cause"),
        "limiting_tensor_counts": _count(layers, "limiting_tensor"),
        "total_cycles": total,
        "layers": layers,
    }


def boundness_data(run_dir):
    """Per layer: compute-bound or I/O-bound, and therefore kernel or tiling.

    Reads the report `vaiprofile --generate-profile-report` writes, generating
    it first from the run's dtrace dumps when it is missing. Needs one board
    run compiled with ai_analyzer_enhanced_profiling and run with
    "aie_tile": "compute_io_bound".
    """
    out = {"run_dir": run_dir, "layers": []}
    try:
        report = _find_report(run_dir)
        why = None
        if report is None:
            why = _make_report(run_dir)
            report = _find_report(run_dir)
        if report is None:
            out["error"] = (
                f"No {CAUSE_CSV} under {run_dir}: {why or 'vaiprofile wrote no report'}. "
                "The run needs to be compiled with "
                '"ai_analyzer_enhanced_profiling": ["control_instrumentation"] and '
                'run on the board with "aie_tile": "compute_io_bound".'
            )
            return out
        out = {"run_dir": run_dir, **_read_boundness(report)}
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    if not out["layers"]:
        out["error"] = f"{os.path.join(report, CAUSE_CSV)} lists no layers"
    return out


def query_data(data, query_filter):
    """Filter timing_data entries by name/type pattern."""
    import re

    results = []
    for t in data.get("timing_data", []):
        name = str(t.get("Name", "") or "")
        op_type = str(t.get("Type", "") or "")
        try:
            hit = re.search(query_filter, name, re.IGNORECASE) or re.search(
                query_filter, op_type, re.IGNORECASE
            )
        except re.error:
            hit = (
                query_filter.lower() in name.lower()
                or query_filter.lower() in op_type.lower()
            )
        if hit:
            results.append(
                {
                    "timeline": t.get("timeline", ""),
                    "Name": name,
                    "Type": op_type,
                    "Execution Time.us": t.get("Execution Time.us", 0),
                    "Execution Time.Cycles": t.get("Execution Time.Cycles", 0),
                    "Start Time (us)": t.get("Start Time (us)", 0),
                    "End Time (us)": t.get("End Time (us)", 0),
                }
            )
    total_us = sum(float(r.get("Execution Time.us", 0) or 0) for r in results)
    return {
        "query": query_filter,
        "matches": len(results),
        "total_execution_time_us": total_us,
        "entries": results,
    }


def top_n_data(data, n, clock_mhz):
    """Return the top-N slowest individual NPU nodes by cycle count."""
    if n <= 0:
        raise ValueError(f"top_n_data: n must be > 0, got {n}")

    def _cycles(t):
        return float(t.get("Execution Time.Cycles", 0) or 0)

    npu = [t for t in data.get("timing_data", []) if t.get("timeline") != "CPU"]
    # Sort without mutating caller-owned dicts (us field is often 0 for NPU entries).
    npu_sorted = sorted(npu, key=_cycles, reverse=True)
    entries = []
    for t in npu_sorted[:n]:
        cycles = _cycles(t)
        entries.append(
            {
                "Name": str(t.get("Name", "") or ""),
                "Type": str(t.get("Type", "") or ""),
                "Execution Time.Cycles": cycles,
                "Approx Time.us": cycles / clock_mhz if clock_mhz > 0 else 0,
            }
        )
    total_cycles = sum(_cycles(t) for t in npu)
    top_cycles = sum(e["Execution Time.Cycles"] for e in entries)
    return {
        "top": n,
        "shown": len(entries),
        "total_npu_entries": len(npu),
        "top_cycles": top_cycles,
        "total_npu_cycles": total_cycles,
        "top_pct": (top_cycles / total_cycles * 100) if total_cycles > 0 else 0,
        "clock_mhz": clock_mhz,
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# Human-readable formatters
# ---------------------------------------------------------------------------


def _fmt_us(us):
    """Format microseconds into the most readable unit."""
    if us <= 0:
        return "0"
    if us < 1:
        return f"{us * 1000:.0f} ns"
    if us < 1000:
        return f"{us:.1f} us"
    if us < 1_000_000:
        return f"{us / 1000:.2f} ms"
    return f"{us / 1_000_000:.3f} s"


def format_human_report(data):
    """Format extracted data as a human-readable text report."""
    W = 78
    lines = []
    lines.append("=" * W)
    lines.append("  VAIML Performance Report (AI Analyzer)")
    lines.append("=" * W)
    lines.append(f"  Run directory: {data.get('run_dir', '?')}")

    total_us = data.get("total_execution_time_us", 0) or 0
    perf_summary = data.get("performance_summary", []) or []

    # Lead with NPU Compute -- the optimization target.
    # The host-side "Kernel Launch Window" (in the host profiling block below)
    # also includes DMA setup/teardown and runtime sync, so it is NOT the
    # number to optimize for kernel or custom-op work.
    for s in perf_summary:
        npu_us = s.get("average_npu_time_usec", 0) or 0
        inf_us = s.get("average_inference_time_usec", 0) or 0
        npu_pct = (npu_us / inf_us * 100) if inf_us > 0 else 0
        lines.append(
            f"  NPU Compute (target): {_fmt_us(npu_us)}"
            f" ({npu_pct:.1f}% of inference)"
        )
        inf_count = s.get("inference_count", 0) or 0
        per_inf_us = (total_us / inf_count) if inf_count else total_us
        lines.append(f"  Total inference time: {_fmt_us(per_inf_us)} (per inference)")
        lines.append(
            f"  Total time (all runs): {_fmt_us(total_us)}"
            f" across {inf_count} inferences"
        )
        lines.append(f"  Clock frequency:      {s.get('clock_freq_mhz', '?')} MHz")

    if not perf_summary:
        lines.append(f"  Total time (all runs): {_fmt_us(total_us)}")

    # Host profiling
    host_ops = [
        o
        for o in data.get("operator_metrics", [])
        if o.get("category") == "host_profiling"
    ]
    if host_ops:
        lines.append("")
        lines.append("--- Host Profiling Breakdown ---")
        lines.append(f"  {'Phase':<45} {'Time':>10} {'%':>8}")
        lines.append(f"  {'-' * 45} {'-' * 10} {'-' * 8}")
        for o in host_ops:
            display_name = o["name"]
            if display_name == "Kernel Execution":
                display_name = "Kernel Launch Window (host view)"
            lines.append(
                f"  {display_name:<45} {_fmt_us(o['value_usec']):>10}"
                f" {o.get('percent', ''):>8}"
            )

    # NPU operators
    npu_ops = [
        o for o in data.get("operator_metrics", []) if o.get("category") == "npu"
    ]
    if npu_ops:
        lines.append("")
        lines.append("--- NPU Operator Breakdown ---")
        lines.append(
            f"  {'Operator':<40} {'Count':>5} {'Total':>10}" f" {'%':>8} {'Avg/op':>10}"
        )
        lines.append(f"  {'-' * 40} {'-' * 5} {'-' * 10} {'-' * 8} {'-' * 10}")
        for o in npu_ops:
            name = o.get("name", "")
            count = o.get("count", 1) or 1
            value_us = o.get("value_usec", 0) or 0
            avg_us = value_us / count
            lines.append(
                f"  {name:<40} {count:>5} {_fmt_us(value_us):>10}"
                f" {o.get('percent', ''):>8}"
                f" {_fmt_us(avg_us):>10}"
            )

    # Model stats
    for s in data.get("summary_data", []):
        gmacs = s.get("totalGmacs", 0) or 0
        if gmacs > 0:
            lines.append("")
            lines.append("--- Model Stats ---")
            lines.append(f"  Total GMACs:        {gmacs:.3f}")
            lines.append(f"  Available GMACs:    {s.get('availableGmacs', 0):.1f}")
            lines.append(f"  GMACs/sec:          {s.get('gmacsPerSecond', 0):,.1f}")

    if data.get("errors"):
        lines.append("")
        lines.append("--- Warnings ---")
        for e in data["errors"]:
            lines.append(f"  ! {e}")

    lines.append("")
    lines.append("=" * W)
    return "\n".join(lines)


def format_human_query(query_result, clock_mhz=1800):
    """Format query results as human-readable text."""
    W = 78
    lines = []
    lines.append("=" * W)
    lines.append(f"  Query: \"{query_result['query']}\"")
    lines.append(f"  Matches: {query_result['matches']}")
    lines.append("=" * W)

    entries = query_result.get("entries", [])
    if not entries:
        lines.append("  No matching entries found.")
        lines.append("=" * W)
        return "\n".join(lines)

    lines.append(f"  {'Name':<35} {'Type':<30} {'Cycles':>10} {'~Time':>10}")
    lines.append(f"  {'-' * 35} {'-' * 30} {'-' * 10} {'-' * 10}")
    total_cycles = 0
    for e in entries:
        name = e.get("Name", "")
        if len(name) > 35:
            name = name[:32] + "..."
        op_type = e.get("Type", "")
        if len(op_type) > 30:
            op_type = op_type[:27] + "..."
        cycles = float(e.get("Execution Time.Cycles", 0) or 0)
        total_cycles += cycles
        approx_us = cycles / clock_mhz if clock_mhz > 0 else 0
        lines.append(
            f"  {name:<35} {op_type:<30} {cycles:>10,.0f}" f" {_fmt_us(approx_us):>10}"
        )

    total_approx_us = total_cycles / clock_mhz if clock_mhz > 0 else 0
    lines.append(f"  {'-' * 35} {'-' * 30} {'-' * 10} {'-' * 10}")
    lines.append(
        f"  {'TOTAL':<35} {'':<30} {total_cycles:>10,.0f}"
        f" {_fmt_us(total_approx_us):>10}"
    )
    lines.append("")
    lines.append(f"  (Times estimated from cycles at {clock_mhz} MHz)")
    lines.append("=" * W)
    return "\n".join(lines)


def format_human_top(top_result):
    """Format top-N results as human-readable text."""
    W = 78
    clock_mhz = top_result.get("clock_mhz", 1800)
    lines = []
    lines.append("=" * W)
    lines.append(
        f"  Top {top_result['shown']} slowest NPU nodes"
        f" (of {top_result['total_npu_entries']} total)"
    )
    lines.append("=" * W)

    entries = top_result.get("entries", [])
    if not entries:
        lines.append("  No NPU timing entries found.")
        lines.append("=" * W)
        return "\n".join(lines)

    lines.append(f"  {'#':>3} {'Name':<35} {'Type':<22} {'Cycles':>10} {'~Time':>10}")
    lines.append(f"  {'-' * 3} {'-' * 35} {'-' * 22} {'-' * 10} {'-' * 10}")
    for i, e in enumerate(entries, 1):
        name = e.get("Name", "")
        if len(name) > 35:
            name = name[:32] + "..."
        op_type = e.get("Type", "")
        if len(op_type) > 22:
            op_type = op_type[:19] + "..."
        cycles = e.get("Execution Time.Cycles", 0)
        approx_us = e.get("Approx Time.us", 0)
        lines.append(
            f"  {i:>3} {name:<35} {op_type:<22} {cycles:>10,.0f}"
            f" {_fmt_us(approx_us):>10}"
        )

    top_cycles = top_result.get("top_cycles", 0)
    total_cycles = top_result.get("total_npu_cycles", 0)
    top_us = top_cycles / clock_mhz if clock_mhz > 0 else 0
    total_us = total_cycles / clock_mhz if clock_mhz > 0 else 0
    lines.append(f"  {'-' * 3} {'-' * 35} {'-' * 22} {'-' * 10} {'-' * 10}")
    lines.append(
        f"  {'':>3} {'TOP TOTAL':<35} {'':<22} {top_cycles:>10,.0f}"
        f" {_fmt_us(top_us):>10}"
    )
    lines.append(
        f"  {'':>3} {'ALL NPU':<35} {'':<22} {total_cycles:>10,.0f}"
        f" {_fmt_us(total_us):>10}"
    )
    pct = top_result.get("top_pct", 0)
    lines.append(
        f"\n  Top {top_result['shown']} nodes account for"
        f" {pct:.1f}% of total NPU cycles"
    )
    lines.append(f"  (Times estimated from cycles at {clock_mhz} MHz)")
    lines.append("=" * W)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Selection / rendering (shared by the CLI and library callers)
# ---------------------------------------------------------------------------

DEFAULT_CLOCK_MHZ = 1800


def clock_mhz_from(data, default=DEFAULT_CLOCK_MHZ):
    """Return the clock reported in *data*, or *default* if it reports none."""
    for s in data.get("performance_summary", []):
        if s.get("clock_freq_mhz"):
            return s["clock_freq_mhz"]
    return default


def build_output(data, top=None, query=None, compact=False, clock_mhz=None):
    """Apply the CLI's view selection to *data* and return the chosen view.

    The precedence is the CLI's: --top, then --query, then --compact, else the
    full extraction. Exposed so a library caller gets the same shaping without
    going through argparse.
    """
    if clock_mhz is None:
        clock_mhz = clock_mhz_from(data)
    if top is not None:
        return top_n_data(data, top, clock_mhz)
    if query:
        return query_data(data, query)
    if compact:
        return compact_output(data)
    return data


def render_human(output, top=None, query=None, clock_mhz=DEFAULT_CLOCK_MHZ):
    """Render *output* (from `build_output`) as text, matching --human.

    Pass the same *top* / *query* used to build it so the right formatter runs.
    """
    if top is not None:
        return format_human_top(output)
    if query:
        return format_human_query(output, clock_mhz)
    return format_human_report(output)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def format_human_boundness(r):
    if r.get("error"):
        return f"{r['error']}\n"
    L = [f"Boundness  ({r['report']})", ""]
    L.append(
        f"  {'layer':>5}  {'kernel':<34} {'bound':<8} {'tensor':<6} "
        f"{'cycles':>10} {'%cycles':>8}  cause"
    )
    for x in r["layers"]:
        cycles = x.get("layer_cycles")
        pct = x.get("cycles_pct")
        L.append(
            f"  {x['layer_id']:>5}  {str(x.get('kernel', ''))[:34]:<34} "
            f"{str(x.get('boundness', '')):<8} {str(x.get('limiting_tensor', '')):<6} "
            f"{cycles if cycles is not None else '':>10} "
            f"{f'{pct:.1f}' if pct is not None else '':>8}  {x.get('cause', '')}"
        )
    L.append("")
    counts = ", ".join(f"{k}: {v}" for k, v in r["boundness_counts"].items())
    L.append(
        f"  {r['total_count']} layers ({counts}), {r['total_cycles']} total NPU cycles"
    )
    L.append("  Compute -> optimize the kernel.   I/O -> optimize the tiling.")
    return "\n".join(L)


def build_parser():
    """Return the CLI parser, so callers can extend or introspect it."""
    parser = argparse.ArgumentParser(
        description="Extract VAIML performance data using AI Analyzer SDK",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  %(prog)s /path/to/run --compact --human          Full summary
  %(prog)s /path/to/run --top 20 --human           Top 20 slowest nodes
  %(prog)s /path/to/run --query "mydomain" --human  Custom ops only
  %(prog)s /path/to/run --query "Conv" --human      Convolution layers
  %(prog)s /path/to/run --boundness --human         Compute-bound vs I/O-bound, per layer
  %(prog)s /path/to/run --compact --human -o p.json  Human + JSON""",
    )
    parser.add_argument("run_dir", help="Directory with profiling outputs")
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Write JSON to this file (human-readable still goes to stdout)",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Compact summary (aggregated metrics, no per-layer data)",
    )
    parser.add_argument(
        "--query",
        type=str,
        default=None,
        help="Filter timing entries by name/type pattern (regex or substring)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=None,
        metavar="N",
        help="Show top N slowest individual NPU nodes (must be a positive integer)",
    )
    parser.add_argument(
        "--boundness",
        action="store_true",
        help="Per layer: compute-bound or I/O-bound (needs a control-instrumentation run)",
    )
    parser.add_argument(
        "--human",
        action="store_true",
        help="Human-readable output to stdout (combine with -o for JSON too)",
    )
    return parser


def main(argv=None):
    """CLI entry point. ``argv`` defaults to ``sys.argv[1:]``.

    Returns a process exit code instead of raising, so it can be called
    in-process (tests, wrappers) as well as from ``__main__``.
    """

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.top is not None and args.top <= 0:
        parser.error(f"--top must be a positive integer, got {args.top}")

    if not os.path.isdir(args.run_dir):
        print(f"Error: {args.run_dir} is not a directory", file=sys.stderr)
        return 1

    if args.boundness:
        result = boundness_data(args.run_dir)
        if args.human:
            print(format_human_boundness(result))
        if args.output or not args.human:
            text = json.dumps(result, indent=2, default=str)
            if args.output:
                with open(args.output, "w") as f:
                    f.write(text)
            else:
                print(text)
        return 1 if result.get("error") else 0

    resolved = resolve_run_dir(args.run_dir)
    if resolved != args.run_dir:
        print(
            f"Note: using {resolved} (the merged report under the directory given)",
            file=sys.stderr,
        )

    try:
        data = extract_performance_data(resolved)
    except ImportError as e:
        print(
            f"Error: dlanalyzer SDK not available ({e}). "
            "Enable the Ryzen AI virtual environment first.",
            file=sys.stderr,
        )
        return 1
    except Exception as e:
        print(f"Error extracting performance data: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 1

    clock_mhz = clock_mhz_from(data)
    output = build_output(
        data,
        top=args.top,
        query=args.query,
        compact=args.compact,
        clock_mhz=clock_mhz,
    )

    output_json = json.dumps(output, indent=2, default=str)

    if args.human:
        print(render_human(output, top=args.top, query=args.query, clock_mhz=clock_mhz))
        if args.output:
            with open(args.output, "w") as f:
                f.write(output_json)
            print(f"\nJSON written to {args.output}", file=sys.stderr)
    elif args.output:
        with open(args.output, "w") as f:
            f.write(output_json)
        print(f"Written to {args.output}", file=sys.stderr)
    else:
        print(output_json)

    return 0


if __name__ == "__main__":
    sys.exit(main())
