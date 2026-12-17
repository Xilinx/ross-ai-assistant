# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Load the product profile an entry skill hands to the template.

A profile is a plain Python file owned by a product's entry skill. It holds
that product's data -- the EP configuration doc and fields and where a config
keeps its flags, a minimal config and the settings the analysis needs, the
relevance policy and the levers worth trying, where its flag catalog lives
and whether it proposes the catalog's public flags or all of them, how it
names devices, which hand-offs it allows, the names and summary lines of its
compiler artifacts and how to run a complete compile -- and imports nothing
from the template, which therefore never carries product knowledge.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, TypeGuard

from metrics import canonical_objectives

# Module-level names every profile file defines.
REQUIRED_ATTRIBUTES: tuple[str, ...] = (
    "NAME",
    "CONFIG_DOC",
    "CONFIG_FIELDS",
    "CONFIG_FILE",
    "EXCLUDED_FLAGS",
    "NEEDS_CONSENT_FLAGS",
    "GOAL_CONFLICTS",
    "SUMMARY_FILES",
    "SUMMARY_PATTERNS",
    "PARTITION_PREFIX",
    "PARTITION_TIMER_PREFIX",
    "L2_BYTES_PER_COLUMN",
    "find_catalog",
    "catalog_not_found_hint",
    "capability_device",
    "compile_model",
    "scan_compile_errors",
    "DEVICE_ALIASES",
    "ALLOWED_HANDOFFS",
    "CONFIG_LAYOUT",
    "ANALYSIS_SETTINGS",
    "LEVERS",
    "baseline_config",
    "CATALOG_SCOPE",
    "BOARD_RUNNERS",
    "BOARD_RUNNER_HINT",
    "board_runner_options",
)

# What each data name must hold; the functions must be callable.
_DATA_TYPES: dict[str, tuple[type | tuple[type, ...], str]] = {
    "NAME": (str, "a string"),
    "CONFIG_DOC": (str, "a string"),
    "CONFIG_FIELDS": ((list, tuple), "a list of field dicts"),
    "CONFIG_FILE": (str, "a string"),
    "EXCLUDED_FLAGS": (Mapping, "a mapping"),
    "NEEDS_CONSENT_FLAGS": (Mapping, "a mapping"),
    "GOAL_CONFLICTS": (Mapping, "a mapping"),
    "SUMMARY_FILES": (Mapping, "a mapping"),
    "SUMMARY_PATTERNS": (Mapping, "a mapping"),
    "PARTITION_PREFIX": (str, "a string"),
    "PARTITION_TIMER_PREFIX": (str, "a string"),
    "L2_BYTES_PER_COLUMN": (int, "an int"),
    "DEVICE_ALIASES": (Mapping, "a mapping"),
    "ALLOWED_HANDOFFS": ((list, tuple), "a list or tuple of strings"),
    "CONFIG_LAYOUT": (Mapping, "a mapping"),
    "ANALYSIS_SETTINGS": (Mapping, "a mapping"),
    "LEVERS": (Mapping, "a mapping"),
    "CATALOG_SCOPE": (str, "a string"),
    "BOARD_RUNNERS": ((list, tuple), "a list of runner paths"),
    "BOARD_RUNNER_HINT": (str, "a string"),
}
_FUNCTIONS = (
    "find_catalog",
    "catalog_not_found_hint",
    "capability_device",
    "compile_model",
    "scan_compile_errors",
    "baseline_config",
    "board_runner_options",
)

# Keys of one CONFIG_FIELDS entry; ``anchor`` is the section of CONFIG_DOC to
# cite, "" for the page itself.
_FIELD_KEYS = frozenset({"name", "type", "default", "description", "anchor"})

# Keys of CONFIG_LAYOUT; ``frontend_keys`` holds a list of strings, the others
# a string. The optional ``file_flags`` holds a list of distinct non-empty
# strings.
_LAYOUT_STRINGS = ("pass_plugin", "section", "device_field")
_LAYOUT_KEYS = frozenset({*_LAYOUT_STRINGS, "frontend_keys"})
_LAYOUT_OPTIONAL_KEYS = frozenset({"file_flags"})

