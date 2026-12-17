#!/usr/bin/env python3
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Apply proven local narrowing recipes to a new ONNX model, preserving its ABI."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import onnx
from graph_order import captured_values, order_nested_graphs, stable_node_order
from model_validation import validate_rewrite
from onnx import TensorProto as T
from onnx import helper, numpy_helper
from range_analysis import INT_TYPES, VIEWS, load_model

__all__ = ["apply_plan", "captured_values", "main"]


def select_applicable_recipes(plan: Any, g: Any, node_names: Any = None) -> Any:
    """Share actual emission eligibility with optional application policies."""
    selected = {}
    skipped = []
    from complete_slot_scatter import preserved_schema_indices
    from shape_controls import exclusive_shape_controls

    native_schema_indices = preserved_schema_indices(g)
    preserved_native_schema_indices = []
    structural_controls = exclusive_shape_controls(g)
    from target_shapes import preserved_dynamic_regions

    identity = plan.get("policy", {}).get("target_profile")
    target_preserved = (
        preserved_dynamic_regions(g, plan["recipes"], identity["definition"])
        if identity is not None
        else {}
    )
    preserved_target = []
    preserved_controls = []
    for recipe in plan["recipes"]:
        if recipe.get("requires") or recipe["status"] != "proven":
            skipped.append(recipe["id"])
            continue
        ident = recipe["node"]
        index = ident["index"]
        if node_names is not None and ident["name"] not in node_names:
            continue
        if g.identity(index) != ident:
            raise ValueError(f"Node identity changed: {index}")
        node = g.nodes[index]
        if node.op_type == "OneHot" and node.domain in ("", "ai.onnx"):
            skipped.append(recipe["id"])
            continue
        if index in native_schema_indices:
            preserved_native_schema_indices.append(recipe["id"])
            continue
        if index in structural_controls:
            preserved_controls.append(recipe["id"])
            continue
        if index in target_preserved:
            preserved_target.append(recipe["id"])
            continue
        selected[index] = recipe
    return {
        "selected": selected,
        "skipped": skipped,
        "preserved_controls": preserved_controls,
        "preserved_native_schema_indices": preserved_native_schema_indices,
        "native_schema_indices": native_schema_indices,
        "preserved_target": preserved_target,
        "target_preserved": target_preserved,
    }


