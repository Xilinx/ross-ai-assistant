# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Helpers that do not depend on the ``onnx`` package.

The embedded boards run ``run.py`` out of a venv built from the TA's ARM
wheels, which does not necessarily carry ``onnx``. Importing it there would
fail at import time, so anything needing it lives in ``custom_ops_onnx_utils``
instead and this module must stay importable without it.
"""

import importlib.util
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

QUARK_OP_NAMES = (
    "BFPQuantizeDequantize",
    "ExtendedQuantizeLinear",
    "ExtendedDequantizeLinear",
)

# Custom ops of the model to register, next to the vitisai_config.json. With
# PDLL patterns, the vitisai_config.json has no custom_ops section, but a model
# that already contains the custom op still needs its schema registered.
CUSTOM_OPS_CONFIG_NAME = "custom_ops_config.json"


class ProductEnvironmentError(RuntimeError):
    """The product virtual environment (TA) is not sourced."""


def ensure_onnxruntime() -> None:
    """Raise ``ProductEnvironmentError`` unless the product venv is sourced.

    The env provides onnxruntime and the VitisAI EP, and on the host also
    flexml and dlanalyzer.

    The probe is ``onnxruntime`` rather than ``flexml`` (or `onnx`) because ``flexml``
    is absent both on the embedded boards and in a skill-only venv, neither of
    which should be blocked from importing these modules.
    """
    if importlib.util.find_spec("onnxruntime") is None:
        raise ProductEnvironmentError(
            "product virtual environment not found, please source it before "
            "running this script"
        )


def session_config_entry(text: str) -> Tuple[str, str]:
    """Parse one ``--session-config KEY=VALUE`` argument into ``(KEY, VALUE)``."""
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise ValueError(f"expected KEY=VALUE, got {text!r}")
    return key, value


def session_config_dict(entries: List[Tuple[str, str]]) -> Dict[str, str]:
    """Collect parsed ``--session-config`` entries, rejecting a repeated key.

    A second entry for the same key would replace the first, so the first
    value would be lost without notice.
    """
    config: Dict[str, str] = {}
    for key, value in entries:
        if key in config:
            raise ValueError(f"{key} is given more than once")
        config[key] = value
    return config


def vitisai_session_options(session_config: Optional[Dict[str, str]] = None):
    """Return ``ort.SessionOptions`` with each entry of *session_config* added.

    For example, ``{"optimization.disable_specified_optimizers":
    "SliceConcatToSpaceToDepthFusion"}`` keeps ONNX Runtime from rewriting a
    pattern before the VitisAI EP receives the graph. Pass the same entries to
    the compile and to the run, so that both see the same graph.
    """
    import onnxruntime as ort

    options = ort.SessionOptions()
    for key, value in (session_config or {}).items():
        options.add_session_config_entry(key, value)
    return options


def _generate_random_tensor(
    rng: np.random.Generator,
    dtype: np.dtype,
    shape: Tuple[Optional[int], ...],
) -> np.ndarray:
    """
    Generate a random numpy array matching dtype and shape.
    Special cases int8 and uint8 to give full-range values.
    """
    for d in shape:
        if isinstance(d, int) and d > 0:
            continue
        raise ValueError(f"Dynamic dimension {d} is not supported")

    concrete_shape = tuple(d for d in shape)

    # Special case for uint8: uniform over [0, 256)
    if dtype == np.uint8:
        arr = rng.integers(0, 256, size=concrete_shape, dtype=np.uint8)
        return arr
    # Special case for int8: uniform over [-128, 128)
    if dtype == np.int8:
        arr = rng.integers(-128, 128, size=concrete_shape, dtype=np.int8)
        return arr

    if np.issubdtype(dtype, np.floating):
        arr = rng.standard_normal(concrete_shape).astype(dtype)
        return arr
    if np.issubdtype(dtype, np.bool_):
        arr = rng.integers(0, 2, size=concrete_shape, dtype=np.int8).astype(bool)
        return arr
    if np.issubdtype(dtype, np.integer):
        # moderate range for stability
        low, high = (-10, 11) if np.issubdtype(dtype, np.signedinteger) else (0, 11)
        arr = rng.integers(low, high, size=concrete_shape, dtype=dtype)
        return arr
    if np.issubdtype(dtype, np.complexfloating):
        real = rng.standard_normal(concrete_shape).astype(dtype.type(0).real.dtype)
        imag = rng.standard_normal(concrete_shape).astype(dtype.type(0).real.dtype)
        return (real + 1j * imag).astype(dtype)

    raise ValueError(f"Unsupported numpy dtype for random generation: {dtype}")


def save_outputs(output_dict: Dict[str, np.ndarray], output_dir: Path) -> None:
    """Save outputs to output_dir as .npz and individual .npy files.

    Args:
        output_dict: Dict mapping output names to numpy arrays
        output_dir: Directory to save outputs
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    # Save as .npz
    np.savez(output_dir / "outputs.npz", **output_dict)
    print(f"Saved outputs.npz to {output_dir}/")

    # Save individual .npy files
    for name, arr in output_dict.items():
        safe_name = name.replace("/", "_").replace("\\", "_")
        filepath = output_dir / f"{safe_name}.npy"
        np.save(filepath, arr)
        print(
            f"  Output '{name}': shape={arr.shape}, dtype={arr.dtype}, "
            f"min={arr.min():.6f}, max={arr.max():.6f} -> {filepath}"
        )