# Keys of one LEVERS entry; ``objectives`` and ``values`` hold non-empty lists,
# ``reason`` a non-empty string. The optional ``device_values`` maps non-empty
# device IDs to non-empty lists, the optional ``exhaust`` and ``alone`` are
# bools, and the optional ``exhaust_misses`` of an ``exhaust`` lever is a
# positive int.
_LEVER_KEYS = frozenset({"objectives", "values", "reason"})
_LEVER_OPTIONAL_KEYS = frozenset(
    {"device_values", "exhaust", "exhaust_misses", "alone"}
)

# The values of CATALOG_SCOPE: a product proposes from the public flags of its
# catalog page, or from all of them.
CATALOG_SCOPES: tuple[str, ...] = ("public", "all")

# The pass summaries a compile writes: the partitioner's and the final one.
SUMMARY_FILE_KEYS = frozenset({"preliminary", "final"})

# The summary lines the template reads. Each pattern captures one number,
# except ``gops`` (GOPs and their percentage) and ``threshold`` (the threshold
# percentage and the subgraph count below it).
SUMMARY_PATTERN_KEYS = frozenset(
    {
        "gops",
        "threshold",
        "offloaded_ops",
        "offloaded_gops",
        "offloaded_ops_pct",
        "offloaded_gops_pct",
        "model_ops",
        "npu_partitions",
        "cpu_partitions",
    }
)
# The groups the template reads from each summary pattern; one when unlisted.
_PATTERN_GROUPS = {"gops": 2, "threshold": 2}


class ProfileError(RuntimeError):
    """A product profile file is missing, does not import, or is malformed."""


@dataclass(frozen=True)
class ConfigField:
    """One documented compiler configuration field; ``path`` is the doc URL to
    cite."""

    name: str
    type: str
    default: Any
    description: str
    path: str


@dataclass(frozen=True)
class ConfigLayout:
    """Where a product's config keeps its flags.

    The flags are the ``section`` dict of the pass whose ``plugin`` is
    ``pass_plugin``. In that dict, ``device_field`` names the device and
    ``frontend_keys`` the entries holding frontend flag tokens, canonical key
    first. ``file_flags`` names the frontend flags whose value is a file path
    (without the frontend key); a product that has none leaves it out.
    """

    pass_plugin: str
    section: str
    device_field: str
    frontend_keys: tuple[str, ...]
    file_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Lever:
    """A flag worth trying for ``objectives``: the ``values`` to try, in that
    order, and the ``reason`` why. ``device_values`` replaces ``values`` for
    a device ID (lower case) whose range differs. An ``exhaust`` lever holds
    off the no-improvement limit until each of its values is tried, or, with
    ``exhaust_misses``, until that many iterations in a row that changed its
    flag did not become the new best (``Ledger.misses``). An
    ``alone`` lever is only ever proposed by itself: an iteration that changes
    its flag changes no other flag of its base."""

    objectives: tuple[str, ...]
    values: tuple[Any, ...]
    reason: str
    device_values: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    exhaust: bool = False
    alone: bool = False
    exhaust_misses: int | None = None

    def values_for(self, device: str) -> tuple[Any, ...]:
        """The values to try on *device*, in order."""
        return self.device_values.get(device.lower(), self.values)


