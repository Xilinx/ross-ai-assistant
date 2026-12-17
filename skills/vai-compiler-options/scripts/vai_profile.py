# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Vitis AI product profile for the compiler-options template.

``product_profile.load_profile`` of the ``vai-compiler-options-template`` skill
reads the module-level names below. Stdlib only: a profile imports nothing from
the template.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType
from typing import Any

NAME = "vai"

# Public, externally reachable source for the EP configuration fields. The
# in-repo vitisai_config_help draft is not shipped with the skill, so citing
# it would hand the user a path they cannot open.
CONFIG_DOC = "https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-config-file.html"

# The EP config file; each iteration writes one, and the run keeps the best one
# as best/vitisai_config.json.
CONFIG_FILE = "vitisai_config.json"

# The vaiml_config fields worth a compile. Fields that only steer the run --
# provider, cacheDir, cacheKey, config_file, encryptionKey, verbosity -- and
# the user-supplied device are left out: the catalog holds what may be tried.
CONFIG_FIELDS: list[dict[str, Any]] = [
    {
        "name": "target",
        "type": "str",
        "default": "AMD_AIE2_Nx4_Overlay",
        "description": "Hardware target/overlay to compile for.",
        "anchor": "",
    },
    {
        "name": "subgraphConfig",
        "type": "list[str]",
        "default": None,
        "description": "Per-subgraph configuration overrides for multi-target deployments.",
        "anchor": "",
    },
    {
        "name": "optimize_level",
        "type": "int",
        "default": 2,
        "description": "Optimization level 1/2/3. O3 applies more aggressive latency optimizations.",
        "anchor": "optimize-level",
    },
    {
        "name": "threshold_gops_percent",
        "type": "int",
        "default": 2,
        "description": (
            "VAIP drops partitions whose GOPs share is below this percent "
            "(0-100). Relative GOPs are not a proxy for E2E latency."
        ),
        "anchor": "threshold-gops-percent",
    },
    {
        "name": "dp_size",
        "type": "int",
        "default": 1,
        "description": "Data parallelism: replicate the model for concurrent requests.",
        "anchor": "dp-size",
    },
    {
        "name": "tp_size",
        "type": "int",
        "default": 0,
        "description": "Tensor parallelism: partition one inference across units (0 = auto).",
        "anchor": "tp-size",
    },
    {
        "name": "keep_outputs",
        "type": "bool",
        "default": False,
        "description": "Retain vaiml cache artifacts (MLIR, spilling CSV). Always true for this skill.",
        "anchor": "keep-outputs",
    },
    {
        "name": "enable_cache_file_io_in_mem",
        "type": "str",
        "default": "1",
        "description": (
            'Keep the compile cache\'s file I/O in memory; "0" writes the files, '
            'the spilling CSV included, to disk. Always "0" for this skill.'
        ),
        "anchor": "",
    },
    {
        "name": "preferred_data_storage",
        "type": "str",
        "default": "auto",
        "description": "Intermediate data layout: vectorized, unvectorized, or auto (compiler picks).",
        "anchor": "preferred-data-storage",
    },
]

# A vitisai_config.json keeps the flags in the vaiml_config dict of the VAIML
# partition pass; frontend flags are the tokens under fe_args or its alias
# fe_experiment.
CONFIG_LAYOUT: dict[str, Any] = {
    "pass_plugin": "vaip-pass_vaiml_partition",
    "section": "vaiml_config",
    "device_field": "device",
    "frontend_keys": ["fe_args", "fe_experiment"],
}

# Every compiled config keeps its outputs on disk: the MLIR and the spilling
# CSV are the evidence the template reads after a compile.
ANALYSIS_SETTINGS: dict[str, Any] = {
    "keep_outputs": True,
    "enable_cache_file_io_in_mem": "0",
}

# The Vitis AI EP converts fp32 to bf16 unless the config sets
# enable_f32_to_bf16_conversion false. The capability probe calls the compiler
# without the EP; without the same default, every op of an fp32 model is
# unsupported there, as the kernels take bf16 or fp16 only.
CAPABILITY_SETTINGS: dict[str, Any] = {"enable_f32_to_bf16_conversion": True}


