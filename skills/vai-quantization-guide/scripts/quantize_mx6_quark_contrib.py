# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""MX6 embedded quantization of an ONNX model for VE2 with ``quark.contrib.embedded_quant``.

Runs the contrib pipeline in the order its documentation gives:
``preprocess_model``, ``generate_qconfig``, ``EmbeddedModelQuantizer``, then,
with ``--deep-quantization``, ``DeepQModelQuantizer``. Calibration data and
its image preprocessing are those of ``mixed_precision_quantize.py``, whose
``--evaluate-only`` scores the output model.

Needs Quark 0.14, the first release with ``quark.contrib.embedded_quant``.
Only the MX6 main types are offered, and only for a VE2 device.

Examples:
  # MX6, with the last Convs and the nodes after them kept in FP32,
  # then Deep Quantization on 64 calibration images for 2 epochs
  python quantize_mx6_quark_contrib.py -i model.onnx -o model_mx6.onnx --device ve2 \\
      --main-quantization-type MX6 --mixed-quantization-type FP32 \\
      --calibration-data calib/ --deep-quantization --nb-images 64 --nb-epochs 2

  # Which nodes the FP32 selection would take, without quantizing
  python quantize_mx6_quark_contrib.py -i model.onnx --device ve2 \\
      --main-quantization-type MX6 --mixed-quantization-type FP32 --list-selection

  # Whether Deep Quantization can run, without quantizing
  python quantize_mx6_quark_contrib.py -i model.onnx --device ve2 \\
      --main-quantization-type MX6 --calibration-data calib/ --check-deep-quantization