@dataclass(frozen=True)
class ProductProfile:
    name: str
    config_doc: str
    config_fields: tuple[ConfigField, ...]
    config_file: str
    excluded_flags: Mapping[str, str]
    needs_consent_flags: Mapping[str, str]
    goal_conflicts: Mapping[str, tuple[str, ...]]
    summary_files: Mapping[str, str]
    summary_patterns: Mapping[str, re.Pattern[str]]
    partition_prefix: str
    partition_timer_prefix: str
    l2_bytes_per_column: int
    find_catalog: Callable[[], Path | None]
    catalog_not_found_hint: Callable[[], str]
    capability_device: Callable[[str], str]
    compile_model: Callable[[Path, Path, Path, bool], None]
    scan_compile_errors: Callable[[Path], list[str]]
    device_aliases: Mapping[str, str]
    allowed_handoffs: tuple[str, ...]
    config_layout: ConfigLayout
    analysis_settings: Mapping[str, Any]
    levers: Mapping[str, Lever]
    baseline_config: Callable[[str], dict[str, Any]]
    catalog_scope: str
    # The board runners a run may use without the user supplying one, as
    # absolute paths; what a runner needs to reach a device; and what to tell
    # a user whose runner lacks it.
    board_runners: tuple[Path, ...]
    board_runner_options: Callable[[str], tuple[str, ...]]
    board_runner_hint: str
    # The flag values the EP sets before it calls the compiler, which the fast
    # capability probe has to set itself because it calls the compiler
    # directly; a value the config sets wins.
    capability_settings: Mapping[str, Any] = field(default_factory=dict)
    # Hand-offs the template itself offers (not orchestrator descriptors).
    # Absent TEMPLATE_HANDOFFS in the profile file means ().
    template_handoffs: tuple[str, ...] = ()

    def resolve_device(self, device: str) -> str:
        """The device ID *device* stands for: the alias target of a shorthand,
        matched ignoring case, else *device* itself, stripped."""
        device = device.strip()
        return self.device_aliases.get(device.lower(), device)


def _import(path: Path) -> ModuleType:
    name = f"_compiler_options_profile_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ProfileError(f"product profile {path} cannot be imported")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        del sys.modules[name]
        raise ProfileError(
            f"product profile {path} cannot be imported: {type(exc).__name__}: {exc}"
        ) from exc
    return module


def _check_types(module: ModuleType, path: Path) -> None:
    for attr, (kind, what) in _DATA_TYPES.items():
        value = getattr(module, attr)
        if not isinstance(value, kind) or isinstance(value, bool):
            raise ProfileError(
                f"product profile {path}: {attr} must be {what}, "
                f"got {type(value).__name__}"
            )
    for attr in _FUNCTIONS:
        value = getattr(module, attr)
        if not callable(value):
            raise ProfileError(
                f"product profile {path}: {attr} must be callable, "
                f"got {type(value).__name__}"
            )


def _check_keys(
    attr: str, value: Mapping[str, Any], keys: frozenset[str], path: Path
) -> None:
    if set(value) != keys:
        raise ProfileError(
            f"product profile {path}: {attr} needs exactly the keys "
            f"{sorted(keys)}, got {sorted(value)}"
        )
    bad = sorted(key for key, item in value.items() if not isinstance(item, str))
    if bad:
        raise ProfileError(f"product profile {path}: {attr} {bad} must be strings")


def _reasons(attr: str, value: Mapping[Any, Any], path: Path) -> dict[str, str]:
    bad = sorted(
        repr(flag)
        for flag, reason in value.items()
        if not isinstance(flag, str)
        or not isinstance(reason, str)
        or not reason.strip()
    )
    if bad:
        raise ProfileError(
            f"product profile {path}: {attr} {', '.join(bad)} must "
            "map a flag name to a non-empty reason string"
        )
    return dict(value)


def _goal_conflicts(value: Mapping[Any, Any], path: Path) -> dict[str, tuple[str, ...]]:
    # A bare str is rejected: set("offload") would be a set of letters.
    bad = sorted(
        repr(flag)
        for flag, goals in value.items()
        if not isinstance(flag, str)
        or not isinstance(goals, (list, tuple))
        or not goals
        or not all(isinstance(goal, str) and goal for goal in goals)
    )
    if bad:
        raise ProfileError(
            f"product profile {path}: GOAL_CONFLICTS {', '.join(bad)} must map "
            "a flag name to a non-empty tuple of objective names"
        )
    return {flag: tuple(canonical_objectives(goals)) for flag, goals in value.items()}


