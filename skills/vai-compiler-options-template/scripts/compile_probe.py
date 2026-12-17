#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Compile or partition-stage probe with structured, user-facing failure reports.

Usage:
  python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_probe.py" <model.onnx> \\
    --config <ep_config.json> \\
    --product-profile <entry skill>/scripts/<product>_profile.py \\
    --mode capability|compile [--cache-dir DIR] [-o probe.json]

``--config`` is the product's EP config file. ``--product-profile`` is the calling
entry skill's product profile: it says where the config keeps its flags, names the
compiler's summaries and partitions, and runs the complete compile.

Fast mode (`capability`): the profile's complete compile, stopped after
partitioning. The probe writes a copy of the EP config beside it, with
``output_type`` ``partition-mlir`` and ``keep_outputs`` set in the flag section
and the device as written, runs ``compile_model`` on that copy, and removes it.
The compile skips the AIE compile, so it is faster, and it goes through the
product's EP like the complete one. It reads the model's ``get_capability_v5.json``
from the cache; the one under each partition directory (the profile's
``partition_prefix``) is skipped. Falls back to a full ORT compile, with ``fallback``
``capability-runtime-error`` in ``probe.json``, when that compile raises. A
capability result also has ``offload_estimate``
(``model_ops.capability_offload_estimate`` of the nodes it rejected), or
``offload_estimate_error`` saying why it has none.

Complete mode (`compile`): the profile's ``compile_model`` (full partition +
AIE compile through the product's EP). Marks the probe failed when the final
pass summary is missing, reports 0 offloaded ops, or any partition directory
lacks ``external_buffer_id.json`` — ORT can print "Compilation successful" after a
partition fell back to CPU. When the summary exists and some partitions
built, the failed probe also has ``partial`` (``partial_result``): the
summary's offload numbers and ``failed_partitions``, the partitions that
fell back to the CPU.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from config_flags import flag_section
from metrics import capability_unsupported
from model_ops import capability_offload_estimate
from product_profile import ProductProfile, ProfileError, load_profile

ERROR_LINE_RE = re.compile(r"^(ERROR|FATAL|error:|\[error\])", re.I)


def _tail_errors(path: Path, limit: int = 12) -> list[str]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    hits = [ln.strip() for ln in lines if ERROR_LINE_RE.search(ln.strip())]
    return hits[-limit:]


def _find_summary(cache_dir: Path, name: str) -> Path | None:
    for candidate in (cache_dir / "cache" / name, cache_dir / name):
        if candidate.is_file():
            return candidate
    return None


def final_summary_text(cache_dir: Path, profile: ProductProfile) -> str | None:
    """The text of the final pass summary (``profile.summary_files["final"]``)
    that the compile in *cache_dir* wrote, ``None`` without one."""
    path = _find_summary(cache_dir, profile.summary_files["final"])
    return None if path is None else path.read_text(encoding="utf-8", errors="replace")


def _read_summaries(cache_dir: Path, profile: ProductProfile) -> dict[str, Any]:
    out: dict[str, Any] = {}
    patterns = profile.summary_patterns
    for key in ("preliminary", "final"):
        name = profile.summary_files[key]
        p = _find_summary(cache_dir, name)
        if p is None:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        out[name] = text
        m = patterns["gops"].search(text)
        if m:
            out[f"{name}_gops"] = float(m.group(1))
            out[f"{name}_gops_pct"] = float(m.group(2))
        t = patterns["threshold"].search(text)
        if t:
            out["threshold_gops_percent_seen"] = int(t.group(1))
            out["subgraphs_below_threshold"] = int(t.group(2))
    return out


def _partition_dirs(cache_dir: Path, prefix: str) -> list[Path]:
    roots = [cache_dir / "cache", cache_dir]
    found: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if child.is_dir() and child.name.startswith(prefix):
                resolved = child.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(child)
    return found


def _has_external_buffer_id(partition: Path) -> bool:
    if (partition / "external_buffer_id.json").is_file():
        return True
    for pattern in ("*/external_buffer_id.json", "*/*/external_buffer_id.json"):
        if any(p.is_file() for p in partition.glob(pattern)):
            return True
    return False


