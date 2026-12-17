#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""
Mixed-Precision Quantization Driver Script

Unified interface for quantizing ONNX models with various mixed-precision
configurations using AMD Quark. Supports JSON-based configuration presets
and exploration mode for finding optimal layer assignments.

In mixed-precision scenarios involving BF16/FP16, the floating-point nodes kept
out of INT8 are simply excluded from quantization, so no BF16/FP16 Q/DQ (cast)
nodes are inserted. The VAIML compiler converts those FP32 islands to bf16/fp16
itself via enable_f32_to_bf16_conversion / enable_f32_to_f16_conversion.
BF16/FP16 quantization by the skill can be enabled is by specifying
--fp-precision bf16|fp16.

A mixed-precision config must therefore be an INT8 global_config plus an
'exclude' list. The inverted topology — a BF16/FP16 global_config with INT8
specific_layer_config islands — is rejected under the default
--fp-precision fp32; use --rewrite-config to turn it into the supported one.

Usage:
    # Basic quantization from JSON config:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json

    # Keep specific nodes out of INT8 (they stay fp32 — the default):
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --fp-nodes "Conv_0,Relu_1"

    # Keep whole op types out of INT8 (they stay fp32):
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --fp-op-types "Sigmoid,Add"

    # Move specific nodes to bf16:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --fp-nodes "Conv_0,Relu_1" --fp-precision bf16

    # Move op types to bf16:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --fp-op-types "Sigmoid,Add" --fp-precision bf16

    # Exploration mode:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --explore --explore-num-samples 10

    # Score the quantized model against the FP32 input. The criterion defaults
    # to mAP, falling back only where mAP cannot be scored; pass one to override:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --evaluate --accuracy-metric map

    # Use calibration data (.npz / .npy tensors):
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --calibration-data inputs.npz

    # Calibrate on images (single-input models); a directory is expanded to the
    # image/tensor files it contains:
    python mixed_precision_quantize.py --input model.onnx --output model_quant.onnx \
        --config full_vint8.json --calibration-data calib_images/ \
        --image-layout nchw --image-resize center_crop \
        --image-mean 0.485 0.456 0.406 --image-std 0.229 0.224 0.225

    # Works with .onnxtxt files:
    python mixed_precision_quantize.py --input model.onnxtxt --output model_quant.onnx \
        --config full_bf16.json

    # Turn a BF16-global + INT8-islands config into the supported VINT8 + FP32 one:
    python mixed_precision_quantize.py --input model.onnx \
        --config bf16_base_with_int8.json --rewrite-config vint8_fp32.json
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import os
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import onnx
from mixed_precision_accuracy_tools import (
    ACCURACY_METRIC_CHOICES,
    BOX_FORMATS,
    DEFAULT_ACCURACY_METRIC,
    DEFAULT_ATOL,
    DEFAULT_F1,
    DEFAULT_F1_IOU,
    DEFAULT_F1_MODE,
    DEFAULT_MAP_BOX_FORMAT,
    DEFAULT_MAP_MAX_DET,
    DEFAULT_MAP_NMS_IOU,
    DEFAULT_MAP_OBJECTNESS,
    DEFAULT_MAP_RETENTION,
    DEFAULT_MAP_SCORE_THRESHOLD,
    DEFAULT_PASS_RATE,
    DEFAULT_PSNR_DB,
    DEFAULT_RTOL,
    DEFAULT_TOPK_AGREEMENT,
    F1_MODES,
    MAP_MIN_SAMPLES,
    OBJECTNESS_MODES,
    MetricNotScorable,
    print_accuracy_report,
    run_accuracy_check,
)
from onnx import TensorProto, numpy_helper
from quark_presets import (
    NPU_OPTION_DEFAULTS,
    REQUIRED_QUARK_VERSION,
    check_quark_version,
    config_metadata,
    describe_config,
    drop_unsupported_options,
    load_preset,
    normalize_extra_options,
    preset_options,
    resolve_algo_configs,
    set_options,
    stamp_metadata,
)

try:
    from onnx import parser as onnx_parser
    from onnx import printer as onnx_printer
except ImportError:
    onnx_parser = None
    onnx_printer = None

try:
    from quark.onnx import ModelQuantizer, QConfig, QLayerConfig
    from quark.onnx.quantization.config.algorithm import AdaRoundConfig
    from quark.onnx.quantization.config.custom_config import (
        DEFAULT_MICROEXPONENTS_PARAMS,
    )
    from quark.onnx.quantization.config.spec import BFloat16Spec, MX6Spec, XInt8Spec

    try:
        from quark.onnx.quantization.config.spec import Float16Spec
    except ImportError:
        Float16Spec = None
    QUARK_AVAILABLE = True
except ImportError:
    QUARK_AVAILABLE = False


# BatchSize override on top of quark.onnx's own AdaRoundConfig defaults.
DEFAULT_ADAROUND_BATCH_SIZE = 1

# Specs that make Quark emit BF16/FP16 Q/DQ (cast) nodes. In the default
# mixed-precision flow they are not applied to the non-INT8 part of the graph:
# those nodes are excluded from quantization and stay FP32 instead.
FLOAT_SPEC_NAMES = frozenset({"BFloat16Spec", "Float16Spec"})

# Default precision for the non-INT8 part of a mixed-precision model.
DEFAULT_FP_PRECISION = "fp32"


# =============================================================================
# Calibration Data Reader
# =============================================================================

_ONNX_DTYPE_TO_NP = {
    TensorProto.FLOAT: np.float32,
    TensorProto.UINT8: np.uint8,
    TensorProto.INT8: np.int8,
    TensorProto.UINT16: np.uint16,
    TensorProto.INT16: np.int16,
    TensorProto.FLOAT16: np.float16,
    TensorProto.INT32: np.int32,
    TensorProto.INT64: np.int64,
    TensorProto.BOOL: np.bool_,
    TensorProto.DOUBLE: np.float64,
    TensorProto.UINT32: np.uint32,
    TensorProto.UINT64: np.uint64,
    TensorProto.BFLOAT16: np.float32,  # no native bf16 in numpy, use float32
}

# Input distribution presets for random input generation.
# Models often require inputs in specific ranges to produce meaningful outputs
# (e.g., image models expect [0,1], audio expects small amplitudes, etc.).
DISTRIBUTIONS = {
    "small": "randn * 0.01  - near-zero, sigmoid/tanh linear region",
    "normal": "randn * 0.1   - moderate scale (default)",
    "unit": "randn * 1.0   - standard normal, exercises saturation",
    "large": "randn * 5.0   - strong saturation in sigmoid/tanh",
    "positive": "uniform(0, 1) - all positive (image-like inputs)",
    "negative": "uniform(-1, 0) - all negative",
    "mixed": "uniform(-5, 5) - wide range",
    "ones": "all ones",
    "zeros": "all zeros",
}


def _sample_float(
    distribution: str, shape: tuple, dtype: np.dtype, rng: np.random.Generator
) -> np.ndarray:
    """Generate float input data using the given distribution preset."""
    if distribution == "small":
        return (rng.standard_normal(shape) * 0.01).astype(dtype)
    if distribution == "normal":
        return (rng.standard_normal(shape) * 0.1).astype(dtype)
    if distribution == "unit":
        return rng.standard_normal(shape).astype(dtype)
    if distribution == "large":
        return (rng.standard_normal(shape) * 5.0).astype(dtype)
    if distribution == "positive":
        return rng.uniform(0, 1, shape).astype(dtype)
    if distribution == "negative":
        return rng.uniform(-1, 0, shape).astype(dtype)
    if distribution == "mixed":
        return rng.uniform(-5, 5, shape).astype(dtype)
    if distribution == "ones":
        return np.ones(shape, dtype=dtype)
    if distribution == "zeros":
        return np.zeros(shape, dtype=dtype)
    raise ValueError(
        f"Unknown distribution: {distribution}. Choose from: {list(DISTRIBUTIONS.keys())}"
    )


# Image files accepted by --calibration-data, decoded through Pillow.
IMAGE_DATA_EXTENSIONS = frozenset(
    {".bmp", ".jpeg", ".jpg", ".png", ".ppm", ".tif", ".tiff", ".webp"}
)

# Everything --calibration-data accepts: images plus raw tensors.
CALIBRATION_DATA_EXTENSIONS = IMAGE_DATA_EXTENSIONS | {".npy", ".npz"}

# The one axis allowed to stay dynamic: VAIP binds it at session-run time.
BATCH_AXIS = 0

DEFAULT_IMAGE_SCALE = 1.0 / 255.0


def _expand_calibration_paths(paths: list[str]) -> list[str]:
    """Expand directories to the supported calibration files they contain."""
    expanded: list[str] = []
    for path in paths:
        if not os.path.isdir(path):
            expanded.append(path)
            continue
        entries = sorted(
            os.path.join(path, name)
            for name in os.listdir(path)
            if os.path.splitext(name)[1].lower() in CALIBRATION_DATA_EXTENSIONS
        )
        if not entries:
            raise ValueError(f"No calibration files found in directory: {path}")
        expanded.extend(entries)
    return expanded


@dataclass(frozen=True)
class ImagePreprocess:
    """How a decoded image is turned into a model input tensor.

    ``tensor = (pixels * scale - mean) / std`` after resizing to the model's
    spatial dims and reordering to the model's layout.
    """

    layout: str = "auto"  # auto | nchw | nhwc
    color: str = "rgb"  # rgb | bgr | gray
    scale: float = DEFAULT_IMAGE_SCALE
    mean: tuple[float, ...] = (0.0,)
    std: tuple[float, ...] = (1.0,)
    resize: str = "stretch"  # stretch | center_crop


def _resolve_image_layout(shape: tuple[int, ...], layout: str) -> tuple[int, int, int]:
    """Return (channel_axis, height, width) for a 4D or 3D image input shape."""
    dims = list(shape)
    if len(dims) == 4:
        dims = dims[1:]  # drop batch
        batched = True
    elif len(dims) == 3:
        batched = False
    else:
        raise ValueError(
            f"Image calibration needs a 3D or 4D model input, got shape {shape}"
        )

    if layout == "nchw":
        c_axis = 0
    elif layout == "nhwc":
        c_axis = 2
    elif dims[0] in (1, 3, 4):
        c_axis = 0
    elif dims[2] in (1, 3, 4):
        c_axis = 2
    else:
        raise ValueError(
            f"Cannot infer image layout from input shape {shape}; "
            "pass --image-layout nchw or --image-layout nhwc"
        )

    height, width = (dims[1], dims[2]) if c_axis == 0 else (dims[0], dims[1])
    return c_axis + (1 if batched else 0), height, width