def _patterns(module: ModuleType, path: Path) -> dict[str, re.Pattern[str]]:
    raw: Mapping[str, str] = module.SUMMARY_PATTERNS
    _check_keys("SUMMARY_PATTERNS", raw, SUMMARY_PATTERN_KEYS, path)
    compiled: dict[str, re.Pattern[str]] = {}
    for key, pattern in raw.items():
        try:
            compiled[key] = re.compile(pattern)
        except re.error as exc:
            raise ProfileError(
                f"product profile {path}: SUMMARY_PATTERNS[{key!r}] is not a "
                f"regular expression: {exc}"
            ) from exc
        groups = _PATTERN_GROUPS.get(key, 1)
        if compiled[key].groups < groups:
            raise ProfileError(
                f"product profile {path}: SUMMARY_PATTERNS[{key!r}] needs "
                f"{groups} capture group(s), got {compiled[key].groups}"
            )
    return compiled


def _field(config_doc: str, entry: Any, path: Path) -> ConfigField:
    if not isinstance(entry, dict) or set(entry) != _FIELD_KEYS:
        raise ProfileError(
            f"product profile {path}: every CONFIG_FIELDS entry needs "
            f"exactly the keys {sorted(_FIELD_KEYS)}, got {entry!r}"
        )
    for key in ("name", "type", "description", "anchor"):
        value = entry[key]
        if not isinstance(value, str) or (key in ("name", "type") and not value):
            raise ProfileError(
                f"product profile {path}: CONFIG_FIELDS entry {entry!r}: {key!r} "
                f"must be a{' non-empty' if key in ('name', 'type') else ''} "
                f"string, got {value!r}"
            )
    anchor = entry["anchor"]
    return ConfigField(
        name=entry["name"],
        type=entry["type"],
        default=entry["default"],
        description=entry["description"],
        path=f"{config_doc}#{anchor}" if anchor else config_doc,
    )


def _config_file(name: str, path: Path) -> str:
    if name in ("", ".", "..") or Path(name).name != name or "\\" in name:
        raise ProfileError(
            f"product profile {path}: CONFIG_FILE must be a plain file name, "
            f"got {name!r}"
        )
    return name


def _strings(value: Any) -> tuple[str, ...] | None:
    """*value* as a tuple if it is a list or tuple of strings, else None."""
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return tuple(value)
    return None


def _device_aliases(aliases: Mapping[Any, Any], path: Path) -> dict[str, str]:
    for short, device in aliases.items():
        if not all(isinstance(text, str) and text for text in (short, device)):
            raise ProfileError(
                f"product profile {path}: DEVICE_ALIASES must map non-empty "
                f"strings to non-empty strings, got {short!r}: {device!r}"
            )
    return {short.lower(): device for short, device in aliases.items()}


def _allowed_handoffs(handoffs: Any, path: Path) -> tuple[str, ...]:
    names = _strings(handoffs)
    if names is None:
        raise ProfileError(
            f"product profile {path}: ALLOWED_HANDOFFS must be a list or tuple "
            f"of strings, got {handoffs!r}"
        )
    return names


def _template_handoffs(handoffs: Any, path: Path) -> tuple[str, ...]:
    """Optional TEMPLATE_HANDOFFS: () when absent; else a tuple of skill names.

    Kept separate from ALLOWED_HANDOFFS because decide.py check refuses an
    allowed name without an orchestrator descriptor, and these have none.
    The product profile supplies the names (they match installed skill
    directories); this loader does not hardcode them, so the template stays
    product-neutral.
    """
    if handoffs is None:
        return ()
    names = _strings(handoffs)
    if names is None:
        raise ProfileError(
            f"product profile {path}: TEMPLATE_HANDOFFS must be a list or tuple "
            f"of strings, got {handoffs!r}"
        )
    bad = [n for n in names if not n or "/" in n or "\\" in n or n != n.strip()]
    if bad:
        raise ProfileError(
            f"product profile {path}: TEMPLATE_HANDOFFS has invalid "
            f"name(s) {bad}: each must be a non-empty skill directory name"
        )
    return names


