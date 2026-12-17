#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Shared Quark ``QConfig`` preset, ``extra_options`` and ``algo_config`` handling.

Requires Quark 0.13.

This module exists because three details of Quark's ``QConfig`` API are easy to
get wrong, and every quantization entry point in this repo needs all three.

**1. ``extra_options`` has two shapes.** ``QConfig.__init__`` assigns
``self.extra_options = kwargs``, so the two constructors disagree::

    QConfig(..., extra_options={"Int32Bias": False})   -> {"extra_options": {"Int32Bias": False}}
    QConfig.from_dict({"extra_options": {...}})        -> {"Int32Bias": False}

``quark.onnx.quantization.config.maps._check_q_config`` then does::

    q_config.extra_options.update(q_config.extra_options.pop("extra_options", {}) or {})

so the nested dict is merged *over* the top level -- any option written outside
it is silently clobbered by a same-named preset value -- and the flat form logs
"direct usage will be deprecated in the next release". :func:`preset_options` is
the only sanctioned place to read or write options.

**2. CLE is opt-in.** The legacy ``QuantizationConfig`` presets all carry
``include_cle=True``, but ``ModelQuantizer.quantize_model`` resolves the
``QConfig`` branch with ``include_cle=_algo_flag(algorithms, CLEConfig)`` alone
-- there is no fallback to a config attribute. CLE is deliberately *not*
applied by default here: it rewrites the graph (Clip6 to Relu, weight
equalization) and costs quantization time, so it is worth trying only when
accuracy is short. Request it with ``"algo_config": ["CLE"]``.

**3. The ``*_QCONFIG`` presets are module-level singletons.** Mutating one
leaks into every later consumer in the same process, so :func:`load_preset`
always returns a deep copy.
"""

from __future__ import annotations

import copy
from typing import Any

REQUIRED_QUARK_VERSION = "0.13"

#: Options forced on top of a preset, with a config's own ``extra_options``
#: having priority.
#:
#: ``DedicatedQDQPair`` gives each *quantized* consumer its own Q/DQ pair, so a
#: branch into an excluded fp32 node keeps reading the unrounded float tensor.
#: The VAIML frontend handles that INT8 island output with a float user,
#: see "Island Boundaries" in skills/vai-quantization-guide/SKILL.md.
#: It is pinned here because Quark's own default, for configs without the VINT8
#: preset, is False.
NPU_OPTION_DEFAULTS: dict[str, Any] = {
    "EnableNPUCnn": True,
    "OptimizeModel": True,
    "UseRandomData": False,
    "DedicatedQDQPair": True,
}

#: Quark ships INT16-activation presets (``A16W8``, ``A16W8_ADAROUND``, ...).
#: This skill never offers or produces INT16 activations: VE2 compiler/NPU
#: support is unverified and no skill here covers it. They are hidden from
#: :func:`available_presets` and refused by :func:`load_preset`.
UNSUPPORTED_PRESET_PREFIXES = ("A16",)


def is_unsupported_preset(name: str) -> bool:
    """True for presets that use a precision outside the skill's supported set."""
    return name.upper().startswith(UNSUPPORTED_PRESET_PREFIXES)


#: Options a recipe asks for that older Quark releases do not know yet. Quark
#: 0.13 only warns about an unknown option and ignores it, so it is dropped
#: here with a clear report instead, and applied once Quark accepts it.
PENDING_QUARK_OPTIONS = ("RefineBF16RoundingMode",)


def quark_accepts_option(name: str) -> bool | None:
    """Whether the installed Quark knows the extra option *name* (None: unknown)."""
    try:
        from quark.onnx.quantization.config.maps import QCONFIG_ALL_PARAMS
    except ImportError:
        return None
    return name in QCONFIG_ALL_PARAMS


def drop_unsupported_options(extra_options: dict[str, Any]) -> list[str]:
    """Remove the PENDING_QUARK_OPTIONS this Quark rejects; return their names."""
    dropped = [
        name
        for name in PENDING_QUARK_OPTIONS
        if name in extra_options and quark_accepts_option(name) is False
    ]
    for name in dropped:
        extra_options.pop(name)
    return dropped


_ALGO_ATTRS: dict[str, str] = {
    "CLE": "CLEConfig",
    "SMOOTHQUANT": "SmoothQuantConfig",
    "ADAROUND": "AdaRoundConfig",
    "ADAQUANT": "AdaQuantConfig",
    "GPTQ": "GPTQConfig",
    "QUAROT": "QuarotConfig",
    "BIASCORRECTION": "BiasCorrectionConfig",
}


def _quark_onnx() -> Any:
    """Import ``quark.onnx`` on demand."""
    try:
        import quark.onnx as module
    except ImportError as exc:
        raise RuntimeError(
            "amd-quark is not installed. Install it with:\n"
            f"  pip install 'amd-quark=={REQUIRED_QUARK_VERSION}'"
        ) from exc
    return module


def quark_available() -> bool:
    """Whether ``quark.onnx`` can be imported right now."""
    try:
        _quark_onnx()
    except RuntimeError:
        return False
    return True


def _algo_module() -> Any:
    from quark.onnx.quantization.config import algorithm

    return algorithm


