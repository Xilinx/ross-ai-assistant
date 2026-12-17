# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

from collections import defaultdict

import onnx


class SpecCheckError(Exception):
    """Raised when a quantized ONNX graph violates the explicit-quantization spec."""


# Ops handled natively by the DPU via Quark's SimulateDPU post-processing.
# SimulateDPU inserts a Mul scale factor after these nodes, so their outputs no
# longer connect directly to a QuantizeLinear — no explicit Q/DQ is required.
SIMULATE_DPU_OPS = {"AveragePool", "GlobalAveragePool", "ReduceMean"}

QUANT_OPS = {
    "BFPQuantizeDequantize",
    "QuantizeLinear",
    "DequantizeLinear",
    "ExtendedQuantizeLinear",
    "ExtendedDequantizeLinear",
    "Cast",
}

INPUT_QUANT_OPS = {
    "DequantizeLinear",
    "ExtendedDequantizeLinear",
    "BFPQuantizeDequantize",
    "Cast",
}
OUTPUT_QUANT_OPS = {
    "QuantizeLinear",
    "ExtendedQuantizeLinear",
    "BFPQuantizeDequantize",
    "Cast",
}

# Only the standard linear Q/DQ ops are valid boundaries for the SimulateDPU
# pattern — BFP, Cast, and Extended variants do not apply here.
LINEAR_QUANT_OPS = {"QuantizeLinear", "DequantizeLinear"}

# Map ONNX TensorProto data types to human-readable quantization labels.
_ZP_DTYPE_LABELS = {
    onnx.TensorProto.INT8: "XInt8",
    onnx.TensorProto.UINT8: "XInt8",
    onnx.TensorProto.INT32: "XInt8",
    onnx.TensorProto.FLOAT16: "FP16",
    onnx.TensorProto.BFLOAT16: "BF16",
}


def _find_simulate_dpu_exempt_ids(
    graph: onnx.GraphProto,
    tensor_to_producer: dict[str, onnx.NodeProto],
    tensor_to_consumers: dict[str, list[onnx.NodeProto]],
) -> set[int]:
    """Return id()s of nodes that match the SimulateDPU pattern and should be skipped.

    Pattern: LINEAR_QUANT_OP → pool_op → Mul(const) → LINEAR_QUANT_OP
    where pool_op ∈ SIMULATE_DPU_OPS.

    Only the standard QuantizeLinear / DequantizeLinear are accepted on both
    sides — BFP, Cast, and Extended variants are excluded.
    All three nodes (pool, Mul, and any Constant feeding the Mul's scale input)
    are returned so the main checker skips them entirely.
    """
    exempt: set[int] = set()

    for node in graph.node:
        if node.op_type not in SIMULATE_DPU_OPS:
            continue

        # All inputs with producers must be QuantizeLinear or DequantizeLinear.
        if not all(
            tensor_to_producer.get(inp) is None
            or tensor_to_producer[inp].op_type in LINEAR_QUANT_OPS
            for inp in node.input
            if inp
        ):
            continue

        # Each output must go to a Mul whose output reaches a QuantizeLinear or DequantizeLinear.
        mul_nodes: list[onnx.NodeProto] = []
        pattern_ok = True
        for out in node.output:
            if not out:
                continue
            consumers = tensor_to_consumers.get(out, [])
            if not consumers:
                pattern_ok = False
                break
            for consumer in consumers:
                if consumer.op_type != "Mul":
                    pattern_ok = False
                    break
                if not any(
                    c.op_type in LINEAR_QUANT_OPS
                    for mul_out in consumer.output
                    if mul_out
                    for c in tensor_to_consumers.get(mul_out, [])
                ):
                    pattern_ok = False
                    break
                mul_nodes.append(consumer)
            if not pattern_ok:
                break

        if not pattern_ok or not mul_nodes:
            continue

        # Pattern matched: exempt pool, Mul(s), and any Constant scale inputs.
        print(
            "SimulateDPU pattern matched: %s %r → Mul %r",
            node.op_type,
            node.name or "(unnamed)",
            ", ".join(m.name or "(unnamed)" for m in mul_nodes),
        )
        exempt.add(id(node))
        for mul_node in mul_nodes:
            exempt.add(id(mul_node))
            for inp in mul_node.input:
                if not inp:
                    continue
                const_producer = tensor_to_producer.get(inp)
                if const_producer is not None and const_producer.op_type == "Constant":
                    exempt.add(id(const_producer))

    return exempt