def assess_compile_artifacts(
    cache_dir: Path, profile: ProductProfile
) -> dict[str, Any]:
    """Judge a completed compile from on-disk artifacts, not ORT's success print.

    Returns ``status`` ``ok`` or ``failed`` plus human-readable ``reasons``.
    """
    reasons: list[str] = []
    final_name = profile.summary_files["final"]
    final = _find_summary(cache_dir, final_name)
    if final is None:
        reasons.append(f"missing {final_name}")
    else:
        text = final.read_text(encoding="utf-8", errors="replace")
        ops_m = profile.summary_patterns["offloaded_ops"].search(text)
        gops_m = profile.summary_patterns["offloaded_gops"].search(text)
        ops = int(ops_m.group(1)) if ops_m else None
        gops = float(gops_m.group(1)) if gops_m else None
        # The summary rounds GOPs to 3 decimals, so a tiny model prints 0.000
        # GOPs offloaded at 100%; the operator count decides when it is there.
        if ops == 0 or (ops is None and gops == 0.0):
            reasons.append(f"0 offloaded ops in {final_name}")

    for part in _partition_dirs(cache_dir, profile.partition_prefix):
        if not _has_external_buffer_id(part):
            reasons.append(f"{part.name} lacks external_buffer_id.json")

    return {
        "status": "failed" if reasons else "ok",
        "reasons": reasons,
    }


def _number(pattern: re.Pattern[str], text: str, kind: type) -> Any:
    match = pattern.search(text)
    return None if match is None else kind(match.group(1))


def partial_result(cache_dir: Path, profile: ProductProfile) -> dict[str, Any] | None:
    """What a compile in *cache_dir* that left partitions on the CPU still
    offloaded, read from its final pass summary: the model's operators and
    those offloaded, the percentages of operators and GOPs offloaded, the
    summary's partitions on the NPU and executed on the CPU, and
    ``failed_partitions``, the partition directories without
    ``external_buffer_id.json``. A number the summary lacks is ``None``.

    ``None`` unless the summary exists and some but not all partitions have
    ``external_buffer_id.json``: such a compile stays failed, and its numbers
    never count as a compiled result.
    """
    final = _find_summary(cache_dir, profile.summary_files["final"])
    parts = _partition_dirs(cache_dir, profile.partition_prefix)
    failed = [part.name for part in parts if not _has_external_buffer_id(part)]
    if final is None or not failed or len(failed) == len(parts):
        return None
    text = final.read_text(encoding="utf-8", errors="replace")
    patterns = profile.summary_patterns
    return {
        "ops_total": _number(patterns["model_ops"], text, int),
        "ops_offloaded": _number(patterns["offloaded_ops"], text, int),
        "ops_offload_pct": _number(patterns["offloaded_ops_pct"], text, float),
        "gops_offload_pct": _number(patterns["offloaded_gops_pct"], text, float),
        "npu_partitions": _number(patterns["npu_partitions"], text, int),
        "cpu_partitions": _number(patterns["cpu_partitions"], text, int),
        "failed_partitions": failed,
    }