def apply_plan(
    source: Any,
    plan: Any,
    output: Any,
    external_data_dir: Any = None,
    assume_defined: Any = False,
    node_names: Any = None,
    external_data_mode: Any = "reference",
    application_context: Any = None,
    assume_no_nan_topk: bool = False,
    preserve_node_names: Any = None,
) -> Any:
    if external_data_mode not in {"reference", "copy", "symlink", "bind"}:
        raise ValueError("Unknown external-data mode")
    if plan.get("policy", {}).get("target_profile") is not None:
        from target_profile import validate_profile_identity

        validate_profile_identity(plan["policy"]["target_profile"])
    source_base = (
        Path(external_data_dir)
        if external_data_dir
        else Path(source).parent
        if not isinstance(source, onnx.ModelProto)
        else Path.cwd()
    )
    output = Path(output)
    g = load_model(source, external_data_dir=external_data_dir)
    from preserved_nodes import bind, verify
    from preserved_nodes import receipt as preserved_receipt

    protected = bind(g.model, preserve_node_names)
    if plan["schema_version"] != "integer-narrowing-plan/v1":
        raise ValueError("Unsupported plan schema")
    if g.source_sha256 != plan["source"]["sha256"]:
        raise ValueError("Source digest differs from plan")
    if plan["policy"]["assume_defined_integer_behavior"] and not assume_defined:
        raise ValueError("Plan requires the explicit defined-integer-behavior contract")
    if g.external_proofs != plan["source"].get("external_constants", []):
        raise ValueError("Proof-relevant external constants changed since analysis")
    if output.exists():
        raise FileExistsError(output)
    from cpu_schema_bindings import validate_cpu_schema_bindings

    cpu_bindings = validate_cpu_schema_bindings(
        plan, g, application_context, assume_defined
    )
    if cpu_bindings is not None and node_names is not None:
        raise ValueError("CPU binding policy requires the selected whole plan")
    from topk_windows import validate as validate_topk_stage

    validate_topk_stage(plan, g, assume_no_nan_topk)
    if plan.get("pre_rewrites"):
        if (
            any(
                r["operation"]
                in {
                    "filtered_additive_scatter",
                    "guarded_coordinate_observation",
                    "complete_slot_scatter",
                }
                for r in plan["pre_rewrites"]
            )
            and not plan["policy"]["assume_defined_integer_behavior"]
        ):
            raise ValueError(
                "Filtered scatter requires the defined-integer-behavior contract"
                if any(
                    r["operation"] == "filtered_additive_scatter"
                    for r in plan["pre_rewrites"]
                )
                else "Complete slot scatter requires the defined-integer-behavior contract"
                if any(
                    r["operation"] == "complete_slot_scatter"
                    for r in plan["pre_rewrites"]
                )
                else "Guarded coordinates require the defined-integer-behavior contract"
            )
        if node_names is not None:
            raise ValueError("Composite observations require the whole plan")
        from observation_rewrites import apply_pre_rewrites

        virtual = apply_pre_rewrites(g, plan["pre_rewrites"])
        verify(virtual, protected)
        result = apply_plan(
            virtual,
            plan["after_pre_rewrites"],
            output,
            source_base,
            assume_defined,
            external_data_mode=external_data_mode,
            application_context=application_context,
            assume_no_nan_topk=assume_no_nan_topk,
            preserve_node_names=preserve_node_names,
        )
        result["pre_rewrites"] = plan["pre_rewrites"]
        result["original_source_sha256"] = g.source_sha256
        if cpu_bindings is not None:
            result["cpu_schema_bindings"] = cpu_bindings
        return result
    from logical_representations import validate_logical_representations

    validate_logical_representations(plan, g)
    eligibility = select_applicable_recipes(plan, g, node_names)
    selected = eligibility["selected"]
    preserved_placement_recipes = [
        recipe["id"]
        for index, recipe in selected.items()
        if g.nodes[index].name in protected
    ]
    selected = {
        index: recipe
        for index, recipe in selected.items()
        if g.nodes[index].name not in protected
    }
    skipped = eligibility["skipped"]
    preserved_controls = eligibility["preserved_controls"]
    preserved_native_schema_indices = eligibility["preserved_native_schema_indices"]
    native_schema_indices = eligibility["native_schema_indices"]
    preserved_target = eligibility["preserved_target"]
    target_preserved = eligibility["target_preserved"]
    logical_i32_outputs = {
        r["node"]["outputs"][p["port"]]
        for r in selected.values()
        if r.get("logical_representation", {}).get("type") == "int32"
        for p in r["ports"]
        if p["direction"] == "output"
    }
    m = copy.deepcopy(g.model)
    normalized_graph_name = None
    if not m.graph.name:
        # Some exporters omit this descriptive field, but ONNX's full checker
        # requires it. Supply a name on the new model without changing the source.
        m.graph.name = "integer_narrowed_graph"
        normalized_graph_name = m.graph.name
    old_nodes = list(m.graph.node)
    # The compiler recognizes boolean extrema from their direct Cast producer.
    # Keep that adjacency when moving numeric conversions through views.
    extremum_inputs = {
        node.input[0]
        for node in old_nodes
        if node.domain in ("", "ai.onnx")
        and node.op_type in {"ReduceMin", "ReduceMax"}
        and node.input
    }
    emission_order = stable_node_order(m.graph, captured_values)
    new = []
    initializers = list(m.graph.initializer)
    used = {x for n in old_nodes for x in [*n.input, *n.output]} | {
        x.name for x in initializers
    }
    native: dict[Any, Any] = {}
    schema_outputs: dict[Any, Any] = {}
    available = {x.name for x in m.graph.input} | {x.name for x in initializers}
    casts = {}
    literal_conversions = {}
    materialized_clip_limits = []
    runtime_inputs = {v.name for v in m.graph.input}
    counter = 0

    def fresh(label: Any) -> Any:
        nonlocal counter
        while True:
            name = f"__vr_{counter}_{label}"
            counter += 1
            if name not in used:
                used.add(name)
                return name

    def constant(value: Any, dtype: Any, label: Any) -> Any:
        name = fresh(label)
        initializers.append(
            numpy_helper.from_array(
                np.asarray(value, dtype=helper.tensor_dtype_to_np_dtype(dtype)), name
            )
        )
        available.add(name)
        return name

    def original(value: Any) -> Any:
        if not value or value in available:
            return value
        if value not in native:
            raise ValueError(f"Missing original value {value}")
        inner, dt = native[value]
        new.append(
            helper.make_node(
                "Cast", [inner], [value], to=g.types[value], name=fresh("restore")
            )
        )
        available.add(value)
        return value

    conversion_movements = []

    def convert(value: Any, dtype: Any) -> Any:
        if (
            value not in runtime_inputs
            and value in g.constants
            and g.types.get(value) in INT_TYPES
            and dtype in INT_TYPES
            and g.types.get(value) != dtype
        ):
            # Typed initializer data avoids a shared executable Cast being
            # pulled into independent kernel-required clusters. Keep the
            # source literal unchanged for wide observers and other uses.
            key = (value, dtype)
            if key not in literal_conversions:
                literal_conversions[key] = constant(
                    g.constants[value], dtype, "literal"
                )
            return literal_conversions[key]
        if value in native:
            src, source_type = native[value]
            if source_type == dtype:
                return src
            # Compose independently proven native representations directly.
            # Restoring the source ABI dtype here would recreate an int64
            # island between an unsigned producer and a signed consumer.
            # A fixed-schema result remains available in its original type.
            # Use it directly rather than making a consumer use the
            # optional native shadow. The fixed-output proof already establishes
            # exactness of that shadow; this changes representation, not facts.
            limits = schema_outputs.get(value, {})
            if (
                value in available
                and dtype in INT_TYPES
                and limits.get("min") is not None
                and limits.get("max") is not None
                and INT_TYPES[dtype][0] <= limits["min"]
                and limits["max"] <= INT_TYPES[dtype][1]
            ):
                src = value
            key = (src, dtype)
            if key not in casts:
                out = fresh("cast")
                new.append(
                    helper.make_node(
                        "Cast", [src], [out], to=dtype, name=fresh("convert")
                    )
                )
                casts[key] = out
                available.add(out)
            return casts[key]
        if g.types.get(value) != dtype and value in g.producer:
            parent = g.nodes[g.producer[value]]
            if parent.domain in ("", "ai.onnx") and parent.op_type == "Cast":
                inner_type = g.types.get(parent.input[0])
                outer_type = g.types.get(value)
                if (
                    inner_type == dtype
                    and inner_type in INT_TYPES
                    and outer_type in INT_TYPES
                ):
                    lo, hi = INT_TYPES[inner_type]
                    wide_lo, wide_hi = INT_TYPES[outer_type]
                    if wide_lo <= lo and hi <= wide_hi:
                        # An exact integer widening followed by conversion back
                        # is identity. Other users keep the original widening.
                        return convert(parent.input[0], dtype)
            if (
                parent.domain in ("", "ai.onnx")
                and parent.op_type in VIEWS
                and g.types.get(parent.input[0]) in set(INT_TYPES) | {T.BOOL}
            ):
                # Integer and boolean conversion commute with shape/order-only
                # views, including low-bit wrapping. Keep a private clone so
                # unrelated observers retain their original representation.
                clone = copy.deepcopy(parent)
                clone.name = fresh("converted_view")
                clone.input[0] = convert(parent.input[0], dtype)
                for p in range(1, len(clone.input)):
                    clone.input[p] = original(parent.input[p])
                out = fresh("view")
                clone.output[0] = out
                new.append(clone)
                native[value] = (out, dtype)
                available.add(out)
                conversion_movements.append(
                    {
                        "source_node": g.identity(g.producer[value]),
                        "source_value": value,
                        "output": out,
                        "target_dtype": T.DataType.Name(dtype).lower(),
                        "proof": "Elementwise conversion commutes with shape/order-only movement; independent source users are preserved.",
                    }
                )
                return out
        src = original(value)
        if g.types.get(value) == dtype:
            return src
        key = (src, dtype)
        if key not in casts:
            out = fresh("cast")
            new.append(
                helper.make_node("Cast", [src], [out], to=dtype, name=fresh("convert"))
            )
            casts[key] = out
            available.add(out)
        return casts[key]

    schema_index_adapter_movements = []
    scatter_index_normalizations = []
    schema_index_views: dict[tuple[str, int], str] = {}

    def schema_index(small: Any, dtype: Any) -> Any:
        # Conversion commutes with these shape/order/copy operations for every
        # element. Keep the broadcast and its compact views visible, stopping
        # before arithmetic. Private clones preserve independent observers.
        if (small, dtype) in schema_index_views:
            return schema_index_views[(small, dtype)]
        current = small
        chain = []
        for _ in range(64):
            parent = next((op for op in reversed(new) if current in op.output), None)
            if (
                parent is None
                or parent.domain not in ("", "ai.onnx")
                or parent.op_type not in VIEWS | {"Tile", "Expand"}
                or not parent.input
                or len(parent.output) != 1
            ):
                break
            chain.append(parent)
            current = parent.input[0]
        # A fixed-schema producer already has its original result available.
        # Use that result directly when its proven range fits this carrier,
        # instead of sharing an optional narrow shadow across CPU/NPU users.
        parent = next((op for op in reversed(new) if current in op.output), None)
        if (
            parent is not None
            and parent.domain in ("", "ai.onnx")
            and parent.op_type == "Cast"
            and parent.input[0] in schema_outputs
            and dtype in INT_TYPES
        ):
            value = parent.input[0]
            limits = schema_outputs[value]
            shadow_type = next(attr.i for attr in parent.attribute if attr.name == "to")
            if (
                shadow_type in INT_TYPES
                and limits.get("min") is not None
                and limits.get("max") is not None
                and max(INT_TYPES[dtype][0], INT_TYPES[shadow_type][0]) <= limits["min"]
                and limits["max"] <= min(INT_TYPES[dtype][1], INT_TYPES[shadow_type][1])
            ):
                current = value
        key = (current, dtype)
        if key not in casts:
            casts[key] = emit("Cast", [current], "schema_index", to=dtype)
        result = casts[key]
        for parent in reversed(chain):
            key = (parent.output[0], dtype)
            if key in schema_index_views:
                result = schema_index_views[key]
                continue
            kind = parent.op_type.lower()
            clone = copy.deepcopy(parent)
            clone.name = fresh("schema_index_" + kind)
            clone.input[0] = result
            out = fresh("schema_index")
            clone.output[0] = out
            new.append(clone)
            available.add(out)
            schema_index_adapter_movements.append(
                {
                    "operation": "commute_schema_index_cast_before_" + kind,
                    "native_" + kind + "_output": parent.output[0],
                    "compact_source": parent.input[0],
                    "schema_type": T.DataType.Name(dtype).lower(),
                    "schema_" + kind + "_output": out,
                    "proof": f"Elementwise Cast commutes with {parent.op_type}; preserve all other users and controls.",
                }
            )
            schema_index_views[key] = out
            result = out
        return result

    def result_name(value: Any, dtype: Any) -> Any:
        if g.types.get(value) == dtype:
            available.add(value)
            return value
        out = fresh("native")
        native[value] = (out, dtype)
        available.add(out)
        return out

    def emit(op: Any, inputs: Any, label: Any, **attrs: Any) -> Any:
        out = fresh(label)
        new.append(helper.make_node(op, inputs, [out], name=fresh(op), **attrs))
        available.add(out)
        return out

    for index in emission_order:
        old = old_nodes[index]
        n = copy.deepcopy(old)
        recipe = selected.get(index)
        for value in sorted(captured_values(n)):
            original(value)
        order_nested_graphs(n, available, captured_values)
        if recipe is None or recipe["operation"] in {
            "existing_integer_input_conversion",
            "existing_input_conversion",
        }:
            for p, value in enumerate(n.input):
                n.input[p] = original(value)
            new.append(n)
            available.update(n.output)
            for value in n.output:
                if g.types.get(value) == T.INT32:
                    native[value] = (value, T.INT32)
            continue
        if recipe["operation"] == "boundary_conversion_through_movement":
            dtype = T.DataType.Value(recipe["target_dtype"].upper())
            value = emit("Cast", [original(recipe["input"])], "boundary_cast", to=dtype)
            for pi in recipe["path"]:
                clone = copy.deepcopy(g.nodes[pi])
                clone.name = fresh("converted_movement")
                clone.input[0] = value
                for p in range(1, len(clone.input)):
                    clone.input[p] = original(clone.input[p])
                value = fresh("movement")
                clone.output[0] = value
                new.append(clone)
                available.add(value)
            new.append(
                helper.make_node("Identity", [value], list(old.output), name=old.name)
            )
            available.update(old.output)
            continue
        if recipe["operation"] == "integer_compare_via_existing_float_projection":
            port = recipe["varying_port"]
            dtype = T.DataType.Value(recipe["projection_dtype"].upper())
            shape = constant(recipe["reshape"], T.INT64, "observation_shape")
            projected = emit(
                "Reshape", [original(recipe["projection"]), shape], "observation"
            )
            n.input[port] = projected
            n.input[1 - port] = convert(old.input[1 - port], dtype)
            new.append(n)
            available.update(n.output)
            continue
        if recipe["operation"] == "gathernd_to_flat_gather":
            idx = convert(n.input[1], T.INT32)
            ext = constant(recipe["indexed_extents"], T.INT32, "extents")
            stride = constant(recipe["strides"], T.INT32, "strides")
            zero = constant(0, T.INT32, "zero")
            neg = emit("Less", [idx, zero], "negative")
            delta = emit("Where", [neg, ext, zero], "delta")
            norm = emit("Add", [idx, delta], "normalized")
            weighted = emit("Mul", [norm, stride], "weighted")
            axis = constant([-1], T.INT64, "axes")
            linear = emit("ReduceSum", [weighted, axis], "linear", keepdims=0)
            dtype = T.DataType.Value(recipe["data_type"].upper())
            data = (
                convert(n.input[0], dtype) if dtype == T.INT32 else original(n.input[0])
            )
            shape = constant(recipe["data_reshape"], T.INT64, "shape")
            flat = emit("Reshape", [data, shape], "flat_data")
            out = result_name(n.output[0], dtype)
            new.append(
                helper.make_node("Gather", [flat, linear], [out], axis=0, name=n.name)
            )
            continue
        if recipe["operation"] != "retarget_integer_ports":
            raise ValueError(f"Unknown recipe {recipe['operation']}")
        changed = {
            p["port"]: T.DataType.Value(p["type"].upper())
            for p in recipe["ports"]
            if p["direction"] == "input"
        }
        native_inputs = {
            p["port"]: T.DataType.Value(p["native_type"].upper())
            for p in recipe["ports"]
            if p["direction"] == "input" and p.get("native_type")
        }
        literals = {c["port"]: c for c in recipe.get("constant_inputs", [])}
        for p, value in enumerate(n.input):
            if p in literals:
                n.input[p] = constant(literals[p]["scalar"], changed[p], "literal")
            elif p in changed:
                if (
                    p in native_inputs
                    and value in logical_i32_outputs
                    and changed[p] == T.INT32
                    and native_inputs[p] == T.UINT16
                    and not recipe.get("logical_representation")
                ):
                    # The producer already exposes this exact logical carrier.
                    # Keep its U16 lowering obligation on the producer instead
                    # of recreating a narrow/extend pair at an index consumer.
                    n.input[p] = convert(value, T.INT32)
                elif p in native_inputs:
                    small = convert(value, native_inputs[p])
                    n.input[p] = schema_index(small, changed[p])
                else:
                    n.input[p] = convert(value, changed[p])
            else:
                n.input[p] = original(value)
        for fixed_input in recipe.get("fixed_inputs", []):
            port = fixed_input["port"]
            small = convert(old.input[port], T.INT32)
            if n.domain in ("", "ai.onnx") and n.op_type == "ScatterND":
                normalization = fixed_input.get("normalization")
                if normalization is not None:
                    extent = normalization["axis_extent"]
                    limits = fixed_input["range"]
                    data_shape = g.shapes.get(old.input[0])
                    index_shape = g.shapes.get(old.input[port])
                    if (
                        port != 1
                        or normalization["operation"] != "normalize_signed_index"
                        or normalization["carrier"] != "uint32"
                        or not data_shape
                        or not index_shape
                        or index_shape[-1] != 1
                        or not isinstance(extent, int)
                        or isinstance(extent, bool)
                        or extent != data_shape[0]
                        or not 0 < extent <= INT_TYPES[T.INT32][1]
                        or not -extent <= limits["min"] <= limits["max"] < extent
                        or g.opsets.get("", g.opsets.get("ai.onnx", 0)) < 12
                    ):
                        raise ValueError("Invalid signed ScatterND index normalization")
                    zero = constant(0, T.INT32, "index_zero")
                    one = constant(1, T.INT32, "index_one")
                    minus_one = constant(-1, T.INT32, "index_minus_one")
                    axis_extent = constant(extent, T.INT32, "index_extent")
                    # A legal index lies in [-extent, extent - 1]. Clipping
                    # its negation produces 1 exactly on the negative side.
                    negative = emit("Mul", [small, minus_one], "index_negated")
                    predicate = emit("Clip", [negative, zero, one], "index_negative")
                    offset = emit("Mul", [predicate, axis_extent], "index_offset")
                    normalized = emit("Add", [small, offset], "index_normalized")
                    small = emit("Cast", [normalized], "index_unsigned", to=T.UINT32)
                    scatter_index_normalizations.append(
                        {"node": recipe["node"], "port": port, **normalization}
                    )
                # Keep native views before the schema-only widening so the
                # backend's index conversion can fold consecutive casts.
                key = (small, T.INT64)
                if key not in casts:
                    casts[key] = emit("Cast", [small], "schema_index", to=T.INT64)
                n.input[port] = casts[key]
            else:
                n.input[port] = schema_index(small, T.INT64)
        if n.domain in ("", "ai.onnx") and n.op_type == "Clip":
            clip_dtype = changed.get(0)
            if (
                clip_dtype is not None
                and clip_dtype in INT_TYPES
                and clip_dtype != T.BOOL
            ):
                # Missing integer bounds equal the native type's endpoints.
                # Spell them out for targets whose Clip kernel needs both.
                for port, limit in enumerate(INT_TYPES[clip_dtype], start=1):
                    if len(n.input) > port and n.input[port]:
                        continue
                    while len(n.input) <= port:
                        n.input.append("")
                    n.input[port] = constant(limit, clip_dtype, "clip_limit")
                    materialized_clip_limits.append(
                        {
                            "node": recipe["node"],
                            "port": port,
                            "type": T.DataType.Name(clip_dtype).lower(),
                            "scalar": limit,
                        }
                    )
        for port in recipe["ports"]:
            if port["direction"] == "output":
                p = port["port"]
                dtype = T.DataType.Value(port["type"].upper())
                n.output[p] = result_name(old.output[p], dtype)
        for name, value in recipe["attributes"].items():
            for attr in list(n.attribute):
                if attr.name == name:
                    n.attribute.remove(attr)
            n.attribute.append(helper.make_attribute(name, value))
        if (
            n.domain in ("", "ai.onnx")
            and n.op_type == "Cast"
            and g.types.get(old.input[0]) == T.BOOL
            and old.output[0] not in extremum_inputs
            and old.input[0] in g.producer
            and g.nodes[g.producer[old.input[0]]].op_type in VIEWS
            and any(a.name == "to" and a.i in INT_TYPES for a in n.attribute)
        ):
            # Place the numeric representation before boolean movement. The
            # original view remains available to independent boolean users.
            dtype = next(a.i for a in n.attribute if a.name == "to")
            n.input[0] = convert(old.input[0], dtype)
            n.op_type = "Identity"
            del n.attribute[:]
        if (
            n.domain in ("", "ai.onnx")
            and n.op_type == "Cast"
            and g.types.get(old.input[0]) == T.INT32
            and g.types.get(old.output[0]) != T.INT32
            and any(a.name == "to" and a.i == T.INT32 for a in n.attribute)
        ):
            native[old.output[0]] = (n.input[0], T.INT32)
            continue
        new.append(n)
        available.update(n.output)
        for fixed in recipe["fixed_outputs"]:
            # Preserve the schema's int64 output and expose a private native
            # view for other recipes. The compiler still owns native lowering.
            value = old.output[fixed["port"]]
            schema_outputs[value] = fixed["native_integer_range"]
            dtype = T.DataType.Value(fixed["adapter_output_type"].upper())
            inner = emit("Cast", [value], "fixed_output", to=dtype)
            native[value] = (inner, dtype)
    for value in m.graph.output:
        original(value.name)
    live_names = {v.name for v in m.graph.output}
    live_names.update(
        value for node in old_nodes if node.name in protected for value in node.output
    )
    kept = []
    for node in reversed(new):
        if any(v in live_names for v in node.output) or node.domain not in (
            "",
            "ai.onnx",
        ):
            kept.append(node)
            live_names.update(node.input)
            live_names.update(captured_values(node))
    new = list(reversed(kept))
    m.graph.ClearField("node")
    m.graph.node.extend(new)
    m.graph.ClearField("initializer")
    m.graph.initializer.extend(initializers)
    live = available | {v for n in new for v in n.input}
    infos = [x for x in m.graph.value_info if x.name in live]
    m.graph.ClearField("value_info")
    m.graph.value_info.extend(infos)
    from topk_windows import lower as lower_topk_windows

    window_receipts = lower_topk_windows(
        m,
        [
            r["topk_window_lowering"]
            for r in selected.values()
            if "topk_window_lowering" in r
        ],
    )
    verify(m, protected)
    # Retain original external references by default. The consumer receives the
    # source directory separately; no payload copy is needed for compiler use.
    output.parent.mkdir(parents=True, exist_ok=True)
    external: list[dict[str, Any]] = []
    base = source_base
    for tensor in onnx.external_data_helper._get_all_tensors(m):
        if tensor.data_location != T.EXTERNAL:
            continue
        entry = next((x for x in tensor.external_data if x.key == "location"), None)
        if entry is None:
            raise ValueError("External tensor has no location")
        path = (base / entry.value).resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        if external_data_mode == "reference":
            external.append(
                {
                    "location": entry.value,
                    "source": str(path),
                    "destination": str(path),
                    "mode": "reference",
                }
            )
            continue
        name = (
            "weights-"
            + hashlib.sha256(str(path).encode()).hexdigest()[:20]
            + path.suffix
        )
        dest = output.parent / name
        if dest.exists() or dest.is_symlink():
            if (
                external_data_mode == "symlink"
                and dest.is_symlink()
                and dest.resolve() == path
            ):
                pass
            elif any(
                e["location"] == name and e["source"] == str(path) for e in external
            ):
                pass
            else:
                raise FileExistsError(dest)
        elif external_data_mode == "bind":
            dest.touch(exist_ok=False)
        elif external_data_mode == "symlink":
            dest.symlink_to(path)
        elif external_data_mode == "copy":
            import shutil

            shutil.copyfile(path, dest)
        else:
            raise ValueError("Unknown external-data mode")
        entry.value = name
        external.append(
            {
                "location": name,
                "source": str(path),
                "destination": str(dest.resolve()),
                "mode": external_data_mode,
            }
        )
    prop = m.metadata_props.add()
    prop.key = "integer_narrowing_source"
    prop.value = g.source_sha256
    prop = m.metadata_props.add()
    prop.key = "integer_narrowing_input_contracts"
    prop.value = json.dumps(plan["accepted_input_contracts"], sort_keys=True)
    validation = validate_rewrite(m, g.model)
    with output.open("xb") as f:
        f.write(m.SerializeToString())
    receipt = {
        "output": str(output),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "applied": [selected[i]["id"] for i in sorted(selected)],
        "skipped_conditional": skipped,
        "preserved_schema_shape_controls": preserved_controls,
        "preserved_native_schema_indices": preserved_native_schema_indices,
        "schema_index_adapter_movements": schema_index_adapter_movements,
        "scatter_index_normalizations": scatter_index_normalizations,
        "integer_conversion_movements": conversion_movements,
        "native_schema_index_preservation_reasons": native_schema_indices,
        "preserved_target_static_ports": preserved_target,
        "materialized_clip_limits": materialized_clip_limits,
        "topk_window_lowerings": window_receipts,
        "target_preservation_reasons": target_preserved,
        "validation": validation,
        "source_nodes": len(old_nodes),
        "source_node_emission_order": emission_order,
        "source_node_order_changed": emission_order != list(range(len(old_nodes))),
        "rewritten_nodes": len(new),
        "external_files": external,
        "external_data_mode": external_data_mode,
        "external_data_directory": str(
            (
                source_base if external_data_mode == "reference" else output.parent
            ).resolve()
        ),
        "target_profile": plan.get("policy", {}).get("target_profile"),
    }
    if cpu_bindings is not None:
        receipt["cpu_schema_bindings"] = cpu_bindings
    if protected:
        receipt["preserved_placement_nodes"] = preserved_receipt(protected)
        receipt["preserved_placement_recipes"] = preserved_placement_recipes
    if normalized_graph_name is not None:
        receipt["normalized_graph_name"] = normalized_graph_name
    logical = [
        {"recipe": selected[i]["id"], **selected[i]["logical_representation"]}
        for i in sorted(selected)
        if "logical_representation" in selected[i]
    ]
    if logical:
        receipt["logical_representations"] = logical
    return receipt


def main() -> Any:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--external-data-dir", type=Path)
    p.add_argument(
        "--external-data-mode",
        choices=("reference", "copy", "bind"),
        default="reference",
        help="Reuse original external data (default), copy a standalone bundle, or prepare read-only bind mounts",
    )
    p.add_argument("--assume-defined-integer-behavior", action="store_true")
    p.add_argument("--assume-no-nan-topk", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--application-context", type=Path)
    p.add_argument(
        "--preserve-node-names",
        type=Path,
        help="JSON list of original node names to retain for caller placement directives",
    )
    a = p.parse_args()
    print(
        json.dumps(
            apply_plan(
                a.source,
                json.loads(a.plan.read_text()),
                a.output,
                a.external_data_dir,
                a.assume_defined_integer_behavior,
                external_data_mode=a.external_data_mode,
                assume_no_nan_topk=a.assume_no_nan_topk,
                application_context=json.loads(a.application_context.read_text())
                if a.application_context
                else None,
                preserve_node_names=json.loads(a.preserve_node_names.read_text())
                if a.preserve_node_names
                else None,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