def _find_focus_stem_exempt_ids(model: onnx.ModelProto) -> set[int]:
    """id()s of the Slices + Concat of each float Focus stem.

    mixed_precision_quantize.py keeps them float on purpose
    (skip_space_to_depth_concat); a quantized stem does not match.
    """
    from mixed_precision_quantize import find_focus_stems

    exempt: set[int] = set()
    for stem in find_focus_stems(model):
        nodes = (*stem["slices"], stem["concat"])
        print(f"Float Focus stem exempt: {len(nodes)} Slice/Concat node(s)")
        exempt.update(id(n) for n in nodes)
    return exempt


def _get_quant_label(
    node: onnx.NodeProto, initializers: dict[str, onnx.TensorProto]
) -> str:
    """Derive a quantization label from a Q/DQ node.

    - BFPQuantizeDequantize → "MX6"
    - Other Q/DQ ops → look up the zero_point initializer's data type.
    """
    if node.op_type == "BFPQuantizeDequantize":
        return "MX6"
    # zero_point is the 3rd input (index 2)
    if len(node.input) >= 3 and node.input[2]:
        init = initializers.get(node.input[2])
        if init is not None:
            return _ZP_DTYPE_LABELS.get(init.data_type, f"dtype{init.data_type}")
    return "XInt8"


