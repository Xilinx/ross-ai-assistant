#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""
Mixed-Precision Accuracy Tools

Task-appropriate acceptance metrics for comparing a quantized ONNX model
against its FP32 reference. Used by mixed_precision_quantize.py --evaluate and
available standalone.

Four metrics are selectable:

- ``pass_rate`` — percentage of output elements within ``atol``/``rtol``.
- ``psnr``      — peak signal-to-noise ratio in dB.
- ``map``       — COCO-style mAP@0.5:0.95 of the quantized model's detections,
                  scored against the FP32 model's own detections.
- ``f1``        — top-1 agreement for classification heads, or
                  precision/recall F1 over decoded detections.
- ``top1``/``top5`` — top-K agreement for classification heads: the share of
                  samples whose FP32 top-1 class is among the quantized
                  model's top K classes.
- ``topk``      — top-1 and top-5 agreement together; both must pass. The
                  default for a classifier.

The top-K metrics measure *agreement with FP32*, not top-K *accuracy*: they
never see a label. A budget stated on top-K accuracy belongs in the user's own
eval pipeline, scored against both models.

``pass_rate`` and ``psnr`` are element-wise and only meaningful when the output
values are consumed directly. A raw detection head is almost entirely
background, so its element-wise error moves independently of the detections
that actually matter; such models must use ``map`` or ``f1``.

The default metric is ``map``: so whenever it can be computed it is the
criterion to gate on. It is not always computable — the model may not be
a detector at all, or the evaluation set may be too small for a precision/recall
curve to mean anything — and in that case the default degrades to a metric the
run *can* support and says, in so many words, why mAP was not used. See
:func:`plan_accuracy_metric`.

Naming a metric explicitly is binding: a stated choice is never silently
replaced, it fails instead. ``auto`` keeps the shape-driven resolution
(``map`` for a detection head, ``topk`` for a class axis, ``pass_rate``
otherwise) available as an explicit option.
"""

from __future__ import annotations

from typing import Any

import numpy as np

# Minimum percentage of elements that must fall within atol/rtol for an output
# to be considered a PASS. Kept in sync with compare_accuracy.DEFAULT_PASS_RATE.
DEFAULT_PASS_RATE = 99.0

DEFAULT_ATOL = 0.015
DEFAULT_RTOL = 0.01

# Top-K agreement metrics and their K.
TOPK_METRICS = {"top1": 1, "top5": 5}
# Scores every metric in TOPK_METRICS together; all of them must pass.
TOPK_COMBINED = "topk"
# Every metric that scores a classification head by top-K agreement.
CLASS_AGREEMENT_METRICS = tuple(TOPK_METRICS) + (TOPK_COMBINED,)

ACCURACY_METRICS = ("pass_rate", "psnr", "map", "f1") + CLASS_AGREEMENT_METRICS
AUTO = "auto"
# What --accuracy-metric accepts: the concrete metrics plus automatic selection.
ACCURACY_METRIC_CHOICES = (AUTO,) + ACCURACY_METRICS
# mAP is the criterion to gate on wherever it can be computed; the default
# degrades to a computable metric only when it cannot. See plan_accuracy_metric.
DEFAULT_ACCURACY_METRIC = "map"

DEFAULT_PSNR_DB = 30.0

# mAP is scored against the FP32 reference rather than labelled ground truth,
# so the threshold is the fraction of the reference mAP that must be retained.
# Deliberately strict: a detector that reshuffles borderline boxes will miss it,
# so override it per model once a realistic agreement level is known.
DEFAULT_MAP_RETENTION = 0.99

DEFAULT_MAP_SCORE_THRESHOLD = 0.25
DEFAULT_MAP_NMS_IOU = 0.7
DEFAULT_MAP_MAX_DET = 300

# An AP is the area under a precision/recall curve built from every detection
# in the evaluation set, swept over ten IoU thresholds. A handful of images
# gives a curve made of a handful of points, where one borderline box moves the
# score by more than quantization does, so below this many samples mAP is not
# treated as computable and the default picks something else.
MAP_MIN_SAMPLES = 10

# How a raw head's channel after the box is interpreted. "auto" infers it from
# how many anchors each reading leaves above the score threshold.
OBJECTNESS_MODES = (AUTO, "yes", "no")
DEFAULT_MAP_OBJECTNESS = AUTO

# Reading an objectness gate as if it were a class score lets conditional class
# probabilities through ungated, so an implausible share of all anchors clears
# the threshold. Above this share the gated reading is taken instead.
OBJECTNESS_PLAIN_FRACTION = 0.05

# Inferring the layout is a statistical argument about how many anchors survive
# the score threshold, so it needs a head with enough anchors to argue about.
# Real heads have thousands; below this the layout must be stated explicitly.
OBJECTNESS_MIN_ANCHORS = 256

# What the four box columns of a raw head hold. "pixels": centre and size in
# input pixels, as a head with its decode in the graph emits them. "grid": an
# anchor-free head exported without its decode (YOLOX): per-anchor offsets from
# the grid cell and log sizes, in units of the level's stride. "auto" reads the
# columns as pixels unless they cannot be (see GRID_RELATIVE_FRACTION).
# Normalized boxes (centre and size in [0, 1] of the input, e.g. RT-DETR) are
# read as they are: IoU and NMS do not depend on the scale.
BOX_FORMATS = (AUTO, "pixels", "grid")
NORMALIZED = "normalized"
DEFAULT_MAP_BOX_FORMAT = AUTO

# The feature-pyramid strides a "grid" head is laid out over, finest first, one
# anchor per cell. An explicit --map-strides overrides them.
GRID_STRIDE_SETS = ((8, 16, 32), (8, 16, 32, 64))

# Over all anchors of a head, the box centres of a pixel-space head spread over
# the image, so their median sits near its middle. Grid offsets stay within a
# cell or two of zero. A median centre below this share of the input size is
# therefore not a pixel coordinate.
GRID_RELATIVE_FRACTION = 0.1

# The input size assumed for that test when neither the caller nor the head's
# layout gives one: no detector takes a smaller image.
MIN_DETECTOR_INPUT = 32

# A quantized model that keeps this little of the reference's detections has not
# lost accuracy, it has stopped detecting. Reported separately from the metric.
DETECTION_COLLAPSE_FRACTION = 0.05

# COCO-style IoU sweep, 0.50:0.05:0.95.
COCO_IOU_THRESHOLDS = tuple(round(0.5 + 0.05 * i, 2) for i in range(10))

DEFAULT_F1 = 0.95
DEFAULT_F1_IOU = 0.5

# The same 1% budget as mAP: at least 99% of the samples keep their FP32 class
# within the quantized model's top K.
DEFAULT_TOPK_AGREEMENT = 0.99
F1_MODES = (AUTO, "classification", "detection")
DEFAULT_F1_MODE = AUTO

# Outputs whose last axis falls in this range are treated as class scores.
CLASSIFICATION_MIN_CLASSES = 2
CLASSIFICATION_MAX_CLASSES = 10000

Detections = tuple[np.ndarray, np.ndarray, np.ndarray]


class MetricNotScorable(ValueError):
    """The gate cannot be scored on this model, input set or budget.

    Raised for deliberate refusals only, so a caller can report them as "no
    verdict" and still let a genuine bug surface as a traceback.
    """


# =============================================================================
# Element-wise metrics
# =============================================================================


def compute_psnr(reference: np.ndarray, actual: np.ndarray) -> float:
    """Peak Signal-to-Noise Ratio in dB. Mirrors compare_accuracy.compute_psnr."""
    ref = np.asarray(reference, dtype=np.float64)
    act = np.asarray(actual, dtype=np.float64)
    mse = float(np.mean((ref - act) ** 2))
    if mse == 0:
        return float("inf")
    max_val = float(np.max(np.abs(ref)))
    if max_val == 0:
        return 0.0
    return 10.0 * float(np.log10(max_val**2 / mse))


def compute_pass_rate(
    reference: np.ndarray,
    actual: np.ndarray,
    atol: float = DEFAULT_ATOL,
    rtol: float = DEFAULT_RTOL,
) -> float:
    """Percentage of elements within atol + rtol * |reference|."""
    ref = np.asarray(reference, dtype=np.float64)
    act = np.asarray(actual, dtype=np.float64)
    if ref.size == 0:
        return 0.0
    within = np.abs(ref - act) <= atol + rtol * np.abs(ref)
    return 100.0 * float(np.sum(within)) / ref.size


# =============================================================================
# Classification F1
# =============================================================================


def looks_like_classification(array: np.ndarray) -> bool:
    """Whether an output tensor looks like per-class logits/probabilities.

    Requires a trailing class axis on an otherwise flat tensor; anything with
    spatial dimensions (rank 4+) is a feature map, not a class score.
    """
    shape = np.shape(array)
    if not 2 <= len(shape) <= 3:
        return False
    if len(shape) == 3 and shape[0] != 1:
        return False
    return CLASSIFICATION_MIN_CLASSES <= shape[-1] <= CLASSIFICATION_MAX_CLASSES


def compute_classification_f1(reference: np.ndarray, actual: np.ndarray) -> float:
    """Micro-F1 over argmax predictions, i.e. top-1 agreement with the reference.

    For single-label multi-class every prediction is exactly one positive, so
    precision == recall == micro-F1 == accuracy.
    """
    ref = np.asarray(reference)
    act = np.asarray(actual)
    ref_classes = np.argmax(ref, axis=-1).ravel()
    act_classes = np.argmax(act, axis=-1).ravel()
    if ref_classes.size == 0:
        return 0.0
    return float(np.sum(ref_classes == act_classes)) / ref_classes.size


def compute_topk_agreement(reference: np.ndarray, actual: np.ndarray, k: int) -> float:
    """Share of rows whose reference top-1 class is in the actual top `k`.

    Ties are ranked the way ``np.argmax`` ranks them: NaN first, then by score,
    and among equal scores the lower class index first. The FP32 class's rank in
    the quantized row is the number of classes ahead of it under that order. So
    the result is deterministic, a model compared with itself scores 1.0, and
    for finite scores top-1 is exactly :func:`compute_classification_f1`. A NaN
    score on the FP32 class is always a miss (where argmax, and so F1, would
    count it as the winner).
    """
    ref = np.asarray(reference)
    act = np.asarray(actual)
    num_classes = ref.shape[-1]
    if k > num_classes:
        raise MetricNotScorable(
            f"top{k} needs at least {k} classes, the output has {num_classes}"
        )
    ref_classes = np.argmax(ref.reshape(-1, num_classes), axis=-1)
    act2 = act.reshape(-1, num_classes)
    if ref_classes.size == 0:
        return 0.0
    ref_score = np.take_along_axis(act2, ref_classes[:, None], axis=-1)
    lower_index = np.arange(num_classes)[None, :] < ref_classes[:, None]
    ahead = (
        (act2 > ref_score)
        | ((act2 == ref_score) & lower_index)
        # argmax returns a NaN before any number.
        | (np.isnan(act2) & (lower_index | ~np.isnan(ref_score)))
    )
    rank = np.sum(ahead, axis=-1)
    hit = (rank < k) & ~np.isnan(ref_score[:, 0])
    return float(np.mean(hit))


# =============================================================================
# Detection decoding
# =============================================================================


def _xywh_to_xyxy(boxes: np.ndarray) -> np.ndarray:
    """Convert center-form (cx, cy, w, h) boxes to corner form (x1, y1, x2, y2)."""
    cx, cy, w, h = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    return np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)


def _iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise IoU between two sets of xyxy boxes, shaped (len(a), len(b))."""
    a = np.asarray(a, dtype=np.float64).reshape(-1, 4)
    b = np.asarray(b, dtype=np.float64).reshape(-1, 4)
    if a.size == 0 or b.size == 0:
        return np.zeros((len(a), len(b)), dtype=np.float64)
    lt = np.maximum(a[:, None, :2], b[None, :, :2])
    rb = np.minimum(a[:, None, 2:], b[None, :, 2:])
    wh = np.clip(rb - lt, 0.0, None)
    inter = wh[..., 0] * wh[..., 1]
    area_a = np.clip(a[:, 2] - a[:, 0], 0.0, None) * np.clip(
        a[:, 3] - a[:, 1], 0.0, None
    )
    area_b = np.clip(b[:, 2] - b[:, 0], 0.0, None) * np.clip(
        b[:, 3] - b[:, 1], 0.0, None
    )
    union = area_a[:, None] + area_b[None, :] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-12), 0.0)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    """Greedy non-maximum suppression. Returns indices into `boxes`/`scores`."""
    order = np.argsort(-scores)
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        ious = _iou_matrix(boxes[i : i + 1], boxes[order[1:]])[0]
        order = order[1:][ious <= iou_threshold]
    return keep


