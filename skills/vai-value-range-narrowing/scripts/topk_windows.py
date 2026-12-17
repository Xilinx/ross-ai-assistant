# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""TopK windows bounded by the target profile with exact index reconstruction."""
from __future__ import annotations

import copy
from typing import Any

import numpy as np
from onnx import TensorProto as T
from onnx import helper, numpy_helper


def window_rule(profile: dict[str, Any]) -> dict[str, int] | None:
    rule = profile.get("operators", {}).get("TopK", {}).get("windowed_index_lowering")
    if rule is None:
        return None
    keys = {"max_window_elements", "window_alignment", "max_merge_elements"}
    if not isinstance(rule, dict) or set(rule) != keys:
        raise ValueError("Invalid TopK window resource policy")
    if any(
        (not isinstance(v, int) or isinstance(v, bool)) or v <= 0 for v in rule.values()
    ):
        raise ValueError("TopK window limits must be positive integers")
    if (
        rule["max_window_elements"] > 65536
        or rule["max_merge_elements"] > 65536
        or rule["max_window_elements"] % rule["window_alignment"]
    ):
        raise ValueError(
            "TopK local and merge positions must fit uint16; window limit must be aligned"
        )
    return copy.deepcopy(rule)


def node_signature(node: Any) -> dict[str, Any]:
    return {
        "name": node.name,
        "domain": node.domain,
        "op_type": node.op_type,
        "inputs": list(node.input),
        "outputs": list(node.output),
        "attributes": {a.name: helper.get_attribute_value(a) for a in node.attribute},
    }


