<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Prepare a raw UINT8 NHWC image input

Use this optional preparation on VE2 with Quark 0.14 `MX6`, with or without
an FP32 tail. It replaces the inference input contract: the caller supplies
raw `uint8` NHWC pixels instead of FP32 pixels. Keep the original
model and reader, and propose the change before writing copies.

## Read the user's data reader

Start from the data reader the user supplied for calibration: their
`CalibrationDataReader` class or preprocessing script. Open its source, take
the tensor the reader hands to Quark (the value `get_next()` or its
equivalent returns), and trace it back to the decoded image, reading every
transform on the way and the settings it actually uses (configuration files,
defaults, arguments). The computation may sit in the reader itself, in a
helper such as `_preprocess_images()`, in a transform pipeline, or in a
configuration file. If the reader loads precomputed tensors, read the script
that produced them; that script is the preprocessing.

If the code is found and does not change pixel values after decoding and
resizing, the reader is the identity; use the adapter described below. If no
code can be found, stop and ask the user for the reader or the script that
produced the tensors. The values alone cannot give the order of operations,
the interpolation, the letterbox fill or the channel order, and the reader
copy needs all of them.

Write down, in execution order, what happens between the decoded image bytes
and the model input, and where those bytes are available. Do not infer the
preprocessing from output values, a model name or an observed range such as
`[0,1]`; only the code identifies that computation.

## Probe the reader and model

Write a small probe in the run directory. It runs the user's reader and its
copy on the same real images to confirm what the code says, and it opens the
supplied ONNX model. Save the probe, its invocation, the sample IDs and its
output there. It must be possible to repeat the decision without a reference
UINT8 model.

Work out which operations to keep and which can move into the Conv. The
reader copy must still perform the same spatial preprocessing, preserve the
channel order expected by the weights, and return a batch of NHWC bytes.
Do not turn fractional interpolation results into bytes by truncation, or
move a subtraction across a letterbox fill without accounting for the fill.

For each channel, express the original model input in terms of the proposed
byte input `u`. A weight fold requires that expression to be `a*u + b`, with
the same coefficients at every pixel and on every sample. Read the constants
from the implementation or its active configuration. For `u/255`, use
`a=1/255, b=0`; for `(u - mean_in_bytes)/std_in_bytes`, use
`a=1/std_in_bytes, b=-mean_in_bytes/std_in_bytes`. These are different
contracts even if both readers call the operation “normalize.”

If the reader normalizes, first check the first Conv's geometry (next
section) before changing anything. Then copy and adapt the actual reader. At
the return point, compare its raw bytes
with the pixels you identified, then apply the derived coefficients and
compare to the original reader on the same images, accounting for layout.
Inspect multiple images and border/fill pixels where relevant. If the check
fails, trace the first difference and revise the rewrite; do not fit new
coefficients to hide it. If the transform is already the identity, prepare
the byte input without changing weights. If it depends on image statistics, fixed weights
cannot reproduce it across images. Explain the specific limitation and keep
the original pipeline when a verified byte-input rewrite is unavailable.

## Choose the rewrite from the reader and graph

If the original graph takes FP32 NCHW, expose a `uint8` NHWC image in
the copy. Cast to FP32 and transpose with `perm=[0,3,1,2]`. Feed that
NCHW tensor to every original image consumer. Preserve the reader's RGB
or BGR order: a layout transpose moves the channel axis without reversing
its values. If the original graph already accepts NHWC, no additional
layout conversion is needed at its input.

- If `a=1, b=0`, the adapter reproduces the original tensor exactly. Keep
  all weights and the original stem. For example, a Focus stem can still
  take four alternating spatial slices of the reconstructed NCHW tensor.
- If `a` differs from 1 or `b` differs from 0 on any channel, require the
  direct `Conv2dRgbMx6` geometry described below **before changing either
  artifact**. For example, a reader that divides by 255 followed by a stride-1
  Conv is a **no-trigger**: keep the normalized reader and FP32 input for MX6
  quantization. The FP32 arithmetic allows that fold, but the kernel requires
  stride 2, and MX6 rounds the rescaled activations and weights separately.
  Do not use the unscaled-input adapter as a fallback; it would drop the
  division by 255.
- When the geometry passes, multiply each input-channel weight by its gain
  and add the sum of `weight * offset` across channels and taps to each
  output bias. A Focus stem is supported here only for the unscaled-input
  adapter above, which leaves every weight unchanged.

Have the probe report the original image's dtype, shape and consumers. For
a weight fold, inspect the path from the image to the Conv, its constant FP32
weights and optional bias, and its actual geometry. Stop if another consumer
would lose the normalization. Leave shared initializers unchanged for other
consumers. For an adapter alone, compare the reconstructed tensor to the
original reader output with exact array equality and check that all original
consumers receive it.

With nonzero offset, folding the bias changes padded
positions because the original Conv pads with zero after normalization.
Keep the baseline if the folded model misses the accuracy budget.

## Worked example: torchvision ResNet50