def _config_layout(layout: Mapping[Any, Any], path: Path) -> ConfigLayout:
    frontend_keys = _strings(layout.get("frontend_keys"))
    file_flags = _strings(layout.get("file_flags", ()))
    keys = set(layout)
    if (
        not _LAYOUT_KEYS <= keys <= _LAYOUT_KEYS | _LAYOUT_OPTIONAL_KEYS
        or not all(isinstance(layout[key], str) for key in _LAYOUT_STRINGS)
        or not frontend_keys
        or len(set(frontend_keys)) != len(frontend_keys)
        or file_flags is None
        or not all(file_flags)
        or len(set(file_flags)) != len(file_flags)
    ):
        raise ProfileError(
            f"product profile {path}: CONFIG_LAYOUT needs the keys "
            f"{sorted(_LAYOUT_KEYS)}, and may have {sorted(_LAYOUT_OPTIONAL_KEYS)}, "
            f"with string values, frontend_keys a non-empty list of distinct "
            f"strings and file_flags a list of distinct non-empty strings, "
            f"got {layout!r}"
        )
    return ConfigLayout(
        pass_plugin=layout["pass_plugin"],
        section=layout["section"],
        device_field=layout["device_field"],
        frontend_keys=frontend_keys,
        file_flags=file_flags,
    )


def _analysis_settings(
    settings: Mapping[Any, Any], path: Path, attr: str = "ANALYSIS_SETTINGS"
) -> dict[str, Any]:
    if not isinstance(settings, Mapping):
        raise ProfileError(
            f"product profile {path}: {attr} must be a mapping, "
            f"got {type(settings).__name__}"
        )
    for name, value in settings.items():
        if not (isinstance(name, str) and name):
            raise ProfileError(
                f"product profile {path}: {attr} must map non-empty "
                f"strings to values, got {name!r}: {value!r}"
            )
    return dict(settings)


def _value_list(values: Any) -> TypeGuard[list[Any] | tuple[Any, ...]]:
    return isinstance(values, (list, tuple)) and bool(values)


def _device_values(entry: Mapping[str, Any]) -> dict[str, tuple[Any, ...]] | None:
    """The entry's ``device_values`` by lower-case device ID, ``{}`` when it
    has none, ``None`` when it is malformed."""
    if "device_values" not in entry:
        return {}
    raw = entry["device_values"]
    if not (isinstance(raw, dict) and raw) or not all(
        isinstance(device, str) and device and _value_list(values)
        for device, values in raw.items()
    ):
        return None
    return {device.lower(): tuple(values) for device, values in raw.items()}


def _lever(name: Any, entry: Any, path: Path) -> Lever:
    fields = entry if isinstance(entry, dict) else {}
    objectives = _strings(fields.get("objectives"))
    values, reason = fields.get("values"), fields.get("reason")
    device_values = _device_values(fields)
    exhaust = fields.get("exhaust", False)
    alone = fields.get("alone", False)
    misses = fields.get("exhaust_misses")
    if (
        not (isinstance(name, str) and name)
        or not _LEVER_KEYS <= set(fields) <= _LEVER_KEYS | _LEVER_OPTIONAL_KEYS
        or not objectives
        or not all(objectives)
        or not _value_list(values)
        or not (isinstance(reason, str) and reason)
        or device_values is None
        or not isinstance(exhaust, bool)
        or not isinstance(alone, bool)
        or not (
            misses is None
            or (
                exhaust
                and isinstance(misses, int)
                and not isinstance(misses, bool)
                and misses > 0
            )
        )
    ):
        raise ProfileError(
            f"product profile {path}: LEVERS must map non-empty strings to dicts "
            f"with the keys {sorted(_LEVER_KEYS)} and optionally "
            f"{sorted(_LEVER_OPTIONAL_KEYS)}, where objectives is a non-empty "
            f"list of non-empty strings, values a non-empty list, reason a "
            f"non-empty string, device_values a non-empty dict of non-empty "
            f"device IDs to non-empty lists, exhaust and alone bools and "
            f"exhaust_misses a positive int of an exhaust lever, got "
            f"{name!r}: {entry!r}"
        )
    return Lever(
        objectives=tuple(canonical_objectives(objectives)),
        values=tuple(values),
        reason=reason,
        device_values=device_values,
        exhaust=exhaust,
        alone=alone,
        exhaust_misses=misses,
    )


