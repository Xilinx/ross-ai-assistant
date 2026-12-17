#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Shared helpers for the Versal RTL design advisories scripts.

The registry (references/advisories.yaml) is written in a restricted YAML
subset so the scripts need only the Python standard library:

* top-level ``key: value`` pairs and one ``advisories:`` list of mappings
* scalars: plain words, or double-quoted strings without escapes
* inline lists: ``[a, "b, c", d]`` (commas only inside double-quoted items)
* folded blocks: ``key: >-`` followed by more-indented lines, joined by spaces
* ``#`` comment lines and blank lines

PyYAML is used when it is installed; ``load_registry(force_builtin=True)``
always uses the built-in parser (validate_registry.py checks both agree).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REGISTRY_PATH = SKILL_DIR / "references" / "advisories.yaml"
SCHEMA_PATH = SKILL_DIR / "references" / "findings-schema.json"

CATEGORIES = ["dsp", "dspcplx", "memory", "carry", "style", "timing", "bram_safety", "migration"]
CATEGORY_LABELS = {
    "dsp": "DSP inference",
    "dspcplx": "DSPCPLX cascade",
    "memory": "Memory inference",
    "carry": "Carry chain / arithmetic",
    "style": "Coding style",
    "timing": "Timing / constraints",
    "bram_safety": "BRAM safety",
    "migration": "UltraScale+ to Versal migration",
}
SEVERITIES = ["HIGH", "MEDIUM", "LOW"]
STATUSES = ["FINDING", "PASS", "SKIPPED", "NOT_VERIFIED"]
DETECT_MODES = ["rtl", "hls", "synth", "rtl+synth", "impl", "context"]
APPLICABILITY_KEYS = ["always", "dsp", "dspcplx", "memory", "uram", "hls", "vhdl", "fsm", "migration"]
VERSAL_PART_PREFIXES = ("xcvc", "xcve", "xcvm", "xcvp", "xcvh", "xcvn", "xqvc", "xqve", "xqvm", "xqvp")

_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):(?:\s+(.*))?$")


def _scalar(text: str):
    text = text.strip()
    if text.startswith('"') and text.endswith('"') and len(text) >= 2:
        return text[1:-1]
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_scalar(item) for item in _split_list(inner)]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def _split_list(inner: str) -> list[str]:
    items, buf, quoted = [], [], False
    for ch in inner:
        if ch == '"':
            quoted = not quoted
        if ch == "," and not quoted:
            items.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    items.append("".join(buf))
    return items


def _parse_builtin(text: str) -> dict:
    lines = text.splitlines()
    root: dict = {}
    current: dict | None = None
    in_list = False
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        body = stripped
        if body.startswith("- "):
            if not in_list:
                raise ValueError(f"line {i + 1}: list item outside a list")
            current = {}
            root["advisories"].append(current)
            body = body[2:].strip()
            indent += 2
        m = _KEY_RE.match(body)
        if not m:
            raise ValueError(f"line {i + 1}: cannot parse {raw!r}")
        key, value = m.group(1), (m.group(2) or "").strip()
        target = current if (in_list and indent > 0) else root
        if indent == 0:
            in_list = False
            current = None
            target = root
        if value in (">-", ">"):
            parts = []
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if nxt.strip() == "":
                    j += 1
                    continue
                nindent = len(nxt) - len(nxt.lstrip(" "))
                if nindent <= indent:
                    break
                parts.append(nxt.strip())
                j += 1
            target[key] = " ".join(parts)
            i = j
            continue
        if value == "" and indent == 0:
            root[key] = []
            in_list = True
            i += 1
            continue
        target[key] = _scalar(value)
        i += 1
    return root


def load_registry(path: Path | None = None, force_builtin: bool = False) -> dict:
    """Return the parsed registry ({'advisories': [...], ...})."""
    text = Path(path or REGISTRY_PATH).read_text(encoding="utf-8")
    if not force_builtin:
        try:
            import yaml  # type: ignore

            data = yaml.safe_load(text)
            if isinstance(data, dict):
                return data
        except ImportError:
            pass
    return _parse_builtin(text)


def advisories_by_id(registry: dict) -> dict:
    return {a["id"]: a for a in registry["advisories"]}


def short_id(adv_id: str) -> str:
    return adv_id.split("-", 1)[1] if "-" in adv_id else adv_id


def is_versal_part(part: str | None) -> bool | None:
    if not part:
        return None
    return part.lower().startswith(VERSAL_PART_PREFIXES)


def read_json(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")