def _read_get_capability_json(
    cache_dir: Path, partition_prefix: str = ""
) -> dict[str, Any] | None:
    """The model's ``get_capability_v5.json`` under *cache_dir*, ``None`` without one.

    The compile also writes one per partition, in a directory whose name
    starts with *partition_prefix*. That one lists only what its own subgraph
    rejects and sorts before the model's, so it is skipped.
    """
    for p in sorted(cache_dir.rglob("get_capability_v5.json")):
        directories = p.relative_to(cache_dir).parent.parts
        if partition_prefix and any(
            name.startswith(partition_prefix) for name in directories
        ):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _unsupported_from_cache(cache_dir: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for p in sorted(cache_dir.rglob("aie_unsupported_original_ops_with_reasons.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(data, list):
            for item in data[:20]:
                if isinstance(item, dict):
                    rows.append(
                        {
                            "op": str(item.get("op_type") or item.get("name") or ""),
                            "reason": str(
                                item.get("reason") or item.get("Message") or ""
                            ),
                        }
                    )
    return rows


def build_failure_report(
    *,
    mode: str,
    cache_dir: Path,
    exception: str | None,
    component_errors: list[str],
    profile: ProductProfile,
) -> dict[str, Any]:
    preliminary = profile.summary_files["preliminary"]
    final = profile.summary_files["final"]
    summaries = _read_summaries(cache_dir, profile)
    cap = _read_get_capability_json(cache_dir, profile.partition_prefix)
    unsupported = _unsupported_from_cache(cache_dir)
    compile_log = cache_dir / "compile.log"
    log_errors = _tail_errors(compile_log)
    artifact = (
        assess_compile_artifacts(cache_dir, profile)
        if mode == "compile"
        else {"reasons": []}
    )

    evidence: list[dict[str, str]] = []
    if exception:
        evidence.append({"source": "exception", "line": exception[:500]})
    for line in component_errors:
        evidence.append({"source": "component_scan", "line": line})
    for line in log_errors:
        evidence.append({"source": str(compile_log), "line": line})
    for reason in artifact.get("reasons", []):
        evidence.append({"source": "compile_artifacts", "line": reason})

    user_parts: list[str] = []
    actionable: list[str] = []

    if summaries.get("subgraphs_below_threshold"):
        user_parts.append(
            f"{summaries['subgraphs_below_threshold']} partition(s) fell below the "
            f"{summaries.get('threshold_gops_percent_seen', '?')}% GOPs threshold and "
            "stayed on CPU — not necessarily unsupported ops."
        )
        actionable.append(
            "Lower the GOPs threshold in the compiler config or inspect "
            f"{preliminary} for the per-partition GOP split."
        )

    if unsupported:
        top = unsupported[0]
        user_parts.append(
            f"Unsupported on NPU: {top['op'] or 'unknown op'} — "
            f"{top['reason'][:200] or 'no reason string'}."
        )
        actionable.append(
            "Map the op/reason through offload_gap routes (fe/be/mllib/user-config)."
        )

    if component_errors:
        user_parts.append(
            "AIE compiler reported errors after the top level printed success — "
            "the subgraph likely fell back to CPU."
        )
        actionable.append("Open AIECompiler.log / aiecompiler-flexml.log under cache.")

    if artifact.get("reasons"):
        user_parts.append(
            "Compile artifacts show NPU offload did not complete: "
            + "; ".join(artifact["reasons"])
            + "."
        )
        actionable.append(
            "Treat the iteration as failed/partial; do not trust ORT "
            f"'Compilation successful' alone. Inspect {final} "
            f"and each {profile.partition_prefix}*/**/external_buffer_id.json."
        )

    if exception and not user_parts:
        user_parts.append(f"Compile raised: {exception[:300]}")

    if mode == "capability" and cap is not None:
        user_parts.append("get_capability JSON is present — fast probe completed.")

    status = "success"
    if exception or component_errors or artifact.get("reasons"):
        status = "failed"
    elif unsupported and mode == "capability":
        status = "capability_blocked"

    return {
        "status": status,
        "mode": mode,
        "user_message": " ".join(user_parts) if user_parts else "Compile finished.",
        "actionable": actionable,
        "evidence": evidence,
        "summaries": {
            k: v
            for k, v in summaries.items()
            if not k.endswith(".txt") and k != preliminary
        },
        "unsupported_ops_sample": unsupported[:5],
        "has_get_capability_json": cap is not None,
        "artifact_assessment": artifact if mode == "compile" else None,
    }


def _partition_mlir_config(
    config: Path, dest: Path, profile: ProductProfile
) -> str | None:
    """Copy *config* to *dest* with its flag section asking for ``partition-mlir``.

    The compile then stops after partitioning and keeps its outputs. The
    device stays as the config has it: the compile is the product's own, so it
    takes the same device ID as the complete one. The caller's file is left
    unchanged. Returns the device, ``None`` when the section names none.
    """
    data = json.loads(config.read_text(encoding="utf-8"))
    layout = profile.config_layout
    section = flag_section(data, layout)
    if section is None:
        raise ProfileError(
            f"config has no {layout.pass_plugin} pass to set output_type on"
        )
    updated = dict(section)
    updated["output_type"] = "partition-mlir"
    updated["keep_outputs"] = True
    for item in data["passes"]:
        if item.get("plugin") == layout.pass_plugin:
            item[layout.section] = updated
            break
    dest.write_text(json.dumps(data), encoding="utf-8")
    device = updated.get(layout.device_field)
    return None if device is None else str(device)


def run_capability_probe(
    model: Path,
    config: Path,
    cache_dir: Path,
    *,
    profile: ProductProfile,
    keep_cache: bool = False,
) -> dict[str, Any]:
    """The fast probe: the profile's complete compile, stopped at ``partition-mlir``.

    The compile gets a copy of *config* that sits beside it, because the compile
    reads the files next to its config, and that is removed afterwards. The
    result has ``available`` false and ``fallback`` ``capability-runtime-error``
    when that compile raises. It keeps the ``flexml_lite`` shape the loop reads:
    ``capability`` is the model's ``get_capability_v5.json``.
    """
    stamped = config.with_name(f"{config.stem}.partition-mlir{config.suffix}")
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        device = _partition_mlir_config(config, stamped, profile)
        profile.compile_model(model, stamped, cache_dir, keep_cache)
    except Exception as exc:  # noqa: BLE001
        return {
            "available": False,
            "fallback": "capability-runtime-error",
            "runtime_error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        stamped.unlink(missing_ok=True)

    written = _read_get_capability_json(cache_dir, profile.partition_prefix)
    return {
        "available": True,
        "flexml_device": device,
        "capability_api": "partition-mlir",
        "capability": written if written is not None else {},
    }


def _add_offload_estimate(
    result: dict[str, Any], model: Path, capability: dict[str, Any]
) -> None:
    """Store in *result* the ``offload_estimate`` of the nodes the capability
    probe *capability* rejected, or why there is none in
    ``offload_estimate_error``."""
    unsupported = capability_unsupported(capability.get("capability") or {})
    if unsupported is None:
        result["offload_estimate_error"] = "the capability result names no nodes"
        return
    try:
        result["offload_estimate"] = capability_offload_estimate(model, unsupported)
    except Exception as exc:  # noqa: BLE001
        # ModelLoadError, or an error of ONNX shape inference.
        result["offload_estimate_error"] = f"{type(exc).__name__}: {exc}"[:500]


def run_compile(
    model: Path,
    config: Path,
    cache_dir: Path,
    keep_cache: bool,
    profile: ProductProfile,
) -> None:
    profile.compile_model(model, config, cache_dir, keep_cache)


def execute_probe(
    *,
    model: Path,
    config: Path,
    cache_dir: Path,
    mode: str,
    keep_cache: bool,
    profile: ProductProfile,
) -> dict[str, Any]:
    """Run capability and/or compile and return the probe JSON payload."""
    result: dict[str, Any] = {
        "model": str(model.resolve()),
        "config": str(config.resolve()),
        "cache_dir": str(cache_dir.resolve()),
        "mode": mode,
    }

    exc: str | None = None
    component_errors: list[str] = []
    attempted_compile = False
    report_mode = mode
    try:
        if mode == "capability":
            cap = run_capability_probe(
                model, config, cache_dir, profile=profile, keep_cache=keep_cache
            )
            result["flexml_lite"] = cap
            if not cap.get("available"):
                result["fallback"] = cap["fallback"]
                if cap.get("runtime_error"):
                    result["capability_error"] = cap["runtime_error"]
                attempted_compile = True
                report_mode = "compile"
                run_compile(model, config, cache_dir, keep_cache, profile)
                result["status"] = "ok"
            else:
                result["status"] = "ok"
                _add_offload_estimate(result, model, cap)
        else:
            attempted_compile = True
            run_compile(model, config, cache_dir, keep_cache, profile)
    except Exception as e:  # noqa: BLE001
        exc = f"{type(e).__name__}: {e}"
        result["status"] = "error"

    try:
        component_errors = profile.scan_compile_errors(cache_dir)
    except Exception:  # noqa: BLE001
        pass

    result["failure_report"] = build_failure_report(
        mode=report_mode,
        cache_dir=cache_dir,
        exception=exc,
        component_errors=component_errors,
        profile=profile,
    )
    partial = partial_result(cache_dir, profile) if attempted_compile else None
    if partial is not None:
        result["partial"] = partial
    if result.get("status") == "error":
        return result
    if component_errors:
        result["status"] = "error"
        result["failure_report"]["status"] = "failed"
        return result
    if attempted_compile:
        assessment = assess_compile_artifacts(cache_dir, profile)
        result["artifact_assessment"] = assessment
        if assessment["status"] == "failed":
            result["status"] = "failed"
            result["failure_report"]["status"] = "failed"
        else:
            result["status"] = "ok"
        return result
    result["status"] = result.get("status") or "ok"
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument(
        "--config", type=Path, required=True, help="the product's EP config file"
    )
    ap.add_argument(
        "--product-profile",
        type=Path,
        required=True,
        help="product profile of the calling entry skill (e.g. its scripts/*_profile.py)",
    )
    ap.add_argument(
        "--mode",
        choices=("capability", "compile"),
        default="compile",
        help="capability=the compile stopped at partition-mlir; compile=full ORT compile",
    )
    ap.add_argument("--cache-dir", type=Path, default=None)
    ap.add_argument("--keep-cache", action="store_true")
    ap.add_argument("-o", "--output", type=Path)
    args = ap.parse_args()
    try:
        profile = load_profile(args.product_profile)
    except ProfileError as exc:
        ap.error(str(exc))

    cache_dir = args.cache_dir or Path(args.model.stem)
    result = execute_probe(
        model=args.model,
        config=args.config,
        cache_dir=cache_dir,
        mode=args.mode,
        keep_cache=args.keep_cache,
        profile=profile,
    )

    text = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(text + "\n")
    else:
        print(text)

    return 0 if result.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