def _levers(levers: Mapping[Any, Any], path: Path) -> dict[str, Lever]:
    return {name: _lever(name, entry, path) for name, entry in levers.items()}


def _catalog_scope(scope: str, path: Path) -> str:
    if scope not in CATALOG_SCOPES:
        raise ProfileError(
            f"product profile {path}: CATALOG_SCOPE must be one of "
            f"{', '.join(map(repr, CATALOG_SCOPES))}, got {scope!r}"
        )
    return scope


def _board_runners(runners: Any, path: Path) -> tuple[Path, ...]:
    """*runners* as absolute paths, a relative one against the profile's
    directory: an entry skill ships its runner next to its profile."""
    names = _strings(runners)
    if names is None or not all(names):
        raise ProfileError(
            f"product profile {path}: BOARD_RUNNERS must be a list of non-empty "
            f"paths, got {runners!r}"
        )
    return tuple(path.parent.absolute() / name for name in names)


def load_profile(path: str | Path) -> ProductProfile:
    """Import the profile file at *path* and check it defines every required name."""
    path = Path(path)
    if not path.is_file():
        raise ProfileError(f"product profile {path} does not exist")
    module = _import(path)
    missing = [attr for attr in REQUIRED_ATTRIBUTES if not hasattr(module, attr)]
    if missing:
        raise ProfileError(f"product profile {path} lacks {', '.join(missing)}")
    _check_types(module, path)
    _check_keys("SUMMARY_FILES", module.SUMMARY_FILES, SUMMARY_FILE_KEYS, path)
    config_doc = module.CONFIG_DOC
    return ProductProfile(
        name=module.NAME,
        config_doc=config_doc,
        config_fields=tuple(
            _field(config_doc, entry, path) for entry in module.CONFIG_FIELDS
        ),
        config_file=_config_file(module.CONFIG_FILE, path),
        excluded_flags=_reasons("EXCLUDED_FLAGS", module.EXCLUDED_FLAGS, path),
        needs_consent_flags=_reasons(
            "NEEDS_CONSENT_FLAGS", module.NEEDS_CONSENT_FLAGS, path
        ),
        goal_conflicts=_goal_conflicts(module.GOAL_CONFLICTS, path),
        summary_files=module.SUMMARY_FILES,
        summary_patterns=_patterns(module, path),
        partition_prefix=module.PARTITION_PREFIX,
        partition_timer_prefix=module.PARTITION_TIMER_PREFIX,
        l2_bytes_per_column=module.L2_BYTES_PER_COLUMN,
        find_catalog=module.find_catalog,
        catalog_not_found_hint=module.catalog_not_found_hint,
        capability_device=module.capability_device,
        compile_model=module.compile_model,
        scan_compile_errors=module.scan_compile_errors,
        device_aliases=_device_aliases(module.DEVICE_ALIASES, path),
        allowed_handoffs=_allowed_handoffs(module.ALLOWED_HANDOFFS, path),
        config_layout=_config_layout(module.CONFIG_LAYOUT, path),
        analysis_settings=_analysis_settings(module.ANALYSIS_SETTINGS, path),
        levers=_levers(module.LEVERS, path),
        baseline_config=module.baseline_config,
        catalog_scope=_catalog_scope(module.CATALOG_SCOPE, path),
        board_runners=_board_runners(module.BOARD_RUNNERS, path),
        board_runner_options=module.board_runner_options,
        board_runner_hint=module.BOARD_RUNNER_HINT,
        capability_settings=_analysis_settings(
            getattr(module, "CAPABILITY_SETTINGS", {}), path, "CAPABILITY_SETTINGS"
        ),
        template_handoffs=_template_handoffs(
            getattr(module, "TEMPLATE_HANDOFFS", None), path
        ),
    )