def candidate(
    graph: Any, node: Any, rule: dict[str, int]
) -> tuple[dict[str, Any] | None, str]:
    """Prove geometry and index arithmetic; no input value facts are supplied."""
    if (
        node.domain not in ("", "ai.onnx")
        or node.op_type != "TopK"
        or len(node.input) != 2
        or len(node.output) != 2
    ):
        return None, "Requires a standard two-output TopK"
    versions = [
        o.version for o in graph.model.opset_import if o.domain in ("", "ai.onnx")
    ]
    if len(versions) != 1 or versions[0] < 11:
        return None, "Requires standard ONNX opset 11 or newer"
    shape = graph.shapes.get(node.input[0])
    if (
        graph.types.get(node.input[0]) != T.FLOAT
        or not shape
        or len(shape) != 1
        or (not isinstance(shape[0], int) or isinstance(shape[0], bool))
        or shape[0] <= 0
    ):
        return None, "Requires static positive rank-one float32 scores"
    length = shape[0]
    attrs = {a.name: helper.get_attribute_value(a) for a in node.attribute}
    if (
        attrs.get("axis", -1) not in (-1, 0)
        or attrs.get("largest", 1) != 1
        or attrs.get("sorted", 1) != 1
    ):
        return None, "Requires sorted largest TopK on its sole axis"
    k = graph.scalar(node.input[1])
    if k is None or not isinstance(k, (int, np.integer)) or not 0 < int(k) <= length:
        return None, "Requires constant positive K within the source extent"
    k = int(k)
    if length <= rule["max_window_elements"]:
        return None, "Source already fits one target window"
    if length > 2**31 - 1:
        return None, "Global indices do not fit signed int32"
    count = (length + rule["max_window_elements"] - 1) // rule["max_window_elements"]
    if count * k > rule["max_merge_elements"]:
        return None, "Local winners exceed the target merge resource bound"
    alignment = rule["window_alignment"]
    span = ((length + count - 1) // count + alignment - 1) // alignment * alignment
    windows = [[start, min(start + span, length)] for start in range(0, length, span)]
    if span > rule["max_window_elements"] or any(
        end - start < k for start, end in windows
    ):
        return None, "No selected aligned partition has at least K elements per window"
    if len(windows) * k > rule["max_merge_elements"]:
        return None, "Local winners exceed the target merge resource bound"
    return (
        {
            "operation": "windowed_topk_u16_indices",
            "source_node": node_signature(node),
            "input": node.input[0],
            "outputs": list(node.output),
            "length": length,
            "k": k,
            "span": span,
            "windows": windows,
            "merge_elements": len(windows) * k,
            "local_index_type": "uint16",
            "global_index_type": "int32",
            "requires_no_nan_topk": True,
        },
        "Profile limits and exact index geometry checked. NaN exclusion requires explicit acceptance.",
    )


def annotate(
    stage: dict[str, Any], graph: Any, profile: dict[str, Any], assume_no_nan: bool
) -> None:
    rule = window_rule(profile)
    if rule is None:
        return
    if graph is None:
        raise ValueError("TopK window policy requires the analyzed source")
    stage.setdefault("policy", {})["assume_no_nan_topk"] = bool(assume_no_nan)
    for recipe in stage.get("recipes", []):
        ident = recipe["node"]
        if ident["op_type"] != "TopK":
            continue
        index = ident["index"]
        if not 0 <= index < len(graph.nodes):
            raise ValueError("Invalid TopK source identity")
        spec, reason = candidate(graph, graph.nodes[index], rule)
        recipe["topk_window_assessment"] = {
            "reason": reason,
            "coverage_certified": False,
            "contract_accepted": bool(assume_no_nan),
        }
        if spec is not None and assume_no_nan:
            recipe["topk_window_lowering"] = spec


def validate(stage: dict[str, Any], graph: Any, assume_no_nan: bool) -> None:
    definition = stage.get("policy", {}).get("target_profile", {}).get("definition", {})
    rule = window_rule(definition)
    for recipe in stage.get("recipes", []):
        if "topk_window_lowering" not in recipe:
            continue
        if (
            rule is None
            or not assume_no_nan
            or stage["policy"].get("assume_no_nan_topk") is not True
        ):
            raise ValueError(
                "Windowed TopK requires explicit acceptance that TopK scores contain no NaN"
            )
        index = recipe["node"]["index"]
        if (
            not isinstance(index, int) or isinstance(index, bool)
        ) or not 0 <= index < len(graph.nodes):
            raise ValueError("Invalid TopK source identity")
        expected, _ = candidate(graph, graph.nodes[index], rule)
        if expected is None or recipe["topk_window_lowering"] != expected:
            raise ValueError("TopK window recipe differs from recomputed source proof")


def lower(model: Any, specifications: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace only the named source outputs, retaining both schema output types."""
    names = {
        v for node in model.graph.node for v in [node.name, *node.input, *node.output]
    }
    names.update(t.name for t in model.graph.initializer)
    names.update(
        v.name
        for v in [*model.graph.input, *model.graph.output, *model.graph.value_info]
    )
    counter = 0

    def fresh() -> str:
        nonlocal counter
        while True:
            counter += 1
            name = f"__vr_topk_window_{counter}"
            if name not in names:
                names.add(name)
                return name

    receipts = []
    for spec in specifications:
        saved = spec["source_node"]
        source = helper.make_node(
            saved["op_type"],
            saved["inputs"],
            saved["outputs"],
            name=saved["name"],
            domain=saved["domain"],
            **saved["attributes"],
        )
        matches = [n for n in model.graph.node if list(n.output) == spec["outputs"]]
        if len(matches) != 1 or node_signature(matches[0]) != saved:
            raise ValueError("TopK emission differs from its validated source node")
        nodes = []

        def constant(values: Any, dtype: int = T.INT64) -> str:
            name = fresh()
            np_type = {
                int(T.INT64): np.int64,
                int(T.INT32): np.int32,
                int(T.UINT16): np.uint16,
            }[dtype]
            model.graph.initializer.append(
                numpy_helper.from_array(np.asarray(values, dtype=np_type), name)
            )
            return name

        def emit(kind: str, inputs: list[str], count: int = 1, **attrs: Any) -> Any:
            outputs = [fresh() for _ in range(count)]
            nodes.append(helper.make_node(kind, inputs, outputs, name=fresh(), **attrs))
            return outputs if count > 1 else outputs[0]

        def reshape(value: str, shape: list[int]) -> str:
            return str(emit("Reshape", [value, constant(shape)]))

        values, indices = [], []
        k = spec["k"]
        for start, end in spec["windows"]:
            part = emit(
                "Slice",
                [source.input[0], constant([start]), constant([end]), constant([0])],
            )
            v, i = emit(
                "TopK",
                [reshape(part, [1, end - start]), source.input[1]],
                2,
                axis=1,
                largest=1,
                sorted=1,
            )
            values.append(reshape(v, [k]))
            indices.append(reshape(emit("Cast", [i], to=T.UINT16), [k]))
        scores = emit("Concat", values, axis=0)
        local = emit("Concat", indices, axis=0)
        v, p = emit(
            "TopK",
            [reshape(scores, [1, spec["merge_elements"]]), source.input[1]],
            2,
            axis=1,
            largest=1,
            sorted=1,
        )
        p = reshape(emit("Cast", [p], to=T.UINT16), [k])
        p32 = emit("Cast", [p], to=T.INT32)
        selected = emit("Gather", [local, p32], axis=0)
        chunk = emit("Cast", [emit("Div", [p32, constant(k, T.INT32)])], to=T.UINT16)
        offset = emit(
            "Mul", [emit("Cast", [chunk], to=T.INT32), constant(spec["span"], T.INT32)]
        )
        global_index = emit("Add", [emit("Cast", [selected], to=T.INT32), offset])
        nodes.append(
            helper.make_node(
                "Reshape", [v, constant([k])], [source.output[0]], name=fresh()
            )
        )
        nodes.append(
            helper.make_node(
                "Cast", [global_index], [source.output[1]], name=fresh(), to=T.INT64
            )
        )
        rewritten = []
        for node in model.graph.node:
            rewritten.extend(nodes if list(node.output) == spec["outputs"] else [node])
        model.graph.ClearField("node")
        model.graph.node.extend(rewritten)
        receipts.append(
            {
                "outputs": spec["outputs"],
                "windows": spec["windows"],
                "k": k,
                "local_index_type": "uint16",
                "global_index_type": "int32",
                "no_nan_contract": True,
                "coverage_certified": False,
            }
        )
    return receipts
