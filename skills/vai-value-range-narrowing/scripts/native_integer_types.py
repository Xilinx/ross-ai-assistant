# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Choose explicitly supported native types using the plan's existing proofs.

This is a target preference, not an input contract or a compiler range hint.
Only pointwise operations and selections whose changed ports have independent
representability proofs are eligible. Reductions require accumulator reasoning
and are deliberately excluded.
"""

from __future__ import annotations

import copy
from typing import Any

from onnx import TensorProto as T
from onnx import defs
from range_analysis import INT_TYPES
from rewrite_plan import allowed, binding

SUPPORTED = {
    "Add",
    "Sub",
    "Mul",
    "Div",
    "Mod",
    "Clip",
    "Gather",
    "GatherElements",
    "Where",
}
NATIVE_BOUNDS = {
    T.DataType.Name(dtype).lower(): bounds
    for dtype, bounds in INT_TYPES.items()
    if dtype != T.BOOL and bounds[1] <= 2**32 - 1
}


def prefer_native_integer_types(
    plan: dict[str, Any], preferences: dict[str, list[str]]
) -> dict[str, Any]:
    """Return a new plan, retaining int32 when a preferred type lacks a proof."""
    if not isinstance(preferences, dict):
        raise ValueError(
            "Native integer preferences must be an operator-to-types object"
        )
    for op, names in preferences.items():
        if op not in SUPPORTED or not isinstance(names, list) or not names:
            raise ValueError(f"Unsupported native integer preference for {op}")
        for name in names:
            if not isinstance(name, str):
                raise ValueError("Native integer type names must be strings")
            try:
                T.DataType.Value(name.upper())
            except ValueError as exc:
                raise ValueError(f"Unknown native integer type {name}") from exc
            if name.lower() not in NATIVE_BOUNDS:
                raise ValueError(
                    f"Not a native integer type of at most 32 bits: {name}"
                )
    result = copy.deepcopy(plan)
    result.setdefault("policy", {})["native_integer_preferences"] = preferences
    if "after_pre_rewrites" in result:
        result["after_pre_rewrites"] = prefer_native_integer_types(
            result["after_pre_rewrites"], preferences
        )
    for recipe in result["recipes"]:
        ident = recipe["node"]
        op = ident["op_type"]
        if (
            op not in preferences
            or ident["domain"] not in ("", "ai.onnx")
            or recipe["operation"] != "retarget_integer_ports"
            or recipe["status"] != "proven"
            or recipe.get("requires")
            or recipe.get("fixed_outputs")
        ):
            continue
        schema = defs.get_schema(op, result["source"]["opsets"].get("", 1), "")
        variable = binding(schema, 0, output=True)
        ports = [
            port
            for port in recipe["ports"]
            if binding(schema, port["port"], output=port["direction"] == "output")
            == variable
        ]
        if not ports or not any(port["direction"] == "output" for port in ports):
            continue
        for name in preferences[op]:
            lo, hi = NATIVE_BOUNDS[name.lower()]
            if f"tensor({name.lower()})" not in allowed(schema, variable):
                continue
            if any(
                port.get("range", {}).get("min") is None
                or port.get("range", {}).get("max") is None
                or port["range"]["min"] < lo
                or port["range"]["max"] > hi
                for port in ports
            ):
                continue
            if any(
                not lo <= literal["scalar"] <= hi
                for literal in recipe.get("constant_inputs", [])
            ):
                continue
            keys = {(port["direction"], port["port"]) for port in ports}
            for port in ports:
                port["type"] = name.lower()
            for edge in recipe["boundary_casts"]:
                at = edge["at"]
                if ("input", at.get("input")) in keys:
                    edge["to"] = name.lower()
                elif ("output", at.get("output")) in keys:
                    edge["from"] = name.lower()
            for literal in recipe.get("constant_inputs", []):
                literal["type"] = name.lower()
            recipe["native_type_proof"] = (
                "The recipe's data-port proofs establish the selected "
                "schema-supported type, including selected-value proofs where applicable; index ports keep their independent types."
            )
            break
    return result
