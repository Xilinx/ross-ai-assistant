# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Keep explicit caller placement targets intact through model rewriting."""
from __future__ import annotations

import hashlib
from typing import Any


def bind(model: Any, names: Any) -> dict[str, bytes]:
    if names is None:
        return {}
    if not isinstance(names, (list, tuple)) or any(
        not isinstance(name, str) or not name for name in names
    ):
        raise ValueError("Preserved node names must be a list of nonempty strings")
    if len(set(names)) != len(names):
        raise ValueError("Duplicate preserved node name")
    result = {}
    for name in names:
        nodes = [node for node in model.graph.node if node.name == name]
        if len(nodes) != 1:
            raise ValueError(f"Preserved node name is missing or ambiguous: {name}")
        result[name] = nodes[0].SerializeToString()
    return result


def verify(model: Any, bindings: dict[str, bytes]) -> None:
    actual = bind(model, list(bindings))
    for name, definition in bindings.items():
        if actual[name] != definition:
            raise ValueError(f"Rewrite changed explicitly preserved node: {name}")


def receipt(bindings: dict[str, bytes]) -> list[dict[str, str]]:
    return [
        {"name": name, "node_sha256": hashlib.sha256(definition).hexdigest()}
        for name, definition in sorted(bindings.items())
    ]