def check_quark_version() -> str:
    """Return the installed amd-quark version, raising if it is below the required Quark version."""
    from importlib.metadata import PackageNotFoundError, version

    from packaging.version import Version

    try:
        installed = version("amd-quark").split("+")[0]
    except PackageNotFoundError:
        return "unknown"
    if Version(installed) < Version(REQUIRED_QUARK_VERSION):
        raise RuntimeError(
            f"amd-quark >= {REQUIRED_QUARK_VERSION} required, found {installed}. "
            "Earlier releases are not supported. Upgrade with:\n"
            f"  pip install --upgrade 'amd-quark=={REQUIRED_QUARK_VERSION}'"
        )
    return installed


def available_presets() -> list[str]:
    """Names accepted by :func:`load_preset`, e.g. ``VINT8``, ``XINT8``, ``BF16``."""
    return sorted(
        name[: -len("_QCONFIG")]
        for name in dir(_quark_onnx())
        if name.endswith("_QCONFIG") and not is_unsupported_preset(name)
    )


def load_preset(name: str) -> Any:
    """Return a deep copy of the ``<NAME>_QCONFIG`` preset exported by quark.onnx."""
    if is_unsupported_preset(name):
        raise ValueError(
            f"Quark preset {name!r} uses INT16 activations, which this skill does "
            "not support (unverified on VE2/STX). Use one of: "
            f"{', '.join(available_presets())}"
        )
    attr = f"{name.upper()}_QCONFIG"
    preset = getattr(_quark_onnx(), attr, None)
    if preset is None:
        raise ValueError(
            f"Unknown Quark preset {name!r}. Available: {', '.join(available_presets())}"
        )
    qconfig = copy.deepcopy(preset)
    normalize_extra_options(qconfig)
    normalize_global_config(qconfig)
    return qconfig


def normalize_global_config(qconfig: Any) -> Any:
    """Rewrite the deprecated ``activation`` spec as ``input_tensors``."""
    global_config = getattr(qconfig, "global_config", None)
    if global_config is None:
        return qconfig
    activation = getattr(global_config, "activation", None)
    if activation is not None and getattr(global_config, "input_tensors", None) is None:
        global_config.input_tensors = activation
        global_config.activation = None
    return qconfig


def normalize_extra_options(qconfig: Any) -> dict[str, Any]:
    """Force ``qconfig.extra_options`` into the nested form and return the inner
    dict.
    """
    raw = getattr(qconfig, "extra_options", None) or {}
    nested = raw.pop("extra_options", None) or {}
    # Top-level keys lose to nested ones under Quark's merge, so preserve that
    # precedence here rather than inverting it.
    merged = {**raw, **nested}
    qconfig.extra_options = {"extra_options": merged}
    return merged


def preset_options(qconfig: Any) -> dict[str, Any]:
    """Return the live nested ``extra_options`` dict, creating it if absent."""
    raw = getattr(qconfig, "extra_options", None)
    if not isinstance(raw, dict) or "extra_options" not in raw or len(raw) > 1:
        return normalize_extra_options(qconfig)
    nested = raw["extra_options"]
    if nested is None:
        nested = {}
        raw["extra_options"] = nested
    return nested


def set_options(qconfig: Any, **options: Any) -> Any:
    """Set Quark options on *qconfig*, ignoring ``None`` values."""
    target = preset_options(qconfig)
    for key, value in options.items():
        if value is not None:
            target[key] = value
    return qconfig


def resolve_algo_configs(names: list[str] | None) -> list[Any]:
    """Map algorithm names (e.g. ``["CLE"]``) to quark.onnx ``AlgoConfig`` objects."""
    if not names:
        return []
    algorithm = _algo_module()
    base_cls = algorithm.AlgoConfig
    algos: list[Any] = []
    for name in names:
        if isinstance(name, base_cls):
            algos.append(name)
            continue
        attr = _ALGO_ATTRS.get(str(name).upper().replace("_", ""))
        if attr is None:
            raise ValueError(
                f"Unknown algorithm {name!r}. Available: "
                f"{', '.join(sorted(_ALGO_ATTRS))}"
            )
        algos.append(getattr(algorithm, attr)())
    return algos


def describe_config(qconfig: Any) -> str:
    """One-line summary of the effective options, for logging."""
    options = preset_options(qconfig)
    algos = [type(a).__name__ for a in (getattr(qconfig, "algo_config", None) or [])]
    exclude = getattr(qconfig, "exclude", None) or []
    return (
        f"{len(options)} extra_options, "
        f"algo_config=[{', '.join(algos) if algos else 'none'}], "
        f"exclude={len(exclude)} node(s)"
    )


def config_metadata(qconfig: Any, **extra: Any) -> dict[str, str]:
    """Flatten *qconfig* into the string key/value pairs stamped onto a model."""
    metadata: dict[str, str] = {}
    for key, value in preset_options(qconfig).items():
        metadata[key] = str(value)
    algos = [type(a).__name__ for a in (getattr(qconfig, "algo_config", None) or [])]
    metadata["algo_config"] = ",".join(algos)
    metadata["IncludeCLE"] = str("CLEConfig" in algos)
    for key, value in extra.items():
        if value is not None:
            metadata[key] = str(value)
    return metadata


def stamp_metadata(model_path: str, metadata: dict[str, str]) -> None:
    """Append *metadata* to the ONNX model's ``metadata_props``, in place."""
    import onnx

    try:
        model = onnx.load(model_path)
        for key, value in metadata.items():
            entry = model.metadata_props.add()
            entry.key = str(key)
            entry.value = str(value)
        onnx.save(model, model_path)
        print(f"  Stamped {len(metadata)} quantization metadata entries")
    except Exception as exc:  # noqa: BLE001 - provenance must not break the flow
        print(f"  WARNING: could not stamp quantization metadata: {exc}")
