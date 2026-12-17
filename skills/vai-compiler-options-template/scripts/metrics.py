# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""The metrics an optimization run can rank its iterations by.

A ``Metric`` names the ``IterationRecord`` field that stores it (``None`` for a
metric kept only in ``IterationRecord.extra_metrics``), says whether higher is
better, and reads its value off the artifacts of one iteration. ``Ledger``
ranks and stops through ``REGISTRY``, read at call time, so a metric added
later with ``register`` (operator-count offload, say) ranks like the built-in
ones without a ledger change, and the fields of older ledgers keep their
meaning.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IterationArtifacts:
    """What one iteration left behind, as the metrics read it.

    ``compile_depth`` is the depth that actually ran, which is ``"full"`` when
    a capability probe fell back to a complete compile.
    """

    compile_depth: str
    probe: Mapping[str, Any] | None  # compile_probe.json
    # The final pass summary's GOPs-offloaded percentage, read by the caller
    # with the profile's SUMMARY_PATTERNS["offloaded_gops_pct"].
    offloaded_gops_pct: float | None
    sdk_timing: Mapping[str, Any] | None  # sdk_timing.json
    model_node_count: int | None  # ONNX nodes of the model


@dataclass(frozen=True)
class Metric:
    name: str
    field: str | None
    higher_is_better: bool
    extract: Callable[[IterationArtifacts], float | None]
    # Measured by the board run after a full compile, so a run with this
    # objective needs a board and full compiles.
    needs_board: bool = False
    # Run-to-run noise: two values closer than ``band(best)`` rank as equal.
    band_abs: float = 0.0
    band_rel: float = 0.0

    def band(self, best: float) -> float:
        """How far a value may lie from *best* and still rank as equal."""
        return self.band_abs + self.band_rel * abs(best)

    def value(self, record: Any) -> float | None:
        """The record's ``field`` when set, else its ``extra_metrics`` entry."""
        raw = None if self.field is None else getattr(record, self.field, None)
        if raw is None:
            raw = record.extra_metrics.get(self.name)
        return None if raw is None else float(raw)


REGISTRY: dict[str, Metric] = {}
# Deprecated objective names, each read as the metric it maps to. A
# run_settings.json or run identity written before the rename still loads.
ALIASES: dict[str, str] = {"latency": "e2e_latency"}


def register(metric: Metric) -> None:
    if metric.name in REGISTRY:
        raise ValueError(f"metric {metric.name!r} is already registered")
    REGISTRY[metric.name] = metric


def canonical_objective(name: str) -> str:
    """*name*, or the metric it is a deprecated alias of."""
    return ALIASES.get(name, name)


def canonical_objectives(names: Sequence[str]) -> list[str]:
    """*names* in their order, each alias replaced by its metric."""
    return [canonical_objective(name) for name in names]


def get_metric(name: str) -> Metric:
    try:
        return REGISTRY[canonical_objective(name)]
    except KeyError:
        known = ", ".join(sorted(REGISTRY))
        raise ValueError(f"unknown metric {name!r}; known metrics: {known}") from None


def board_objectives(objectives: Sequence[str]) -> list[str]:
    """The *objectives* the board run measures, in their order; a name that
    is no metric is left out."""
    return [
        name
        for name in canonical_objectives(objectives)
        if name in REGISTRY and REGISTRY[name].needs_board
    ]


def _compile_score(artifacts: IterationArtifacts) -> float | None:
    probe = artifacts.probe
    return 1.0 if probe is not None and probe.get("status") == "ok" else 0.0


def capability_unsupported(capability: Mapping[str, Any]) -> list[str] | None:
    """The nodes a capability probe's result *capability* rejects, ``None``
    when it names none."""
    # get_capability_v5 writes aie_unsupported_original_ops to its JSON and
    # returns unsupported_ops; v4 returned unsupported_nodes.
    for key in ("aie_unsupported_original_ops", "unsupported_ops", "unsupported_nodes"):
        unsupported = capability.get(key)
        if isinstance(unsupported, list):
            return [str(name) for name in unsupported]
    return None


def _supported_ops_pct(artifacts: IterationArtifacts) -> float | None:
    """A capability probe's offload: its ``offload_estimate``, the GOPs share
    before the node share, else the % of nodes it did not reject."""
    if artifacts.probe is None:
        return None
    estimate = artifacts.probe.get("offload_estimate") or {}
    for key in ("gops_pct", "ops_pct"):
        if isinstance(estimate.get(key), (int, float)):
            return float(estimate[key])
    nodes = artifacts.model_node_count
    if nodes is None or nodes <= 0:
        return None
    capability = (artifacts.probe.get("flexml_lite") or {}).get("capability") or {}
    unsupported = capability_unsupported(capability)
    if unsupported is None:
        return None
    pct = 100.0 * (1.0 - len(unsupported) / nodes)
    return round(min(100.0, max(0.0, pct)), 3)


def _offload_pct(artifacts: IterationArtifacts) -> float | None:
    if artifacts.compile_depth == "capability":
        return _supported_ops_pct(artifacts)
    return artifacts.offloaded_gops_pct


def _board_e2e_usec(artifacts: IterationArtifacts) -> float | None:
    timing = artifacts.sdk_timing
    if timing is None or timing.get("sdk_status") != "OK":
        return None
    usec = timing.get("board_e2e_usec")
    return None if usec is None else float(usec)


def _board_npu_usec(artifacts: IterationArtifacts) -> float | None:
    """NPU device time for the full input batch, excluding host work."""
    timing = artifacts.sdk_timing
    if timing is None or timing.get("sdk_status") != "OK":
        return None
    ms = timing.get("npu_inference_ms")
    if (
        isinstance(ms, bool)
        or not isinstance(ms, (int, float))
        or not math.isfinite(ms)
    ):
        return None
    return round(ms * 1000, 3)


register(Metric("compile", "compiled", True, _compile_score))
# Offloads within 0.05 percentage points are equal.
register(Metric("offload", "npu_offload_pct", True, _offload_pct, band_abs=0.05))
# End-to-end time: host pre/post-processing plus the NPU. Board times within
# 2% of each other are equal: the host part alone varies by more from one
# run to the next.
register(
    Metric(
        "e2e_latency",
        "board_inference_usec",
        False,
        _board_e2e_usec,
        needs_board=True,
        band_rel=0.02,
    )
)
register(
    Metric(
        "npu_latency",
        "npu_inference_usec",
        False,
        _board_npu_usec,
        needs_board=True,
        band_rel=0.02,
    )
)