def load_image_tensor(
    path: str,
    shape: tuple[int, ...],
    dtype: np.dtype,
    prep: ImagePreprocess,
) -> np.ndarray:
    """Decode *path* and preprocess it into a tensor of *shape*/*dtype*."""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RuntimeError(
            "Image calibration data requires Pillow. Install it with: pip install pillow"
        ) from exc

    normalizes = (
        prep.scale != 1.0
        or any(m != 0.0 for m in prep.mean)
        or any(s != 1.0 for s in prep.std)
    )
    if np.issubdtype(dtype, np.integer) and normalizes:
        raise ValueError(
            f"{path}: the model input is {np.dtype(dtype).name}, so normalized "
            "pixels would be truncated back to integers. Either "
            "pass --image-scale 1.0 with no --image-mean/--image-std to feed "
            "raw 0-255 pixels, or dequantize the model to float first."
        )

    c_axis, height, width = _resolve_image_layout(shape, prep.layout)
    channels = shape[c_axis]

    img = Image.open(path)
    img = img.convert("L" if prep.color == "gray" else "RGB")

    if prep.resize == "center_crop":
        src_w, src_h = img.size
        side_scale = max(width / src_w, height / src_h)
        img = img.resize(
            (max(1, round(src_w * side_scale)), max(1, round(src_h * side_scale))),
            Image.BILINEAR,
        )
        left = (img.size[0] - width) // 2
        top = (img.size[1] - height) // 2
        img = img.crop((left, top, left + width, top + height))
    else:
        img = img.resize((width, height), Image.BILINEAR)

    arr = np.asarray(img, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    if prep.color == "bgr":
        arr = arr[:, :, ::-1]
    if arr.shape[2] != channels:
        raise ValueError(
            f"{path}: decoded {arr.shape[2]} channel(s) but the model input "
            f"expects {channels}; use --image-color to select rgb/bgr/gray"
        )

    mean = np.asarray(prep.mean, dtype=np.float32)
    std = np.asarray(prep.std, dtype=np.float32)
    if mean.size not in (1, channels) or std.size not in (1, channels):
        raise ValueError(
            f"--image-mean/--image-std must have 1 or {channels} value(s), "
            f"got {mean.size}/{std.size}"
        )
    arr = (arr * prep.scale - mean) / std

    if c_axis in (0, 1):  # channels-first (with or without a batch axis)
        arr = np.transpose(arr, (2, 0, 1))
    if len(shape) == 4:
        arr = arr[None, ...]
        if shape[0] > 1:
            arr = np.repeat(arr, shape[0], axis=0)
    return arr.astype(dtype)


def get_model_input_info(model: onnx.ModelProto) -> list[dict[str, Any]]:
    """Extract input name, shape, dtype and dynamic axes (excluding initializers).

    A dynamic dim is reported as 1 in ``shape``; ``dynamic_axes`` records which
    axes were free so callers that synthesize a tensor can reject them.
    """
    initializer_names = {init.name for init in model.graph.initializer}
    inputs = []
    for inp in model.graph.input:
        if inp.name in initializer_names:
            continue
        dims = list(inp.type.tensor_type.shape.dim)
        shape = [d.dim_value if d.dim_value > 0 else 1 for d in dims]
        dynamic_axes = tuple(i for i, d in enumerate(dims) if d.dim_value <= 0)
        elem_type = inp.type.tensor_type.elem_type
        np_dtype = _ONNX_DTYPE_TO_NP.get(elem_type, np.float32)
        inputs.append(
            {
                "name": inp.name,
                "shape": tuple(shape),
                "dtype": np_dtype,
                "dynamic_axes": dynamic_axes,
            }
        )
    return inputs


def require_static_input_shapes(input_info: list[dict[str, Any]]) -> None:
    """Reject inputs with dynamic non-batch dims before a tensor is synthesized.

    A free batch axis is accepted and calibrated at 1: VAIP carries the
    symbolic dim and binds the real batch at session-run time, and calibration
    ranges are per-tensor, so the batch size does not change them. Every other
    free dim would silently become 1 — a [N, C, H, W] model would calibrate on
    1xCx1x1 samples — so it is refused instead.
    """
    pinned = [info["name"] for info in input_info if BATCH_AXIS in info["dynamic_axes"]]
    if pinned:
        # VAIML itself has no batch exemption: any non-static shape becomes a
        # CpuBecause, so the batch must be pinned again before compiling.
        print(f"  Dynamic batch pinned to 1 for calibration: {', '.join(pinned)}")

    offenders = [
        (info["name"], [a for a in info["dynamic_axes"] if a != BATCH_AXIS])
        for info in input_info
        if any(a != BATCH_AXIS for a in info["dynamic_axes"])
    ]
    if not offenders:
        return
    details = "; ".join(f"{name} at axes {axes}" for name, axes in offenders)
    raise ValueError(
        f"Model input(s) have dynamic dimensions: {details}. They cannot be "
        "sized automatically (every free dim would default to 1)."
    )


class CalibrationDataReader:
    """Calibration data reader for Quark quantization.

    Supports:
    - .npz files (keys match model input names)
    - .npy files (one per model input)
    - image files (.png/.jpg/...), preprocessed per ``ImagePreprocess``
    - directories, expanded to the supported files they contain
    - Deterministic random generation

    ``num_samples`` is the number of samples to use. Without calibration paths
    it is the number of random samples to generate (``None`` means 1). With
    calibration paths it keeps only the first ``num_samples`` samples in load
    order (``None`` keeps them all). The order is .npz files, then .npy groups,
    then images; directory contents are sorted, and explicit files keep the
    order they were given in. The cap is applied to the path list before any
    file is read, so files beyond it are never decoded.
    ``num_available`` is how many samples the paths provide before the cap.
    The reader prints no warning when ``num_samples`` exceeds it; callers
    decide whether that is worth reporting.
    """

    def __init__(
        self,
        model: onnx.ModelProto,
        calibration_paths: list[str] | None = None,
        num_samples: int | None = None,
        seed: int = 2024,
        distribution: str = "positive",
        image_preprocess: ImagePreprocess | None = None,
    ):
        if num_samples is not None and num_samples < 1:
            raise ValueError(f"num_samples must be >= 1, got {num_samples}")
        self.input_info = get_model_input_info(model)
        self.image_preprocess = image_preprocess or ImagePreprocess()
        self.samples: list[dict[str, np.ndarray]] = []
        self._index = 0

        self.num_available = 0
        if calibration_paths:
            self._load_files(_expand_calibration_paths(calibration_paths), num_samples)
        else:
            self._generate_random(
                1 if num_samples is None else num_samples, seed, distribution
            )
            self.num_available = len(self.samples)

    def _load_files(self, paths: list[str], limit: int | None = None) -> None:
        """Load samples from *paths*, reading only the first *limit* of them.

        One .npz or image file is one sample; .npy files form one sample per
        group of ``len(input_info)`` files.
        """
        npz = [p for p in paths if p.endswith(".npz")]
        npy = [p for p in paths if p.endswith(".npy")]
        images = [
            p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_DATA_EXTENSIONS
        ]

        unsupported = sorted(set(paths) - set(npz) - set(npy) - set(images))
        if unsupported:
            raise ValueError(
                "Unsupported --calibration-data file(s): "
                f"{', '.join(unsupported)}. Supported: "
                f"{', '.join(sorted(CALIBRATION_DATA_EXTENSIONS))}"
            )

        npy_groups: list[list[str]] = []
        if npy:
            n_inputs = len(self.input_info)
            npy_groups = [
                npy[s * n_inputs : (s + 1) * n_inputs]
                for s in range(len(npy) // n_inputs)
            ]

        self.num_available = len(npz) + len(npy_groups) + len(images)
        if limit is not None:
            npz = npz[:limit]
            npy_groups = npy_groups[: limit - len(npz)]
            images = images[: limit - len(npz) - len(npy_groups)]

        for path in npz:
            data = dict(np.load(path))
            sample = {}
            for info in self.input_info:
                if info["name"] in data:
                    sample[info["name"]] = data[info["name"]].astype(info["dtype"])
                else:
                    keys = list(data.keys())
                    idx = next(
                        (
                            i
                            for i, inf in enumerate(self.input_info)
                            if inf["name"] == info["name"]
                        ),
                        None,
                    )
                    if idx is not None and idx < len(keys):
                        sample[info["name"]] = data[keys[idx]].astype(info["dtype"])
            self.samples.append(sample)

        for group in npy_groups:
            sample = {}
            for path, info in zip(group, self.input_info):
                sample[info["name"]] = np.load(path).astype(info["dtype"])
            self.samples.append(sample)

        if images:
            self._load_images(images)

        if not self.samples:
            raise ValueError(
                f"No calibration samples could be built from: {', '.join(paths)}"
            )

    def _load_images(self, paths: list[str]) -> None:
        """One image file = one calibration sample; single-input models only."""
        if len(self.input_info) != 1:
            raise ValueError(
                "Image calibration data is only supported for single-input "
                f"models; this model has {len(self.input_info)} inputs "
                f"({', '.join(i['name'] for i in self.input_info)}). Provide "
                ".npz/.npy tensors instead."
            )
        require_static_input_shapes(self.input_info)
        info = self.input_info[0]
        for path in paths:
            tensor = load_image_tensor(
                path, info["shape"], info["dtype"], self.image_preprocess
            )
            self.samples.append({info["name"]: tensor})

    def _generate_random(self, num_samples: int, seed: int, distribution: str) -> None:
        require_static_input_shapes(self.input_info)
        rng = np.random.default_rng(seed)
        for _ in range(num_samples):
            sample = {}
            for info in self.input_info:
                if np.issubdtype(info["dtype"], np.floating):
                    sample[info["name"]] = _sample_float(
                        distribution, info["shape"], info["dtype"], rng
                    )
                elif np.issubdtype(info["dtype"], np.integer):
                    iinfo = np.iinfo(info["dtype"])
                    sample[info["name"]] = rng.integers(
                        0,
                        min(100, iinfo.max + 1),
                        size=info["shape"],
                        dtype=info["dtype"],
                    )
                elif info["dtype"] == np.bool_:
                    # Attention/padding masks are the usual bool inputs; an
                    # all-true mask keeps every position live during calibration.
                    sample[info["name"]] = np.ones(info["shape"], dtype=np.bool_)
                else:
                    sample[info["name"]] = _sample_float(
                        distribution, info["shape"], np.float32, rng
                    )
            self.samples.append(sample)

    def get_next(self) -> dict[str, np.ndarray] | None:
        if self._index >= len(self.samples):
            return None
        sample = self.samples[self._index]
        self._index += 1
        return sample

    def rewind(self) -> None:
        self._index = 0

    # Alias for Deep Quantization (quark.contrib.embedded_quant), which
    # calls reset_iter() to rewind the reader before each training pass.
    # Quark's ONNX guide documents the method as rewind().
    reset_iter = rewind


# =============================================================================
# Model I/O
# =============================================================================


def load_model(path: str) -> onnx.ModelProto:
    """Load model from .onnx or .onnxtxt."""
    if path.endswith(".onnxtxt") and onnx_parser:
        with open(path) as f:
            return onnx_parser.parse_model(f.read())
    return onnx.load(path)


def save_model(model: onnx.ModelProto, path: str) -> None:
    """Save model to .onnx or .onnxtxt."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if path.endswith(".onnxtxt") and onnx_printer:
        with open(path, "w") as f:
            f.write(onnx_printer.to_text(model))
    else:
        onnx.save(model, path)


# =============================================================================
# Quark config building from JSON
# =============================================================================


def resolve_spec(spec_name: str, params: dict | None = None):
    """Resolve spec name to Quark spec object."""
    if not QUARK_AVAILABLE:
        raise RuntimeError("Quark is not installed")
    params = params or {}
    if spec_name == "XInt8Spec":
        return XInt8Spec(**params)
    elif spec_name == "BFloat16Spec":
        return BFloat16Spec(**params)
    elif spec_name == "Float16Spec":
        if Float16Spec:
            return Float16Spec(**params)
        return BFloat16Spec(**params)  # fallback
    elif spec_name == "MX6Spec":
        return MX6Spec(**params)
    raise ValueError(f"Unknown spec: {spec_name}")


# QLayerConfig fields settable from JSON.
_LAYER_CONFIG_FIELDS = (
    "input_tensors",
    "output_tensors",
    "activation",
    "weight",
    "bias",
)


def build_layer_config(cfg_dict: dict) -> QLayerConfig:
    """Build QLayerConfig from dict."""
    kwargs = {}
    for field in _LAYER_CONFIG_FIELDS:
        if field in cfg_dict:
            spec_info = cfg_dict[field]
            if spec_info is None:
                kwargs[field] = None
            else:
                kwargs[field] = resolve_spec(spec_info["spec"], spec_info.get("params"))
    return QLayerConfig(**kwargs)


def layer_config_spec_names(cfg_dict: dict | None) -> set[str]:
    """Spec names referenced by a layer_config/global_config dict."""
    return {
        value["spec"]
        for value in (cfg_dict or {}).values()
        if isinstance(value, dict) and "spec" in value
    }


def is_float_only_config(cfg_dict: dict | None) -> bool:
    """True when every spec in the dict is a BF16/FP16 spec."""
    specs = layer_config_spec_names(cfg_dict)
    return bool(specs) and specs <= FLOAT_SPEC_NAMES


def is_float_only_layer_config(layer_config: Any) -> bool:
    """True when every spec on a built ``QLayerConfig`` is a BF16/FP16 spec.

    Unlike :func:`is_float_only_config` this also covers configs that come from
    a ``"preset"`` (e.g. ``BF16_QCONFIG``) rather than from inline JSON.
    """
    if layer_config is None:
        return False
    specs = {
        type(value).__name__
        for value in vars(layer_config).values()
        if value is not None
    }
    return bool(specs) and specs <= FLOAT_SPEC_NAMES


def has_non_float_spec(cfg_dict: dict | None) -> bool:
    """True when the dict assigns at least one non-BF16/FP16 spec (e.g. INT8)."""
    return bool(layer_config_spec_names(cfg_dict) - FLOAT_SPEC_NAMES)


def int8_island_entries(config: dict[str, Any]) -> list[dict[str, Any]]:
    """``specific_layer_config`` entries that quantize their targets to INT8/MX.

    These are the "islands" of an inverted (float-global) mixed-precision
    config: the global config keeps the model in BF16/FP16 and the specific
    layers are the ones pulled down to INT8.
    """
    return [
        entry
        for entry in config.get("specific_layer_config", [])
        if entry.get("target_node_names")
        and has_non_float_spec(entry.get("layer_config"))
    ]


def is_inverted_mixed_precision_config(
    config: dict[str, Any], global_config: Any
) -> bool:
    """True for a float *global* config that carries INT8 ``specific_layer_config``.

    This is mixed precision written upside down: the non-INT8 part is expressed
    as a BF16/FP16 global spec instead of being excluded from quantization, so
    Quark emits bf16/fp16 Q/DQ — and, with ``BF16QDQToCast``, a pair of ``Cast``
    nodes around every float node. See
    :func:`invert_float_global_config` for the supported topology.
    """
    return is_float_only_layer_config(global_config) and bool(
        int8_island_entries(config)
    )


INVERTED_CONFIG_ERROR = (
    "Inverted mixed-precision config: global_config is BF16/FP16 while "
    "specific_layer_config pulls {n_entries} target pattern(s) down to INT8. "
    "A mixed-precision model must be the other way round — an INT8 "
    "global_config plus an 'exclude' list of the nodes that stay fp32 — "
    "otherwise Quark quantizes the whole float part to bf16/fp16 and (with "
    "BF16QDQToCast) wraps every float node in Cast(to=BFLOAT16)/Cast(to=FLOAT) "
    "pairs, which the compiler then has to undo. "
    "Rewrite the config with "
    "'mixed_precision_quantize.py --input <model.onnx> --config <config.json> "
    "--rewrite-config <fixed.json>', or pass --fp-precision bf16|fp16 if the "
    "bf16/fp16 Q/DQ really is what you want."
)


def match_node_names(
    model: onnx.ModelProto | None, patterns: Iterable[str]
) -> set[str]:
    """Node names matched by Quark target patterns.

    Quark's ``get_all_target_nodes`` treats a pattern starting with ``^`` as a
    regular expression and anything else as an exact node name.
    """
    if model is None:
        raise ValueError(
            "rewriting a float-global config needs the model to resolve the "
            "INT8 target patterns to node names"
        )
    names = [n.name for n in model.graph.node if n.name]
    matched: set[str] = set()
    for pattern in patterns:
        if pattern.startswith("^"):
            compiled = re.compile(pattern)
            matched.update(name for name in names if compiled.match(name))
        elif pattern in names:
            matched.add(pattern)
    return matched


def invert_float_global_config(
    config: dict[str, Any], model: onnx.ModelProto | None
) -> dict[str, Any]:
    """Rewrite a float-global + INT8-islands config into VINT8 + FP32.

    The INT8 ``specific_layer_config`` entries become the global config and
    every other named node is added to ``exclude.node_names`` so it stays fp32
    — the mandatory mixed-precision topology. The result quantizes the same
    nodes to INT8 as the input config, but leaves the rest untouched instead of
    casting it to bf16/fp16.
    """
    entries = int8_island_entries(config)
    if not entries:
        raise ValueError(
            "config has no INT8 specific_layer_config entries to invert; it is "
            "a full BF16/FP16 design, not mixed precision"
        )
    int8_layer_configs = {
        json.dumps(e["layer_config"], sort_keys=True) for e in entries
    }
    if len(int8_layer_configs) > 1:
        raise ValueError(
            "config assigns more than one INT8 layer_config to its islands "
            f"({len(int8_layer_configs)} distinct ones); merge them before "
            "inverting, or write the VINT8 + FP32 config by hand"
        )

    int8_names = match_node_names(
        model, [p for e in entries for p in e["target_node_names"]]
    )
    kept_fp32 = [
        n.name
        for n in model.graph.node  # type: ignore[union-attr]
        if n.name and n.name not in int8_names
    ]

    inverted = {k: v for k, v in config.items() if k != "specific_layer_config"}
    inverted["global_config"] = json.loads(next(iter(int8_layer_configs)))
    exclude = list((config.get("exclude") or {}).get("node_names") or [])
    for name in kept_fp32:
        if name not in exclude:
            exclude.append(name)
    inverted["exclude"] = {"node_names": exclude}
    # BF16QDQToCast only has a meaning for a float global config; keeping it
    # would be misleading in a VINT8 config that emits no bf16 Q/DQ at all.
    extra_options = dict(config.get("extra_options") or {})
    extra_options.pop("BF16QDQToCast", None)
    if extra_options or "extra_options" in config:
        inverted["extra_options"] = extra_options
    print(
        f"  Inverted config: {len(int8_names)} node(s) quantized to INT8, "
        f"{len(exclude)} node(s) excluded (fp32)"
    )
    return inverted


def nodes_with_op_types(
    model: onnx.ModelProto | None, op_types: list[str]
) -> list[onnx.NodeProto]:
    """Model nodes whose op_type is in op_types, named or not."""
    if model is None:
        raise ValueError(
            "--fp-op-types needs the model to resolve op types to node names "
            "when the floating-point layers are kept in fp32"
        )
    wanted = set(op_types)
    nodes = [n for n in model.graph.node if n.op_type in wanted]
    if not nodes:
        print(f"  WARNING: no nodes found for op types {sorted(wanted)}")
    return nodes


def exclusion_names(nodes: Iterable[onnx.NodeProto]) -> list[str]:
    """Names of nodes, warning about the unnamed ones that cannot be excluded
    according to Quark 0.13 API.

    NOTE: Quark resolves exclusions by node name only (``get_all_target_nodes``),
    so a node without the optional ``name`` field cannot be kept out of INT8.
    """
    nodes = list(nodes)
    unnamed = [n for n in nodes if not n.name]
    if unnamed:
        counts = sorted(Counter(n.op_type for n in unnamed).items())
        print(
            f"  WARNING: {len(unnamed)} node(s) have no name and cannot be "
            "excluded by Quark, so they remain eligible for int8: "
            + ", ".join(f"{op}x{count}" for op, count in counts)
            + ". Name them in the ONNX graph (or list them with --fp-nodes) "
            "to keep them in fp32."
        )
    return [n.name for n in nodes if n.name]


def non_float_tensors(model: onnx.ModelProto) -> set[str]:
    """Tensors that shape inference types as non-float (shapes, indices, masks).

    Quark never quantizes them, so they are never an island boundary. Returns an
    empty set when shape inference is not possible (e.g. a model over 2 GB).
    """
    try:
        inferred = onnx.shape_inference.infer_shapes(model)
    except (ValueError, onnx.shape_inference.InferenceError):
        return set()
    floats = FLOAT_ELEM_TYPES | {TensorProto.UNDEFINED}
    infos = [*inferred.graph.value_info, *inferred.graph.input, *inferred.graph.output]
    return {v.name for v in infos if v.type.tensor_type.elem_type not in floats}


#: NPU ops with no INT8 kernel (operator table; vai-special-structures Catalog B).
#: Quantized, they stay FP32 between a DQ and a Q and run on the CPU.
NO_INT8_OPS = frozenset(
    {
        "ArgMax",
        "Atan",
        "GatherElements",
        "GridSample",
        "GroupNormalization",
        "IsNaN",
        "LSTM",
        "PRelu",
        "RotaryEmbedding",
        "Selu",
        "Softplus",
        "ThresholdedRelu",
        "TopK",
        "Where",
    }
)


def no_int8_kernel(
    node: onnx.NodeProto,
    producers: Mapping[str, onnx.NodeProto],
    constants: Container[str],
) -> str | None:
    """Why ``node`` has no INT8 kernel once quantized, or ``None`` if it has one.

    ``"no_int8"`` for :data:`NO_INT8_OPS`; ``"div_by_constant"`` for a ``Div``
    whose dequantized constant divisor the frontend folds into a float
    reciprocal.
    """
    if node.op_type in NO_INT8_OPS:
        # A Where on a constant mask is folded away (MaskDINO's padding mask).
        if node.op_type == "Where" and node.input and node.input[0] in constants:
            return None
        return "no_int8"
    if node.op_type == "Div" and len(node.input) == 2:
        divisor = producers.get(node.input[1])
        if node.input[1] in constants or (
            divisor is not None
            and divisor.op_type in DEQUANT_OP_TYPES
            and divisor.input[0] in constants
        ):
            return "div_by_constant"
    return None


def shared_boundary_nodes(
    model: onnx.ModelProto,
    excluded: set[str],
    non_float: Iterable[str] = (),
    dedicated_qdq_pair: bool = False,
) -> set[str]:
    """Excluded nodes that would read the same DequantizeLinear as a quantized node.

    The float boundary is drawn at a *tensor*, not at a node. When Quark gives
    such a tensor a single DequantizeLinear, FPConversion must preserve that DQ
    in f32 for the INT8 consumers, and the excluded consumers are left needing
    an f32 -> bf16 cast that has no AIE kernel (a CastIntToFloat on the CPU,
    which also splits the partition).

    With ``dedicated_qdq_pair`` Quark only shares the DQ when the tensor has a
    single quantized consumer; with two or more, the excluded consumers keep
    the float tensor and there is no conflict.

    Only node-produced float tensors count: a graph input or a ``non_float``
    tensor (a shape fed to two Reshapes) is not an island boundary, and a
    shared constant is split by :func:`shared_constant_op_types` instead.
    """
    skip = set(non_float)
    produced = {
        o for n in model.graph.node for o in n.output if not n.op_type == "Constant"
    } - skip
    consumers: dict[str, list[onnx.NodeProto]] = {}
    for node in model.graph.node:
        for name in node.input:
            consumers.setdefault(name, []).append(node)

    conflicting: set[str] = set()
    for tensor, users in consumers.items():
        if tensor not in produced or len(users) < 2:
            continue
        float_users = {u.name for u in users if u.name in excluded}
        # Unnamed nodes cannot be excluded, so Quark quantizes them.
        quantized = [u for u in users if u.name not in excluded]
        if dedicated_qdq_pair:
            shares_dq = len(quantized) == 1
        else:
            shares_dq = any(u.name for u in quantized)
        if float_users and shares_dq:
            conflicting |= float_users
    return conflicting


def resolve_shared_boundary_excludes(
    model: onnx.ModelProto, excluded: Iterable[str], dedicated_qdq_pair: bool = False
) -> set[str]:
    """Quantize the excluded nodes that sit on a shared boundary tensor.

    Pulling the excluded consumer into INT8 is the minimal resolution: the
    float region restarts one node later, behind its own Q/DQ, so both domains
    get a DequantizeLinear they do not have to share. Iterates because doing so
    can expose the same conflict on the next node down. An op with no INT8
    kernel stays excluded: quantized, it would run on the CPU itself.
    """
    return _pull_back_shared_boundaries(
        model, set(excluded), *_boundary_context(model), dedicated_qdq_pair
    )


def _boundary_context(model: onnx.ModelProto) -> tuple[set[str], set[str]]:
    """Non-float tensors and ops with no INT8 kernel, the costly part of a pass."""
    producers, _ = graph_maps(model)
    constants = {i.name for i in model.graph.initializer} | {
        o for n in model.graph.node if n.op_type == "Constant" for o in n.output
    }
    no_int8 = {
        n.name for n in model.graph.node if no_int8_kernel(n, producers, constants)
    }
    return non_float_tensors(model), no_int8


def _pull_back_shared_boundaries(
    model: onnx.ModelProto,
    resolved: set[str],
    non_float: set[str],
    no_int8: set[str],
    dedicated_qdq_pair: bool,
) -> set[str]:
    while True:
        conflicting = (
            shared_boundary_nodes(model, resolved, non_float, dedicated_qdq_pair)
            - no_int8
        )
        if not conflicting:
            return resolved
        resolved -= conflicting
        if not resolved:
            return resolved


def matmul_bias_pairs(model: onnx.ModelProto) -> list[tuple[str, str]]:
    """``(MatMul, Add)`` name pairs the frontend fuses into one ``Gemm``.

    A weighted MatMul whose only reader is an ``Add`` with a constant operand.
    """
    constants = {i.name for i in model.graph.initializer} | {
        o for n in model.graph.node if n.op_type == "Constant" for o in n.output
    }
    _, consumers = graph_maps(model)
    pairs = []
    for mm in model.graph.node:
        if mm.op_type != "MatMul" or len(mm.input) != 2 or not mm.name:
            continue
        if mm.input[1] not in constants:
            continue
        users = consumers.get(mm.output[0], [])
        if len(users) != 1 or users[0].op_type != "Add" or not users[0].name:
            continue
        if any(i in constants for i in users[0].input):
            pairs.append((mm.name, users[0].name))
    return pairs


def resolve_excludes(
    model: onnx.ModelProto, excluded: Iterable[str], dedicated_qdq_pair: bool = False
) -> set[str]:
    """Exclusions with no shared boundary tensor and no split MatMul + bias.

    An INT8 MatMul whose bias ``Add`` stays float leaves a Q/DQ inside the
    ``Gemm`` the frontend builds which causes post-DSE compilation to abort.
    The pair goes float together, unless the shared-boundary resolution
    pulls the MatMul back, then both go INT8.
    """
    context = _boundary_context(model)
    pairs = matmul_bias_pairs(model)
    resolved = set(excluded)
    int8_matmuls: set[str] = set()
    while True:
        for mm, add in pairs:
            if (mm in resolved) != (add in resolved):
                if mm in int8_matmuls:
                    resolved.discard(add)
                else:
                    resolved |= {mm, add}
        again = _pull_back_shared_boundaries(
            model, set(resolved), *context, dedicated_qdq_pair
        )
        int8_matmuls |= {mm for mm, _ in pairs if mm in resolved - again}
        if again == resolved:
            return resolved
        resolved = again


def pulled_back_bias_adds(
    model: onnx.ModelProto, excluded: Iterable[str], resolved: Container[str]
) -> set[str]:
    """Excluded bias Adds that :func:`resolve_excludes` quantizes with their MatMul."""
    excluded = set(excluded)
    return {
        add
        for _, add in matmul_bias_pairs(model)
        if add in excluded and add not in resolved
    }


# Limit for shared constant elements. It mirrors onnxslim's weight-tying threshold.
SHARED_CONSTANT_MAX_ELEMENTS = 999

FLOAT_ELEM_TYPES = frozenset(
    {TensorProto.FLOAT, TensorProto.FLOAT16, TensorProto.BFLOAT16, TensorProto.DOUBLE}
)


def shared_constant_op_types(
    model: onnx.ModelProto, excluded: Container[str]
) -> list[str]:
    """Op types to pass as Quark's ``CopySharedInit`` so no constant spans the
    INT8/fp32 boundary, or ``[]`` when no constant does.

    Quark quantizes a constant read by a quantized node once, and that single
    DequantizeLinear replaces the constant for every reader, excluded ones
    included. DSE then fails on a float Mul reading it.
    Quark's preprocessing merges equal-valued constants before
    it quantizes, so constants are grouped by value. ``CopySharedInit`` works
    per op type and leaves the first reader on the original, so every op type
    reading such a group is listed, not only the excluded ones.
    """

    def _constant_tensor(node: onnx.NodeProto) -> onnx.TensorProto | None:
        for a in node.attribute:
            if a.name == "value":
                return a.t
            if a.name in ("value_float", "value_floats"):
                return numpy_helper.from_array(
                    np.asarray(onnx.helper.get_attribute_value(a), np.float32)
                )
        return None

    constants = [(t.name, t) for t in model.graph.initializer] + [
        (n.output[0], t)
        for n in model.graph.node
        if n.op_type == "Constant" and (t := _constant_tensor(n)) is not None
    ]

    _, consumers = graph_maps(model)
    groups: dict[Any, set[str]] = {}
    for name, tensor in constants:
        if tensor.data_type not in FLOAT_ELEM_TYPES:
            continue
        key: Any = ("name", name)
        if (
            not tensor.external_data
            and int(np.prod(tensor.dims)) <= SHARED_CONSTANT_MAX_ELEMENTS
        ):
            value = numpy_helper.to_array(tensor)
            key = (tensor.data_type, tuple(tensor.dims), value.tobytes())
        groups.setdefault(key, set()).add(name)

    op_types: set[str] = set()
    for members in groups.values():
        readers = [u for m in members for u in consumers.get(m, [])]
        # Unnamed nodes cannot be excluded, so Quark quantizes them.
        if any(u.name in excluded for u in readers) and any(
            u.name not in excluded for u in readers
        ):
            op_types |= {u.op_type for u in readers}
    return sorted(op_types)


def gptq_requested(algo_names: Iterable[Any]) -> bool:
    """True when *algo_names* (strings or ``AlgoConfig`` instances) include GPTQ."""
    for name in algo_names:
        if type(name).__name__ == "GPTQConfig":
            return True
        if isinstance(name, str) and name.upper().replace("_", "") == "GPTQ":
            return True
    return False


def constant_weight_matmuls(model: onnx.ModelProto) -> list[str]:
    """MatMul nodes whose weight (input 1) is a graph initializer.

    Mirrors the eligibility test of Quark's ``GptqProcessor``, which rewrites
    only MatMul nodes with ``node.input[1]`` in ``graph.initializer`` — Conv,
    Gemm and activation×activation MatMul are never touched.
    """
    initializers = {init.name for init in model.graph.initializer}
    return [
        node.name
        for node in model.graph.node
        if node.op_type == "MatMul"
        and len(node.input) > 1
        and node.input[1] in initializers
    ]


GPTQ_WEIGHT_ONLY_ERROR = (
    "GPTQ is weight-only: once UseGPTQ is set, Quark's quantizer silently "
    "switches to weights_only, so every activation stays in floating point "
    "regardless of the configured specs, and the result scores a near-perfect "
    "PSNR against the FP32 reference while nothing runs in INT8. If a "
    'weight-only model is the intended deliverable, state "WeightsOnly": true '
    "in the config's extra_options; otherwise drop GPTQ from algo_config."
)

GPTQ_NO_MATMUL_ERROR = (
    "GPTQ rewrites only MatMul nodes whose weight is a constant (a graph "
    "initializer), and this model has none, so Quark's GptqProcessor would "
    "leave every weight untouched. Drop GPTQ from algo_config."
)


def check_gptq_applicability(
    algo_names: list[Any],
    extra_options: dict[str, Any],
    model: onnx.ModelProto | None,
) -> None:
    """Refuse a GPTQ request that cannot produce the configured model."""
    if not gptq_requested(algo_names):
        return
    if extra_options.get("WeightsOnly") is not True:
        raise ValueError(GPTQ_WEIGHT_ONLY_ERROR)
    if model is not None and not constant_weight_matmuls(model):
        raise ValueError(GPTQ_NO_MATMUL_ERROR)


def build_qconfig_from_json(
    config: dict[str, Any],
    fp_nodes: list[str] | None = None,
    fp_op_types: list[str] | None = None,
    fp_precision: str = DEFAULT_FP_PRECISION,
    tmp_dir: str | None = None,
    model: onnx.ModelProto | None = None,
) -> QConfig:
    """Build Quark QConfig from JSON config dict.
    A ``"preset"`` key seeds the config from the matching
    ``<NAME>_QCONFIG``.
    """
    if not QUARK_AVAILABLE:
        raise RuntimeError("Quark is not installed")

    preset_name = config.get("preset")
    base = load_preset(preset_name) if preset_name else None
    if base is not None:
        print(f"  Seeded from {preset_name.upper()}_QCONFIG preset")

    global_cfg = config.get("global_config")
    if global_cfg:
        global_config = build_layer_config(global_cfg)
    elif base is not None:
        global_config = base.global_config
    else:
        global_config = build_layer_config({})

    # A float-only global config is a full BF16/FP16 request, not mixed
    # precision, so it keeps quantizing in float.
    if fp_precision == "fp32" and is_inverted_mixed_precision_config(
        config, global_config
    ):
        raise ValueError(
            INVERTED_CONFIG_ERROR.format(n_entries=len(int8_island_entries(config)))
        )
    keep_fp32 = fp_precision == "fp32" and not is_float_only_layer_config(global_config)

    layer_type_config = {}

    # Build specific_layer_config as dict[QLayerConfig, list[str]]
    # QConfig expects: {QLayerConfig_instance: [pattern1, pattern2, ...]}
    # where patterns starting with ^ are treated as regex, others as exact names.
    # IMPORTANT: Regex patterns MUST start with ^ AND contain .* to be valid.
    specific_layer_config: dict[Any, list[str]] = {}

    # Node name patterns that must stay FP32 (excluded from quantization).
    fp32_patterns: list[str] = []

    # Process specific_layer_config from JSON
    for entry in config.get("specific_layer_config", []):
        target_names = entry.get("target_node_names", [])
        if not target_names:
            continue
        layer_cfg = entry["layer_config"]
        if keep_fp32 and is_float_only_config(layer_cfg):
            print(
                f"  Keeping {len(target_names)} BF16/FP16 target pattern(s) in fp32 "
                "(excluded from quantization); pass --fp-precision bf16|fp16 to "
                "quantize them explicitly"
            )
            fp32_patterns.extend(target_names)
            continue
        specific_layer_config[build_layer_config(layer_cfg)] = target_names

    if keep_fp32:
        # Default mixed-precision behaviour: the floating-point layers are left
        # untouched in fp32 rather than quantized to bf16/fp16.
        if fp_nodes:
            fp32_patterns.extend(fp_nodes)
        if fp_op_types:
            fp32_patterns.extend(
                exclusion_names(nodes_with_op_types(model, fp_op_types))
            )
    else:
        fp_spec_name = "Float16Spec" if fp_precision == "fp16" else "BFloat16Spec"
        # FP overrides for specific nodes (passed via --fp-nodes CLI arg)
        if fp_nodes:
            fp_lc = QLayerConfig(
                input_tensors=resolve_spec(fp_spec_name),
                weight=resolve_spec(fp_spec_name),
            )
            # Use exact node names (not regex) for --fp-nodes arguments.
            # Quark's get_all_target_nodes treats non-^ strings as exact matches.
            fp_node_patterns = list(fp_nodes)
            if fp_lc in specific_layer_config:
                specific_layer_config[fp_lc].extend(fp_node_patterns)
            else:
                specific_layer_config[fp_lc] = fp_node_patterns

        # FP overrides for op types
        if fp_op_types:
            fp_type_lc = QLayerConfig(
                input_tensors=resolve_spec(fp_spec_name),
                weight=resolve_spec(fp_spec_name),
            )
            layer_type_config[fp_type_lc] = fp_op_types

    # Extra options
    extra_options = dict(preset_options(base)) if base is not None else {}
    extra_options.update(NPU_OPTION_DEFAULTS)
    extra_options.update(config.get("extra_options", {}))

    # Handle BFP attributes
    if "BFPAttributes" not in extra_options:
        # Check if any spec uses MX6
        has_mx6 = False
        if "MX6" in str(config.get("global_config", {})):
            has_mx6 = True
        for entry in config.get("specific_layer_config", []):
            if "MX6" in str(entry.get("layer_config", {})):
                has_mx6 = True
        if has_mx6:
            extra_options["BFPAttributes"] = DEFAULT_MICROEXPONENTS_PARAMS

    if tmp_dir:
        extra_options["TmpDir"] = tmp_dir

    for name in drop_unsupported_options(extra_options):
        print(
            f"  {name}: not supported by Quark {check_quark_version()}, not "
            "applied (it is applied once Quark supports it)"
        )
    if extra_options.get("RefineBF16RoundingMode"):
        print(
            "  RefineBF16RoundingMode: applied. BF16 rounding, and so accuracy, "
            "differs from runs on a Quark that dropped it (e.g. 0.13)"
        )

    # Nodes kept at their original (float) precision.
    exclude_cfg = config.get("exclude", {})
    exclude_nodes = list(exclude_cfg.get("node_names") or []) if exclude_cfg else []
    for pattern in fp32_patterns:
        if pattern not in exclude_nodes:
            exclude_nodes.append(pattern)
    stems = find_focus_stems(model) if model is not None else []
    # Full VINT8 (no float part, no MX): the stem stays INT8 like the manual
    # model, which compiles to one partition only with one shared input Q/DQ.
    full_vint8 = (
        bool(stems)
        and not exclude_nodes
        and not layer_type_config
        and all(
            type(spec).__name__.lower().endswith("int8spec")
            for lc in (global_config, *specific_layer_config)
            for spec in vars(lc).values()
            if spec is not None
        )
    )
    if full_vint8 and "DedicatedQDQPair" not in config.get("extra_options", {}):
        extra_options["DedicatedQDQPair"] = False
        print(
            "  Focus stem in a full VINT8 model: DedicatedQDQPair false, so the "
            "stem stays INT8 behind one shared input Q/DQ"
        )
    keep_stem_int8 = full_vint8 and not extra_options.get("DedicatedQDQPair")
    if stems and config.get("skip_space_to_depth_concat", not keep_stem_int8):
        stem = focus_stem_nodes(stems)
        if stem:
            print(
                f"  Focus stem Slice + Concat kept in fp32 "
                f"(skip_space_to_depth_concat): {len(stem)} node(s)"
            )
            exclude_nodes += sorted(
                expand_exclusion_aliases(model, stem) - set(exclude_nodes)
            )
    if exclude_nodes and model is not None:
        matched = set(match_node_names(model, exclude_nodes))
        resolved = resolve_excludes(
            model, matched, bool(extra_options.get("DedicatedQDQPair", False))
        )
        if resolved != matched:
            # Patterns cannot express the exception, so list the names instead.
            bias_adds = pulled_back_bias_adds(model, matched, resolved)
            if matched - resolved - bias_adds:
                print(
                    f"  {len(matched - resolved - bias_adds)} excluded node(s) "
                    "share an input tensor with a quantized node and are "
                    "quantized instead, so neither domain has to share a "
                    "DequantizeLinear"
                )
            if bias_adds:
                print(
                    f"  {len(bias_adds)} bias Add(s) follow their MatMul back "
                    "into INT8"
                )
            if resolved - matched:
                print(
                    f"  {len(resolved - matched)} MatMul/bias-Add node(s) follow "
                    "their excluded partner into fp32, so the Gemm they form has "
                    "one precision"
                )
            exclude_nodes = sorted(resolved | expand_exclusion_aliases(model, resolved))
        else:
            # The patterns already match every excluded node, so keep them
            # (regexes included) and only add the `<matmul>_output_0` name
            # Quark's MatMul + bias Add -> Gemm fusion gives the node; without
            # it the exclusion of that Gemm silently matches nothing.
            float_mms = {mm for mm, _ in matmul_bias_pairs(model) if mm in resolved}
            exclude_nodes += sorted(
                expand_exclusion_aliases(model, float_mms) - set(exclude_nodes)
            )
        if "CopySharedInit" not in extra_options:
            copy_types = shared_constant_op_types(model, resolved)
            if copy_types:
                extra_options["CopySharedInit"] = copy_types
                print(
                    "  Constants read by both quantized and excluded nodes are "
                    f"duplicated per reader: CopySharedInit {copy_types}"
                )
    if exclude_nodes:
        print(
            "  Nodes kept in fp32 (excluded from quantization): "
            f"{len(exclude_nodes)}"
        )

    # Algorithms. Nothing is applied by default.
    algo_names = config.get("algo_config", [])
    if algo_names:
        check_gptq_applicability(algo_names, extra_options, model)
        print(f"  Algorithms: {', '.join(str(a) for a in algo_names)}")

    # Build QConfig — pass specific_layer_config so per-layer overrides take effect
    qconfig = QConfig(
        global_config=global_config,
        specific_layer_config=specific_layer_config if specific_layer_config else None,
        layer_type_config=layer_type_config if layer_type_config else None,
        exclude=exclude_nodes if exclude_nodes else None,
        algo_config=resolve_algo_configs(algo_names) or None,
        extra_options=extra_options,
    )
    normalize_extra_options(qconfig)
    return qconfig


# =============================================================================
# AdaRound (optional fine-tuning algorithm)
# =============================================================================


def check_adaround_requirements() -> None:
    """Raise a clear error if PyTorch (required by Quark's AdaRound) is missing."""
    try:
        import torch  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "--adaround requires PyTorch, which quark.onnx uses to run the "
            "AdaRound fine-tuning loop, but it is not importable in this "
            "environment. Install it (pip install torch) or rerun without "
            "--adaround."
        ) from e


def build_adaround_config(
    data_size: int,
    batch_size: int = DEFAULT_ADAROUND_BATCH_SIZE,
    learning_rate: float | None = None,
    num_iterations: int | None = None,
    drop_ratio: float | None = None,
) -> AdaRoundConfig:
    """Build a quark.onnx AdaRoundConfig (new-style QConfig.algo_config entry).

    The following settings can also be overriden by the user:
    - data_size which has no default and will be set based on the number of calibration
      samples
    - batch_size
    - learning_rate
    - num_iterations
    - drop_ratio
    """
    if not QUARK_AVAILABLE:
        raise RuntimeError("Quark is not installed")
    kwargs: dict[str, Any] = {"data_size": data_size, "batch_size": batch_size}
    if learning_rate is not None:
        kwargs["learning_rate"] = learning_rate
    if num_iterations is not None:
        kwargs["num_iterations"] = num_iterations
    if drop_ratio is not None:
        kwargs["drop_ratio"] = drop_ratio
    return AdaRoundConfig(**kwargs)


def apply_adaround(qconfig: QConfig, **adaround_kwargs: Any) -> QConfig:
    """Thin wrapper attaching an AdaRound algo_config to an existing QConfig.

    build_qconfig_from_json's JSON schema has no field for AdaRound's own
    parameters, so this is applied as a separate step on the QConfig it
    already built.
    """
    qconfig.algo_config = list(qconfig.algo_config or []) + [
        build_adaround_config(**adaround_kwargs)
    ]
    return qconfig


# =============================================================================
# Temporary directories on network filesystems
# =============================================================================

# Unlinking a still-open file here leaves a hidden .nfsXXXX file behind, so
# removing its directory fails with ENOTEMPTY.
NETWORK_FS_TYPES = frozenset({"nfs", "nfs4", "cifs", "smb3", "smbfs", "fuse.sshfs"})


def filesystem_type(path: str, mounts: str | None = None) -> str | None:
    """Type of the filesystem holding *path* (from /proc/mounts), or None."""
    if mounts is None:
        try:
            with open("/proc/mounts") as f:
                mounts = f.read()
        except OSError:
            return None
    path = os.path.realpath(path)
    best_mount, best_type = "", None
    for line in mounts.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        mount_point = fields[1].replace("\\040", " ")
        inside = path == mount_point or path.startswith(mount_point.rstrip("/") + "/")
        if inside and len(mount_point) > len(best_mount):
            best_mount, best_type = mount_point, fields[2]
    return best_type


def warn_if_tmp_on_network_fs(tmp_dir: str | None) -> None:
    """Warn when TMPDIR or --tmp-dir lives on NFS or another network filesystem."""
    for label, path in (("TMPDIR", tempfile.gettempdir()), ("--tmp-dir", tmp_dir)):
        fs_type = filesystem_type(path) if path else None
        if fs_type in NETWORK_FS_TYPES:
            print(
                f"WARNING: {label} ({path}) is on a network filesystem ({fs_type}). "
                "Temporary-directory cleanup can fail there; this script ignores "
                "those cleanup errors, but local disk is faster and safer when "
                "allowed."
            )


@contextlib.contextmanager
def tolerate_tmpdir_cleanup_errors():
    """Default tempfile.TemporaryDirectory to ignore_cleanup_errors=True.

    onnxruntime's save_and_reload_model_with_shape_infer, which Quark calls
    after calibration, otherwise loses the finished model to an NFS rmdir
    failure.
    """
    original = tempfile.TemporaryDirectory

    class _LenientTemporaryDirectory(original):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs.setdefault("ignore_cleanup_errors", True)
            super().__init__(*args, **kwargs)

    tempfile.TemporaryDirectory = _LenientTemporaryDirectory
    try:
        yield
    finally:
        tempfile.TemporaryDirectory = original


# ORT graph transformers that Quark's OptimizeModel step (ORT_ENABLE_BASIC)
# must not run, because they rewrite patterns VAIML fuses into forms it does not.
ORT_DISABLED_OPTIMIZERS = (
    # YOLOX Focus stem: Slice x4 + Concat -> SpaceToDepth + Gather. VAIML fuses
    # Slice + Concat into the first Conv but builds SpaceToDepth as a separate
    # kernel chain (~5x slower stem on VE2).
    "SliceConcatToSpaceToDepthFusion",
)


@contextlib.contextmanager
def disable_ort_optimizers(names: Iterable[str] = ORT_DISABLED_OPTIMIZERS):
    """Disable the ORT graph transformers *names* in every InferenceSession.

    ORT honours ``disabled_optimizers`` only as an InferenceSession argument
    (a session-config entry does not work), and Quark creates sessions in many
    places. So InferenceSession is replaced, for the duration of the block, in
    onnxruntime and in every module that imported it by name. ORT ignores
    names it does not know, so this is safe on older ORT builds.
    """
    extra = list(names)
    try:
        import onnxruntime as ort
    except ImportError:
        ort = None
    original = getattr(ort, "InferenceSession", None)
    if not extra or not isinstance(original, type):
        yield
        return

    class _Session(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            disabled = list(kwargs.get("disabled_optimizers") or [])
            disabled += [n for n in extra if n not in disabled]
            kwargs["disabled_optimizers"] = disabled
            super().__init__(*args, **kwargs)

    def _rebind(old: Any, new: Any) -> None:
        for module in list(sys.modules.values()):
            namespace = getattr(module, "__dict__", None)
            module_name = getattr(module, "__name__", "") or ""
            # onnxruntime.capi defines the class; its own references must stay.
            if (
                isinstance(namespace, dict)
                and namespace.get("InferenceSession") is old
                and not module_name.startswith("onnxruntime.capi")
            ):
                namespace["InferenceSession"] = new

    _rebind(original, _Session)
    try:
        yield
    finally:
        _rebind(_Session, original)


# =============================================================================
# Main quantization logic
# =============================================================================

_ACT_FIELDS = ("input_tensors", "output_tensors", "activation")


def quantizes_activations(lc) -> bool:
    return any(
        type(getattr(lc, f, None)).__name__ not in FLOAT_SPEC_NAMES
        for f in _ACT_FIELDS
        if getattr(lc, f, None) is not None
    )


# Quark's single-node fake-quantization ops.
FUNCTIONAL_QUANT_OPS = frozenset(
    {
        # MX6 in vaiml is represented by BFPQuantizeDequantize.
        ("com.amd.quark", "BFPQuantizeDequantize"),
    }
)


def _is_functional_quant(node: onnx.NodeProto | None) -> bool:
    return node is not None and (node.domain, node.op_type) in FUNCTIONAL_QUANT_OPS


def quantize_model(
    input_path: str,
    output_path: str,
    config_path: str,
    fp_nodes: list[str] | None = None,
    fp_op_types: list[str] | None = None,
    fp_precision: str = DEFAULT_FP_PRECISION,
    calibration_paths: list[str] | None = None,
    num_calibration_samples: int | None = None,
    random_seed: int = 2024,
    distribution: str = "positive",
    tmp_dir: str | None = None,
    image_preprocess: ImagePreprocess | None = None,
    adaround: bool = False,
    adaround_batch_size: int = DEFAULT_ADAROUND_BATCH_SIZE,
    adaround_learning_rate: float | None = None,
    adaround_num_iterations: int | None = None,
    adaround_drop_ratio: float | None = None,
) -> None:
    """Quantize model using Quark with JSON config."""
    if not QUARK_AVAILABLE:
        print("ERROR: Quark is not installed. Install it with:")
        print(f"  pip install amd-quark=={REQUIRED_QUARK_VERSION}")
        sys.exit(1)

    try:
        print(f"Using amd-quark {check_quark_version()}")
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    if adaround:
        check_adaround_requirements()

    # Load config
    print(f"Loading config: {config_path}")
    with open(config_path) as f:
        config = json.load(f)
    ort_disabled = config_ort_disabled_optimizers(config)

    # Loaded up front: op-type -> node-name resolution needs the graph.
    model = load_model(input_path)

    # Build QConfig. AdaRound is attached after the calibration reader exists,
    # so its data_size is the number of samples actually used.
    print("Building quantization config...")
    qconfig = build_qconfig_from_json(
        config, fp_nodes, fp_op_types, fp_precision, tmp_dir, model
    )

    # Prepare calibration reader.
    use_random = bool(preset_options(qconfig).get("UseRandomData", False))
    if use_random and calibration_paths:
        raise ValueError(
            "UseRandomData is true but calibration data was supplied "
            f"({len(calibration_paths)} file(s)). 'Drop --calibration-data, "
            f'or set "UseRandomData": false in the config\'s extra_options.'
        )
    if use_random:
        print("  Using random calibration data (from config)")
        set_options(qconfig, UseRandomData=True)
        reader = None
        # The flag is ignored with UseRandomData
        num_used = 1
    elif calibration_paths:
        print(f"  Loading calibration data from {len(calibration_paths)} path(s)")
        reader = CalibrationDataReader(
            model,
            calibration_paths,
            num_calibration_samples,
            random_seed,
            image_preprocess=image_preprocess,
        )
        num_used = len(reader.samples)
        if (
            num_calibration_samples is not None
            and num_calibration_samples > reader.num_available
        ):
            print(
                f"WARNING: --num-calibration-samples {num_calibration_samples} "
                f"requested but only {reader.num_available} calibration "
                f"sample(s) available; using all {reader.num_available}."
            )
        if num_used < reader.num_available:
            print(
                f"  Using the first {num_used} of {reader.num_available} "
                "calibration sample(s) (--num-calibration-samples)"
            )
        else:
            print(f"  Using all {num_used} calibration sample(s)")
    else:
        print(
            f"  Generating random calibration data (seed={random_seed}, distribution={distribution})"
        )
        reader = CalibrationDataReader(
            model, None, num_calibration_samples, random_seed, distribution
        )
        num_used = len(reader.samples)

    if adaround:
        apply_adaround(
            qconfig,
            data_size=num_used,
            batch_size=adaround_batch_size,
            learning_rate=adaround_learning_rate,
            num_iterations=adaround_num_iterations,
            drop_ratio=adaround_drop_ratio,
        )
        # Matched by class name rather than isinstance: AdaRoundConfig is only
        # bound when the quark import at the top of this module succeeded.
        algos = qconfig.algo_config or []
        algo = next(
            (a for a in algos if type(a).__name__ == "AdaRoundConfig"),
            algos[-1] if algos else None,
        )
        if algo is not None:
            print(
                f"  AdaRound enabled: data_size={algo.data_size}, "
                f"batch_size={algo.batch_size}, learning_rate={algo.learning_rate}, "
                f"num_iterations={algo.num_iterations}, drop_ratio={algo.drop_ratio}, "
                f"mem_opt_level={algo.mem_opt_level}"
            )

    print(f"  Effective config: {describe_config(qconfig)}")

    # Run quantization
    warn_if_tmp_on_network_fs(tmp_dir)
    print(f"Quantizing: {input_path} → {output_path}")
    quantizer = ModelQuantizer(qconfig)
    with tolerate_tmpdir_cleanup_errors(), disable_ort_optimizers(ort_disabled):
        quantizer.quantize_model(
            input_path, output_path, calibration_data_reader=reader
        )
    print("  Quantization complete!")

    if config.get("remove_qdq_inside_conv_silu", False):
        edited = load_model(output_path)
        bypassed, pruned = remove_qdq_inside_conv_silu(edited)
        if bypassed:
            save_model(edited, output_path)
        print(
            f"  remove_qdq_inside_conv_silu: removed {pruned} BFP node(s) on "
            f"SiLU Sigmoid->Mul edges ({bypassed} Mul input(s) rewired); "
            "Conv-output BFPs kept"
        )

    if not output_path.endswith(".onnxtxt"):
        stamp_metadata(
            output_path,
            config_metadata(
                qconfig,
                quant_config_preset=config.get("preset", "custom"),
                source_model=os.path.basename(input_path),
            ),
        )

    # Report
    quantized = (
        onnx.load(output_path)
        if not output_path.endswith(".onnxtxt")
        else load_model(output_path)
    )
    n_q = sum(1 for n in quantized.graph.node if n.op_type == "QuantizeLinear")
    n_dq = sum(1 for n in quantized.graph.node if n.op_type == "DequantizeLinear")
    n_eq = sum(1 for n in quantized.graph.node if n.op_type == "ExtendedQuantizeLinear")
    n_edq = sum(
        1 for n in quantized.graph.node if n.op_type == "ExtendedDequantizeLinear"
    )
    print(f"  QDQ nodes: {n_q} Q + {n_dq} DQ")
    if n_eq or n_edq:
        print(f"  Extended QDQ: {n_eq} EQ + {n_edq} EDQ")
    n_bfp = sum(1 for n in quantized.graph.node if _is_functional_quant(n))
    if n_bfp:
        print(f"  BFP QDQ nodes: {n_bfp}")
    # A quantized activation shows up as a Q (standard, extended or BFP) node;
    # quantized weights alone produce only DQs. Zero Qs where the config
    # quantizes activations means nothing runs in INT8, however well the model
    # scores against the FP32 reference — the activations *are* FP32.
    weights_only = bool(preset_options(qconfig).get("WeightsOnly", False))
    activations_expected = not weights_only and (
        not is_float_only_layer_config(getattr(qconfig, "global_config", None))
        or any(
            quantizes_activations(lc)
            for lc in getattr(qconfig, "specific_layer_config", None) or {}
        )
    )
    if activations_expected and not (n_q + n_eq + n_bfp):
        raise RuntimeError(
            f"{output_path} carries 0 activation quantize nodes (QuantizeLinear, "
            "ExtendedQuantizeLinear or BFPQuantizeDequantize) even though the "
            "config quantizes activations, so no accuracy score against the "
            "FP32 reference says anything about INT8. Typical causes: a "
            "weight-only algorithm (GPTQ), 'WeightsOnly': true, or an "
            "'OpTypesToQuantize' allow-list matching no node. Fix the Quark "
            'config, or state "WeightsOnly": true in extra_options if a '
            "weight-only model is really wanted."
        )
    n_float_cast = sum(
        1
        for n in quantized.graph.node
        if n.op_type == "Cast"
        and any(
            a.name == "to" and a.i in (TensorProto.BFLOAT16, TensorProto.FLOAT16)
            for a in n.attribute
        )
    )
    if n_float_cast:
        print(f"  bf16/fp16 Cast nodes: {n_float_cast}")
        if fp_precision == "fp32" and not is_float_only_layer_config(
            qconfig.global_config
        ):
            raise RuntimeError(
                f"{output_path} carries {n_float_cast} bf16/fp16 Cast node(s) "
                "even though the floating-point part of this mixed-precision "
                "model was meant to stay fp32. The non-INT8 nodes must be "
                "excluded from quantization ('exclude' / --fp-nodes / "
                "--fp-op-types), never given a BFloat16Spec/Float16Spec. Fix "
                "the Quark config, or pass --fp-precision bf16|fp16 if the "
                "casts really are wanted."
            )
    print(f"  Total nodes: {len(quantized.graph.node)}")
    report_quantization_scales(check_quantization_scales(quantized))
    report_asymmetric_quant_boundaries(check_asymmetric_quant_boundaries(quantized))
    report_island_boundaries(check_island_boundaries(quantized))
    report_shared_constant_dequantize(check_shared_constant_dequantize(quantized))
    report_pad_fed_quantize_linear(check_pad_fed_quantize_linear(quantized))
    rewrite = check_space_to_depth_rewrite(model, quantized)
    if "SliceConcatToSpaceToDepthFusion" in ort_disabled:
        assert_no_space_to_depth_rewrite(rewrite, output_path)
    elif rewrite:
        print(f"  WARNING: quantization added {rewrite} (ort_disabled_optimizers)")
    # Only stems build_qconfig_from_json kept float; a full VINT8 stem is INT8.
    excluded = set(qconfig.exclude or [])
    if any(s["concat"].name in excluded for s in find_focus_stems(model)):
        assert_focus_stem_unquantized(
            check_focus_stem_quantized(model, quantized), output_path
        )
    if preset_options(qconfig).get("RefineBF16RoundingMode"):
        assert_bf16_rounding_refined(quantized, output_path)


def assert_bf16_rounding_refined(quantized: onnx.ModelProto, output_path: str) -> None:
    """Fail when RefineBF16RoundingMode reached Quark but no BFP node shows it."""
    bfp = [n for n in quantized.graph.node if n.op_type == "BFPQuantizeDequantize"]
    if bfp and not any(
        a.name == "convert_to_bfloat_with_rounding_mode"
        for n in bfp
        for a in n.attribute
    ):
        raise RuntimeError(
            f"{output_path}: RefineBF16RoundingMode was passed to Quark, but none "
            f"of the {len(bfp)} BFPQuantizeDequantize node(s) carries "
            "convert_to_bfloat_with_rounding_mode, so it did not run."
        )


def config_ort_disabled_optimizers(config: dict[str, Any]) -> list[str]:
    """The config's "ort_disabled_optimizers", which must be a list of names."""
    names = config.get("ort_disabled_optimizers", list(ORT_DISABLED_OPTIMIZERS))
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError(
            '"ort_disabled_optimizers" must be a list of onnxruntime optimizer '
            'names, e.g. ["SliceConcatToSpaceToDepthFusion"] (the default) or '
            f"[] to disable the guard; got {names!r}"
        )
    return names


# =============================================================================
# Exploration mode
# =============================================================================

# Default for both synthetic inputs generated and calibration files read.
DEFAULT_EXPLORE_NUM_SAMPLES = 10

# ONNX operators VAIML maps to the NPU that transform tensor *values*.
# Only compute ops are considered for promotion.
# Intentionally excluded:
# - comparison/logical/bitwise/IsNan: boolean ops have no usable dynamic range
# - ArgMax/ArgMin/IsNaN: index outputs have no usable dynamic range
# - Cast/CastLike and Q/DQ ops: these perform data type conversion, not arithmetic.
# - ops lowered purely by decomposition (no kernel of their own).
COMPUTE_OPS_BY_CATEGORY: dict[str, frozenset[str]] = {
    "activations_softmax": frozenset({"Softmax"}),
    "arithmetic_binary": frozenset(
        {"Add", "Div", "Max", "Min", "Mod", "Mul", "Pow", "Sub"}
    ),
    "convolution": frozenset({"Conv", "ConvTranspose"}),
    "custom": frozenset({"RotaryEmbedding"}),
    "interpolation_selection": frozenset({"Resize", "Where"}),
    "elementwise_unary": frozenset(
        {
            "Abs",
            "Atan",
            "Ceil",
            "Clip",
            "Elu",
            "Erf",
            "Exp",
            "Floor",
            "Gelu",
            "HardSigmoid",
            "HardSwish",
            "LeakyRelu",
            "Log",
            "Mish",
            "Neg",
            "Reciprocal",
            "Relu",
            "Round",
            "Shrink",
            "Sigmoid",
            "Sign",
            "Sin",
            "Softplus",
            "Sqrt",
            "Tanh",
        }
    ),
    "grid_sampling": frozenset({"GridSample"}),
    "matmul_linalg": frozenset({"Gemm", "MatMul"}),
    "normalization": frozenset(
        {
            "BatchNormalization",
            "GroupNormalization",
            "InstanceNormalization",
            "LayerNormalization",
        }
    ),
    "pooling": frozenset({"AveragePool", "GlobalAveragePool", "MaxPool"}),
    "recurrent_attention": frozenset({"Attention", "LSTM"}),
    "reduction": frozenset(
        {
            "ReduceL2",
            "ReduceMax",
            "ReduceMean",
            "ReduceMin",
            "ReduceSum",
        }
    ),
}


def compute_ops(categories: Iterable[str] | None = None) -> frozenset[str]:
    """Default-domain compute-op types, optionally restricted to categories.

    Domain-qualified operators are not here; see COMPUTE_OPS_BY_DOMAIN.
    """
    if categories is None:
        selected = COMPUTE_OPS_BY_CATEGORY.values()
    else:
        missing = sorted(set(categories) - set(COMPUTE_OPS_BY_CATEGORY))
        if missing:
            raise ValueError(
                f"Unknown compute-op categories: {missing}. "
                f"Choose from: {sorted(COMPUTE_OPS_BY_CATEGORY)}"
            )
        selected = [COMPUTE_OPS_BY_CATEGORY[c] for c in categories]
    return frozenset().union(*selected) if selected else frozenset()


# ONNX ops in non-default domain.
COMPUTE_OPS_BY_DOMAIN: dict[str, frozenset[str]] = {
    "com.microsoft": frozenset({"MatMulNBits"}),
}

# An empty node domain means the default ONNX domain.
DEFAULT_ONNX_DOMAINS = frozenset({""})


def is_compute_node(node: onnx.NodeProto) -> bool:
    """Whether a node is a compute op whose precision is worth ranking."""
    domain = node.domain or ""
    if domain in DEFAULT_ONNX_DOMAINS:
        return node.op_type in compute_ops()
    return node.op_type in COMPUTE_OPS_BY_DOMAIN.get(domain, frozenset())


def sensitivity_samples(
    model: onnx.ModelProto,
    num_samples: int,
    seed: int,
    calibration_paths: list[str] | None,
    distribution: str,
    image_preprocess: ImagePreprocess | None = None,
) -> list[dict[str, np.ndarray]]:
    """Input feeds for sensitivity analysis, preferring real calibration data.

    Falls back to synthetic inputs when no calibration data is given, and says
    so: as the ranking decides promotion order, we want to be informed about
    what kind of data have been used.
    """
    reader = CalibrationDataReader(
        model, calibration_paths, num_samples, seed, distribution, image_preprocess
    )
    samples = reader.samples

    if calibration_paths:
        print(
            f"  Sensitivity ranking from calibration data "
            f"({reader.num_available} sample(s) from {len(calibration_paths)} path(s))"
        )
    else:
        print(
            f"WARNING: No --calibration-data given; the sensitivity ranking is "
            f"measured on synthetic '{distribution}' inputs."
        )

    if reader.num_available > len(samples):
        print(
            f"  Using the first {len(samples)} of {reader.num_available} sample(s) "
            f"for sensitivity analysis (--explore-num-samples)"
        )
    return samples


def infer_shapes_or_declared(model: onnx.ModelProto, purpose: str) -> onnx.ModelProto:
    """Run ONNX shape inference, falling back to the path-based API.

    ``infer_shapes`` serializes the model in memory and fails above the 2 GB
    protobuf limit; ``infer_shapes_path`` handles models with external data.
    If both fail, warns and returns ``model`` unchanged (declared types only),
    so that ``purpose`` is known to run on partial information.
    """
    try:
        return onnx.shape_inference.infer_shapes(model)
    except Exception as first_error:  # noqa: BLE001
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src = os.path.join(tmp, "model.onnx")
                dst = os.path.join(tmp, "model_inferred.onnx")
                # Saving with external data strips the weights from the proto
                # it is given, so save a copy and leave the caller's intact.
                copy = onnx.ModelProto()
                copy.CopyFrom(model)
                onnx.save_model(copy, src, save_as_external_data=True)
                onnx.shape_inference.infer_shapes_path(src, dst)
                return onnx.load(dst)
        except Exception as second_error:  # noqa: BLE001
            print(
                f"WARNING: ONNX shape inference failed ({first_error}; "
                f"path-based retry: {second_error}). Using declared tensor "
                f"types only, so {purpose} may be incomplete."
            )
            return model


def tensor_elem_types(model: onnx.ModelProto) -> dict[str, int]:
    """Element type of every tensor whose type is known after shape inference.

    Probing a tensor as an extra graph output needs its real element type: an
    int64 tensor (TopK indices, shape arithmetic) declared FLOAT makes ORT
    refuse the whole session. See infer_shapes_or_declared for the fallback.
    """
    inferred = infer_shapes_or_declared(model, "tensor element types")
    types: dict[str, int] = {}
    for vi in (
        *inferred.graph.input,
        *inferred.graph.value_info,
        *inferred.graph.output,
    ):
        if vi.type.tensor_type.elem_type:
            types[vi.name] = vi.type.tensor_type.elem_type
    return types


def explore_sensitivity(
    input_path: str,
    num_samples: int = DEFAULT_EXPLORE_NUM_SAMPLES,
    seed: int = 2024,
    calibration_paths: list[str] | None = None,
    distribution: str = "positive",
    image_preprocess: ImagePreprocess | None = None,
) -> dict[str, float]:
    """Run sensitivity analysis to identify accuracy-critical layers.

    For each layer, computes the output range and estimates the quantization
    error when using INT8 vs BF16.

    Returns dict of {node_name: sensitivity_score} sorted by sensitivity.
    """
    import onnxruntime as ort

    model = load_model(input_path)

    # Get all compute nodes
    target_nodes = [n for n in model.graph.node if n.name and is_compute_node(n)]

    if not target_nodes:
        print("WARNING: No named compute nodes found for sensitivity analysis")
        return {}

    # Add intermediate outputs
    model_copy = onnx.ModelProto()
    model_copy.CopyFrom(model)

    existing_outputs = {o.name for o in model_copy.graph.output}
    elem_types = tensor_elem_types(model)
    node_output_map = {}
    for node in model_copy.graph.node:
        if not node.name or not node.output:
            continue
        elem_type = elem_types.get(node.output[0], TensorProto.FLOAT)
        if elem_type not in FLOAT_ELEM_TYPES:
            continue
        node_output_map[node.name] = node.output[0]
        if node.output[0] not in existing_outputs:
            vi = onnx.helper.make_tensor_value_info(node.output[0], elem_type, None)
            model_copy.graph.output.append(vi)

    # Run inference
    try:
        sess = ort.InferenceSession(
            model_copy.SerializeToString(), providers=["CPUExecutionProvider"]
        )
    except Exception as e:
        print(f"WARNING: Cannot create session for exploration: {e}")
        return {}

    samples = sensitivity_samples(
        model, num_samples, seed, calibration_paths, distribution, image_preprocess
    )
    sensitivities: dict[str, list[float]] = {n.name: [] for n in target_nodes}

    evaluated = 0
    for feeds in samples:
        try:
            output_names = [o.name for o in sess.get_outputs()]
            results = sess.run(output_names, feeds)
            result_map = dict(zip(output_names, results))
        except Exception as e:
            print(f"WARNING: Sensitivity sample failed to run and was skipped: {e}")
            continue
        evaluated += 1

        for node in target_nodes:
            if node.name in node_output_map:
                tensor_name = node_output_map[node.name]
                if tensor_name in result_map:
                    arr = result_map[tensor_name].astype(np.float64)
                    # Sensitivity = dynamic range (larger range → more quantization error)
                    dyn_range = float(np.max(np.abs(arr)))
                    sensitivities[node.name].append(dyn_range)

    if evaluated == 0:
        print(
            "WARNING: No sensitivity sample ran successfully; the layer ranking "
            "is empty and exploration cannot order promotions."
        )
        return {}

    # Average sensitivity scores
    avg_sensitivity = {}
    for name, scores in sensitivities.items():
        if scores:
            avg_sensitivity[name] = float(np.mean(scores))

    if not avg_sensitivity:
        print(
            f"WARNING: {evaluated} sensitivity sample(s) ran but produced no "
            "per-layer readings, so the ranking is empty and exploration cannot "
            "order promotions."
        )
        return {}

    # Sort by sensitivity (highest first = most likely to lose accuracy in int8)
    sorted_sens = dict(
        sorted(avg_sensitivity.items(), key=lambda x: x[1], reverse=True)
    )
    return sorted_sens


# =============================================================================
# Saturating-concat detection
# =============================================================================

# A Concat shares one quantization scale across all of its inputs and its
# output. When the branches it joins live in different value domains, the
# widest one sets the scale and the narrowest is rounded away. Post-processing
# tails are where this bites: they join coordinates in pixel units with
# probabilities in [0, 1].
DEFAULT_SATURATING_RANGE_RATIO = 100.0

# Ops that carry weights. They are the reason to be in int8 at all, so a
# float region is grown up to them and never through them.
WEIGHTED_OPS = frozenset({"Conv", "ConvTranspose", "Gemm", "MatMul", "ConvInteger"})

# Ops that only move, reorder or select existing values. The VAIML frontend
# folds them into their neighbours, so a QuantizeLinear placed after such a
# chain ends up sitting directly on the output of whatever produced the chain.
# Anything that computes a new value must stay out of this set.
VALUE_PRESERVING_OPS = frozenset(
    {
        "Concat",
        "Flatten",
        "Gather",
        "Identity",
        "MaxPool",
        "Reshape",
        "Slice",
        "Split",
        "Squeeze",
        "Transpose",
        "Unsqueeze",
    }
)

# Growing the float region past this share of the graph means the int8 region
# was not worth defending in the first place; report instead of quantizing
# almost nothing.
MAX_QUANT_BOUNDARY_REGION_FRACTION = 0.25

# Activation rank from which a Linear runs over tokens ([B, N, C],
# [B, H, W, C]) rather than over one flat feature vector.
TOKEN_LINEAR_MIN_RANK = 3

# Output ranges of activations that are bounded by construction. Used to turn a
# quantization scale into a number of representable levels.
BOUNDED_OUTPUT_RANGES = {
    "Sigmoid": 1.0,
    "HardSigmoid": 1.0,
    "Softmax": 1.0,
    "LogSoftmax": 1.0,
    "Tanh": 2.0,
}

# Below this many representable levels a bounded activation carries no usable
# information: 8 levels over [0, 1] is already a coarse probability.
MIN_BOUNDED_ACTIVATION_LEVELS = 16


def concat_input_tensors(model: onnx.ModelProto) -> list[str]:
    """Tensors feeding a Concat, which are the ones forced to share a scale."""
    initializers = {i.name for i in model.graph.initializer}
    produced = {o for n in model.graph.node for o in n.output}
    wanted: list[str] = []
    for node in model.graph.node:
        if node.op_type != "Concat" or not node.name:
            continue
        for name in node.input:
            if name in produced and name not in initializers and name not in wanted:
                wanted.append(name)
    return wanted


def measure_tensor_ranges(
    input_path: str,
    tensor_names: Iterable[str],
    num_samples: int,
    seed: int,
    calibration_paths: list[str] | None,
    distribution: str,
) -> dict[str, float]:
    """Dynamic range (max |value|) of individual tensors, averaged over samples.

    Measured per tensor rather than per node because the branches that get
    crushed by a shared Concat scale are often one output of a multi-output
    node, which a per-node reading would mis-attribute.
    """
    import onnxruntime as ort

    model = load_model(input_path)
    elem_types = tensor_elem_types(model)
    wanted = [
        t
        for t in tensor_names
        if elem_types.get(t, TensorProto.FLOAT) in FLOAT_ELEM_TYPES
    ]
    if not wanted:
        return {}

    probe = onnx.ModelProto()
    probe.CopyFrom(model)
    existing = {o.name for o in probe.graph.output}
    for name in wanted:
        if name not in existing:
            probe.graph.output.append(
                onnx.helper.make_tensor_value_info(
                    name, elem_types.get(name, TensorProto.FLOAT), None
                )
            )

    try:
        session = ort.InferenceSession(
            probe.SerializeToString(), providers=["CPUExecutionProvider"]
        )
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: cannot measure tensor ranges: {exc}")
        return {}

    samples = sensitivity_samples(
        model, num_samples, seed, calibration_paths, distribution
    )
    output_names = [o.name for o in session.get_outputs()]
    collected: dict[str, list[float]] = {name: [] for name in wanted}
    for feeds in samples:
        try:
            results = dict(zip(output_names, session.run(output_names, feeds)))
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: tensor-range sample failed and was skipped: {exc}")
            continue
        for name in wanted:
            if name in results:
                collected[name].append(float(np.max(np.abs(results[name]))))
    return {n: float(np.mean(v)) for n, v in collected.items() if v}


def find_saturating_concats(
    model: onnx.ModelProto,
    tensor_ranges: dict[str, float],
    ratio: float = DEFAULT_SATURATING_RANGE_RATIO,
) -> dict[str, dict[str, Any]]:
    """Concat nodes whose inputs live in value domains too far apart to share a scale.

    `tensor_ranges` maps tensor name to dynamic range, as produced by
    `measure_tensor_ranges`.
    """
    found: dict[str, dict[str, Any]] = {}
    for node in model.graph.node:
        if node.op_type != "Concat" or not node.name:
            continue
        positive = {
            name: tensor_ranges[name]
            for name in node.input
            if tensor_ranges.get(name, 0.0) > 0.0
        }
        if len(positive) < 2:
            continue
        widest = max(positive, key=lambda n: positive[n])
        narrowest = min(positive, key=lambda n: positive[n])
        if positive[widest] / positive[narrowest] < ratio:
            continue
        found[node.name] = {
            "widest": (widest, positive[widest]),
            "narrowest": (narrowest, positive[narrowest]),
            "ratio": positive[widest] / positive[narrowest],
        }
    return found


def derive_float_region(model: onnx.ModelProto, seeds: Iterable[str]) -> set[str]:
    """Grow the float region around `seeds` out to the nearest weighted ops.

    Walks backwards to the producers that feed each seed and forwards to the
    graph outputs, stopping at weighted ops in both directions. The result is
    the post-processing region that has to stay out of INT8 for the seed's
    scale conflict to disappear, without giving up the weighted layers that
    make int8 worth doing.

    A weighted op whose activation inputs all come from the region and whose
    outputs all feed the region is absorbed too (e.g. the YOLOv8 DFL Conv
    between Softmax and Reshape): left INT8 it is a one-op island whose
    boundary QuantizeLinear can break the partition.
    """
    producers, consumers = graph_maps(model)
    by_name = {n.name: n for n in model.graph.node if n.name}
    constants = {i.name for i in model.graph.initializer} | {
        o for n in model.graph.node if n.op_type == "Constant" for o in n.output
    }

    region: set[str] = set()
    frontier = [by_name[s] for s in seeds if s in by_name]
    region.update(n.name for n in frontier)

    while frontier:
        node = frontier.pop()
        neighbours = [producers[i] for i in node.input if i in producers]
        neighbours += [c for o in node.output for c in consumers.get(o, [])]
        for other in neighbours:
            if not other.name or other.name in region:
                continue
            if other.op_type in WEIGHTED_OPS:
                continue
            region.add(other.name)
            frontier.append(other)

    def sandwiched(node: onnx.NodeProto) -> bool:
        sources = [producers.get(i) for i in node.input if i and i not in constants]
        users = [c for o in node.output for c in consumers.get(o, [])]
        return (
            bool(sources)
            and bool(users)
            and all(s is not None and s.name in region for s in sources)
            and all(u.name in region for u in users)
        )

    if region:
        region.update(
            n.name
            for n in model.graph.node
            if n.name and n.op_type in WEIGHTED_OPS and sandwiched(n)
        )
    return region


def report_saturating_tail(
    model: onnx.ModelProto,
    saturating: dict[str, dict[str, Any]],
    region: set[str],
) -> None:
    """Print the saturating Concats and the float region kept around them."""
    print(
        f"\nSaturating Concat(s) found: {len(saturating)}. One INT8 "
        "scale cannot cover branches this far apart:"
    )
    for name, info in saturating.items():
        widest, widest_range = info["widest"]
        narrowest, narrowest_range = info["narrowest"]
        print(
            f"  {name}: {widest} (range {widest_range:.3g}) vs "
            f"{narrowest} (range {narrowest_range:.3g}) "
            f"-> {info['ratio']:.0f}x"
        )
    print(
        f"  Keeping the surrounding region of {len(region)} node(s) in "
        "floating point. Pass --no-auto-exclude-saturating-tail to "
        "quantize it anyway."
    )
    weighted = sorted(
        n.name
        for n in model.graph.node
        if n.name in region and n.op_type in WEIGHTED_OPS
    )
    if weighted:
        print(
            f"  Also keeping {len(weighted)} weighted op(s) in float, because "
            "the region surrounds them on every side: " + ", ".join(weighted)
        )


def graph_maps(
    model: onnx.ModelProto,
) -> tuple[dict[str, onnx.NodeProto], dict[str, list[onnx.NodeProto]]]:
    """Producer and consumer indexes over a graph's tensors."""
    producers = {o: n for n in model.graph.node for o in n.output}
    consumers: dict[str, list[onnx.NodeProto]] = {}
    for node in model.graph.node:
        for name in node.input:
            consumers.setdefault(name, []).append(node)
    return producers, consumers


def is_value_preserving(node: onnx.NodeProto) -> bool:
    """True if the node only reorders or selects values already on its input grid."""
    if node.op_type in VALUE_PRESERVING_OPS:
        return True
    # Resize only selects existing values in 'nearest' mode; 'linear' and
    # 'cubic' interpolate onto points that are not on the input's grid.
    if node.op_type == "Resize":
        mode = next(
            (a.s.decode() for a in node.attribute if a.name == "mode"), "nearest"
        )
        return mode == "nearest"
    return False


def dynamic_matmuls(model: onnx.ModelProto) -> list[onnx.NodeProto]:
    """MatMul nodes whose two operands are both runtime activations.

    These are the attention-score (Q x K^T) and attention-value (attn x V)
    products. They carry no weight, so the NPU matches them as a bf16 kernel
    (``GemmBfp16``) that needs bf16 on *both* sides. There is no int8 kernel
    for them unless both operands are quantized as well.
    """
    initializers = {i.name for i in model.graph.initializer}
    producers, _ = graph_maps(model)

    def is_constant(name: str) -> bool:
        if name in initializers:
            return True
        node = producers.get(name)
        if node is None:
            return False
        if node.op_type == "Constant":
            return True
        # A DequantizeLinear of an initializer is a quantized weight, not an
        # activation, so a MatMul fed by one is an ordinary weighted op.
        return (
            node.op_type == "DequantizeLinear"
            and bool(node.input)
            and node.input[0] in initializers
        )

    return [
        node
        for node in model.graph.node
        if node.op_type == "MatMul"
        and node.name
        and not any(is_constant(i) for i in node.input)
    ]


def first_computing_consumers(
    node: onnx.NodeProto, consumers: dict[str, list[onnx.NodeProto]]
) -> set[str]:
    """Names of the nearest consumers downstream that are not value-preserving.

    The value-preserving ops in between are transparent: the frontend folds
    them away, so a Q on the input of one of these consumers ends up on
    ``node``'s own output.
    """
    found: set[str] = set()
    seen: set[str] = set()
    stack = list(node.output)
    while stack:
        tensor = stack.pop()
        if tensor in seen:
            continue
        seen.add(tensor)
        for consumer in consumers.get(tensor, []):
            if is_value_preserving(consumer):
                stack.extend(consumer.output)
            elif consumer.name:
                found.add(consumer.name)
    return found


def find_asymmetric_quant_boundaries(
    model: onnx.ModelProto, excluded: set[str]
) -> dict[str, list[str]]:
    """Float-only MatMuls that a neighbouring INT8 op would force a Q onto.

    An activation x activation MatMul kept out of INT8 runs as a bf16 kernel,
    which requires bf16 in *and* bf16 out. If any of its nearest computing
    consumers is still quantized, Quark puts that consumer's input Q on a
    tensor that the frontend then folds back onto this MatMul's output. The
    kernel signature becomes ``(bf16, bf16) -> f32``, nothing matches, and the
    MatMul plus its Q become a two-node CPU island in the middle of the graph.

    Maps each offending MatMul to the quantized consumers responsible.
    """
    _, consumers = graph_maps(model)
    found: dict[str, list[str]] = {}
    for node in dynamic_matmuls(model):
        # A MatMul that is itself quantized has DQ-fed operands on both sides:
        # a consistent int8 island, which the NPU does match.
        if node.name not in excluded:
            continue
        quantized = sorted(
            name
            for name in first_computing_consumers(node, consumers)
            if name not in excluded
        )
        if quantized:
            found[node.name] = quantized
    return found


def exclusion_aliases(node: onnx.NodeProto) -> set[str]:
    """Every name Quark might know a node by, so an exclusion cannot miss it.

    Quark runs graph optimizations before resolving `exclude`, and the
    MatMul + bias-Add -> Gemm fusion renames the pair: the fused Gemm takes the
    name of the MatMul's *output tensor*, not of the MatMul. An exclusion
    keyed only on the input-model node name then silently matches nothing,
    which is indistinguishable from not excluding it at all. Emitting both
    forms is harmless — a pattern that matches no node is simply ignored.
    """
    names = {node.name}
    if node.op_type == "MatMul" and node.output:
        names.add(node.output[0])
    # onnxslim merges chained Slices into one named after the first output.
    if node.op_type == "Slice" and node.output:
        names.add(node.output[0])
    return names


def derive_quant_boundary_region(
    model: onnx.ModelProto, excluded: set[str]
) -> set[str]:
    """Nodes to add to the float region so no bf16-only op has to carry a Q.

    Excluding the MatMul alone does not help — it is already excluded, and the
    offending Q belongs to its *consumer*. Excluding only that consumer does
    not help either: it would then be a float op with a quantized output and
    de-match in exactly the same way. So the region grows forward, one
    computing op at a time, and stops as soon as the next one is already
    float, because then there is no Q at that boundary at all.
    """
    _, consumers = graph_maps(model)
    by_name = {n.name: n for n in model.graph.node if n.name}
    region: set[str] = set()
    frontier = [
        by_name[name] for name in find_asymmetric_quant_boundaries(model, excluded)
    ]
    while frontier:
        node = frontier.pop()
        for name in first_computing_consumers(node, consumers):
            if name in excluded or name in region:
                continue
            region.add(name)
            frontier.append(by_name[name])
    return region


def tensor_ranks(model: onnx.ModelProto) -> dict[str, int]:
    """Rank of every tensor whose shape is known after shape inference.

    Tensors of unknown rank are absent; find_token_linears leaves them alone.
    """
    inferred = infer_shapes_or_declared(model, "token-major Linear detection")
    ranks: dict[str, int] = {}
    for vi in (
        *inferred.graph.input,
        *inferred.graph.value_info,
        *inferred.graph.output,
    ):
        if vi.type.tensor_type.HasField("shape"):
            ranks[vi.name] = len(vi.type.tensor_type.shape.dim)
    return ranks


def find_token_linears(
    model: onnx.ModelProto, excluded: set[str]
) -> dict[str, list[str]]:
    """Still-quantized Linear layers applied to token-major activations.

    A MatMul with a 2-D weight whose activation has rank >= 3 is the QKV,
    output projection, MLP or patch-merging Linear of a transformer. The
    INT8 form is lowered to a 1x1 Conv2d in NCHW wrapped in Transpose4d
    re-layouts, while the float form maps to a bf16 GEMM on the tensor as it
    is.

    Maps each such MatMul to the nodes to keep in float: the MatMul and its
    bias Add, which Quark fuses with it into one Gemm.
    """
    weight_ranks = {i.name: len(i.dims) for i in model.graph.initializer}
    for node in model.graph.node:
        if node.op_type == "Constant" and node.output:
            value = next((a.t for a in node.attribute if a.name == "value"), None)
            if value is not None:
                weight_ranks[node.output[0]] = len(value.dims)
    producers, consumers = graph_maps(model)
    ranks = tensor_ranks(model)

    def weight_rank(name: str) -> int | None:
        if name in weight_ranks:
            return weight_ranks[name]
        node = producers.get(name)
        if node is not None and node.op_type == "DequantizeLinear" and node.input:
            return weight_ranks.get(node.input[0])
        return None

    found: dict[str, list[str]] = {}
    for node in model.graph.node:
        if node.op_type != "MatMul" or not node.name or node.name in excluded:
            continue
        if len(node.input) != 2 or weight_rank(node.input[1]) != 2:
            continue
        if ranks.get(node.input[0], 0) < TOKEN_LINEAR_MIN_RANK:
            continue
        group = [node.name]
        for user in consumers.get(node.output[0], []):
            if (
                user.op_type == "Add"
                and user.name
                and user.name not in excluded
                and any(weight_rank(i) == 1 for i in user.input)
            ):
                group.append(user.name)
        found[node.name] = group
    return found


def expand_exclusion_aliases(model: onnx.ModelProto, names: Iterable[str]) -> set[str]:
    """Exclusion patterns covering `names` under every alias Quark may use."""
    by_name = {n.name: n for n in model.graph.node if n.name}
    patterns: set[str] = set()
    for name in names:
        node = by_name.get(name)
        patterns |= exclusion_aliases(node) if node is not None else {name}
    return patterns


def quant_boundary_report(
    model: onnx.ModelProto, exclude_patterns: Iterable[str] | None
) -> dict[str, Any]:
    """The `quant_boundaries` section of a dry-run report, ready to serialize.

    Assesses an *exclusion plan* against the float model, which is the only
    form of this question a dry-run can answer: the hazard is created by
    keeping an activation x activation MatMul out of INT8 while its consumer
    stays in, so a plan that excludes nothing cannot exhibit it.

    Pass the `exclude.node_names` of the Quark config under consideration.
    Pass ``None`` when there is no mixed plan yet: the result then reports
    ``checked: false``, because a count of 0 would otherwise read as "assessed
    and clean" when it only means "nothing was assessed". `dynamic_matmul_count`
    is reported either way — those are the sites a future mixed plan must not
    strand, so it stays meaningful even when no plan exists.

    Returns the schema shape so callers never hand-assemble it; see
    `dry_run_report.schema.json`.
    """
    dynamic_count = len(dynamic_matmuls(model))
    if exclude_patterns is None:
        return {
            "checked": False,
            "dynamic_matmul_count": dynamic_count,
            "asymmetric_matmul_count": 0,
            "asymmetric_matmuls": [],
            "repair_node_count": 0,
        }

    excluded = match_node_names(model, exclude_patterns)
    boundaries = find_asymmetric_quant_boundaries(model, excluded)
    region = derive_quant_boundary_region(model, excluded)
    return {
        "checked": True,
        "dynamic_matmul_count": dynamic_count,
        "asymmetric_matmul_count": len(boundaries),
        "asymmetric_matmuls": [
            {"node": node, "quantized_consumers": consumers}
            for node, consumers in sorted(boundaries.items())
        ],
        # Nodes, not exclusion patterns: a fusable MatMul is written out under
        # two aliases but is still one node moving to float.
        "repair_node_count": len(region),
    }


def check_asymmetric_quant_boundaries(
    model: onnx.ModelProto,
) -> list[dict[str, Any]]:
    """Dynamic MatMuls left in float whose output still reaches a QuantizeLinear.

    The post-quantization counterpart of `find_asymmetric_quant_boundaries`,
    run on the quantized graph where the Q/DQ nodes actually exist. This is the
    ground truth: each finding becomes a two-node CPU island at compile time.
    Needs no inference and no reference, so it runs after every quantization.
    """
    _, consumers = graph_maps(model)
    producers = {o: n for n in model.graph.node for o in n.output}

    def dq_fed(tensor: str, seen: set[int] | None = None) -> bool:
        """True if the tensor comes from a DequantizeLinear, transparently."""
        seen = seen if seen is not None else set()
        node = producers.get(tensor)
        if node is None:
            return False
        if node.op_type == "DequantizeLinear":
            return True
        if is_value_preserving(node) and id(node) not in seen:
            seen.add(id(node))
            return any(dq_fed(i, seen) for i in node.input if i)
        return False

    def reaches_quantize(
        node: onnx.NodeProto, seen: set[int] | None = None
    ) -> str | None:
        seen = seen if seen is not None else set()
        for out in node.output:
            for consumer in consumers.get(out, []):
                if consumer.op_type == "QuantizeLinear":
                    return consumer.name
                if is_value_preserving(consumer) and id(consumer) not in seen:
                    seen.add(id(consumer))
                    hit = reaches_quantize(consumer, seen)
                    if hit:
                        return hit
        return None

    findings: list[dict[str, Any]] = []
    for node in dynamic_matmuls(model):
        quantize = reaches_quantize(node)
        # Quantized on both sides is consistent and matches an int8 kernel;
        # only the float-in / int8-out mix is unrepresentable.
        if quantize is None or all(dq_fed(i) for i in node.input):
            continue
        findings.append({"node": node.name, "quantize": quantize})
    return findings


def report_asymmetric_quant_boundaries(findings: list[dict[str, Any]]) -> None:
    """Print the verdict of check_asymmetric_quant_boundaries."""
    if not findings:
        return
    print(
        f"\n  WARNING: {len(findings)} activation x activation MatMul(s) are in "
        "float but their output reaches a QuantizeLinear:"
    )
    for finding in findings:
        print(f"    {finding['node']}  -> Q: {finding['quantize']}")
    print(
        "  Each of these becomes a two-node CPU island at compile time: the "
        "kernel signature is (bf16, bf16) -> f32 and nothing matches it. "
        "Requantize with --auto-exclude-attention-matmul so the float region "
        "covers the consumer that owns the Q."
    )


def check_quantization_scales(
    model: onnx.ModelProto,
) -> list[dict[str, Any]]:
    """Bounded activations whose quantization scale leaves them no resolution.

    A Sigmoid output lives in [0, 1]; quantized at scale 8.0 every value below
    4.0 becomes zero and the branch is gone. Needs no inference and no
    reference, so it runs after every quantization.
    """
    from onnx import numpy_helper

    initializers = {i.name: i for i in model.graph.initializer}
    producers = {o: n for n in model.graph.node for o in n.output}
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    for node in model.graph.node:
        if node.op_type != "QuantizeLinear" or len(node.input) < 2:
            continue
        source = producers.get(node.input[0])
        if source is None or source.op_type not in BOUNDED_OUTPUT_RANGES:
            continue
        tensor = initializers.get(node.input[1])
        if tensor is None:
            continue
        scale = float(numpy_helper.to_array(tensor).reshape(-1)[0])
        if scale <= 0.0:
            continue
        span = BOUNDED_OUTPUT_RANGES[source.op_type]
        levels = span / scale
        if levels >= MIN_BOUNDED_ACTIVATION_LEVELS:
            continue
        key = (source.name, scale)
        if key in seen:
            continue
        seen.add(key)
        findings.append(
            {
                "node": source.name,
                "op_type": source.op_type,
                "scale": scale,
                "levels": levels,
            }
        )
    return findings


#: Ops that mark an INT8 boundary. Quark emits the Extended* variants for the
#: block-float (MX) specs.
QUANT_OP_TYPES = frozenset({"QuantizeLinear", "ExtendedQuantizeLinear"})
DEQUANT_OP_TYPES = frozenset({"DequantizeLinear", "ExtendedDequantizeLinear"})
QDQ_OP_TYPES = QUANT_OP_TYPES | DEQUANT_OP_TYPES


def check_island_boundaries(model: onnx.ModelProto) -> list[dict[str, Any]]:
    """Quantized tensors that an unquantized consumer still reads directly.

    A tensor with a QuantizeLinear consumer is an INT8 island output. With
    ``DedicatedQDQPair`` true (the default, see
    :data:`quark_presets.NPU_OPTION_DEFAULTS`) its float branches read the
    unrounded tensor. That compiles, but a multi-op INT8 kernel ending in that
    tensor (a vint8 SiLU) is not fused there.
    """
    producers = {o: n for n in model.graph.node for o in n.output}
    consumers: dict[str, list[onnx.NodeProto]] = {}
    for node in model.graph.node:
        for name in node.input:
            consumers.setdefault(name, []).append(node)

    findings: list[dict[str, Any]] = []
    for tensor, users in consumers.items():
        source = producers.get(tensor)
        # A DQ output feeding a Q is a requantization chain, already quantized.
        if source is None or source.op_type in QDQ_OP_TYPES:
            continue
        quantized = [u for u in users if u.op_type in QUANT_OP_TYPES]
        floating = [u for u in users if u.op_type not in QDQ_OP_TYPES]
        if not quantized or not floating:
            continue
        findings.append(
            {
                "node": source.name or tensor,
                "op_type": source.op_type,
                "quantized_users": len(quantized),
                "float_users": sorted(u.name or u.op_type for u in floating),
            }
        )
    return findings


def check_shared_constant_dequantize(
    model: onnx.ModelProto,
) -> list[dict[str, Any]]:
    """DequantizeLinear nodes on a constant that both a quantized and an
    unquantized node read.

    A reader is unquantized when another of its inputs is a float activation
    (not a constant and not a DequantizeLinear output). See
    :func:`shared_constant_op_types` for why this fails the compile.
    """
    producers, consumers = graph_maps(model)
    constants = {i.name for i in model.graph.initializer} | {
        o for n in model.graph.node if n.op_type == "Constant" for o in n.output
    }
    non_float = non_float_tensors(model)

    def reads_float(node: onnx.NodeProto) -> bool:
        for name in node.input:
            if not name or name in constants or name in non_float:
                continue
            source = producers.get(name)
            if source is None or source.op_type not in DEQUANT_OP_TYPES:
                return True
        return False

    findings: list[dict[str, Any]] = []
    for node in model.graph.node:
        if node.op_type not in DEQUANT_OP_TYPES:
            continue
        source = producers.get(node.input[0])
        if node.input[0] not in constants and not (
            source is not None
            and source.op_type in QUANT_OP_TYPES
            and source.input[0] in constants
        ):
            continue
        users = consumers.get(node.output[0], [])
        floating = [u for u in users if reads_float(u)]
        if floating and len(floating) < len(users):
            findings.append(
                {
                    "dequantize": node.name or node.output[0],
                    "quantized_users": len(users) - len(floating),
                    "float_users": sorted(u.name or u.op_type for u in floating),
                }
            )
    return findings


def report_shared_constant_dequantize(findings: list[dict[str, Any]]) -> None:
    """Print the verdict of check_shared_constant_dequantize."""
    if not findings:
        return
    print(
        f"\n  WARNING: {len(findings)} quantized constant(s) are also read by "
        "unquantized nodes through the same DequantizeLinear:"
    )
    for f in findings[:10]:
        users = ", ".join(f["float_users"][:3])
        if len(f["float_users"]) > 3:
            users += f", +{len(f['float_users']) - 3} more"
        print(
            f"    {f['dequantize']}: {f['quantized_users']} quantized reader(s) "
            f"plus float reader(s) {users}"
        )
    if len(findings) > 10:
        print(f"    ... and {len(findings) - 10} more")
    print(
        "  VAIML DSE can reject such a float reader (VAIML-DSE 4000 DataFormat "
        'mismatch). Add the readers\' op types to "CopySharedInit" in the '
        "config's extra_options so each reader gets its own copy."
    )


def is_constant_pad(node: onnx.NodeProto) -> bool:
    """True for a Pad that fills the padded region with a constant value.

    Only constant-mode Pads carry a pad value; 'reflect' and 'edge' copy
    existing values and have nothing for the frontend to pre-quantize.
    """
    if node.op_type != "Pad":
        return False
    mode = next((a.s.decode() for a in node.attribute if a.name == "mode"), "constant")
    return mode == "constant"


def check_pad_fed_quantize_linear(model: onnx.ModelProto) -> list[dict[str, Any]]:
    """QuantizeLinear nodes reached from a constant-mode Pad via data movement only.

    This is the shape that makes the frontend fold the quantization into the
    Pad's constant value (see :func:`find_pad_fed_quant_consumers`). Runs on
    the *quantized* model.
    """
    _, consumers = graph_maps(model)
    findings: list[dict[str, Any]] = []
    for node in model.graph.node:
        if not is_constant_pad(node):
            continue
        seen: set[str] = set()
        stack = [(t, []) for t in node.output]
        while stack:
            tensor, path = stack.pop()
            if tensor in seen:
                continue
            seen.add(tensor)
            for consumer in consumers.get(tensor, []):
                if consumer.op_type in QUANT_OP_TYPES:
                    findings.append(
                        {
                            "pad": node.name or node.output[0],
                            "quantize": consumer.name or consumer.output[0],
                            "via": path,
                        }
                    )
                elif is_value_preserving(consumer):
                    stack.extend(
                        (o, [*path, consumer.op_type]) for o in consumer.output
                    )
    return findings


def report_pad_fed_quantize_linear(findings: list[dict[str, Any]]) -> None:
    """Print the verdict of check_pad_fed_quantize_linear."""
    if not findings:
        return
    print(
        f"\n  WARNING: {len(findings)} QuantizeLinear node(s) sit downstream of a "
        "constant-mode Pad through data movement only:"
    )
    for f in findings[:10]:
        via = " -> ".join(f["via"]) or "(direct)"
        print(f"    {f['pad']} -> {via} -> {f['quantize']}")
    if len(findings) > 10:
        print(f"    ... and {len(findings) - 10} more")
    print(
        "  The frontend folds such a Q into the Pad's constant value, which is "
        "not supported by the compiler. Keep the consumer behind "
        "the Pad in floating point: requantize with "
        "--auto-exclude-pad-fed-quant (the default)."
    )


# SpaceToDepth marks the rewrite; Gather (its companion) is only reported.
SPACE_TO_DEPTH_REWRITE_OPS = ("SpaceToDepth", "Gather")


def check_space_to_depth_rewrite(
    original: onnx.ModelProto, quantized: onnx.ModelProto
) -> dict[str, int]:
    """SpaceToDepth / Gather nodes *quantized* has beyond those of *original*."""
    before = Counter(n.op_type for n in original.graph.node)
    after = Counter(n.op_type for n in quantized.graph.node)
    return {
        op: after[op] - before[op]
        for op in SPACE_TO_DEPTH_REWRITE_OPS
        if after[op] > before[op]
    }


def assert_no_space_to_depth_rewrite(
    findings: dict[str, int], output_path: str
) -> None:
    """Fail when the Focus Slice + Concat rewrite slipped through.

    The rewrite always adds a SpaceToDepth; extra Gathers alone (a generic op)
    are only reported.
    """
    if "SpaceToDepth" not in findings:
        if findings:
            print(
                f"  WARNING: quantization added {findings['Gather']} Gather "
                "node(s) the float model did not have"
            )
        return
    added = ", ".join(f"{count} {op}" for op, count in findings.items())
    raise RuntimeError(
        f"{output_path} has {added} node(s) the float model did not have: a "
        "Slice + Concat pattern (e.g. the YOLOX Focus stem) was rewritten into "
        "SpaceToDepth / Gather. VAIML fuses Slice + Concat into the next Conv "
        "but builds SpaceToDepth as a separate, slower kernel chain, and "
        "exclusions written against the float graph miss the renamed nodes. "
        "Keep SliceConcatToSpaceToDepthFusion in the config's "
        '"ort_disabled_optimizers" (the default).'
    )


def _constant_tensors(model: onnx.ModelProto) -> dict[str, onnx.TensorProto]:
    """Initializers and Constant outputs by name, not converted to numpy."""
    tensors = {i.name: i for i in model.graph.initializer}
    for node in model.graph.node:
        attrs = node.attribute
        if node.op_type == "Constant" and attrs and attrs[0].name == "value":
            tensors[node.output[0]] = attrs[0].t
    return tensors


def _slice_params(
    node: onnx.NodeProto, tensors: dict[str, onnx.TensorProto]
) -> dict[int, tuple[int, int]] | None:
    """{axis: (start, step)} of a rank-4 Slice with constant parameters, or None."""
    if len(node.input) < 3 or any(t and t not in tensors for t in node.input[1:]):
        return None

    def read(i: int) -> np.ndarray | None:
        if len(node.input) > i and node.input[i]:
            return numpy_helper.to_array(tensors[node.input[i]]).reshape(-1)
        return None

    starts = read(1)
    axes = read(3)
    steps = read(4)
    if axes is None:
        axes = np.arange(len(starts))
    if steps is None:
        steps = np.ones(len(starts), np.int64)
    return {int(a) % 4: (int(b), int(s)) for a, b, s in zip(axes, starts, steps)}


def _tensor_rank(model: onnx.ModelProto, name: str) -> int | None:
    """Rank of *name* from the graph inputs/value_info/outputs, if recorded."""
    graph = model.graph
    for vi in (*graph.input, *graph.value_info, *graph.output):
        if vi.name == name and vi.type.tensor_type.HasField("shape"):
            return len(vi.type.tensor_type.shape.dim)
    return None


def find_focus_stems(model: onnx.ModelProto) -> list[dict[str, Any]]:
    """YOLOX Focus stems: s*s strided Slices of one tensor -> channel Concat.

    Matches both export forms: one Slice per patch striding H and W, and a
    chain of two Slices striding H then W. Every patch must stride the two
    spatial axes of the same rank-4 tensor (when its rank is recorded) by the
    same step s >= 2, the patches must start at the s*s distinct phases
    (0..s-1, 0..s-1), and the Concat must join them on the channel axis (a
    block-size s space-to-depth).
    """
    producers, _ = graph_maps(model)
    concats = [
        n
        for n in model.graph.node
        if n.op_type == "Concat"
        and next((a.i for a in n.attribute if a.name == "axis"), None) in (1, -3)
        and any(getattr(producers.get(t), "op_type", None) == "Slice" for t in n.input)
    ]
    if not concats:
        return []
    tensors = _constant_tensors(model)
    stems: list[dict[str, Any]] = []
    for concat in concats:
        roots: set[str] = set()
        slices: list[onnx.NodeProto] = []
        patches: list[dict[int, tuple[int, int]]] = []
        for tensor in concat.input:
            strided: list[tuple[int, tuple[int, int]]] = []
            node = producers.get(tensor)
            while node is not None and node.op_type == "Slice":
                params = _slice_params(node, tensors)
                if params is None:
                    break
                strided += [(ax, p) for ax, p in params.items() if p[1] != 1]
                slices.append(node)
                tensor = node.input[0]
                node = producers.get(tensor)
            if sorted(ax for ax, _ in strided) != [2, 3]:
                break
            patches.append(dict(strided))
            roots.add(tensor)
        else:
            steps = {step for patch in patches for _, step in patch.values()}
            step = max(steps)
            phases = {(patch[2][0], patch[3][0]) for patch in patches}
            if (
                len(roots) == 1
                and len(steps) == 1
                and step >= 2
                and len(patches) == step * step
                and phases == set(itertools.product(range(step), repeat=2))
                and _tensor_rank(model, next(iter(roots))) in (4, None)
            ):
                stems.append(
                    {
                        "concat": concat,
                        "slices": list({id(s): s for s in slices}.values()),
                        "input": roots.pop(),
                    }
                )
    return stems


def focus_stem_nodes(stems: list[dict[str, Any]]) -> set[str]:
    """Names of every Slice and Concat in *stems* (see find_focus_stems).

    Unnamed nodes cannot be excluded by Quark; exclusion_names warns about them.
    """
    return set(
        exclusion_names(n for stem in stems for n in (*stem["slices"], stem["concat"]))
    )


def check_focus_stem_quantized(
    original: onnx.ModelProto, quantized: onnx.ModelProto
) -> list[str]:
    """Quantization nodes between a Focus stem's Slices and its Concat."""
    stem_concats = {s["concat"].name for s in find_focus_stems(original)} - {""}
    if not stem_concats:
        return []
    producers, _ = graph_maps(quantized)
    found: list[str] = []
    for node in quantized.graph.node:
        if node.name not in stem_concats:
            continue
        for tensor in node.input:
            producer = producers.get(tensor)
            if producer is not None and (
                _is_functional_quant(producer)
                or producer.op_type in QUANT_OP_TYPES | DEQUANT_OP_TYPES
            ):
                found.append(producer.name or producer.output[0])
    return found


def assert_focus_stem_unquantized(findings: list[str], output_path: str) -> None:
    """Fail when skip_space_to_depth_concat did not keep the stem float."""
    if findings:
        names = ", ".join(findings[:4])
        raise RuntimeError(
            f"{output_path}: {len(findings)} quantization node(s) sit between "
            f"the Slices and the Concat of a Focus stem ({names}), although "
            "skip_space_to_depth_concat is on. The frontend then cannot "
            "recompose the stem into one strided Conv."
        )


def _same_fake_quantized_value(
    a: str, b: str, producers: dict[str, onnx.NodeProto]
) -> bool:
    """True if *a* and *b* are one tensor, or DedicatedQDQPair copies of one."""
    if a == b:
        return True
    pa, pb = producers.get(a), producers.get(b)
    return (
        _is_functional_quant(pa)
        and _is_functional_quant(pb)
        and pa.op_type == pb.op_type
        and pa.input[0] == pb.input[0]
        and [x.SerializeToString() for x in pa.attribute]
        == [x.SerializeToString() for x in pb.attribute]
    )


def _conv_output(tensor: str, producers: dict[str, onnx.NodeProto]) -> bool:
    """True if *tensor* is a Conv output, directly or through its output BFP."""
    node = producers.get(tensor)
    if _is_functional_quant(node):
        node = producers.get(node.input[0])
    return node is not None and node.op_type == "Conv"


def find_silu_gate_quant_nodes(
    model: onnx.ModelProto,
) -> list[tuple[onnx.NodeProto, onnx.NodeProto, str]]:
    """Every Conv-fed SiLU Sigmoid->Mul edge that carries a functional quant node.

    Matches Mul(t, Q(Sigmoid(t))) in either input order, where both branches
    read the same tensor t (or dedicated copies of its Conv-output BFP) and t
    is a Conv output, the only SiLU Conv2dMx6 fuses.
    Returns one ``(mul, quant, sigmoid_output)`` triple per match.
    """
    producers, _ = graph_maps(model)
    found: list[tuple[onnx.NodeProto, onnx.NodeProto, str]] = []
    for mul in model.graph.node:
        if mul.op_type != "Mul" or len(mul.input) != 2:
            continue
        for gate in (0, 1):
            quant = producers.get(mul.input[gate])
            if not _is_functional_quant(quant):
                continue
            sigmoid = producers.get(quant.input[0])
            if sigmoid is None or sigmoid.op_type != "Sigmoid":
                continue
            if not _conv_output(sigmoid.input[0], producers):
                continue
            if not _same_fake_quantized_value(
                sigmoid.input[0], mul.input[1 - gate], producers
            ):
                continue
            found.append((mul, quant, sigmoid.output[0]))
            break
    return found


def remove_qdq_inside_conv_silu(model: onnx.ModelProto) -> tuple[int, int]:
    """Drop the BFP on the Sigmoid->Mul edge of every SiLU, in place.

    Sanctioned post-quantization edit of the MX6 recipe (see the Model
    Modification Policy): Conv2dMx6 computes Conv + SiLU in one kernel and
    keeps the sigmoid in bf16, so this BFP models rounding the hardware never
    does and hides the Mul(x, Sigmoid(x)) shape the kernel matcher binds to.
    The Conv-output BFP stays. Only functional quantization ops are touched;
    a QuantizeLinear / DequantizeLinear pair on that edge is left alone.

    Returns ``(bypassed, pruned)``: Mul inputs rewired, and nodes deleted. A
    node is deleted only once nothing else reads it.
    """
    matches = find_silu_gate_quant_nodes(model)
    bypassed = 0
    for mul, quant, sigmoid_output in matches:
        for index, name in enumerate(mul.input):
            if name == quant.output[0]:
                mul.input[index] = sigmoid_output
                bypassed += 1

    consumed = {name for node in model.graph.node for name in node.input if name}
    graph_outputs = {o.name for o in model.graph.output}
    orphaned = {
        quant.output[0]
        for _, quant, _ in matches
        if quant.output[0] not in consumed | graph_outputs
    }
    pruned = [n for n in model.graph.node if n.output and n.output[0] in orphaned]
    for node in pruned:
        model.graph.node.remove(node)
    kept = [vi for vi in model.graph.value_info if vi.name not in orphaned]
    del model.graph.value_info[:]
    model.graph.value_info.extend(kept)
    return bypassed, len(pruned)


def report_island_boundaries(findings: list[dict[str, Any]]) -> None:
    """Print the verdict of check_island_boundaries."""
    if not findings:
        return
    print(
        f"\n  NOTE: {len(findings)} INT8 island output(s) are also read "
        "directly by an unquantized node:"
    )
    for f in findings:
        users = ", ".join(f["float_users"][:3])
        if len(f["float_users"]) > 3:
            users += f", +{len(f['float_users']) - 3} more"
        print(
            f"    {f['op_type']} {f['node']}: {f['quantized_users']} quantized "
            f"branch(es) plus float branch(es) {users}"
        )
    print(
        "  The float branches keep full precision. A vint8 SiLU ending there "
        "compiles as an int8 Sigmoid plus a bf16 Mul instead of one fused "
        'kernel. If that costs too much, set "DedicatedQDQPair": false in the '
        "config's extra_options: every branch then reads the INT8 value."
    )


def report_quantization_scales(findings: list[dict[str, Any]]) -> None:
    """Print the verdict of check_quantization_scales."""
    if not findings:
        return
    print(
        f"\n  WARNING: {len(findings)} bounded activation(s) were quantized at a "
        "scale that leaves them almost no resolution:"
    )
    for f in findings:
        print(
            f"    {f['op_type']} {f['node']}: scale={f['scale']:g} "
            f"-> {f['levels']:.1f} levels over a range of "
            f"{BOUNDED_OUTPUT_RANGES[f['op_type']]:g}"
        )
    print(
        "  This is what a shared Concat scale does to a probability branch. "
        "Keep the surrounding post-processing region out of INT8 "
        "(--auto-exclude-saturating-tail, or --fp-nodes) and requantize."
    )


def _stride_list(value: str) -> tuple[int, ...]:
    """argparse type for --map-strides: '8,16,32' -> (8, 16, 32)."""
    try:
        strides = tuple(int(v) for v in value.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected S1,S2,..., got {value!r}") from None
    if not strides or min(strides) < 1:
        raise argparse.ArgumentTypeError(f"strides must be positive, got {value!r}")
    return strides


def _positive_int(value: str) -> int:
    """argparse type for a count that must be >= 1."""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {number}")
    return number


def _json_default(obj: Any) -> Any:
    """Encode the numpy scalars and arrays an accuracy result carries."""
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, np.generic):
        return obj.item()
    return str(obj)


def add_calibration_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the calibration data and image preprocessing options."""
    parser.add_argument(
        "--calibration-data",
        nargs="+",
        help="Calibration data: .npy/.npz tensors, image files "
        f"({', '.join(sorted(IMAGE_DATA_EXTENSIONS))}), or directories containing "
        "them. Images are preprocessed with the --image-* options and are "
        "only supported for single-input models.",
    )
    parser.add_argument(
        "--image-layout",
        choices=["auto", "nchw", "nhwc"],
        default="auto",
        help="Tensor layout for image calibration data. 'auto' infers it from "
        "the model input shape (default: auto)",
    )
    parser.add_argument(
        "--image-color",
        choices=["rgb", "bgr", "gray"],
        default="rgb",
        help="Channel order images are decoded into (default: rgb)",
    )
    parser.add_argument(
        "--image-scale",
        type=float,
        default=DEFAULT_IMAGE_SCALE,
        help="Factor applied to raw 0-255 pixels before mean/std "
        f"normalization. Use 1.0 to keep the 0-255 range (default: {DEFAULT_IMAGE_SCALE:.6f}, i.e. 1/255)",
    )
    parser.add_argument(
        "--image-mean",
        type=float,
        nargs="+",
        default=[0.0],
        help="Per-channel mean subtracted after --image-scale; one value or "
        "one per channel (default: 0.0)",
    )
    parser.add_argument(
        "--image-std",
        type=float,
        nargs="+",
        default=[1.0],
        help="Per-channel standard deviation divided out after --image-mean; "
        "one value or one per channel (default: 1.0)",
    )
    parser.add_argument(
        "--image-resize",
        choices=["stretch", "center_crop"],
        default="stretch",
        help="How images are fit to the model's spatial dims: 'stretch' "
        "resizes directly, 'center_crop' resizes the short side then crops "
        "(default: stretch)",
    )
    parser.add_argument(
        "--num-calibration-samples",
        type=_positive_int,
        # None, not 1: with --calibration-data it keeps every sample, and
        # random data falls back to 1 sample.
        default=None,
        help="Number of calibration samples. Without --calibration-data: the "
        "number of random samples generated (default: 1). With "
        "--calibration-data: only the first N samples in load order are read "
        "and used for calibration (default: all). Load order is .npz files, "
        "then .npy groups, then images; directory contents are sorted and "
        "explicit files keep the order given. --evaluate still scores every "
        "calibration sample. AdaRound's data_size (--adaround) is set to the "
        "number of samples actually used.",
    )
    parser.add_argument(
        "--random-seed", type=int, default=2024, help="Random seed for calibration data"
    )
    parser.add_argument(
        "--distribution",
        choices=list(DISTRIBUTIONS.keys()),
        default="positive",
        help="Input distribution for random calibration data generation. "
        "Use 'positive' for image models (0-1 range), 'normal' for general "
        "models, 'small' for sigmoid/tanh-heavy networks. (default: positive)",
    )


def image_preprocess_from_args(args: argparse.Namespace) -> ImagePreprocess:
    """Build the image preprocessing set by add_calibration_arguments."""
    return ImagePreprocess(
        layout=args.image_layout,
        color=args.image_color,
        scale=args.image_scale,
        mean=tuple(args.image_mean),
        std=tuple(args.image_std),
        resize=args.image_resize,
    )


def main():
    parser = argparse.ArgumentParser(description="Mixed-precision quantization")
    parser.add_argument("--input", "-i", required=True, help="Input float model")
    parser.add_argument("--output", "-o", help="Output quantized model")
    parser.add_argument("--config", "-c", help="Quark JSON config")
    parser.add_argument(
        "--rewrite-config",
        metavar="PATH",
        default=None,
        help="Rewrite an inverted mixed-precision config (BF16/FP16 "
        "global_config plus INT8 specific_layer_config, as produced by a "
        "top-down exploration that starts from a full-BF16 base) into the "
        "mandatory VINT8 + FP32 topology — an INT8 global_config plus an "
        "'exclude' list — write it to PATH and exit without quantizing.",
    )
    parser.add_argument(
        "--fp-nodes",
        help="Comma-separated node names to keep out of INT8. With the default "
        "--fp-precision fp32 they are excluded from quantization and stay fp32.",
    )
    parser.add_argument(
        "--fp-op-types",
        help="Comma-separated op types to keep out of INT8. With the default "
        "--fp-precision fp32 their nodes are excluded from quantization.",
    )
    parser.add_argument(
        "--fp-precision",
        choices=["fp32", "bf16", "fp16"],
        default=DEFAULT_FP_PRECISION,
        help="Precision of the non-INT8 part of a mixed-precision model. "
        "'fp32' (default) leaves those nodes unquantized. "
        "'bf16'/'fp16' explicitly quantize them to that float format.",
    )
    add_calibration_arguments(parser)
    parser.add_argument(
        "--tmp-dir",
        default=None,
        help="Directory Quark uses for its intermediate models (Quark's "
        "TmpDir option). Defaults to Quark's own choice, the working "
        "directory.",
    )
    parser.add_argument(
        "--explore",
        action="store_true",
        help="Enable exploration mode (sensitivity analysis)",
    )
    parser.add_argument(
        "--explore-num-samples",
        type=_positive_int,
        default=DEFAULT_EXPLORE_NUM_SAMPLES,
        help="Number of samples used for the sensitivity ranking "
        f"(default: {DEFAULT_EXPLORE_NUM_SAMPLES})",
    )
    parser.add_argument(
        "--accuracy-metric",
        choices=list(ACCURACY_METRIC_CHOICES),
        default=None,
        help="Acceptance metric used to decide whether the quantized model is "
        f"good enough (default: {DEFAULT_ACCURACY_METRIC}). When {DEFAULT_ACCURACY_METRIC} "
        "cannot be scored, a different metric is used instead: "
        "'topk' (top-1 and top-5 agreement with FP32, both must pass) for a "
        "classifier, 'f1' for a detector with fewer than "
        f"{MAP_MIN_SAMPLES} evaluation samples, 'pass_rate' for "
        "outputs whose values are consumed directly. Name 'top1' or 'top5' "
        "only when the user asked for that one alone. The top-K metrics are "
        "agreement with FP32, not top-K accuracy. "
        "'auto' resolves from the reference model's output shapes. "
        "'pass_rate'/'psnr' are element-wise and are refused on a detection head",
    )
    parser.add_argument(
        "--accuracy-threshold",
        type=float,
        default=None,
        help="Absolute floor for --accuracy-metric. Defaults per metric: "
        f"map={DEFAULT_MAP_RETENTION} (fraction of the FP32 mAP@0.5:0.95 "
        f"that must be retained), f1={DEFAULT_F1}, "
        f"top1/top5/topk={DEFAULT_TOPK_AGREEMENT} (share of samples whose FP32 "
        "top-1 class is in the quantized top 1 / top 5; topk applies it to "
        "both), "
        f"pass_rate={DEFAULT_PASS_RATE}%%, psnr={DEFAULT_PSNR_DB} dB",
    )
    parser.add_argument(
        "--max-accuracy-drop",
        type=float,
        default=None,
        help="Accuracy budget stated as the largest acceptable drop below an "
        "exact match with the FP32 reference (1.0 for map/f1/top1/top5/topk, "
        "100 for pass_rate), in the units of --accuracy-metric: for pass_rate "
        "that is percentage points, so 1.0 means within 1%%. Every metric here "
        "scores the quantized model against the FP32 model's own outputs, so "
        "for map this is a share of the FP32 mAP: 0.01 means retaining at "
        "least 99%% of it. A budget on a task metric measured by an external "
        "eval pipeline is on a different scale -- apply it there, against "
        "both models. Mutually exclusive with --accuracy-threshold.",
    )
    parser.add_argument(
        "--require-accuracy-budget",
        action="store_true",
        help="Refuse to quantize unless an accuracy budget was stated "
        "(--accuracy-threshold or --max-accuracy-drop). Checked before Quark "
        "runs, so a long quantization is not spent on a model whose result "
        "nobody can accept or reject.",
    )
    parser.add_argument(
        "--evaluate",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="After quantizing, run the FP32 input model and the quantized "
        "model on CPU over the calibration samples and report "
        "--accuracy-metric. Defaults to on whenever --calibration-data is "
        "given, which is exactly when the score is trustworthy; pass "
        "--no-evaluate to skip it.",
    )
    parser.add_argument(
        "--accuracy-json",
        default=None,
        help="Also write the --evaluate result (metric, value, threshold, "
        "details) to this JSON file, for mixed_precision_metrics.py "
        "variant --cpu-accuracy-result.",
    )
    parser.add_argument(
        "--evaluate-only",
        action="store_true",
        help="Do not quantize: score the existing --output model against "
        "--input with the --evaluate options. Use it to (re)measure a "
        "model that is already built, e.g. for reporting.",
    )
    parser.add_argument(
        "--auto-exclude-saturating-tail",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Before quantizing, find Concat nodes whose branches live in value "
        "domains too far apart to share one INT8 scale and keep the "
        "surrounding post-processing region in floating point. Needs "
        "--calibration-data to measure the ranges (default: True)",
    )
    parser.add_argument(
        "--saturating-range-ratio",
        type=float,
        default=DEFAULT_SATURATING_RANGE_RATIO,
        help="How far apart two branches of a Concat must be, as a ratio of "
        "their dynamic ranges, before the Concat counts as saturating "
        f"(default: {DEFAULT_SATURATING_RANGE_RATIO:g})",
    )
    parser.add_argument(
        "--auto-exclude-attention-matmul",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Before quantizing, find activation x activation MatMuls that are "
        "kept in float but whose nearest computing consumer is still INT8, "
        "and grow the float region over that consumer. Such a MatMul would "
        "otherwise compile to a (bf16, bf16) -> f32 kernel that nothing "
        "matches, becoming a CPU island. Pure topology, so it needs no "
        "calibration data (default: True)",
    )
    parser.add_argument(
        "--auto-exclude-token-linear",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Before quantizing, keep Linear layers on token-major activations "
        "(MatMul with a 2-D weight and an activation of rank >= 3: QKV, "
        "output projection, MLP) and their bias Add in floating point. The "
        "INT8 form is lowered to a 1x1 Conv2d with Transpose4d re-layouts, "
        "which is slower than the bf16 GEMM. Pure topology, so it needs no "
        "calibration data (default: True)",
    )
    parser.add_argument(
        "--atol",
        type=float,
        default=DEFAULT_ATOL,
        help=f"Absolute tolerance for the pass_rate metric (default: {DEFAULT_ATOL})",
    )
    parser.add_argument(
        "--rtol",
        type=float,
        default=DEFAULT_RTOL,
        help=f"Relative tolerance for the pass_rate metric (default: {DEFAULT_RTOL})",
    )
    parser.add_argument(
        "--map-score-threshold",
        type=float,
        default=DEFAULT_MAP_SCORE_THRESHOLD,
        help="Confidence threshold applied before NMS when decoding detections "
        f"(default: {DEFAULT_MAP_SCORE_THRESHOLD})",
    )
    parser.add_argument(
        "--map-nms-iou",
        type=float,
        default=DEFAULT_MAP_NMS_IOU,
        help="IoU threshold for the per-class NMS applied when decoding "
        f"detections (default: {DEFAULT_MAP_NMS_IOU})",
    )
    parser.add_argument(
        "--map-max-det",
        type=int,
        default=DEFAULT_MAP_MAX_DET,
        help=f"Maximum detections kept per image (default: {DEFAULT_MAP_MAX_DET})",
    )
    parser.add_argument(
        "--map-objectness",
        choices=list(OBJECTNESS_MODES),
        default=DEFAULT_MAP_OBJECTNESS,
        help="Whether the channel after the box in a raw head is an objectness "
        "gate that the class scores must be multiplied by. 'auto' infers it "
        "from how many anchors each reading leaves above the score threshold "
        f"(default: {DEFAULT_MAP_OBJECTNESS})",
    )
    parser.add_argument(
        "--map-box-format",
        choices=list(BOX_FORMATS),
        default=DEFAULT_MAP_BOX_FORMAT,
        help="What the four box columns of a raw detection head hold: 'pixels' "
        "(centre and size in input pixels, a head with its decode in the "
        "graph) or 'grid' (per-anchor grid-cell offsets and log sizes, an "
        "anchor-free head exported without its decode, e.g. YOLOX). 'auto' "
        "reads pixels unless the box centres sit in the image corner, then "
        "decodes the grid when the anchor count matches a stride pyramid on "
        "the input size, and stops with an error otherwise "
        f"(default: {DEFAULT_MAP_BOX_FORMAT})",
    )
    parser.add_argument(
        "--map-strides",
        type=_stride_list,
        default=None,
        metavar="S1,S2,...",
        help="Strides of a 'grid' head's pyramid levels, finest first, one "
        "anchor per cell (default: 8,16,32 or 8,16,32,64, whichever matches "
        "the anchor count)",
    )
    parser.add_argument(
        "--f1-mode",
        choices=list(F1_MODES),
        default=DEFAULT_F1_MODE,
        help="How --accuracy-metric f1 is computed: 'classification' scores "
        "top-1 agreement with the reference, 'detection' scores "
        "precision/recall over decoded boxes, 'auto' picks whichever the "
        f"model's outputs support (default: {DEFAULT_F1_MODE})",
    )
    parser.add_argument(
        "--f1-iou",
        type=float,
        default=DEFAULT_F1_IOU,
        help="IoU at which a detection counts as matching the reference in "
        f"detection F1 mode (default: {DEFAULT_F1_IOU})",
    )
    parser.add_argument(
        "--adaround",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Enable AdaRound weight-rounding fine-tuning on top of the Quark "
        "config. Use --adaround-* options to fine-tune it, e.g., for a QDrop sweep "
        "over learning rate/iterations (default: False)",
    )
    parser.add_argument(
        "--adaround-batch-size",
        type=int,
        default=DEFAULT_ADAROUND_BATCH_SIZE,
        help=f"AdaRoundConfig batch_size override (default: {DEFAULT_ADAROUND_BATCH_SIZE})",
    )
    parser.add_argument(
        "--adaround-learning-rate",
        type=float,
        default=None,
        help="AdaRoundConfig learning_rate (default: quark.onnx's own "
        "AdaRoundConfig default, 0.1)",
    )
    parser.add_argument(
        "--adaround-num-iterations",
        type=int,
        default=None,
        help="AdaRoundConfig num_iterations (default: quark.onnx's own "
        "AdaRoundConfig default, 1000)",
    )
    parser.add_argument(
        "--adaround-drop-ratio",
        type=float,
        default=None,
        help="AdaRoundConfig drop_ratio override in [0, 1]. 1.0 (quark.onnx's "
        "default) is plain AdaRound; values below 1.0 enable QDrop-style "
        "fine-tuning (randomly uses float-model activations instead of "
        "quantized ones).",
    )
    args = parser.parse_args()

    if args.rewrite_config:
        if not args.config:
            parser.error("--rewrite-config needs --config/-c")
        with open(args.config) as f:
            config = json.load(f)
        inverted = invert_float_global_config(config, load_model(args.input))
        with open(args.rewrite_config, "w") as f:
            json.dump(inverted, f, indent=2)
        print(f"Wrote VINT8 + FP32 config: {args.rewrite_config}")
        return

    if not args.output:
        parser.error("--output/-o is required unless --rewrite-config is given")
    if args.evaluate_only and not os.path.isfile(args.output):
        parser.error(
            f"--evaluate-only scores an existing model: {args.output} not found"
        )
    if not args.config and not args.evaluate_only:
        parser.error("--config/-c is required unless --evaluate-only is given")

    fp_nodes = args.fp_nodes.split(",") if args.fp_nodes else None
    fp_op_types = args.fp_op_types.split(",") if args.fp_op_types else None
    evaluate = args.evaluate_only or (
        bool(args.calibration_data) if args.evaluate is None else args.evaluate
    )
    image_preprocess = image_preprocess_from_args(args)

    has_budget = (
        args.accuracy_threshold is not None or args.max_accuracy_drop is not None
    )
    if args.accuracy_threshold is not None and args.max_accuracy_drop is not None:
        print(
            "ERROR: pass either --accuracy-threshold or --max-accuracy-drop, "
            "not both: they are two ways of stating the same budget."
        )
        sys.exit(2)
    # Checked up front: a budget agreed after the fact is not a budget.
    if args.require_accuracy_budget and not has_budget:
        print(
            "ERROR: --require-accuracy-budget was given but no accuracy budget "
            "was stated. Agree the largest acceptable drop in the task metric "
            "with whoever owns the model, then pass it as --max-accuracy-drop "
            "(or an absolute floor as --accuracy-threshold). The built-in "
            "defaults measure closeness to the FP32 reference; they are not a "
            "judgement that the remaining loss is acceptable."
        )
        sys.exit(2)
    if evaluate and not has_budget:
        print(
            "WARNING: no accuracy budget was stated, so the verdict will rest "
            "on a built-in default threshold. Pass --max-accuracy-drop to gate "
            "on a budget the user approved."
        )

    if args.evaluate_only:
        evaluate_quantized(args, image_preprocess)
        return

    # Shared by exploration and saturating-tail detection, so measure it once.
    sens: dict[str, float] = {}

    if args.auto_exclude_attention_matmul:
        model = load_model(args.input)
        with open(args.config) as f:
            config_json = json.load(f)
        exclude_patterns = list(
            (config_json.get("exclude") or {}).get("node_names") or []
        )
        exclude_patterns.extend(fp_nodes or [])
        excluded = match_node_names(model, exclude_patterns)
        boundaries = find_asymmetric_quant_boundaries(model, excluded)
        if boundaries:
            region = derive_quant_boundary_region(model, excluded)
            print(
                f"\nAsymmetric quantization boundarie(s) found: {len(boundaries)}. "
                "These activation x activation MatMuls stay in float, but an "
                "INT8 consumer would put a Q on their output:"
            )
            for name, owners in list(boundaries.items())[:10]:
                print(f"  {name} <- Q owned by {', '.join(owners)}")
            if len(boundaries) > 10:
                print(f"  ... and {len(boundaries) - 10} more")
            limit = MAX_QUANT_BOUNDARY_REGION_FRACTION * len(model.graph.node)
            if len(region) > limit:
                print(
                    f"  NOT growing the float region: it would take "
                    f"{len(region)} node(s), more than "
                    f"{MAX_QUANT_BOUNDARY_REGION_FRACTION:.0%} of the graph. "
                    "The INT8 region is too fragmented to defend — revisit the "
                    "config's exclude list instead."
                )
            else:
                patterns = expand_exclusion_aliases(model, region)
                print(
                    f"  Keeping the {len(region)} consumer node(s) that own "
                    "those Q's in floating point too, so the attention core "
                    "compiles as one bf16 island. Pass "
                    "--no-auto-exclude-attention-matmul to quantize them anyway."
                )
                fp_nodes = sorted(set(fp_nodes or []) | patterns)

    if args.auto_exclude_token_linear:
        model = load_model(args.input)
        with open(args.config) as f:
            config_json = json.load(f)
        exclude_patterns = list(
            (config_json.get("exclude") or {}).get("node_names") or []
        )
        exclude_patterns.extend(fp_nodes or [])
        excluded = match_node_names(model, exclude_patterns)
        linears = find_token_linears(model, excluded)
        if linears:
            names = {n for group in linears.values() for n in group}
            print(
                f"\nLinear layer(s) on token-major activations: {len(linears)}. "
                "Their INT8 form needs a 1x1 Conv2d with Transpose4d "
                "re-layouts; the bf16 GEMM is faster:"
            )
            for name in list(linears)[:10]:
                print(f"  {name}")
            if len(linears) > 10:
                print(f"  ... and {len(linears) - 10} more")
            print(
                f"  Keeping those {len(names)} node(s) in floating point. Pass "
                "--no-auto-exclude-token-linear to quantize them anyway."
            )
            fp_nodes = sorted(
                set(fp_nodes or []) | expand_exclusion_aliases(model, names)
            )

    auto_tail = args.auto_exclude_saturating_tail and bool(args.calibration_data)
    if args.auto_exclude_saturating_tail and not args.calibration_data:
        print(
            "NOTE: --auto-exclude-saturating-tail needs --calibration-data to "
            "measure per-branch dynamic ranges; skipping the check."
        )

    if auto_tail:
        model = load_model(args.input)
        tensor_ranges = measure_tensor_ranges(
            args.input,
            concat_input_tensors(model),
            args.explore_num_samples,
            args.random_seed,
            args.calibration_data,
            args.distribution,
        )
        saturating = find_saturating_concats(
            model, tensor_ranges, args.saturating_range_ratio
        )
        if saturating:
            region = derive_float_region(model, saturating)
            report_saturating_tail(model, saturating, region)
            fp_nodes = sorted(
                set(fp_nodes or []) | expand_exclusion_aliases(model, region)
            )

    if args.explore:
        sens = explore_sensitivity(
            args.input,
            args.explore_num_samples,
            args.random_seed,
            calibration_paths=args.calibration_data,
            distribution=args.distribution,
            image_preprocess=image_preprocess,
        )
        print("\nLayer sensitivity (highest = most accuracy-critical):")
        for name, score in list(sens.items())[:20]:
            print(f"  {name}: {score:.4f}")
        print("\nRecommendation: keep the top layers out of INT8 for better accuracy.")
        if sens:
            top_layers = list(sens.keys())[:5]
            print(f"Suggested --fp-nodes: {','.join(top_layers)}")
        selection = ""
        if args.accuracy_metric is not None:
            selection = f" --accuracy-metric {args.accuracy_metric}"
        if args.accuracy_threshold is not None:
            selection += f" --accuracy-threshold {args.accuracy_threshold}"
        print(
            "Exclude layers one at a time, re-checking the acceptance metric "
            "after each one:\n"
            "  python mixed_precision_quantize.py --input <fp32.onnx> "
            "--output <quantized.onnx> --config <config.json> --evaluate"
            f"{selection}"
        )

    quantize_model(
        args.input,
        args.output,
        args.config,
        fp_nodes=fp_nodes,
        fp_op_types=fp_op_types,
        fp_precision=args.fp_precision,
        calibration_paths=args.calibration_data,
        num_calibration_samples=args.num_calibration_samples,
        random_seed=args.random_seed,
        distribution=args.distribution,
        tmp_dir=args.tmp_dir,
        image_preprocess=image_preprocess,
        adaround=args.adaround,
        adaround_batch_size=args.adaround_batch_size,
        adaround_learning_rate=args.adaround_learning_rate,
        adaround_num_iterations=args.adaround_num_iterations,
        adaround_drop_ratio=args.adaround_drop_ratio,
    )

    if evaluate:
        evaluate_quantized(args, image_preprocess)


def evaluate_quantized(
    args: argparse.Namespace, image_preprocess: ImagePreprocess
) -> None:
    """Score `args.output` against `args.input`.

    Exits 1 when the model misses the budget, and 2 when the gate cannot be
    scored at all on this model, input set or budget (MetricNotScorable), with
    the reason on one ERROR line and no verdict.
    """
    requested = (
        f"--accuracy-metric {args.accuracy_metric}"
        if args.accuracy_metric is not None
        else f"default criterion: {DEFAULT_ACCURACY_METRIC}"
    )
    print(f"Evaluating quantized model ({requested})")
    # --num-calibration-samples bounds calibration/AdaRound only. The accuracy
    # gate scores every calibration sample, so a small cap cannot decide it on
    # a handful of inputs (or drop mAP below MAP_MIN_SAMPLES).
    reader = CalibrationDataReader(
        load_model(args.input),
        args.calibration_data,
        None if args.calibration_data else args.num_calibration_samples,
        args.random_seed,
        args.distribution,
        image_preprocess,
    )
    print(f"  Scoring on {len(reader.samples)} sample(s)")
    try:
        result = run_accuracy_check(
            args.input,
            args.output,
            reader.samples,
            metric=args.accuracy_metric,
            threshold=args.accuracy_threshold,
            max_accuracy_drop=args.max_accuracy_drop,
            atol=args.atol,
            rtol=args.rtol,
            map_score_threshold=args.map_score_threshold,
            map_nms_iou=args.map_nms_iou,
            map_max_det=args.map_max_det,
            map_objectness=args.map_objectness,
            f1_mode=args.f1_mode,
            f1_iou=args.f1_iou,
            map_box_format=args.map_box_format,
            map_strides=args.map_strides,
        )
    except MetricNotScorable as e:
        print(f"ERROR: {e}")
        sys.exit(2)
    print_accuracy_report(result)
    if args.accuracy_json:
        with open(args.accuracy_json, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, default=_json_default)
    if not result["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