def baseline_config(device: str) -> dict[str, Any]:
    """A new copy of the SKILL.md minimal baseline config for *device*."""
    return {
        "passes": [
            {"name": "init", "plugin": "vaip-pass_init"},
            {
                "name": "vaiml_partition",
                "plugin": "vaip-pass_vaiml_partition",
                "vaiml_config": {"device": device, "keep_outputs": True},
            },
        ],
        "target": "VAIML",
        "targets": [{"name": "VAIML", "pass": ["init", "vaiml_partition"]}],
    }


# Hand-offs the user may approve for a flag run; Vitis AI allows none.
ALLOWED_HANDOFFS: tuple[str, ...] = ()
# Hand-offs the template itself offers (no orchestrator descriptor).
TEMPLATE_HANDOFFS: tuple[str, ...] = ("vai-value-range-narrowing",)

# The bundled board runner a latency run uses unless the user supplies one.
BOARD_RUNNERS: tuple[str, ...] = ("run_on_board.py",)
BOARD_RUNNER_HINT = "provide your own board command or script"


def board_runner_options(device: str) -> tuple[str, ...]:
    """Board access is configured by the caller, not inferred from the device."""
    return ()


# --------------------------------------------------------------------------
# Relevance policy
# --------------------------------------------------------------------------
# The flag catalog page decides which flags exist; this policy only marks the
# ones never worth a compile, the ones that need the user's consent and the
# ones that work against an objective. Flags are TAGGED, never dropped, so the
# agent can still answer "why didn't you try X?" -- see the SKILL.md
# Transparency rule. `test_policy_names_all_exist_in_the_catalog` guards
# against a name here drifting out of sync with the compiler sources.
#
# This file ships to customers: name public flags only. Rules for internal
# flags belong to the internal profile, which extends these tables.

# Public catalog flags the ordinary flag loop must not invent a value for.
# `use-hsi-json-file` is public so the value-range hand-off can name and
# protect it, but the path comes from an HSI file the hand-off (or user)
# writes — the loop never proposes a bare path on its own.
EXCLUDED_FLAGS: dict[str, str] = {
    "use-hsi-json-file": (
        "requires a FlexMLRT HSI JSON file path; set by the value-range "
        "hand-off (or the user), not invented by the flag loop"
    ),
}

NEEDS_CONSENT_FLAGS: dict[str, str] = {
    # -- trades numerical accuracy; this skill does no correctness checking --
    "use-accurate-mode": "trades speed against accuracy per operation",
    "unsafe-fp-math-optimizations": (
        "controls a group of floating-point graph rewrites that can change "
        "numerical results; disabling the group may reduce performance, "
        "and this skill does not check numerical correctness"
    ),
}

GOAL_CONFLICTS: dict[str, tuple[str, ...]] = {
    # These move ops from the NPU onto the CPU by construction. That lowers
    # offload, and lowers the NPU time only because the NPU runs less of the
    # model, so neither goal may propose them.
    "unwrap-input-onnx-edge-by-op-type": ("offload", "npu_latency"),
    "unwrap-output-onnx-edge-by-op-type": ("offload", "npu_latency"),
    "unwrap-kernels-tgs-from-edges": ("offload", "npu_latency"),
    "small-tensor-threshold-unwrapping": ("offload", "npu_latency"),
}


# --------------------------------------------------------------------------
# Levers
# --------------------------------------------------------------------------
# vaiml_config fields worth trying for an objective, with the values to try in
# that order; each reason cites the CONFIG_DOC section and the default.