def check_explicit_quant(model_path: str, *, simulate_dpu: bool = True) -> None:
    """Verify every compute op in the quantized graph has explicit quantization.

    - Every activation input must be produced by a quantization node
      (DequantizeLinear or BFPQuantizeDequantize).
    - Every activation output must be consumed by a quantization node
      (QuantizeLinear or BFPQuantizeDequantize).
    - Constants with no producer (initializers, graph inputs) are exempt.
    - Quantization nodes themselves are exempt.
    - When simulate_dpu=True, ops in SIMULATE_DPU_OPS are exempt: Quark's
      SimulateDPU post-processing inserts a Mul scale factor after them,
      so their outputs do not connect directly to a quantization node.
    - The Slices + Concat of a float Focus stem are exempt.

    Raises SpecCheckError with details on every violation found.
    Prints a summary table of op types and their quantization types.
    """
    model = onnx.load(model_path)
    graph = model.graph

    initializers = {init.name: init for init in graph.initializer}

    # Build maps
    tensor_to_producer: dict[str, onnx.NodeProto] = {}
    tensor_to_consumers: dict[str, list[onnx.NodeProto]] = defaultdict(list)

    for node in graph.node:
        for output in node.output:
            if output:
                tensor_to_producer[output] = node
        for inp in node.input:
            if inp:
                tensor_to_consumers[inp].append(node)

    graph_output_names = {out.name for out in graph.output}

    simulate_dpu_exempt_ids = (
        _find_simulate_dpu_exempt_ids(graph, tensor_to_producer, tensor_to_consumers)
        if simulate_dpu
        else set()
    )
    focus_stem_exempt_ids = _find_focus_stem_exempt_ids(model)

    violations = []
    # op_type -> set of quantization labels seen (e.g. {"MX6", "XInt8"})
    op_quant_types: dict[str, set[str]] = defaultdict(set)
    # (op_type, quant_label) -> name of first occurrence
    op_first_name: dict[tuple[str, str], str] = {}
    simulate_dpu_exempted: set[str] = set()

    for node in graph.node:
        if node.op_type in QUANT_OPS or id(node) in focus_stem_exempt_ids:
            continue
        if id(node) in simulate_dpu_exempt_ids:
            if node.op_type in SIMULATE_DPU_OPS:
                simulate_dpu_exempted.add(node.op_type)
            continue

        # Per-node labels to check consistency (track input/output separately)
        node_labels: set[str] = set()
        input_labels: set[str] = set()
        output_labels: set[str] = set()

        # Check inputs
        for i, inp in enumerate(node.input):
            if not inp:
                continue
            if inp not in tensor_to_producer:
                continue
            producer = tensor_to_producer[inp]
            if producer.op_type in INPUT_QUANT_OPS:
                label = _get_quant_label(producer, initializers)
                node_labels.add(label)
                input_labels.add(label)
                op_quant_types[node.op_type].add(label)
                key = (node.op_type, label)
                if key not in op_first_name:
                    op_first_name[key] = node.name or ""
                continue
            if producer.op_type in QUANT_OPS:
                continue
            violations.append(
                f'  Node "{node.name}" ({node.op_type}): input[{i}] "{inp}"'
                f' -- producer "{producer.name}" is {producer.op_type},'
                f" expected {' or '.join(sorted(INPUT_QUANT_OPS))}"
            )

        # Check outputs
        for i, out in enumerate(node.output):
            if not out:
                continue
            consumers = tensor_to_consumers.get(out, [])
            if not consumers:
                if out in graph_output_names:
                    violations.append(
                        f'  Node "{node.name}" ({node.op_type}): output[{i}] "{out}"'
                        f" -- direct graph output with no quantization consumer"
                    )
                continue
            for consumer in consumers:
                if consumer.op_type in OUTPUT_QUANT_OPS:
                    label = _get_quant_label(consumer, initializers)
                    node_labels.add(label)
                    output_labels.add(label)
                    op_quant_types[node.op_type].add(label)
                    key = (node.op_type, label)
                    if key not in op_first_name:
                        op_first_name[key] = node.name or ""
                elif consumer.op_type not in QUANT_OPS:
                    violations.append(
                        f'  Node "{node.name}" ({node.op_type}): output[{i}] "{out}"'
                        f' -- consumer "{consumer.name}" is {consumer.op_type},'
                        f" expected {' or '.join(sorted(OUTPUT_QUANT_OPS))}"
                    )

        # Check quantization type consistency.
        # - All inputs must use the same type.
        # - All outputs must use the same type.
        # - When both sides are present, they must overlap: at least one
        #   output type must match an input type.  A node that branches to
        #   an *additional* output type (dual-quant boundary, e.g. Relu
        #   feeding both BFP/Conv and QL/Add) is allowed.
        if len(input_labels) > 1:
            violations.append(
                f'  Node "{node.name}" ({node.op_type}): mixed input quantization types'
                f" {sorted(input_labels)} -- all input Q/DQ must use the same type"
            )
        if len(output_labels) > 1 and not (output_labels & input_labels):
            violations.append(
                f'  Node "{node.name}" ({node.op_type}): mixed output quantization types'
                f" {sorted(output_labels)} -- all output Q/DQ must use the same type"
            )
        if input_labels and output_labels and not (input_labels & output_labels):
            violations.append(
                f'  Node "{node.name}" ({node.op_type}): mismatched quantization types'
                f" inputs={sorted(input_labels)} outputs={sorted(output_labels)}"
                f" -- no common type between input and output Q/DQ"
            )

    # --- Summary report ---
    print(f"\nQuantization summary ({model_path}):")
    for op_type in sorted(op_quant_types):
        for label in sorted(op_quant_types[op_type]):
            first = op_first_name.get((op_type, label), "")
            print(f"  {op_type:20s} {label:12s} (e.g. {first})")
    for op_type in sorted(simulate_dpu_exempted):
        print(f"  {op_type:20s} (SimulateDPU exempt)")

    if violations:
        header = f"\nSpec check failed ({len(violations)} violation(s)):"
        raise SpecCheckError(header + "\n" + "\n".join(violations))

    print(f"\nSpec check passed ({len(op_quant_types)} op types verified)")


# Keep backward-compatible alias
check_mx6_xint8_spec = check_explicit_quant


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Check explicit quantization spec")
    parser.add_argument("model", help="Path to quantized ONNX model")
    parser.add_argument(
        "--simulate-dpu",
        action="store_true",
        help="Exempt SimulateDPU ops (AveragePool, GlobalAveragePool, ReduceMean)"
        " from explicit-quant checks",
    )
    args = parser.parse_args()

    try:
        check_explicit_quant(args.model, simulate_dpu=args.simulate_dpu)
    except SpecCheckError as e:
        print(e)
        raise SystemExit(1)