"""

import argparse
import contextlib
import copy
import json
import re
import sys
import tempfile
from pathlib import Path

import onnx
from mixed_precision_quantize import (
    CalibrationDataReader,
    add_calibration_arguments,
    image_preprocess_from_args,
)
from quark.contrib.embedded_quant.quantization import EmbeddedModelQuantizer
from quark.contrib.embedded_quant.utils import (
    generate_qconfig,
    preprocess_model,
    walk_last_convs,
)
from quark.contrib.embedded_quant.utils.generate_qconfig import (
    _MAIN_TYPE_CONV_PRECISIONS,
    MIXED_SELECTIONS,
)
from quark_presets import (
    check_quark_version,
    config_metadata,
    set_options,
    stamp_metadata,
)

# The contrib main types that put Convs in MX6. MX6 keeps every other node in
# FP32; MX6_VINT8 and MX6_BF16 quantize the other nodes to VINT8 or BF16.
MAIN_QUANTIZATION_TYPES = ("MX6", "MX6_VINT8", "MX6_BF16")
# NONE keeps the whole model in the main type; FP32 excludes the selected nodes.
MIXED_QUANTIZATION_TYPES = ("NONE", "FP32")
# Deep Quantization trains with pyvaisw, which re-exports the ONNX model
# through torch.onnx. Torch < 2.6 fails at that step (error P29196).
MIN_DEEP_QUANTIZATION_TORCH = (2, 6)


def is_ve2(device: str) -> bool:
    """Whether *device* names a VE2 target, the only one with MX6 support."""
    return device == "ve2" or device.startswith("ve2-")


def list_selection(model: onnx.ModelProto, args: argparse.Namespace) -> dict:
    """Name the nodes ``--mixed-selection`` moves to the mixed type, in graph order."""
    walk = walk_last_convs(
        model, *_MAIN_TYPE_CONV_PRECISIONS[args.main_quantization_type]
    )
    tail = [node.name for node in walk.tail]
    last_convs = [node.name for node in walk.last_conv_with_fused_act]
    selected = tail + last_convs if args.mixed_selection == "BEFORE_LAST_CONV" else tail
    return {
        "main_quantization_type": args.main_quantization_type,
        "mixed_quantization_type": args.mixed_quantization_type,
        "mixed_selection": args.mixed_selection,
        "last_conv_with_fused_act": last_convs,
        "tail": tail,
        "selected": selected,
    }


def _torch_version() -> tuple[int, int] | None:
    """The installed torch major and minor version, or None when torch is missing."""
    try:
        import torch
    except ModuleNotFoundError:
        return None
    match = re.match(r"(\d+)\.(\d+)", torch.__version__)
    return (int(match.group(1)), int(match.group(2))) if match else None


def _pyvaisw_embedded_quant_available() -> bool:
    try:
        import pyvaisw.embedded_quant  # noqa: F401
    except ModuleNotFoundError:
        return False
    return True


def deep_quantization_blockers(
    model: onnx.ModelProto, args: argparse.Namespace
) -> list[str]:
    """Every reason Deep Quantization cannot run on *model*, empty when it can.

    The sample count is checked later, once the calibration samples are loaded.
    """
    reasons = []
    if not args.calibration_data:
        reasons.append(
            "no --calibration-data: Deep Quantization trains on the calibration "
            "samples, and random samples would train the model on noise"
        )
    initializers = {init.name for init in model.graph.initializer}
    inputs = [i for i in model.graph.input if i.name not in initializers]
    if len(inputs) != 1:
        reasons.append(
            f"the model has {len(inputs)} inputs; Deep Quantization trains "
            "single-input models only"
        )
    if args.main_quantization_type == "MX6_VINT8":
        # MX6_VINT8 puts every Gemm it quantizes in VINT8; the FP32
        # selection can exclude some of them. Quark stores a VINT8 weight as
        # an INT8 initializer behind a lone DequantizeLinear, and pyvaisw only
        # finds a weight that is a constant, or a constant behind a full
        # Q/DQ pair, so Deep Quantization cannot read it.
        excluded = set(
            generate_qconfig(
                model,
                args.main_quantization_type,
                args.mixed_quantization_type,
                args.mixed_selection,
            ).exclude
        )
        int8_gemms = [
            node.name
            for node in model.graph.node
            if node.op_type == "Gemm" and node.name not in excluded
        ]
        if int8_gemms:
            reasons.append(
                f"MX6_VINT8 quantizes Gemm {int8_gemms[0]} to INT8, and Deep "
                "Quantization cannot train an INT8 Gemm; use MX6 or MX6_BF16, "
                "or a --mixed-selection that keeps it in FP32"
            )
    if not _pyvaisw_embedded_quant_available():
        reasons.append("pyvaisw.embedded_quant is not importable")
    torch_version = _torch_version()
    if torch_version is None:
        reasons.append("torch is not installed")
    elif torch_version < MIN_DEEP_QUANTIZATION_TORCH:
        reasons.append(
            f"torch {torch_version[0]}.{torch_version[1]} is installed; the "
            "re-export of the trained model needs torch 2.6 or later"
        )
    return reasons


def _deep_quantization_nb_images(nb_images: int | None) -> int:
    """The number of samples Deep Quantization trains on, given ``--nb-images``."""
    from quark.contrib.embedded_quant.algorithms.deep_quantization import (
        DeepQuantizationAlgoConfig,
    )

    return (
        nb_images if nb_images is not None else DeepQuantizationAlgoConfig().nb_images
    )


def check_deep_quantization_samples(available: int, nb_images: int | None) -> None:
    """Exit before calibration when Deep Quantization would lack samples."""
    needed = _deep_quantization_nb_images(nb_images)
    if available < needed:
        print(
            f"ERROR: Deep Quantization trains on {needed} samples but only "
            f"{available} calibration samples are available. Pass more with "
            "--calibration-data and --num-calibration-samples, or lower "
            "--nb-images."
        )
        sys.exit(2)


def run_deep_quantization(
    quantized_model: onnx.ModelProto,
    qconfig,
    reader: CalibrationDataReader,
    args: argparse.Namespace,
) -> onnx.ModelProto:
    """Fine-tune the Quark output with Deep Quantization and return it.

    Deep Quantization trains in pyvaisw, on IRIZ, the graph representation of
    pyvaisw (``pyvaisw.iriz.Graph``). It converts the Quark output from ONNX
    to an IRIZ graph, trains that graph, then exports it back to ONNX. The
    ``iriz_workspace`` option is the directory for the intermediate files of
    that loop, and ``loss_target_op_types`` names IRIZ operator types
    (``OpType``), not ONNX op types.
    """
    import torch
    from quark.contrib.embedded_quant.algorithms.deep_quantization import (
        DeepQModelQuantizer,
        DeepQuantizationAlgoConfig,
    )

    # oneDNN raises SIGFPE in the backward pass of strided 1x1 convolutions
    # during Deep Quantization training (torch 2.10, AMD EPYC Zen 4).
    torch.backends.mkldnn.enabled = False
    options = {
        "nb_images": args.nb_images,
        "nb_epochs": args.nb_epochs,
        "learning_rate": args.learning_rate,
        "data_splitting_ratio": args.data_splitting_ratio,
        "training_batch_size": args.training_batch_size,
        "validation_batch_size": args.validation_batch_size,
        "iriz_workspace": args.iriz_workspace,
        "loss_target_op_types": args.deep_quantization_loss_target_op_types,
        "layer_loss_factor": args.deep_quantization_layer_loss_factor,
    }
    cfg = DeepQuantizationAlgoConfig(
        **{key: value for key, value in options.items() if value is not None}
    )
    cfg.validate()
    return DeepQModelQuantizer(quant_config=qconfig).quantize_model(
        model_input=quantized_model, calibration_data_reader=reader, cfg=cfg
    )


def _calibration_reader(
    model: onnx.ModelProto, args: argparse.Namespace
) -> CalibrationDataReader:
    return CalibrationDataReader(
        model,
        args.calibration_data,
        args.num_calibration_samples,
        args.random_seed,
        args.distribution,
        image_preprocess_from_args(args),
    )


def quantize(model: onnx.ModelProto, args: argparse.Namespace) -> None:
    """Quantize the preprocessed *model* into ``args.output``."""
    from quark.onnx.utils.model_utils import save_onnx_model_with_external_data

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.tmp_dir:
        Path(args.tmp_dir).mkdir(parents=True, exist_ok=True)

    qconfig = generate_qconfig(
        model,
        args.main_quantization_type,
        args.mixed_quantization_type,
        args.mixed_selection,
    )
    set_options(qconfig, TmpDir=args.tmp_dir)
    reader = _calibration_reader(model, args)
    if args.deep_quantization:
        check_deep_quantization_samples(len(reader.samples), args.nb_images)
    quark_output = (
        output.with_name(f"{output.stem}_quark.onnx")
        if args.deep_quantization
        else output
    )
    # EmbeddedModelQuantizer declares model_input as str | Path | ModelProto,
    # but passing a ModelProto fails for MX6_VINT8 and MX6_BF16. Those modes
    # produce a non-empty specific_layer_config in the QConfig (one entry per
    # Conv). Inside Quark, _map_specific_layer_config (maps.py line 439)
    # calls onnx.load(model_input), which expects a path, not a ModelProto.
    # MX6 works because it uses only exclude and global_config, so the code
    # path that calls onnx.load is never reached.
    #
    # Save the preprocessed model to a temporary file and pass that path,
    # so every main type works.
    with tempfile.TemporaryDirectory(dir=args.tmp_dir) as workdir:
        preprocessed = Path(workdir) / "preprocessed.onnx"
        onnx.save(model, preprocessed)
        quantized = EmbeddedModelQuantizer(qconfig).quantize_model(
            model_input=str(preprocessed),
            model_output=str(quark_output),
            calibration_data_reader=reader,
        )
    print(f"Quark stage written to {quark_output}")

    if args.deep_quantization:
        tuned = run_deep_quantization(quantized, qconfig, reader, args)
        save_onnx_model_with_external_data(
            tuned, str(output), save_as_external_data=False
        )
        print(f"Deep Quantization output written to {output}")

    stages = {quark_output: False}
    if args.deep_quantization:
        stages[output] = True
    for path, deep_quantized in stages.items():
        stamp_metadata(
            str(path),
            config_metadata(
                copy.deepcopy(qconfig),
                quant_config_preset="embedded_quant",
                main_quantization_type=args.main_quantization_type,
                mixed_quantization_type=args.mixed_quantization_type,
                mixed_selection=args.mixed_selection,
                deep_quantization=str(deep_quantized),
            ),
        )


def check_deep_quantization(model: onnx.ModelProto, args: argparse.Namespace) -> dict:
    """Whether Deep Quantization can run, with every reason it cannot."""
    reasons = deep_quantization_blockers(model, args)
    if args.calibration_data:
        try:
            available = len(_calibration_reader(model, args).samples)
        except ValueError as exc:
            reasons.append(f"the calibration data cannot be loaded: {exc}")
        else:
            needed = _deep_quantization_nb_images(args.nb_images)
            if available < needed:
                reasons.append(
                    f"{available} calibration samples, Deep Quantization trains on {needed}"
                )
    return {"ready": not reasons, "reasons": reasons}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MX6 embedded quantization for VE2 with quark.contrib.embedded_quant"
    )
    parser.add_argument("--input", "-i", required=True, help="Input float model")
    parser.add_argument("--output", "-o", help="Output quantized model")
    parser.add_argument(
        "--device",
        required=True,
        help="Target device string. Must name a VE2 device (ve2 or "
        "ve2-<part>), the only one with MX6 support. Only checked: the "
        "QConfig does not depend on it.",
    )
    parser.add_argument(
        "--main-quantization-type",
        choices=MAIN_QUANTIZATION_TYPES,
        required=True,
        help="Quantization of the whole model before the mixed selection. "
        "Supported non-depthwise Convs are MX6 in all three; the other nodes "
        "stay FP32 (MX6), or take VINT8 (MX6_VINT8) or BF16 (MX6_BF16).",
    )
    parser.add_argument(
        "--mixed-quantization-type",
        choices=MIXED_QUANTIZATION_TYPES,
        default="NONE",
        help="Precision of the nodes chosen by --mixed-selection. NONE "
        "(default) keeps the whole model in the main type; FP32 excludes them "
        "from quantization.",
    )
    parser.add_argument(
        "--mixed-selection",
        choices=MIXED_SELECTIONS,
        default="BEFORE_LAST_CONV",
        help="Nodes that take --mixed-quantization-type: the last Convs and "
        "the nodes after them (BEFORE_LAST_CONV, default), or only the nodes "
        "after them (AFTER_LAST_CONV).",
    )
    parser.add_argument(
        "--list-selection",
        action="store_true",
        help="Print the nodes --mixed-selection chooses as JSON and exit. "
        "Does not quantize or modify the model.",
    )
    parser.add_argument(
        "--check-deep-quantization",
        action="store_true",
        help="Print as JSON whether Deep Quantization can run on this model "
        "and calibration data, with every reason it cannot, and exit. Does "
        "not quantize or modify the model.",
    )
    add_calibration_arguments(parser)
    parser.add_argument(
        "--tmp-dir",
        default=None,
        help="Directory for intermediate models (Quark's TmpDir option).",
    )
    deep = parser.add_argument_group(
        "Deep Quantization",
        "Fine-tunes the Quark output on the calibration samples. Options left "
        "unset take DeepQuantizationAlgoConfig's defaults.",
    )
    deep.add_argument("--deep-quantization", action="store_true")
    deep.add_argument("--nb-images", type=int, default=None)
    deep.add_argument("--nb-epochs", type=int, default=None)
    deep.add_argument("--learning-rate", type=float, default=None)
    deep.add_argument("--data-splitting-ratio", type=float, default=None)
    deep.add_argument("--training-batch-size", type=int, default=None)
    deep.add_argument("--validation-batch-size", type=int, default=None)
    deep.add_argument(
        "--iriz-workspace",
        default=None,
        help="Directory for the intermediate files of the training loop, "
        "which runs on IRIZ, the graph representation of pyvaisw. Default: "
        "a temporary directory.",
    )
    deep.add_argument(
        "--deep-quantization-loss-target-op-types",
        default=None,
        help='Operators in the loss: "all", "auto", or IRIZ OpType names '
        'separated by semicolons, such as "conv;linear".',
    )
    deep.add_argument(
        "--deep-quantization-layer-loss-factor",
        type=float,
        default=None,
        help="Weight of the intermediate-layer losses against the output loss: "
        "0 uses only the output loss, 1 only the intermediate-layer losses.",
    )
    args = parser.parse_args(argv)
    if not (args.list_selection or args.check_deep_quantization) and not args.output:
        parser.error(
            "--output/-o is required unless --list-selection or "
            "--check-deep-quantization is given"
        )
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if not is_ve2(args.device):
        print(
            f"ERROR: --device {args.device} has no MX6 support. MX6 runs on VE2 "
            "only; target a VE2 device (ve2 or ve2-<part>)."
        )
        sys.exit(2)
    json_mode = args.list_selection or args.check_deep_quantization
    # The JSON modes print only the JSON on stdout. Everything else printed on
    # the way (this version line, preprocessing, the calibration reader's
    # "Dynamic batch pinned" line) goes to stderr.
    with contextlib.redirect_stdout(
        sys.stderr
    ) if json_mode else contextlib.nullcontext():
        print(f"Using amd-quark {check_quark_version()}")
        model = preprocess_model(args.input)
        if args.list_selection:
            result = list_selection(model, args)
        elif args.check_deep_quantization:
            result = check_deep_quantization(model, args)
    if json_mode:
        print(json.dumps(result, indent=2))
        return

    if args.deep_quantization:
        reasons = deep_quantization_blockers(model, args)
        if reasons:
            print("ERROR: Deep Quantization cannot run: " + "; ".join(reasons) + ".")
            sys.exit(2)
    quantize(model, args)


if __name__ == "__main__":
    main()