LEVERS: dict[str, dict[str, Any]] = {
    # threshold_gops_percent is intentionally not a lever: auto-sweeping
    # 10 → 5 → 0 often hurts E2E. Seed it from findings only when evidence
    # of the extremes in the skill's Offload goal section holds (default 2).
    "optimize_level": {
        "objectives": ["e2e_latency", "npu_latency"],
        # O1 is never a lever: it disables L1/L2 chain opts, is slower than
        # O2/O3 by design (debug/observability), and wastes an iteration.
        "values": [3],
        # Never together with preferred_data_storage (or any other flag), so that
        # a latency change is due to the optimization level only.
        "alone": True,
        "reason": (
            "O3 applies more aggressive latency optimizations than the "
            "default O2; never try O1 for latency or QoR "
            "(#optimize-level: 1, 2, 3; default 2)"
        ),
    },
    "preferred_data_storage": {
        "objectives": ["e2e_latency", "npu_latency"],
        "values": ["vectorized", "unvectorized"],
        # Never together with optimize_level (or any other flag), so that a
        # latency change is due to the data storage only.
        "alone": True,
        "reason": (
            "a vectorized layout suits conv-heavy models, an unvectorized one "
            "GEMM-heavy ones (#preferred-data-storage, default auto)"
        ),
    },
    "tp_size": {
        "objectives": ["e2e_latency", "npu_latency"],
        "values": [6, 5, 4, 3, 2, 1],
        "device_values": {"ve2-xc2ve3858": [5, 7, 4, 8, 3, 9, 2, 1]},
        # An iteration that changes tp_size changes no other flag, so that a
        # latency change or compiler abort is due to the tensor parallelism alone.
        "alone": True,
        # Latency is not monotonic in tp_size: a value that regresses says
        # nothing about the next one, so the no-improvement limit waits for
        # the whole sweep, up to 6 values in a row that do not become the new
        # best: enough to reach 9 on ve2-xc2ve3858 after 5, 7, 4, 8 and 3.
        "exhaust": True,
        "exhaust_misses": 6,
        "reason": (
            "tensor parallelism splits one inference across units "
            "(#tp-size: 0-6 on ve2-xc2ve3558, 0-9 on ve2-xc2ve3858, where the "
            "default 0 resolves to 6)"
        ),
    },
}


# --------------------------------------------------------------------------
# Where the flag catalog lives
# --------------------------------------------------------------------------

# Customers get the public flags only, even from a full page in FE_ARGS_HTML.
CATALOG_SCOPE = "public"

# Public catalog only — generated by fe-experiments.py --only-public-facing.
_FE_HTML_CANDIDATES = (
    Path("docs") / "fe-args.html",
    Path("fe-args.html"),
)
# Pre-rename filename. A TA that still ships only this file predates ``fe_args``
# and must not leak a parent checkout's ``fe-args.html``.
_FE_HTML_LEGACY_CANDIDATES = (
    Path("docs") / "fe-experiments.html",
    Path("fe-experiments.html"),
)


def _html_catalog_env_path() -> Path | None:
    env = os.environ.get("FE_ARGS_HTML")
    if env and Path(env).is_file():
        return Path(env)
    return None


def _installed_roots() -> list[Path]:
    """Install locations that hold the catalog whatever the caller's cwd is.

    The TA installs the catalog at ``flexml/flexml_extras/docs/fe-args.html``
    and this skill under ``flexml_extras/ai_utils/skills``; a staged copy of the
    skill only reaches it through the active ``flexml`` package.
    """
    roots = [Path(__file__).resolve().parent]
    try:
        spec = importlib.util.find_spec("flexml")
    except (ImportError, ValueError):
        spec = None
    if spec is not None and spec.submodule_search_locations:
        roots += [Path(p) / "flexml_extras" for p in spec.submodule_search_locations]
    return roots


def _find_upward(base: Path) -> Path | None:
    for parent in [base, *base.parents]:
        for candidate in _FE_HTML_CANDIDATES:
            path = parent / candidate
            if path.is_file():
                return path
        if any((parent / legacy).is_file() for legacy in _FE_HTML_LEGACY_CANDIDATES):
            return None
    return None


def find_catalog() -> Path | None:
    """Locate the shipped public frontend flag catalog (``fe-args.html``).

    Order: ``FE_ARGS_HTML`` env override, then walk up from the cwd, then from
    each install location in ``_installed_roots``; ``None`` when none has it.
    A walk stops at a tree that only has the pre-rename ``fe-experiments.html``:
    that is an older TA, not a missing file to skip past.
    """
    env_path = _html_catalog_env_path()
    if env_path is not None:
        return env_path
    for root in [Path.cwd().resolve(), *_installed_roots()]:
        found = _find_upward(root)
        if found is not None:
            return found
    return None