def _pyramid_cells(input_size: tuple[int, int], strides: tuple[int, ...]) -> int:
    return sum((input_size[0] // s) * (input_size[1] // s) for s in strides)


def grid_layout(
    num_anchors: int,
    input_size: tuple[int, int] | None = None,
    strides: tuple[int, ...] | None = None,
) -> tuple[tuple[int, int], tuple[int, ...]] | None:
    """The (input size, strides) that lay out `num_anchors` one per grid cell.

    Without `input_size` a square input is assumed and solved for. None when no
    stride set fits.
    """
    for candidate in (strides,) if strides else GRID_STRIDE_SETS:
        if input_size is not None:
            if _pyramid_cells(input_size, candidate) == num_anchors:
                return input_size, candidate
            continue
        side = int(round(np.sqrt(num_anchors / sum(1.0 / s**2 for s in candidate))))
        if side % max(candidate) == 0 and _pyramid_cells((side, side), candidate) == (
            num_anchors
        ):
            return (side, side), candidate
    return None


def _anchors_per_cell(
    num_anchors: int, input_size: tuple[int, int] | None
) -> int | None:
    """How many anchors share a grid cell, when that is more than one."""
    for strides in GRID_STRIDE_SETS:
        for k in (2, 3, 4, 5, 6, 9):
            if num_anchors % k == 0 and grid_layout(
                num_anchors // k, input_size, strides
            ):
                return k
    return None


def _decode_grid(
    boxes: np.ndarray, input_size: tuple[int, int], strides: tuple[int, ...]
) -> np.ndarray:
    """Grid offsets and log sizes -> centre and size in input pixels (YOLOX)."""
    grids, scale = [], []
    for s in strides:
        xv, yv = np.meshgrid(
            np.arange(input_size[1] // s), np.arange(input_size[0] // s)
        )
        grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
        scale.append(np.full((grids[-1].shape[0], 1), float(s)))
    grid, stride = np.concatenate(grids), np.concatenate(scale)
    return np.concatenate(
        [(boxes[:, :2] + grid) * stride, np.exp(boxes[:, 2:4]) * stride], axis=1
    )


def resolve_box_format(
    boxes: np.ndarray,
    box_format: str = DEFAULT_MAP_BOX_FORMAT,
    input_size: tuple[int, int] | None = None,
    strides: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Settle how a raw head's (N, 4) box columns map to pixels.

    Returns ``{"format": "pixels"}``, ``{"format": "normalized"}`` (every box
    column in [0, 1]: read as it is) or ``{"format": "grid", "input_size",
    "strides"}``. Raises when the columns cannot be pixel coordinates and the
    head's layout does not say how to decode them: scoring them as pixels would
    match boxes in the image's corner and report a number that means nothing.
    """
    if box_format not in BOX_FORMATS + (NORMALIZED,):
        raise ValueError(
            f"Unknown box format: {box_format}. Choose from: {list(BOX_FORMATS)}"
        )
    if box_format in ("pixels", NORMALIZED):
        return {"format": box_format}
    num_anchors = len(boxes)
    layout = grid_layout(num_anchors, input_size, strides)
    if box_format == "grid":
        if layout is None:
            raise MetricNotScorable(
                f"--map-box-format grid: the head's {num_anchors} anchors are not "
                "one per cell of a stride pyramid "
                f"{'(' + ','.join(map(str, strides)) + ')' if strides else ''} "
                f"on a {_size_text(input_size)} input. Pass the strides with "
                "--map-strides."
            )
        return {"format": "grid", "input_size": layout[0], "strides": layout[1]}

    if num_anchors == 0:
        return {"format": "pixels"}
    # Offsets and log sizes of a grid head leave [0, 1]; normalized boxes do not.
    if np.all((boxes[:, :4] >= 0.0) & (boxes[:, :4] <= 1.0)):
        return {"format": NORMALIZED}
    size = input_size or (layout[0] if layout else None)
    limit = GRID_RELATIVE_FRACTION * (min(size) if size else MIN_DETECTOR_INPUT)
    centre = np.median(boxes[:, :2], axis=0)
    if np.all(np.abs(centre) >= limit):
        return {"format": "pixels"}
    if layout is not None:
        return {"format": "grid", "input_size": layout[0], "strides": layout[1]}
    per_cell = _anchors_per_cell(num_anchors, input_size)
    kind = (
        f"The {num_anchors} anchors are {per_cell} per cell of a stride pyramid: "
        "an anchor-based head exported without its decode (YOLOv5/v7 style), "
        "whose box sizes need the anchor priors, which are not in the tensor."
        if per_cell
        else f"The {num_anchors} anchors match no stride pyramid "
        f"({' or '.join(','.join(map(str, s)) for s in GRID_STRIDE_SETS)}) "
        f"on a {_size_text(input_size)} input."
    )
    raise MetricNotScorable(
        "The detection head's box columns are neither pixel coordinates nor "
        "normalized [0, 1] boxes: the median box centre over all "
        f"{num_anchors} anchors is ({centre[0]:.2f}, {centre[1]:.2f}), within "
        f"{limit:.1f} px of the image corner, on a {_size_text(size)} input, and "
        "some columns leave [0, 1]. Such a head was exported without its decode: "
        "its boxes are grid offsets and log sizes, and scored as pixels every box "
        "lands in the corner, so the metric would mean nothing. "
        f"{kind} Export the model with the decode in the graph, pass "
        "--map-box-format grid (and --map-strides) for an anchor-free head, or "
        "--map-box-format pixels if the columns really are pixels."
    )


def _size_text(size: tuple[int, int] | None) -> str:
    return f"{size[0]}x{size[1]}" if size else "unknown-size"


def uses_objectness(
    arr: np.ndarray,
    score_threshold: float,
    max_det: int,
    mode: str = DEFAULT_MAP_OBJECTNESS,
) -> bool:
    """Whether the channel right after the box is an objectness gate.

    Raw heads come in two layouts and nothing in the tensor's shape tells them
    apart without knowing the class count: ``4 + num_classes`` (scores are
    absolute) and ``4 + 1 + num_classes`` (scores are conditional and only
    meaningful once multiplied by the objectness channel).

    Reading the second layout as the first drops the gate, so the conditional
    probabilities — which sit near 1.0 for plenty of background anchors — clear
    the score threshold on their own. The tell is quantitative: an implausible
    share of all anchors survives and the detection budget saturates, while the
    gated reading leaves a sane number. No detector finds objects in 5% of its
    anchors, so that is the discriminator used here.
    """
    if mode not in OBJECTNESS_MODES:
        raise ValueError(
            f"Unknown objectness mode: {mode}. Choose from: {list(OBJECTNESS_MODES)}"
        )
    if mode != AUTO:
        return mode == "yes"
    # Needs a box, a gate and at least one class to be the gated layout, and
    # enough anchors for the survival rate below to carry any information.
    if arr.shape[1] < 6 or len(arr) < OBJECTNESS_MIN_ANCHORS:
        return False
    plain = arr[:, 4:].max(axis=1)
    n_plain = int(np.count_nonzero(plain >= score_threshold))
    if n_plain <= max_det or n_plain < OBJECTNESS_PLAIN_FRACTION * len(arr):
        return False
    gated = arr[:, 4:5] * arr[:, 5:]
    return int(np.count_nonzero(gated.max(axis=1) >= score_threshold)) < n_plain


def _head_rows(output: np.ndarray) -> np.ndarray:
    """A detection output as (rows, channels), the way decode_detections reads it.

    An axis of exactly 6 is the channel axis of decoded detections
    (x1/y1/x2/y2/score/class); otherwise the shorter axis is, which is what
    every raw head with more anchors than channels produces.
    """
    arr = np.asarray(output, dtype=np.float64)
    if arr.ndim == 3 and arr.shape[0] == 1:
        arr = arr[0]
    if arr.ndim != 2:
        raise MetricNotScorable(
            f"Cannot decode detections from output of shape {np.shape(output)}; "
            "expected a 2D or (1, ...) 3D detection-head tensor"
        )
    if 6 in arr.shape and arr.shape[0] != arr.shape[1]:
        channel_axis = 0 if arr.shape[0] == 6 else 1
    else:
        channel_axis = int(np.argmin(arr.shape))
    return arr.T if channel_axis == 0 else arr


def _is_raw_head(rows: np.ndarray) -> bool:
    """Box columns, then scores: not decoded (6 channels), and at least 5."""
    return rows.shape[1] != 6 and rows.shape[1] >= 5


def decode_detections(
    output: np.ndarray,
    score_threshold: float = DEFAULT_MAP_SCORE_THRESHOLD,
    nms_iou: float = DEFAULT_MAP_NMS_IOU,
    max_det: int = DEFAULT_MAP_MAX_DET,
    objectness: str = DEFAULT_MAP_OBJECTNESS,
    box_format: str = DEFAULT_MAP_BOX_FORMAT,
    input_size: tuple[int, int] | None = None,
    strides: tuple[int, ...] | None = None,
) -> Detections:
    """Decode a detection-head tensor into (boxes_xyxy, scores, classes).

    Accepts anchor-per-column raw heads — (1, 4 + num_classes, num_anchors) or
    its transpose, box in center form, class scores already activated, with or
    without an objectness channel — and already-decoded (1, N, 6)
    x1/y1/x2/y2/score/class tensors. An axis of exactly 6 is taken to be the
    decoded-detection channel axis; otherwise the shorter axis is the channel
    axis, which is what every detection head with more anchors than channels
    produces.

    A raw head's box columns are decoded per :func:`resolve_box_format`:
    pixels as they are, or grid offsets and log sizes (an anchor-free head
    exported without its decode, e.g. YOLOX) over `input_size` (height, width)
    and `strides`. Columns that cannot be pixels and cannot be decoded raise.
    """
    arr = _head_rows(output)
    channels = arr.shape[1]
    if channels == 6:
        boxes = arr[:, :4]
        scores = arr[:, 4]
        classes = arr[:, 5].astype(np.int64)
    elif _is_raw_head(arr):
        plan = resolve_box_format(arr[:, :4], box_format, input_size, strides)
        centre_size = arr[:, :4]
        if plan["format"] == "grid":
            centre_size = _decode_grid(arr[:, :4], plan["input_size"], plan["strides"])
        boxes = _xywh_to_xyxy(centre_size)
        if uses_objectness(arr, score_threshold, max_det, objectness):
            class_scores = arr[:, 5:]
            classes = np.argmax(class_scores, axis=1)
            scores = arr[:, 4] * class_scores[np.arange(len(class_scores)), classes]
        else:
            class_scores = arr[:, 4:]
            classes = np.argmax(class_scores, axis=1)
            scores = class_scores[np.arange(len(class_scores)), classes]
    else:
        raise MetricNotScorable(
            f"Detection output has {channels} channels; expected 6 (decoded) or "
            ">= 5 (box + class scores)"
        )

    selected = scores >= score_threshold
    boxes, scores, classes = boxes[selected], scores[selected], classes[selected]

    kept: list[int] = []
    for cls in np.unique(classes):
        idx = np.flatnonzero(classes == cls)
        kept.extend(int(idx[k]) for k in _nms(boxes[idx], scores[idx], nms_iou))
    kept_arr = np.array(kept, dtype=np.int64)
    kept_arr = kept_arr[np.argsort(-scores[kept_arr])][:max_det] if kept else kept_arr
    return boxes[kept_arr], scores[kept_arr], classes[kept_arr]


def select_detection_output(outputs: dict[str, np.ndarray]) -> str:
    """Pick the output tensor that looks like a detection head.

    Prefers the tensor with the most anchors among those whose shorter
    non-batch axis has >= 5 channels (box + scores) or exactly 6 (decoded).
    A head always has strictly more anchors than channels, which is what rules
    out square feature maps.
    """
    best: tuple[int, str] | None = None
    for name, arr in outputs.items():
        shape = [d for d in np.shape(arr) if d != 1]
        if len(shape) != 2:
            continue
        channels, anchors = shape if shape[0] < shape[1] else shape[::-1]
        if channels < 5 or anchors <= channels:
            continue
        if best is None or anchors > best[0]:
            best = (anchors, name)
    if best is None:
        raise MetricNotScorable(
            "No detection-head output found; the 'map' metric needs an output "
            "shaped (1, 4 + num_classes, num_anchors) or (1, N, 6)"
        )
    return best[1]


def settle_head_reading(
    reference_outputs: list[dict[str, np.ndarray]],
    name: str,
    decode_kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Fix how a raw head is read, once, from the reference outputs.

    The box format and the objectness gate are properties of the model's head,
    not of an image. Settled per sample, a gate read on one image and not on
    the next -- or on the FP32 output and not on the quantized one of the same
    image -- compares two different readings. Returns `decode_kwargs` with both
    made explicit: the box format from the first reference sample, the gate
    from all reference samples pooled. Use the result for both models.
    """
    rows = [_head_rows(s[name]) for s in reference_outputs]
    first = rows[0]
    if not _is_raw_head(first):
        return decode_kwargs
    settled = dict(decode_kwargs)
    plan = resolve_box_format(
        first[:, :4],
        decode_kwargs.get("box_format", DEFAULT_MAP_BOX_FORMAT),
        decode_kwargs.get("input_size"),
        decode_kwargs.get("strides"),
    )
    settled["box_format"] = plan["format"]
    if plan["format"] == "grid":
        settled["input_size"] = plan["input_size"]
        settled["strides"] = plan["strides"]
    gated = uses_objectness(
        np.concatenate(rows),
        decode_kwargs.get("score_threshold", DEFAULT_MAP_SCORE_THRESHOLD),
        decode_kwargs.get("max_det", DEFAULT_MAP_MAX_DET) * len(rows),
        decode_kwargs.get("objectness", DEFAULT_MAP_OBJECTNESS),
    )
    settled["objectness"] = "yes" if gated else "no"
    return settled


def describe_box_decode(output: np.ndarray, **decode_kwargs: Any) -> str | None:
    """How decode_detections reads this head's boxes, for the report."""
    rows = _head_rows(output)
    if not _is_raw_head(rows):
        return None
    plan = resolve_box_format(
        rows[:, :4],
        decode_kwargs.get("box_format", DEFAULT_MAP_BOX_FORMAT),
        decode_kwargs.get("input_size"),
        decode_kwargs.get("strides"),
    )
    if plan["format"] == "pixels":
        text = "pixels (centre, size)"
    elif plan["format"] == NORMALIZED:
        text = "normalized (centre, size in [0, 1] of the input)"
    else:
        text = (
            "grid offsets and log sizes, decoded over strides "
            f"{','.join(map(str, plan['strides']))} on a "
            f"{_size_text(plan['input_size'])} input"
        )
    gate = decode_kwargs.get("objectness")
    if gate in ("yes", "no"):
        text += "; scores " + ("gated by objectness" if gate == "yes" else "ungated")
    return text


def _detections_for_outputs(
    outputs: list[dict[str, np.ndarray]], name: str, **decode_kwargs: Any
) -> list[Detections]:
    return [decode_detections(sample[name], **decode_kwargs) for sample in outputs]


# =============================================================================
# Detection metrics
# =============================================================================


def _average_precision(tp: np.ndarray, n_gt: int) -> float:
    """101-point interpolated AP from a score-sorted true-positive mask."""
    if n_gt == 0:
        return float("nan")
    if tp.size == 0:
        return 0.0
    cum_tp = np.cumsum(tp)
    cum_fp = np.cumsum(1.0 - tp)
    recall = cum_tp / n_gt
    precision = cum_tp / np.maximum(cum_tp + cum_fp, 1e-12)
    precision = np.maximum.accumulate(precision[::-1])[::-1]
    points = np.linspace(0.0, 1.0, 101)
    interpolated = np.interp(
        points, recall, precision, left=float(precision[0]), right=0.0
    )
    return float(np.mean(interpolated))


def _match_class(
    reference_dets: list[Detections],
    actual_dets: list[Detections],
    cls: int,
    iou_threshold: float,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Greedily match one class's predictions to references by descending score.

    Returns (scores, true_positive_mask, num_reference_boxes) concatenated over
    all samples and sorted by descending score.
    """
    n_gt = 0
    scores_all: list[np.ndarray] = []
    tp_all: list[np.ndarray] = []
    for (gb, _gs, gc), (pb, ps, pc) in zip(reference_dets, actual_dets):
        gt_idx = np.flatnonzero(np.asarray(gc) == cls)
        n_gt += len(gt_idx)
        pred_idx = np.flatnonzero(np.asarray(pc) == cls)
        if pred_idx.size == 0:
            continue
        order = pred_idx[np.argsort(-ps[pred_idx])]
        tp = np.zeros(len(order), dtype=np.float64)
        if gt_idx.size:
            ious = _iou_matrix(pb[order], gb[gt_idx])
            matched = np.zeros(len(gt_idx), dtype=bool)
            for k in range(len(order)):
                candidates = np.where(matched, -1.0, ious[k])
                best = int(np.argmax(candidates))
                if candidates[best] >= iou_threshold:
                    matched[best] = True
                    tp[k] = 1.0
        scores_all.append(ps[order])
        tp_all.append(tp)
    if not scores_all:
        return np.zeros(0), np.zeros(0), n_gt
    scores_cat = np.concatenate(scores_all)
    order = np.argsort(-scores_cat)
    return scores_cat[order], np.concatenate(tp_all)[order], n_gt


def _all_classes(*det_lists: list[Detections]) -> list[int]:
    classes: set[int] = set()
    for dets in det_lists:
        for _, _, cls in dets:
            classes.update(int(c) for c in np.asarray(cls).ravel())
    return sorted(classes)


def compute_map(
    reference_dets: list[Detections],
    actual_dets: list[Detections],
    iou_thresholds: tuple[float, ...] = COCO_IOU_THRESHOLDS,
) -> dict[str, Any]:
    """mAP of `actual_dets` scored with `reference_dets` as ground truth.

    Using the FP32 model's own detections as ground truth keeps this usable
    without a labelled dataset: it measures how much of the FP32 detection
    behaviour the quantized model reproduces.
    """
    classes = _all_classes(reference_dets, actual_dets)
    per_iou: dict[float, float] = {}
    for thr in iou_thresholds:
        aps: list[float] = []
        for cls in classes:
            _scores, tp, n_gt = _match_class(reference_dets, actual_dets, cls, thr)
            if n_gt == 0:
                continue
            aps.append(_average_precision(tp, n_gt))
        per_iou[float(thr)] = float(np.mean(aps)) if aps else float("nan")

    finite = [v for v in per_iou.values() if not np.isnan(v)]
    return {
        "map": float(np.mean(finite)) if finite else float("nan"),
        "map50": per_iou.get(0.5, float("nan")),
        "per_iou": per_iou,
    }


def compute_detection_f1(
    reference_dets: list[Detections],
    actual_dets: list[Detections],
    iou_threshold: float = DEFAULT_F1_IOU,
) -> dict[str, float]:
    """Precision / recall / F1 of `actual_dets` against `reference_dets`.

    Unlike mAP this ignores score ranking: a detection either matches a
    reference box of the same class at `iou_threshold` or it does not.
    """
    tp_total = 0.0
    n_pred = 0
    n_gt_total = 0
    for cls in _all_classes(reference_dets, actual_dets):
        _scores, tp, n_gt = _match_class(
            reference_dets, actual_dets, cls, iou_threshold
        )
        tp_total += float(np.sum(tp))
        n_pred += int(tp.size)
        n_gt_total += n_gt

    precision = tp_total / n_pred if n_pred else 0.0
    recall = tp_total / n_gt_total if n_gt_total else 0.0
    denominator = precision + recall
    f1 = 2.0 * precision * recall / denominator if denominator else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "true_positives": tp_total,
        "predictions": n_pred,
        "references": n_gt_total,
    }


# =============================================================================
# Metric dispatch
# =============================================================================


def has_detection_head(outputs: dict[str, np.ndarray]) -> bool:
    """Whether any output is shaped like a detection head."""
    try:
        select_detection_output(outputs)
    except ValueError:
        return False
    return True


def has_class_axis(outputs: dict[str, np.ndarray]) -> bool:
    """Whether any output is shaped like per-class scores."""
    return any(looks_like_classification(arr) for arr in outputs.values())


def map_unavailable(
    outputs: dict[str, np.ndarray], num_samples: int | None = None
) -> tuple[str, str] | None:
    """Why mAP cannot gate this run, as ``(kind, reason)``, or None if it can.

    Two things can rule it out before anything is scored: the model is not a
    detector, so there are no detections to compare, or the evaluation set is
    too small for the precision/recall curve behind an AP to carry information.
    """
    if not has_detection_head(outputs):
        return (
            "no_detection_head",
            "the reference model exposes no detection head (no output shaped "
            "(1, 4 + num_classes, num_anchors), its transpose, or a decoded "
            "(1, N, 6)), so there are no detections to score",
        )
    if num_samples is not None and num_samples < MAP_MIN_SAMPLES:
        return (
            "too_few_samples",
            f"the evaluation set holds {num_samples} sample(s) and mAP needs at "
            f"least {MAP_MIN_SAMPLES}: an AP is the area under a precision/"
            "recall curve over every detection in the set, and over a handful "
            "of images a single borderline box moves it more than quantization "
            "does",
        )
    return None


def fallback_accuracy_metric(outputs: dict[str, np.ndarray], kind: str) -> str:
    """The metric to gate on when mAP is unavailable for `kind`.

    A detection model keeps a detection metric: `f1` matches decoded boxes at a
    single IoU, which needs far fewer samples than an AP sweep. Element-wise
    metrics are never chosen here — they are refused on a detection head for
    the reason in :func:`resolve_accuracy_metric`.

    A classifier gets `topk`: top-1 and top-5 agreement together. Top-1
    agreement is the same number classification `f1` gives, so `f1` would add
    nothing, while top-5 catches a model that keeps the winner but scrambles
    the runners-up.
    """
    if kind == "too_few_samples":
        return "f1"
    return TOPK_COMBINED if has_class_axis(outputs) else "pass_rate"


def explain_map_fallback(
    kind: str, reason: str, fallback: str, num_samples: int | None = None
) -> str:
    """Say why mAP was not used, what replaced it, and whether that is a loss.

    mAP is only the better criterion where it applies at all, so a
    classification or regression model is told that it is a detection metric,
    not that it is missing out on one.
    """
    head = f"mAP is the default acceptance criterion, but {reason}."
    if kind == "no_detection_head":
        note = ""
        if fallback == TOPK_COMBINED:
            note = (
                "\n'topk' scores top-1 and top-5 agreement with the FP32 model, "
                "and both must pass. It is agreement, not top-K accuracy: a "
                "budget on top-K accuracy is checked in the user's own eval "
                "pipeline. Pass --accuracy-metric top1 or top5 to gate on only "
                "one of them."
            )
        return (
            f"{head}\nGating on '{fallback}' instead, which is what this "
            "model's outputs support. mAP scores decoded boxes, so it does "
            f"not apply here; nothing is lost by not using it.{note}"
        )
    samples = num_samples if num_samples is not None else 0
    return (
        f"{head}\nGating on '{fallback}' instead: it matches decoded boxes at "
        "a single IoU and stays meaningful on a small set, but it ignores "
        "score ranking, which is most of what quantization damages in a "
        "detector.\nmAP is the more suitable criterion for this model and the "
        f"one to report. Re-run with at least {MAP_MIN_SAMPLES} representative "
        f"samples (--calibration-data, {samples} given) to gate on it. Element-"
        "wise metrics (psnr, pass_rate) are not an option on a detection head: "
        "almost every element of it is background, so a model that has stopped "
        "detecting still scores well on them."
    )


def resolve_accuracy_metric(
    outputs: dict[str, np.ndarray], metric: str, num_samples: int | None = None
) -> str:
    """Resolve a metric choice against the reference model's outputs.

    `auto` is resolved from the output shapes and the size of the evaluation
    set: a detection head that can carry an AP sweep gets `map`, a class axis
    gets `topk`, and anything whose values are consumed directly falls back to
    the element-wise `pass_rate`. Any other choice is binding and is only
    checked for being scoreable at all.
    """
    if metric not in ACCURACY_METRIC_CHOICES:
        raise ValueError(
            f"Unknown accuracy metric: {metric}. "
            f"Choose from: {list(ACCURACY_METRIC_CHOICES)}"
        )
    detection_head = has_detection_head(outputs)
    if metric == AUTO:
        unavailable = map_unavailable(outputs, num_samples)
        if unavailable is None:
            return "map"
        return fallback_accuracy_metric(outputs, unavailable[0])
    if detection_head and metric in ("pass_rate", "psnr"):
        raise MetricNotScorable(
            f"--accuracy-metric {metric} is element-wise and cannot gate a "
            "detection head: almost every element of the head is background, so "
            "the score moves independently of the detections that matter. A "
            "model that has stopped detecting entirely still scores well on it. "
            "Use 'map' (acceptance) or 'f1' (diagnosis)."
        )
    if metric in CLASS_AGREEMENT_METRICS and not has_class_axis(outputs):
        raise MetricNotScorable(
            f"--accuracy-metric {metric} scores a classification head, but no "
            "output is shaped like class scores ([N, num_classes])."
        )
    if metric == "map" and not detection_head:
        # No head means map_unavailable always reports "no_detection_head".
        kind, reason = map_unavailable(outputs) or ("no_detection_head", "")
        raise MetricNotScorable(
            f"--accuracy-metric map was requested but {reason}. Use "
            f"'{fallback_accuracy_metric(outputs, kind)}' for this model, or "
            "drop the flag to let the default pick it."
        )
    return metric


def plan_accuracy_metric(
    outputs: dict[str, np.ndarray],
    metric: str | None = None,
    num_samples: int | None = None,
) -> dict[str, Any]:
    """Decide which metric gates this run and record how that was decided.

    `metric` None asks for the default criterion, mAP, and degrades to a
    computable metric when mAP cannot be scored — reporting the degradation
    rather than performing it quietly. A named metric, `auto` included, is
    binding: it is resolved by :func:`resolve_accuracy_metric` and a choice
    that cannot be scored raises instead of being replaced.

    Returns ``{"metric", "requested", "fallback"}``, where ``fallback`` is None
    unless the default mAP had to give way, in which case it carries ``kind``,
    ``reason`` and a user-facing ``message``.
    """
    if metric is not None:
        return {
            "metric": resolve_accuracy_metric(outputs, metric, num_samples),
            "requested": metric,
            "fallback": None,
        }

    unavailable = map_unavailable(outputs, num_samples)
    if unavailable is None:
        return {
            "metric": DEFAULT_ACCURACY_METRIC,
            "requested": DEFAULT_ACCURACY_METRIC,
            "fallback": None,
        }

    kind, reason = unavailable
    chosen = fallback_accuracy_metric(outputs, kind)
    return {
        "metric": chosen,
        "requested": DEFAULT_ACCURACY_METRIC,
        "fallback": {
            "from": DEFAULT_ACCURACY_METRIC,
            "kind": kind,
            "reason": reason,
            "message": explain_map_fallback(kind, reason, chosen, num_samples),
        },
    }


def default_accuracy_threshold(metric: str) -> float:
    """Acceptance threshold used when no explicit threshold is given."""
    thresholds = {
        "pass_rate": DEFAULT_PASS_RATE,
        "psnr": DEFAULT_PSNR_DB,
        "map": DEFAULT_MAP_RETENTION,
        "f1": DEFAULT_F1,
        **{name: DEFAULT_TOPK_AGREEMENT for name in CLASS_AGREEMENT_METRICS},
    }
    if metric not in thresholds:
        raise ValueError(
            f"Unknown accuracy metric: {metric}. Choose from: {list(ACCURACY_METRICS)}"
        )
    return thresholds[metric]


# Every metric here scores the quantized model against the FP32 model's own
# outputs, so FP32 trivially reads the value below. An accuracy budget is a
# permitted drop from it. `psnr` is unbounded above and so has no entry: a drop
# budget on it is not expressible and has to be stated as an absolute floor.
METRIC_PERFECT_SCORE = {
    "pass_rate": 100.0,
    "map": 1.0,
    "f1": 1.0,
    **{name: 1.0 for name in CLASS_AGREEMENT_METRICS},
}


def meets_threshold(
    value: float, threshold: float, rtol: float = 1e-9, atol: float = 0.0
) -> bool:
    """Whether `value` clears `threshold`, treating the boundary as inclusive
    and with considering tolerances.
    """
    if np.isnan(value):
        return False
    return bool(
        value >= threshold or np.isclose(value, threshold, rtol=rtol, atol=atol)
    )


def resolve_accuracy_budget(
    metric: str,
    threshold: float | None = None,
    max_accuracy_drop: float | None = None,
) -> tuple[float, dict[str, Any]]:
    """Turn an acceptance budget into a threshold, and record where it came from.

    A budget is either an absolute floor (`threshold`) or a permitted drop from
    an exact match with the FP32 reference (`max_accuracy_drop`). The returned
    record carries ``source`` so a report can state whether the verdict rests on
    a decision the user actually made or on a built-in default standing in for
    one.

    The drop is always taken from :data:`METRIC_PERFECT_SCORE`, because that is
    the scale every metric in this module is on: each one compares the quantized
    model to the FP32 model's own outputs. A budget expressed on the scale of a
    task metric measured by an external eval pipeline does not belong here --
    apply it there, against both models.
    """
    if threshold is not None and max_accuracy_drop is not None:
        raise MetricNotScorable(
            "Pass either an absolute accuracy threshold or a maximum accuracy "
            "drop, not both: they are two ways of stating the same budget."
        )

    if max_accuracy_drop is not None:
        if max_accuracy_drop < 0:
            raise MetricNotScorable(
                f"Maximum accuracy drop must not be negative, got {max_accuracy_drop}"
            )
        if metric not in METRIC_PERFECT_SCORE:
            raise MetricNotScorable(
                f"A drop budget cannot be expressed on '{metric}': the metric is "
                "unbounded above, so there is no exact-match score to drop from. "
                "State an absolute threshold instead."
            )
        baseline = METRIC_PERFECT_SCORE[metric]
        return baseline - max_accuracy_drop, {
            "source": "user",
            "kind": "max_drop",
            "baseline": baseline,
            "max_drop": max_accuracy_drop,
        }

    if threshold is not None:
        return threshold, {"source": "user", "kind": "absolute"}

    return default_accuracy_threshold(metric), {
        "source": "default",
        "kind": "absolute",
    }


def resolve_f1_mode(outputs: dict[str, np.ndarray], f1_mode: str) -> str:
    """Resolve an 'auto' --f1-mode into 'detection' or 'classification'."""
    if f1_mode not in F1_MODES:
        raise ValueError(f"Unknown f1 mode: {f1_mode}. Choose from: {list(F1_MODES)}")
    if f1_mode != "auto":
        return f1_mode
    if has_detection_head(outputs):
        return "detection"
    if has_class_axis(outputs):
        return "classification"
    raise MetricNotScorable(
        "Could not infer an f1 mode: no detection head and no output shaped "
        "like class scores. Pass --f1-mode classification or detection."
    )


def _select_classification_output(outputs: dict[str, np.ndarray]) -> str:
    """Pick the widest class-score-shaped output."""
    candidates = {
        name: np.shape(arr)[-1]
        for name, arr in outputs.items()
        if looks_like_classification(arr)
    }
    if not candidates:
        raise MetricNotScorable(
            "No classification output found; the 'f1' metric in classification "
            "mode needs an output whose last axis is a class axis"
        )
    return max(candidates, key=lambda name: candidates[name])


def _evaluate_elementwise(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    metric: str,
    atol: float,
    rtol: float,
) -> tuple[float, dict[str, Any]]:
    per_output: dict[str, float] = {}
    for name in reference_outputs[0]:
        samples = [
            (
                compute_pass_rate(ref[name], act[name], atol, rtol)
                if metric == "pass_rate"
                else compute_psnr(ref[name], act[name])
            )
            for ref, act in zip(reference_outputs, actual_outputs)
            if name in act
        ]
        if samples:
            per_output[name] = float(np.mean(samples))
    if not per_output:
        raise MetricNotScorable("No output tensors in common between the two models")
    # The worst output decides, so one bad head cannot be averaged away.
    return min(per_output.values()), {"per_output": per_output}


def _evaluate_map(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    decode_kwargs: dict[str, Any],
    map_iou_thresholds: tuple[float, ...],
) -> tuple[float, dict[str, Any]]:
    name = select_detection_output(reference_outputs[0])
    decode_kwargs = settle_head_reading(reference_outputs, name, decode_kwargs)
    ref_dets = _detections_for_outputs(reference_outputs, name, **decode_kwargs)
    act_dets = _detections_for_outputs(actual_outputs, name, **decode_kwargs)
    _require_reference_detections(ref_dets, name, decode_kwargs["score_threshold"])
    ref_map = compute_map(ref_dets, ref_dets, map_iou_thresholds)
    act_map = compute_map(ref_dets, act_dets, map_iou_thresholds)
    reference_value = ref_map["map"]
    value = float(act_map["map"] / reference_value) if reference_value else float("nan")
    return value, {
        "output": name,
        "box_decode": describe_box_decode(reference_outputs[0][name], **decode_kwargs),
        "reference_detections": [int(len(d[1])) for d in ref_dets],
        "actual_detections": [int(len(d[1])) for d in act_dets],
        "collapsed": detection_collapse(ref_dets, act_dets),
        "map": act_map["map"],
        "map50": act_map["map50"],
        "per_iou": act_map["per_iou"],
    }


def _evaluate_f1(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    f1_mode: str,
    f1_iou: float,
    decode_kwargs: dict[str, Any],
) -> tuple[float, dict[str, Any]]:
    mode = resolve_f1_mode(reference_outputs[0], f1_mode)
    if mode == "detection":
        name = select_detection_output(reference_outputs[0])
        decode_kwargs = settle_head_reading(reference_outputs, name, decode_kwargs)
        ref_dets = _detections_for_outputs(reference_outputs, name, **decode_kwargs)
        act_dets = _detections_for_outputs(actual_outputs, name, **decode_kwargs)
        _require_reference_detections(ref_dets, name, decode_kwargs["score_threshold"])
        scores = compute_detection_f1(ref_dets, act_dets, f1_iou)
        return scores["f1"], {
            "output": name,
            "box_decode": describe_box_decode(
                reference_outputs[0][name], **decode_kwargs
            ),
            "mode": mode,
            "iou": f1_iou,
            "collapsed": detection_collapse(ref_dets, act_dets),
            **scores,
        }

    name = _select_classification_output(reference_outputs[0])
    per_sample = [
        compute_classification_f1(ref[name], act[name])
        for ref, act in zip(reference_outputs, actual_outputs)
        if name in act
    ]
    if not per_sample:
        raise MetricNotScorable("No output tensors in common between the two models")
    return float(np.mean(per_sample)), {
        "output": name,
        "mode": mode,
        "per_sample": per_sample,
    }


def _stack_class_scores(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
) -> tuple[str, np.ndarray, np.ndarray]:
    """The class-score output's rows over every sample, as (name, ref, act)."""
    name = _select_classification_output(reference_outputs[0])
    pairs = [
        (ref[name], act[name])
        for ref, act in zip(reference_outputs, actual_outputs)
        if name in act
    ]
    if not pairs:
        raise MetricNotScorable("No output tensors in common between the two models")
    num_classes = np.shape(pairs[0][0])[-1]
    ref = np.concatenate([np.reshape(r, (-1, num_classes)) for r, _ in pairs])
    act = np.concatenate([np.reshape(a, (-1, num_classes)) for _, a in pairs])
    return name, ref, act


def _evaluate_topk(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    k: int,
) -> tuple[float, dict[str, Any]]:
    name, ref, act = _stack_class_scores(reference_outputs, actual_outputs)
    return compute_topk_agreement(ref, act, k), {
        "output": name,
        "k": k,
        "num_samples": int(ref.shape[0]),
        "num_classes": int(ref.shape[-1]),
    }


def _evaluate_topk_combined(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    threshold: float,
) -> tuple[float, dict[str, Any]]:
    """Every metric in TOPK_METRICS against the same floor; all must pass.

    The returned value is the lowest of them -- the one closest to the floor --
    so `value >= threshold` is exactly "every one passed". A K larger than the
    class count is skipped and recorded rather than failed.
    """
    name, ref, act = _stack_class_scores(reference_outputs, actual_outputs)
    num_classes = int(ref.shape[-1])
    per_metric: dict[str, dict[str, Any]] = {}
    skipped: dict[str, str] = {}
    for metric, k in TOPK_METRICS.items():
        if k > num_classes:
            skipped[metric] = f"the output has {num_classes} classes, fewer than {k}"
            continue
        value = compute_topk_agreement(ref, act, k)
        per_metric[metric] = {
            "k": k,
            "value": value,
            "passed": meets_threshold(value, threshold),
        }
    return min(m["value"] for m in per_metric.values()), {
        "output": name,
        "num_samples": int(ref.shape[0]),
        "num_classes": num_classes,
        "per_metric": per_metric,
        "skipped": skipped,
    }


def _require_reference_detections(
    reference_dets: list[Detections], name: str, score_threshold: float
) -> None:
    if not any(len(d[1]) for d in reference_dets):
        raise MetricNotScorable(
            f"The reference model produced no detections on '{name}' above "
            f"score threshold {score_threshold}; detection metrics cannot be "
            "scored. Detection models must be evaluated on real images, not on "
            "random tensors. No other metric stands in here: psnr and "
            "pass_rate are element-wise and a detector that detects nothing "
            "still scores well on them, so a number produced from this input "
            "set would not mean anything. Pass real samples with "
            "--calibration-data, or lower --map-score-threshold if the "
            "reference genuinely scores low."
        )


def detection_collapse(
    reference_dets: list[Detections], actual_dets: list[Detections]
) -> dict[str, Any] | None:
    """Report a quantized model that has stopped detecting, if it has.

    Scored separately from the metric and from its threshold: whatever mAP a
    model with (almost) no detections happens to land on, it is not a model
    that can be accepted. The usual cause is a bounded activation — the class
    or objectness branch — sharing one coarse scale with a wide-range branch,
    which rounds every score to zero.
    """
    reference_total = sum(int(len(d[1])) for d in reference_dets)
    actual_total = sum(int(len(d[1])) for d in actual_dets)
    if reference_total and actual_total < DETECTION_COLLAPSE_FRACTION * reference_total:
        return {
            "reference_total": reference_total,
            "actual_total": actual_total,
            "fraction": actual_total / reference_total,
        }
    return None


def evaluate_accuracy(
    reference_outputs: list[dict[str, np.ndarray]],
    actual_outputs: list[dict[str, np.ndarray]],
    metric: str | None = None,
    threshold: float | None = None,
    max_accuracy_drop: float | None = None,
    atol: float = DEFAULT_ATOL,
    rtol: float = DEFAULT_RTOL,
    map_score_threshold: float = DEFAULT_MAP_SCORE_THRESHOLD,
    map_nms_iou: float = DEFAULT_MAP_NMS_IOU,
    map_max_det: int = DEFAULT_MAP_MAX_DET,
    map_iou_thresholds: tuple[float, ...] = COCO_IOU_THRESHOLDS,
    map_objectness: str = DEFAULT_MAP_OBJECTNESS,
    f1_mode: str = DEFAULT_F1_MODE,
    f1_iou: float = DEFAULT_F1_IOU,
    map_box_format: str = DEFAULT_MAP_BOX_FORMAT,
    map_input_size: tuple[int, int] | None = None,
    map_strides: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Score `actual_outputs` against `reference_outputs` with one metric.

    Both arguments are per-sample {output_name: tensor} dicts. `metric` None
    asks for the default criterion, mAP, which degrades to a computable metric
    when mAP cannot be scored on this model and sample set; a named metric
    (including "auto") is binding. Returns {"metric", "requested_metric",
    "fallback", "value", "threshold", "passed", "details"}; for "map" the value
    is the fraction of the reference mAP@0.5:0.95 that was retained.
    """
    if not reference_outputs or not actual_outputs:
        raise MetricNotScorable("evaluate_accuracy needs at least one evaluated sample")

    plan = plan_accuracy_metric(
        reference_outputs[0], metric, num_samples=len(reference_outputs)
    )
    metric = plan["metric"]
    threshold, budget = resolve_accuracy_budget(metric, threshold, max_accuracy_drop)

    decode_kwargs = {
        "score_threshold": map_score_threshold,
        "nms_iou": map_nms_iou,
        "max_det": map_max_det,
        "objectness": map_objectness,
        "box_format": map_box_format,
        "input_size": map_input_size,
        "strides": map_strides,
    }

    if metric == "map":
        value, details = _evaluate_map(
            reference_outputs, actual_outputs, decode_kwargs, map_iou_thresholds
        )
    elif metric == "f1":
        value, details = _evaluate_f1(
            reference_outputs, actual_outputs, f1_mode, f1_iou, decode_kwargs
        )
    elif metric == TOPK_COMBINED:
        value, details = _evaluate_topk_combined(
            reference_outputs, actual_outputs, threshold
        )
    elif metric in TOPK_METRICS:
        value, details = _evaluate_topk(
            reference_outputs, actual_outputs, TOPK_METRICS[metric]
        )
    else:
        value, details = _evaluate_elementwise(
            reference_outputs, actual_outputs, metric, atol, rtol
        )

    return {
        "metric": metric,
        "requested_metric": plan["requested"],
        "fallback": plan["fallback"],
        "value": value,
        "threshold": threshold,
        "budget": budget,
        "passed": bool(
            meets_threshold(value, threshold) and not details.get("collapsed")
        ),
        "details": details,
    }


# =============================================================================
# Model execution and reporting
# =============================================================================


def cpu_session(model_path: str) -> Any:
    """Open a CPUExecutionProvider session for a model.

    A model importing the com.amd.quark domain (BFP, MX and extended Q/DQ
    ops) runs with Quark's CPU custom-op library registered.
    """
    import onnx
    import onnxruntime as ort

    options = ort.SessionOptions()
    opsets = onnx.load(model_path, load_external_data=False).opset_import
    if any(opset.domain == "com.amd.quark" for opset in opsets):
        from quark.onnx.operators.custom_ops import get_library_path

        options.register_custom_ops_library(get_library_path("CPU"))
    return ort.InferenceSession(model_path, options, providers=["CPUExecutionProvider"])


def run_session(session: Any, feeds: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Run a session and return {output_name: tensor}.

    Outputs are copied: ORT hands back views into the session's memory arena, so
    a kept view would pin the whole arena (80-100 MB for YOLOv8m at 640x640).
    """
    names = [o.name for o in session.get_outputs()]
    return {n: np.array(v) for n, v in zip(names, session.run(None, feeds))}


def run_cpu(model_path: str, feeds: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Run a model once on CPUExecutionProvider and return {output_name: tensor}.

    The session comes from ``cpu_session``, which registers Quark's CPU
    custom-op library for models importing the ``com.amd.quark`` domain (BFP/MX
    and extended Q/DQ ops). A plain ORT session cannot load those models.
    """
    return run_session(cpu_session(model_path), feeds)


def run_cpu_samples(
    model_path: str, samples: list[dict[str, np.ndarray]]
) -> list[dict[str, np.ndarray]]:
    """Run a model over every sample with one session, so the ORT arena is allocated
    once rather than per sample."""
    session = cpu_session(model_path)
    return [run_session(session, s) for s in samples]


def image_size_from_feeds(feeds: dict[str, np.ndarray]) -> tuple[int, int] | None:
    """(height, width) of the one image-shaped input, NCHW or NHWC, else None."""
    images = [np.shape(a) for a in feeds.values() if np.ndim(a) == 4]
    if len(images) != 1:
        return None
    shape = images[0]
    if shape[1] in (1, 3, 4):
        return int(shape[2]), int(shape[3])
    if shape[3] in (1, 3, 4):
        return int(shape[1]), int(shape[2])
    return None


def run_accuracy_check(
    reference_path: str,
    quantized_path: str,
    samples: list[dict[str, np.ndarray]],
    metric: str | None = None,
    threshold: float | None = None,
    **metric_kwargs: Any,
) -> dict[str, Any]:
    """Run both models on CPU over `samples` and score them with `metric`.

    The image size a raw detection head is decoded over is read from the
    samples unless `map_input_size` is given.
    """
    if metric_kwargs.get("map_input_size") is None and samples:
        metric_kwargs["map_input_size"] = image_size_from_feeds(samples[0])
    reference_outputs = run_cpu_samples(reference_path, samples)
    actual_outputs = run_cpu_samples(quantized_path, samples)
    return evaluate_accuracy(
        reference_outputs, actual_outputs, metric, threshold, **metric_kwargs
    )


# Short suffix printed after every number on a metric's scale.
METRIC_UNITS = {
    "pass_rate": "%",
    "psnr": " dB",
    "map": " (share of FP32 mAP)",
    "f1": " (F1)",
    **{name: " (share of samples)" for name in CLASS_AGREEMENT_METRICS},
}

# What a metric measures, printed once per report.
METRIC_DESCRIPTIONS = {
    "pass_rate": "share of output elements within atol/rtol of the FP32 outputs",
    "psnr": "peak signal-to-noise ratio of the outputs against the FP32 outputs",
    "map": "mAP@0.5:0.95 retained, scored against the FP32 model's own detections",
    "f1": "F1 against the FP32 model's own predictions",
    "top1": "samples whose FP32 top-1 class is the quantized top-1 class "
    "(agreement with FP32, not top-1 accuracy)",
    "top5": "samples whose FP32 top-1 class is in the quantized top 5 "
    "(agreement with FP32, not top-5 accuracy)",
    "topk": "top-1 and top-5 agreement with FP32, each against the threshold; "
    "both must pass (agreement, not top-K accuracy)",
}


def print_accuracy_report(result: dict[str, Any]) -> None:
    """Print the single-metric verdict produced by evaluate_accuracy."""
    unit = METRIC_UNITS[result["metric"]]
    status = "PASS" if result["passed"] else "FAIL"
    print(f"\n{'=' * 70}")
    fallback = result.get("fallback")
    if fallback:
        headline = (
            "mAP does not apply to this model"
            if fallback["kind"] == "no_detection_head"
            else "mAP was not used for this run"
        )
        print(f"METRIC: {headline}")
        for line in fallback["message"].splitlines():
            print(f"  {line}")
        print(f"{'-' * 70}")
    print(f"ACCURACY ({result['metric']}): [{status}]")
    print(f"  measures:  {METRIC_DESCRIPTIONS[result['metric']]}")
    print(f"  value:     {result['value']:.4f}{unit}")
    print(f"  threshold: {result['threshold']:.4f}{unit}")
    budget = result.get("budget", {})
    if budget.get("kind") == "max_drop":
        print(
            f"  budget:    user-approved, at most {budget['max_drop']:.4f}{unit} "
            f"below an exact match with the FP32 reference "
            f"(exact match = {budget['baseline']:.4f})"
        )
    elif budget.get("source") == "user":
        print("  budget:    user-approved absolute floor")
    else:
        print("  budget:    BUILT-IN DEFAULT, not approved by the user")
    details = result.get("details", {})
    if "k" in details:
        print(
            f"    top-{details['k']} on output '{details['output']}', "
            f"{details['num_samples']} samples"
        )
    if "per_metric" in details:
        print(
            f"    output '{details['output']}', {details['num_samples']} samples, "
            f"{details['num_classes']} classes"
        )
        for name, scored in details["per_metric"].items():
            verdict = "PASS" if scored["passed"] else "FAIL"
            print(f"    {name}: {scored['value']:.4f}{unit} [{verdict}]")
        for name, why in details.get("skipped", {}).items():
            print(f"    {name}: not scored, {why}")
    if "per_output" in details:
        for name, value in details["per_output"].items():
            print(f"    {name}: {value:.4f}{unit}")
    if "map" in details:
        print(f"    mAP@0.5:0.95: {details['map']:.4f}")
        print(f"    mAP@0.5:      {details['map50']:.4f}")
    if "precision" in details:
        print(f"    precision: {details['precision']:.4f}")
        print(f"    recall:    {details['recall']:.4f}")
    if "mode" in details:
        print(f"    mode: {details['mode']} (output '{details['output']}')")
    if details.get("box_decode"):
        print(f"    boxes: {details['box_decode']}")
    if "reference_detections" in details:
        print(f"    detections (reference): {details['reference_detections']}")
        print(f"    detections (quantized): {details['actual_detections']}")
    collapsed = details.get("collapsed")
    if collapsed:
        print(
            f"\n  DETECTION COLLAPSE: {collapsed['actual_total']} detections vs "
            f"{collapsed['reference_total']} in the reference "
            f"({collapsed['fraction']:.1%})."
        )
        print(
            "  The model has stopped detecting, so this is a FAIL whatever the "
            "metric reads. Check the quantization scale of the bounded "
            "activation feeding the head (Sigmoid/Softmax): sharing one scale "
            "with a wide-range branch of a Concat rounds every score to zero. "
            "Keep the decode tail out of INT8 and requantize."
        )
    if result.get("budget", {}).get("source") != "user" and result["passed"]:
        print(
            "\n  NOTE: this verdict rests on a built-in default threshold. It "
            "says the model matches its FP32 reference closely, NOT that the "
            "remaining loss is acceptable for the task. Agree a budget with "
            "the user and re-check before calling the quantization successful."
        )
    print(f"{'=' * 70}\n")