def split_domain_and_name(op_fully_qualified_name: str):
    try:
        domain_name_separator = op_fully_qualified_name.rindex(".")
        op_domain = op_fully_qualified_name[:domain_name_separator]
        op_name = op_fully_qualified_name[domain_name_separator + 1 :]
    except ValueError:
        op_name = op_fully_qualified_name
        op_domain = ""
    return op_domain, op_name


def get_num_inputs_from_op_config(op_config_path: str) -> int:
    """
    Determine the number of inputs from an op config YAML file.

    Args:
        op_config_path: Path to the op config YAML file

    Returns:
        Number of inputs defined in the signature, or 1 if not available
    """
    if not op_config_path:
        return 1

    import yaml

    op_config_file = Path(op_config_path)
    if not op_config_file.exists():
        return 1

    with open(op_config_file) as yf:
        op_yaml = yaml.safe_load(yf)

    sig = op_yaml.get("signature", {})
    inputs = sig.get("inputs", [])

    return len(inputs) if inputs else 1


def register_custom_ops_from_vitisai_config(vitisai_config: Path):
    from onnxruntime_custom_ops import (
        register_dynamic_custom_ops_to_onnxruntime,
        vaiml_custom_op_schema,
    )

    if not vitisai_config.exists():
        raise FileNotFoundError(
            f"File {vitisai_config} does not exist in the filesystem."
        )

    with open(vitisai_config) as f:
        config = json.load(f)

    ops = [
        vaiml_custom_op_schema(
            domain="com.amd.quark", name=name, nb_inputs=1, nb_outputs=1
        )
        for name in QUARK_OP_NAMES
    ]

    # Account for the fact that sometimes the vitisai_config has a init pass
    # {
    #     "name": "init",
    #     "plugin": "vaip-pass_init"
    # },
    passes = config["passes"]
    custom_ops = {}
    for p in passes:
        if p["name"] == "vaiml_partition":
            custom_ops = p.get("vaiml_config", {}).get("custom_ops", {})
            break

    # Op name -> (number of inputs, number of outputs).
    arities = {
        op: (get_num_inputs_from_op_config(op_info.get("op_config")), 1)
        for op, op_info in custom_ops.items()
    }

    # Maps each op name to its "inputs" and "outputs" counts.
    custom_ops_config = vitisai_config.parent / CUSTOM_OPS_CONFIG_NAME
    if custom_ops_config.exists():
        with open(custom_ops_config) as f:
            for op, op_info in json.load(f).items():
                arities[op] = (op_info["inputs"], op_info["outputs"])

    if not arities:
        print(
            f"No custom ops found in the Vitis AI config or {CUSTOM_OPS_CONFIG_NAME}."
        )

    for op, (nb_inputs, nb_outputs) in arities.items():
        op_domain, op_name = split_domain_and_name(op)
        ops.append(
            vaiml_custom_op_schema(
                domain=op_domain,
                name=op_name,
                nb_inputs=nb_inputs,
                nb_outputs=nb_outputs,
            )
        )
    register_dynamic_custom_ops_to_onnxruntime(ops)