def catalog_not_found_hint() -> str:
    """What was searched, and how to point the loader at the catalog."""
    searched = ", ".join(str(p) for p in [Path.cwd(), *_installed_roots()])
    return (
        "fe-args.html not found: FE_ARGS_HTML is "
        f"{os.environ.get('FE_ARGS_HTML') or 'unset'}, searched upward from "
        f"{searched}. Activate the TA (--t) so its flexml package is "
        "importable, or set FE_ARGS_HTML to "
        "<site-packages>/flexml/flexml_extras/docs/fe-args.html."
    )


# --------------------------------------------------------------------------
# Devices
# --------------------------------------------------------------------------


# No nicknames. This profile takes a part ID. A name it does not know is
# left unchanged.
DEVICE_ALIASES: dict[str, str] = {}


def capability_device(device: str) -> str:
    """The flexml device token ``get_capability`` expects for an EP device ID.

    The Vitis AI EP takes hyphenated part IDs (``ve2-xc2ve3858``). A part ID
    in the ``ve2-`` family maps to ``ve2``. Any other name is returned as given.
    """
    device = DEVICE_ALIASES.get(device.lower(), device)
    if device.startswith("ve2-"):
        return "ve2"
    return device


# --------------------------------------------------------------------------
# Compiler artifacts
# --------------------------------------------------------------------------

# The pass summaries a VAIML compile writes into its cache.
SUMMARY_FILES: dict[str, str] = {
    "preliminary": "preliminary-vaiml-pass-summary.txt",
    "final": "final-vaiml-pass-summary.txt",
}

# The summary lines the template reads, in VAIML's wording.
SUMMARY_PATTERNS: dict[str, str] = {
    "gops": r"GOPs (?:supported|offloaded) by VAIML:\s*([\d.]+)\s*\(([\d.]+)%\)",
    "threshold": (
        r"Number of subgraphs below (\d+)% GOPs threshold \(fall back to CPU\):\s*(\d+)"
    ),
    "offloaded_ops": r"Number of operators offloaded by VAIML:\s*(\d+)",
    "offloaded_gops": r"GOPs offloaded by VAIML:\s*([\d.]+)",
    "offloaded_ops_pct": r"Number of operators offloaded by VAIML:\s*\d+\s*\(([\d.]+)%\)",
    "offloaded_gops_pct": r"GOPs offloaded by VAIML:\s*[\d.]+\s*\(([\d.]+)%\)",
    "model_ops": r"Number of operators in the model:\s*(\d+)",
    "npu_partitions": r"Number of partitions offloaded to NPU:\s*(\d+)",
    "cpu_partitions": r"Number of partitions executed on CPU:\s*(\d+)",
}

# A VAIML partition's cache directory and its row in the board timeline.
PARTITION_PREFIX = "vaiml_par_"
# The VAIP per-partition timer files, ``<prefix><partition>.json``.
PARTITION_TIMER_PREFIX = "record_timer_vaip_"

# L2 memory of one AIE column on the supported devices (STX, ve2-xc2ve3858, ve2-xc2ve3558).
L2_BYTES_PER_COLUMN = 512 * 1024


def _compile_script() -> ModuleType:
    """``compile.py``, which the install ships next to this profile."""
    path = Path(__file__).resolve().with_name("compile.py")
    if not path.is_file():
        raise FileNotFoundError(f"compile.py not found at {path}")
    spec = importlib.util.spec_from_file_location("_vai_compile_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compile_model(model: Path, config: Path, cache_dir: Path, keep_cache: bool) -> None:
    """Full ORT VitisAI EP compile: partition and AIE compile."""
    _compile_script().compile_vitisai(
        model_path=model,
        vitisai_config=config,
        cache_dir=cache_dir,
        keep_cache=keep_cache,
        analyze=False,
    )


def scan_compile_errors(cache_dir: Path) -> list[str]:
    """Errors the AIE compiler logged in *cache_dir* after ORT printed success."""
    errors: list[str] = _compile_script().scan_errors(cache_dir)
    return errors
