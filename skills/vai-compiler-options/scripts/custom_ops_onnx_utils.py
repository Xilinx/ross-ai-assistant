# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""ONNX-dependent helpers, split out of ``custom_ops_utils``.

Everything here needs the ``onnx`` package, so it is kept apart from
``custom_ops_utils``: the embedded boards run ``run.py`` without ``onnx``
installed, and importing it there would fail at import time. Only host-side
code (``compile.py``) should reach for this module.
"""

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from custom_ops_utils import _generate_random_tensor
from onnx import GraphProto, TensorProto, ValueInfoProto


def _onnx_dtype_to_numpy(elem_type: int) -> np.dtype:
    """
    Map ONNX TensorProto.DataType enum to numpy dtype.
    """
    mapping = {
        TensorProto.FLOAT: np.float32,
        TensorProto.DOUBLE: np.float64,
        TensorProto.FLOAT16: np.float16,
        TensorProto.BOOL: np.bool_,
        TensorProto.UINT8: np.uint8,
        TensorProto.INT8: np.int8,
        TensorProto.UINT16: np.uint16,
        TensorProto.INT16: np.int16,
        TensorProto.INT32: np.int32,
        TensorProto.INT64: np.int64,
        TensorProto.UINT32: np.uint32,
        TensorProto.UINT64: np.uint64,
        TensorProto.COMPLEX64: np.complex64,
        TensorProto.COMPLEX128: np.complex128,
    }

    # Handle bfloat16 if available
    if hasattr(TensorProto, "BFLOAT16") and elem_type == TensorProto.BFLOAT16:
        if "bfloat16" in np.sctypeDict:
            return np.dtype("bfloat16")
        raise ValueError("Input dtype 'bfloat16' is not supported by this numpy build.")

    if elem_type in mapping:
        return np.dtype(mapping[elem_type])

    raise ValueError(
        f"Unsupported or unrecognized ONNX tensor element type: {elem_type}"
    )


def _shape_from_value_info(
    value_info: ValueInfoProto,
) -> Tuple[Optional[int], ...]:
    """
    Extract shape from ONNX ValueInfoProto.
    Returns tuple of ints for static dims, None for dynamic dims.
    """
    dims: List[Optional[int]] = []
    tensor_type = value_info.type.tensor_type

    if not tensor_type.HasField("shape"):
        return tuple()  # scalar tensor

    for dim in tensor_type.shape.dim:
        if dim.HasField("dim_value"):
            dims.append(dim.dim_value)
        else:
            # dim_param (symbolic) or empty -> dynamic
            dims.append(None)

    return tuple(dims)


def prepare_random_inputs_from_graph(
    graph: GraphProto,
    rng: np.random.Generator,
) -> Dict[str, np.ndarray]:
    """
    Build feeds dict of name -> random tensor based on ONNX graph input metadata.
    Skips inputs that are also initializers (constant weights).
    """
    # Get names of initializers to skip them (they are weights, not inputs)
    initializer_names = {init.name for init in graph.initializer}

    feeds: Dict[str, np.ndarray] = {}
    for inp in graph.input:
        if inp.name in initializer_names:
            continue  # Skip initializers

        dtype = _onnx_dtype_to_numpy(inp.type.tensor_type.elem_type)
        shape = _shape_from_value_info(inp)
        feeds[inp.name] = _generate_random_tensor(rng, dtype, shape)

    return feeds


def generate_and_save_inputs(
    model_graph: GraphProto,
    input_dir: Optional[Path] = None,
    seed: int = 42,
    model_stem: str = "model",
) -> Dict[str, np.ndarray]:
    """Generate random inputs and save to input_dir.

    Args:
        model_graph: ONNX graph
        input_dir: Directory to save inputs (default: <model_stem>_inputs/)
        seed: Random seed
        model_stem: Model stem for default input_dir name

    Returns:
        Dict mapping input names to numpy arrays
    """
    if input_dir is None:
        input_dir = Path(f"{model_stem}_inputs")
    input_dir.mkdir(parents=True, exist_ok=True)

    print(f"Generating random inputs (seed={seed})...")
    rng = np.random.default_rng(seed=seed)
    feeds = prepare_random_inputs_from_graph(model_graph, rng)

    # Save as .npz
    np.savez(input_dir / "inputs.npz", **feeds)
    print(f"Saved inputs.npz to {input_dir}/")

    # Save individual .npy files
    for name, arr in feeds.items():
        safe_name = name.replace("/", "_").replace("\\", "_")
        filepath = input_dir / f"{safe_name}.npy"
        np.save(filepath, arr)
        print(f"  Input '{name}': shape={arr.shape}, dtype={arr.dtype} -> {filepath}")

    return feeds


def load_inputs(input_dir: Path, model_graph: GraphProto) -> Dict[str, np.ndarray]:
    """Load inputs from input_dir.

    Args:
        input_dir: Directory containing inputs.npz or individual .npy files
        model_graph: ONNX graph to get input names

    Returns:
        Dict mapping input names to numpy arrays
    """
    # Try loading inputs.npz first
    input_npz = input_dir / "inputs.npz"
    if input_npz.exists():
        print(f"Loading inputs from {input_npz}")
        data = np.load(input_npz)
        feeds = dict(data)
        for name, arr in feeds.items():
            print(f"  Input '{name}': shape={arr.shape}, dtype={arr.dtype}")
        return feeds

    # Try loading individual .npy files
    initializer_names = {init.name for init in model_graph.initializer}
    graph_inputs = [
        inp for inp in model_graph.input if inp.name not in initializer_names
    ]

    feeds = {}
    for inp in graph_inputs:
        safe_name = inp.name.replace("/", "_").replace("\\", "_")
        npy_file = input_dir / f"{safe_name}.npy"
        if npy_file.exists():
            arr = np.load(npy_file)
            feeds[inp.name] = arr
            print(
                f"  Loaded '{inp.name}' from {npy_file}: shape={arr.shape}, dtype={arr.dtype}"
            )
        else:
            raise FileNotFoundError(
                f"  Input '{inp.name}' ({npy_file}) not found in {input_dir}"
            )

    if not feeds:
        raise FileNotFoundError(f"No inputs found in {input_dir}")

    return feeds
