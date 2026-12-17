# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Validate rewritten standard ONNX regions around unchanged source extensions."""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any

import onnx
from onnx import TensorProto as T
from onnx import defs, helper


def standard_extensions(model: Any) -> Any:
    result = []

    def visit(graph: Any) -> Any:
        for node in graph.node:
            if node.domain in ("", "ai.onnx"):
                try:
                    defs.get_schema(
                        node.op_type,
                        next(
                            x.version
                            for x in model.opset_import
                            if x.domain in ("", "ai.onnx")
                        ),
                        "",
                    )
                except defs.SchemaError:
                    result.append(node)
            for attr in node.attribute:
                if attr.type == onnx.AttributeProto.GRAPH:
                    visit(attr.g)
                elif attr.type == onnx.AttributeProto.GRAPHS:
                    for child in attr.graphs:
                        visit(child)

    visit(model.graph)
    return result


def validate_rewrite(model: Any, source: Any) -> Any:
    """Opaque source extensions retain their exact node/edge definitions."""
    original = Counter(n.SerializeToString() for n in standard_extensions(source))
    preserved = standard_extensions(model)
    for node in preserved:
        raw = node.SerializeToString()
        if not original[raw]:
            raise ValueError(
                "Unreviewed source extension was introduced or modified: "
                + node.op_type
            )
        original[raw] -= 1
    has_external = any(
        tensor.data_location == T.EXTERNAL
        for tensor in onnx.external_data_helper._get_all_tensors(model)
    )
    # A normal inline-weight model needs no validation-only edits. Checking it
    # directly avoids duplicating every parameter before checker serialization.
    checked = copy.deepcopy(model) if preserved or has_external else model
    # Keep unknown default-domain extensions only in the validation copy under
    # an opaque domain. Standard nodes, graph topology and declared edge types
    # remain checked. The executable model keeps the source's original domain.
    unknown = standard_extensions(checked)
    if unknown:
        domain = "value_range_source_extension"
        if any(x.domain == domain for x in checked.opset_import):
            raise ValueError("Reserved validation domain already used")
        checked.opset_import.append(helper.make_opsetid(domain, 1))
        for node in unknown:
            node.domain = domain

    def external_inputs(graph: Any) -> Any:
        keep = []
        known = {v.name for v in graph.input}
        for tensor in graph.initializer:
            if tensor.data_location != T.EXTERNAL:
                keep.append(tensor)
                continue
            if tensor.name not in known:
                graph.input.append(
                    helper.make_tensor_value_info(
                        tensor.name, tensor.data_type, list(tensor.dims)
                    )
                )
                known.add(tensor.name)
        graph.ClearField("initializer")
        graph.initializer.extend(keep)
        for node in graph.node:
            for attr in node.attribute:
                if attr.type == onnx.AttributeProto.GRAPH:
                    external_inputs(attr.g)
                elif attr.type == onnx.AttributeProto.GRAPHS:
                    for child in attr.graphs:
                        external_inputs(child)

    if has_external:
        external_inputs(checked.graph)
    onnx.checker.check_model(checked, full_check=True)
    return {
        "standard_regions": "ONNX full schema/type check; external initializers represented as typed inputs",
        "preserved_source_extensions": [
            {"name": n.name, "op": n.op_type, "domain": n.domain} for n in preserved
        ],
        "extension_semantics": "not certified by the standard checker; require runtime/compiler qualification",
    }