For torchvision ResNet50, start from a batch-1 FP32 export at `224x224`.
Use an ImageNet reader with `Resize`, `CenterCrop`, `ToTensor`, and
`Normalize`. Copy the reader. Keep image decoding, resize and crop unchanged;
replace `ToTensor()` and `Normalize(...)` at the end of the pipeline. For
example, if `cropped` is the same RGB PIL image the original reader passed
to `ToTensor()`, the copy's `get_next()` returns:

```python
return {input_name: np.asarray(cropped, dtype=np.uint8)[None, ...]}
```

Feed this dictionary directly to the folded model at inference. Only for the
Quark CLI, save the values returned by each reader to `work/normalized/`
and `work/raw/`, keyed by input name (`np.savez(path, **sample)`). Match
sample IDs and keep labeled evaluation images separate from calibration.

For a reader that computes `(u/255 - mean) / std`, use `a=1/(255*std)` and
`b=-mean/std` from its active settings. For a `224x224` image, verify that
the first Conv is `7x7`, stride 2, pad 3, with 64 outputs at `112x112`.
When the checks pass, write the reader and model to new paths. Validate the
copied ONNX graph and run FP32 inference on paired inputs: compare the first
Conv's interior and border separately, then the graph outputs. With nonzero
`b`, report border differences rather than claiming exact equivalence.

Run the quantizer from the installed `vai-mx6-quant` directory, with `DEVICE`
set to the user's VE2 device:

```bash
python ../vai-quantization-guide/scripts/quantize_mx6_quark_contrib.py \
    --input work/resnet50_uint8.onnx --output work/resnet50_uint8_mx6.onnx \
    --device "$DEVICE" --main-quantization-type MX6 --calibration-data work/raw
```

For the FP32 tail, add `--mixed-quantization-type FP32 --mixed-selection
BEFORE_LAST_CONV` to the quantizer and use a separate output. For the
baseline, use `work/resnet50.onnx` and `work/normalized` with the same mode.
If Deep Quantization was requested, check its output too. If it cannot
process the UINT8 candidate, report the failure and distinguish the Quark-only
result from the requested Deep Quantization result.

## Verify and report

- Reopen the quantized model in the probe. Check the UINT8 input and the path
  back to the original layout. No Q/DQ may consume the raw graph input. Run
  both MX6 models on the same held-out images and compare outputs and task
  results. Report downstream quantization placement differences. FP32 agreement
  does not establish MX6 agreement.
- The direct RGB matcher checks the Conv after frontend kernel padding. It
  expects a static batch-1, three-channel image and a dense `3x3` or `7x7`
  Conv with stride 2 and dilation 1. Top and left padding must be 1 for `3x3`
  or 3 for `7x7`. The matcher requires output height and width to be exactly
  half the corresponding image dimensions. A stride-2 Conv that rounds an odd
  input height of 65 up to an output height of 33 does not match.
  Accept a `6x6`, stride-2, pad-2 ONNX stem such as YOLOv5su as a candidate:
  the frontend can add one zero row at the top of the weights and one zero
  column on the left. This gives `7x7` weights and image padding 3 before
  and 2 after on both axes. A native `5x5`, stride-2, pad-2 MX6 Conv already
  fits `Conv2dMx6`, so the padding pass leaves it `5x5` on that path.
  MX6 Q/DQ after the transpose is optional; MX6 Q/DQ on the weights and
  directly on the Conv output is required for this pattern. A different
  stem can still accept NHWC bytes.
- A Focus stem with the unscaled-input adapter can also reach `Conv2dRgbMx6`.
  The frontend folds its Slices into the next Conv as a `6x6` stride-2 Conv
  and pads that kernel to `7x7` with `HWPadding [[3,2],[3,2]]`. This works
  only if the frontend receives the four Slices, so compile and run with the
  session option in the skill's "Focus stem: keep the Slices in the VitisAI
  session" section. Then check that the frontend `input.onnx` still has the
  Slices and no SpaceToDepth, and that the stem is `Conv2dRgbMx6` with
  `kernel_height = 7`.
- For a kernel candidate on a build with the experiment, merge `enable-conv-rgb-mx6=1` into
  `fe_experiment` and confirm `Conv2dRgbMx6` in the compile log or IR, either
  alone or in the maxpool `InCoreChain`. If `group_args=mx6` selects the
  ordinary `Conv2dMx6`, inspect the stem's kernel shape and stride. Stride
  folding can turn a `7x7` stride `(2,2)` Conv into `7x4` stride `(2,1)`,
  which no longer matches the RGB kernel. In that case, keep the other
  settings and retry with `enable-mx6-stride-folding=0` in `fe_experiment`.
  Report kernel selection and full compilation separately: the stem can match
  even when a later layer fails to build.
- Check accuracy on the compiled path with the compiler numerical reference
  if available. Report CPU ONNX accuracy separately; it does not model the
  kernel's 2×2-pixel MX6 blocks. When the compiled reference is unavailable,
  mark compiled-path accuracy unverified. Board benchmarking is not required.
- Report the change in input contract, which variant was tested, and the
  artifacts. Removing host normalization and reducing image input bytes to
  one quarter are expected performance benefits; neither establishes measured
  end-to-end latency.
