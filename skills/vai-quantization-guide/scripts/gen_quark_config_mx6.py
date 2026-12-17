# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Standalone MX6 quantization script with graph-aware op detection.

This is the standard path of the vai-mx6-quant skill, the one it runs on Quark
0.13: it writes the JSON config that mixed_precision_quantize.py reads, and
needs Quark 0.13 or later. When Quark 0.14 is installed, the skill runs the
contrib path instead, quantize_mx6_quark_contrib.py, which takes the QConfig
from quark.contrib.embedded_quant and adds the mx6-bf16 mode, the FP32 tail
selection and Deep Quantization.

Single-input activations (Relu, Sigmoid, SiLU, …) are detected via structural
patterns in the mx6_spec/ package — each pattern requires a Conv predecessor, so a
bare activation with no Conv before it stays in VInt8.

Multi-input aggregation ops (Concat, …) are still handled by the threshold-based
predecessor-fraction propagation in detect_mx6_nodes().
"""

import argparse
import enum
import json
import logging
import sys
from pathlib import Path

import onnx
from quark.onnx import QConfig, QLayerConfig
from quark.onnx.quantization.config.custom_config import (
    DEFAULT_MICROEXPONENTS_PARAMS,
)
from quark.onnx.quantization.config.spec import MX6Spec, XInt8Spec
from quark_presets import check_quark_version, load_preset, preset_options

logger = logging.getLogger(__name__)

_SCRIPTS_DIR = Path(__file__).resolve().parent
# The mx6_spec/ package stays with the vai-mx6-quant skill rather than in this
# shared scripts/ directory, so it sits elsewhere in the repository than in the
# installed bundle (where scripts/ hangs off the vai-quantization-guide skill).
_MX6_SPEC_ROOTS = (
    _SCRIPTS_DIR.parent / "skills" / "vai-mx6-quant",
    _SCRIPTS_DIR.parents[1] / "vai-mx6-quant",
)


def _add_mx6_spec_to_path() -> None:
    """Put the directory holding the ``mx6_spec`` package on ``sys.path``."""
    for root in _MX6_SPEC_ROOTS:
        if (root / "mx6_spec" / "__init__.py").is_file():
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            return
    raise ModuleNotFoundError(
        "cannot locate the mx6_spec package of the vai-mx6-quant skill; looked "
        f"in {', '.join(str(root) for root in _MX6_SPEC_ROOTS)}"
    )


_SENTINEL = object()


class QuantMode(enum.Enum):
    MX6_VINT8 = "mx6-vint8"
    MX6 = "mx6"
    MX6_BF16 = "mx6-bf16"


class MX6DetectionResult(list):
    """list[NodeProto] carrying pattern match counts, transparent to existing callers."""

    def __init__(self, iterable=()):
        super().__init__(iterable)
        self.pattern_match_counts: dict[str, int] = {}


def detect_pattern_nodes(
    model_ir,
    pattern_specs: list,
) -> tuple[set[str], dict[str, int]]:
    """Match structural patterns using onnxscript against an ir.Model.

    Returns:
        all_matched_names: set of node names belonging to any matched instance
        instance_counts: {pattern_name: number of matched instances}
    """
    nodes_by_op: dict[str, list] = {}
    for node in model_ir.graph:
        nodes_by_op.setdefault(node.op_type, []).append(node)

    all_matched: set[str] = set()
    instance_counts: dict[str, int] = {}

    for spec in pattern_specs:
        count = 0
        for anchor in nodes_by_op.get(spec.anchor_op, []):
            if anchor.name and anchor.name in all_matched:
                continue  # already consumed by a more-specific pattern
            for pat in spec.patterns:
                match = pat.match(
                    model_ir,
                    model_ir.graph,
                    anchor,
                    check_nodes_are_removable=False,
                )
                if match:
                    unnamed_count = 0
                    for ir_node in match.nodes:
                        if ir_node.name:
                            all_matched.add(ir_node.name)
                        else:
                            unnamed_count += 1
                    if unnamed_count:
                        logger.debug(
                            "Pattern %s: %d matched node(s) have no name and "
                            "won't appear in specific_layer_config",
                            spec.name,
                            unnamed_count,
                        )
                    count += 1
                    break  # first matching alternative wins; don't double-count
        instance_counts[spec.name] = count

    return all_matched, instance_counts


def detect_mx6_nodes(
    model: onnx.ModelProto,
    mx6_aggregation_types: list[str],
    mx6_mandatory: list[str],
    threshold: float = 0.5,
    pattern_matched_names: set[str] | None = None,
) -> MX6DetectionResult:
    """Return the list of NodeProtos that should be MX6-quantized.

    Mandatory nodes (op_type in mx6_mandatory) are always included.
    Pattern-matched nodes (names in pattern_matched_names) are seeded before
    propagation so they act as MX6 predecessors during the threshold walk.
    Aggregation nodes (op_type in mx6_aggregation_types) are added when the fraction of their
    activation predecessors already in the MX6 set meets the threshold.
    Propagation runs iteratively until convergence.
    """
    graph = model.graph

    # Map output-tensor-name → producing node (graph inputs / initializers are absent)
    producer = {}
    for node in graph.node:
        for out in node.output:
            if out:
                producer[out] = node

    mx6_mandatory_set = set(mx6_mandatory)
    mx6_aggregation_set = set(mx6_aggregation_types)

    found_types = {node.op_type for node in graph.node}
    for op_type in mx6_mandatory_set:
        if op_type not in found_types:
            logger.warning("Mandatory MX6 op type '%s' not found in model", op_type)

    # NodeProto is not hashable, so track membership by identity
    mx6_nodes = [node for node in graph.node if node.op_type in mx6_mandatory_set]
    mx6_ids = {id(n) for n in mx6_nodes}

    # Seed pattern-matched nodes before propagation so they contribute as MX6 predecessors
    if pattern_matched_names:
        for node in graph.node:
            if node.name in pattern_matched_names and id(node) not in mx6_ids:
                mx6_nodes.append(node)
                mx6_ids.add(id(node))

    # Iterative propagation until no new nodes are added
    changed = True
    while changed:
        changed = False
        for node in graph.node:
            if id(node) in mx6_ids or node.op_type not in mx6_aggregation_set:
                continue
            act_preds = [producer[inp] for inp in node.input if inp and inp in producer]
            if not act_preds:
                continue
            mx6_ratio = sum(1 for p in act_preds if id(p) in mx6_ids) / len(act_preds)
            if mx6_ratio >= threshold:
                mx6_nodes.append(node)
                mx6_ids.add(id(node))
                changed = True

    return MX6DetectionResult(mx6_nodes)


def print_detection_summary(
    model: onnx.ModelProto,
    mx6_nodes: list,
    mx6_mandatory: list[str],
    mx6_aggregation_types: list[str],
    threshold: float,
) -> None:
    graph = model.graph
    print(f"\nMX6 node detection summary (threshold={threshold:.2f}):")
    for op_type in sorted(mx6_mandatory):
        total = sum(1 for n in graph.node if n.op_type == op_type)
        detected = sum(1 for n in mx6_nodes if n.op_type == op_type)
        print(f"  {op_type:20s} (mandatory): {detected:4d} / {total:4d} nodes -> MX6")
    for op_type in sorted(mx6_aggregation_types):
        total = sum(1 for n in graph.node if n.op_type == op_type)
        detected = sum(1 for n in mx6_nodes if n.op_type == op_type)
        if total == 0:
            status = "not in model"
        elif detected == 0:
            status = "skipped (no qualifying predecessors)"
        else:
            status = "-> MX6"
        print(
            f"  {op_type:20s} (aggregation): {detected:4d} / {total:4d} nodes {status}"
        )
    counts = getattr(mx6_nodes, "pattern_match_counts", {})
    for pat_name, count in sorted(counts.items()):
        print(f"  [pattern] {pat_name:16s}   : {count:4d} instances -> MX6")
    print(f"  Total: {len(mx6_nodes)} / {len(graph.node)} nodes quantized with MX6\n")


def _build_mx6_vint8_config(
    mx6_node_names: list[str],
) -> QConfig:
    """Build a QConfig for the mx6-vint8 mixed mode.

    Global config is XInt8 (all non-MX6 ops stay int8).
    All MX6 nodes (Conv, propagation-detected, pattern-matched) are listed
    by name in specific_layer_config so the JSON serializer can emit them
    directly. mixed_precision_quantize.py reads specific_layer_config from
    JSON but not layer_type_config, so everything must go through names.
    """
    global_config = QLayerConfig(
        input_tensors=XInt8Spec(),
        output_tensors=XInt8Spec(),
        bias=XInt8Spec(),
        weight=XInt8Spec(),
    )

    # Seed from the VINT8 preset's own options.
    # NOTE: No algo_config is set. With CLE, the preset's ReplaceClip6Relu=True
    # would rewrite Clip(0,6) to Relu and undo ConvertClipToRelu=False.
    # Set "ReplaceClip6Relu": False before enabling CLE.
    extra_options = dict(preset_options(load_preset("VINT8")))
    extra_options.update(
        {
            "EnableNPUCnn": True,
            "OptimizeModel": True,
            "BFPAttributes": DEFAULT_MICROEXPONENTS_PARAMS,
            "EnableDualQuantNodePairs": True,
            "DedicatedQDQPair": False,
            "ConvertClipToRelu": False,
            "QuantizeAllOpTypes": True,
            # The VINT8 preset sets UseRandomData, which makes
            # mixed_precision_quantize.py refuse --calibration-data; without
            # data it generates random samples on its own.
            "UseRandomData": False,
        }
    )
    config = QConfig(
        global_config=global_config,
        extra_options=extra_options,
    )

    if mx6_node_names:
        mx6_layer_cfg = QLayerConfig(
            input_tensors=MX6Spec(),
            output_tensors=None,
            weight=MX6Spec(),
            bias=MX6Spec(),
        )
        config.specific_layer_config = {mx6_layer_cfg: mx6_node_names}

    return config


def get_excluded_nodes(
    model: onnx.ModelProto,
    spec_node_names: list[str],
    mandatory_op_types: list[str],
) -> list[str]:
    """Return names of nodes that are neither in spec_node_names nor have a mandatory op type."""
    spec_names = set(spec_node_names)
    mandatory_ops = set(mandatory_op_types)
    return [
        node.name
        for node in model.graph.node
        if node.name not in spec_names and node.op_type not in mandatory_ops
    ]


def _build_mx6_config(
    model: onnx.ModelProto,
    spec_node_names: list[str],
    mandatory_op_types: list[str],
) -> QConfig:
    """Build a QConfig for the pure-MX6 mode (all detected nodes MX6, rest excluded)."""
    global_config = QLayerConfig(
        input_tensors=MX6Spec(),
        output_tensors=MX6Spec(),
        bias=None,
        weight=MX6Spec(),
    )
    extra_options = {
        "BFPAttributes": DEFAULT_MICROEXPONENTS_PARAMS,
        "QuantizeAllOpTypes": True,
    }

    quant_config = QConfig(
        global_config=global_config,
        extra_options=extra_options,
    )
    quant_config.exclude = get_excluded_nodes(
        model, spec_node_names, mandatory_op_types
    )
    return quant_config


def build_mx6_config(
    model: onnx.ModelProto,
    spec_node_names: list[str],
    mandatory_op_types: list[str],
    quant_mode: QuantMode,
) -> QConfig:
    """Dispatch to the appropriate config builder based on quant_mode.

    For mx6-vint8, mandatory op types (Conv) are resolved to node names and
    merged with spec_node_names so that all MX6 assignments go through
    specific_layer_config. This is required because
    mixed_precision_quantize.py reads specific_layer_config from JSON but
    not layer_type_config.

    For mx6 (MX6 on Convs, the rest FP32), the global config is MX6 and
    non-MX6 nodes are excluded, so no resolution is needed.
    """
    if quant_mode is QuantMode.MX6_VINT8:
        mandatory_node_names = [
            node.name
            for node in model.graph.node
            if node.op_type in set(mandatory_op_types) and node.name
        ]
        return _build_mx6_vint8_config(mandatory_node_names + spec_node_names)
    elif quant_mode is QuantMode.MX6:
        return _build_mx6_config(model, spec_node_names, mandatory_op_types)
    elif quant_mode is QuantMode.MX6_BF16:
        raise NotImplementedError(
            f"quant-mode {quant_mode.value} is not yet implemented"
        )


def generate_quark_config_mx6(
    input_onnx: str,
    mx6_mandatory: list[str] | None = None,
    mx6_aggregation_types: list[str] | None = None,
    threshold: float = 0.5,
    patterns=_SENTINEL,
    quant_mode: QuantMode = QuantMode.MX6_VINT8,
) -> QConfig:
    """Build a QConfig for MX6 quantization with graph-detected node assignment.

    Args:
        input_onnx: Input float32 ONNX model path.
        mx6_mandatory: Op types always quantized with MX6 (default: ["Conv"]).
        mx6_aggregation_types: Op types quantized with MX6 via threshold-based predecessor
            propagation (default: ["Concat"]).  Single-input activations (Relu,
            Sigmoid, SiLU) are handled by ALL_PATTERNS instead.
        threshold: Minimum fraction of MX6 activation predecessors required for
            a spec-type node to be included (default: 0.5).
        patterns: List of MX6PatternSpec to detect subgraph patterns. Defaults to
            ALL_PATTERNS from the spec/ package. Pass None to disable.
        quant_mode: Quantization mode selecting the config builder (default: mx6-vint8).

    Returns:
        QConfig ready to pass to ModelQuantizer or run_quantize().
    """
    check_quark_version()

    if mx6_mandatory is None:
        mx6_mandatory = ["Conv"]
    if mx6_aggregation_types is None:
        # Single-input activations (Relu, Sigmoid, SiLU) are handled by ALL_PATTERNS.
        # Only multi-input aggregation ops that need threshold-based propagation stay here.
        mx6_aggregation_types = ["Concat"]
    if patterns is _SENTINEL:
        _add_mx6_spec_to_path()
        from mx6_spec import ALL_PATTERNS

        patterns = ALL_PATTERNS

    model = onnx.load(input_onnx, load_external_data=False)

    pattern_matched_names: set[str] = set()
    instance_counts: dict[str, int] = {}
    if patterns:
        from onnxscript import ir

        model_ir = ir.serde.deserialize_model(model)
        pattern_matched_names, instance_counts = detect_pattern_nodes(
            model_ir, patterns
        )

    mx6_nodes = detect_mx6_nodes(
        model, mx6_aggregation_types, mx6_mandatory, threshold, pattern_matched_names
    )
    mx6_nodes.pattern_match_counts = instance_counts
    print_detection_summary(
        model, mx6_nodes, mx6_mandatory, mx6_aggregation_types, threshold
    )

    unnamed = [n for n in mx6_nodes if not n.name]
    if unnamed:
        logger.warning(
            "%d detected MX6 nodes have no name and cannot be added to specific_layer_config: %s",
            len(unnamed),
            [n.op_type for n in unnamed],
        )

    # Propagation-detected and pattern-matched node names (non-mandatory).
    # Mandatory op types (Conv) are resolved to node names in build_mx6_config
    # so all MX6 assignments end up in specific_layer_config for the JSON path.
    spec_node_names = [
        node.name
        for node in mx6_nodes
        if node.op_type not in set(mx6_mandatory) and node.name
    ]

    return build_mx6_config(model, spec_node_names, mx6_mandatory, quant_mode)


def parse_args():
    parser = argparse.ArgumentParser(
        description="MX6 quantization with graph-aware op detection"
    )
    parser.add_argument(
        "--input",
        default=None,
        help="Input onnx model",
    )
    parser.add_argument("--output", default="quarked_mx6.onnx", help="Output ONNX path")
    parser.add_argument(
        "--quant-mode",
        default=QuantMode.MX6_VINT8.value,
        choices=[m.value for m in QuantMode],
        help="MX6 quantization mode (default: mx6-vint8)",
    )
    parser.add_argument(
        "--config",
        default="quark_config.json",
        help="Path to write the generated quark config JSON",
    )
    parser.add_argument(
        "--mx6-mandatory",
        nargs="+",
        default=["Conv"],
        metavar="OP",
        help="Op types always quantized with MX6 (default: Conv)",
    )
    parser.add_argument(
        "--mx6-aggregation-types",
        nargs="+",
        default=["Concat"],
        metavar="OP",
        help="Multi-input aggregation ops quantized with MX6 via threshold propagation (default: Concat). Activations (Relu, Sigmoid, SiLU) are handled by patterns.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.5,
        help="Min fraction of MX6 predecessors required for spec-type nodes (default: 0.5)",
    )
    return parser.parse_args()


# QConfig.to_dict() serializes each spec as a flat dict of its fields
# ({"symmetric": true, "data_type": "Int8", ...}), but
# mixed_precision_quantize.py's build_layer_config expects the wrapped
# format {"spec": "XInt8Spec"} (or {"spec": "MX6Spec", "params": {...}}).
# The functions below bridge the two.

# Maps each Spec class to its name in the resolve_spec registry of
# mixed_precision_quantize.py.
_SPEC_CLASS_NAMES: dict[type, str] = {
    XInt8Spec: "XInt8Spec",
    MX6Spec: "MX6Spec",
}


def _spec_to_json(spec) -> dict:
    name = _SPEC_CLASS_NAMES.get(type(spec))
    if name is None:
        raise TypeError(f"Unknown spec type: {type(spec)}")
    # The JSON carries the class name only, and the reader rebuilds the spec
    # with no arguments, so a spec with parameters must not be written.
    if vars(spec) != vars(type(spec)()):
        raise ValueError(
            f"{name} has non-default parameters, which the JSON format cannot carry"
        )
    return {"spec": name}


def _layer_config_to_json(layer_config: QLayerConfig) -> dict:
    """Serialize a QLayerConfig; a None bias or output_tensors is written as null."""
    out = {}
    for field in ("input_tensors", "output_tensors", "activation", "weight", "bias"):
        value = getattr(layer_config, field, None)
        if value is not None:
            out[field] = _spec_to_json(value)
        elif field in ("bias", "output_tensors"):
            out[field] = None
    return out


def qconfig_to_json(qconfig: QConfig) -> dict:
    """Serialize a QConfig to the JSON format mixed_precision_quantize.py reads.

    The output has these top-level keys (all optional):
      global_config: {field: {"spec": "..."} | null, ...}
      specific_layer_config: [{layer_config: {...}, target_node_names: [...]}, ...]
      exclude: {node_names: [...]}
      extra_options: {...}
    """
    out: dict = {}
    if qconfig.global_config is not None:
        out["global_config"] = _layer_config_to_json(qconfig.global_config)
    if qconfig.specific_layer_config:
        out["specific_layer_config"] = [
            {
                "layer_config": _layer_config_to_json(layer_config),
                "target_node_names": list(names),
            }
            for layer_config, names in qconfig.specific_layer_config.items()
        ]
    if qconfig.extra_options:
        # QConfig stores its keyword arguments as extra_options, so
        # QConfig(extra_options={...}) holds {"extra_options": {...}};
        # to_dict() merges that inner map into the outer one.
        # mixed_precision_quantize.py reads the JSON map as is, so a nested map
        # would leave every option one level down, unread.
        out["extra_options"] = qconfig.to_dict()["extra_options"]
    if qconfig.exclude:
        out["exclude"] = {"node_names": list(qconfig.exclude)}
    return out


#: Top-level keys of the MX6 recipe, as in AIModelTesting's auto_generate_models
#: (config/setting_template.json). mixed_precision_quantize.py reads them.
MX6_RECIPE_OPTIONS: dict = {
    "ort_disabled_optimizers": ["SliceConcatToSpaceToDepthFusion"],
    "skip_space_to_depth_concat": True,
}

#: Recipe keys written only in mx6 mode: the other modes run
#: explicit_quant_spec_check.py, which rejects the bare Sigmoid->Mul edge.
MX6_ONLY_RECIPE_OPTIONS: dict = {"remove_qdq_inside_conv_silu": True}

#: extra_options of the recipe's override_quark_config.json that the generated
#: QConfig does not already carry. BFPAttributes match Quark's defaults.
#: NOTE: RemoveQDQConvSilu is left out on purpose: it strips the quantization
#: on both sides of the Sigmoid, including the Conv-output BFP that
#: remove_qdq_inside_conv_silu keeps.
MX6_RECIPE_EXTRA_OPTIONS: dict = {"RefineBF16RoundingMode": True}


def mx6_config_json(qconfig: QConfig, quant_mode: QuantMode) -> dict:
    """qconfig_to_json plus the MX6 recipe defaults for *quant_mode*."""
    out = qconfig_to_json(qconfig)
    out["extra_options"] = {
        **out.get("extra_options", {}),
        **MX6_RECIPE_EXTRA_OPTIONS,
    }
    out.update(MX6_RECIPE_OPTIONS)
    if quant_mode is QuantMode.MX6:
        out.update(MX6_ONLY_RECIPE_OPTIONS)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    args = parse_args()

    quant_mode = QuantMode(args.quant_mode)
    quantization_config = generate_quark_config_mx6(
        input_onnx=args.input,
        mx6_mandatory=args.mx6_mandatory,
        mx6_aggregation_types=args.mx6_aggregation_types,
        threshold=args.threshold,
        quant_mode=quant_mode,
    )

    with open(args.config, "w") as f:
        json.dump(mx6_config_json(quantization_config, quant_mode), f, indent=2)
    logger.info("Config written to %s", args.config)
