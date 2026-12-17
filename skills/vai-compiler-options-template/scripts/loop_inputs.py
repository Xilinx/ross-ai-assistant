# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""The inputs one iteration of a run starts from, read and checked.

``load_inputs`` reads a run's settings, product profile, flag catalog,
findings and starting config, builds the config of iteration 0 and the
user-set flags, and finds the run's directory and ledger; it writes nothing,
and raises when an input cannot be used. ``base_state`` gives what the next
iteration changes, and ``claim_run`` claims the run's directory.
``select_flags.py`` proposes each iteration's flags from these inputs and
re-exports these names.
"""
from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from config_flags import (
    ConfigError,
    apply_flags,
    canonical_name,
    flag_section,
    flag_types,
    frontend_name_problems,
    frontend_prefix,
    read_flags,
    type_problem,
)
from flag_catalog import EXCLUDED, FlagSpec, load_catalog
from ledger import (
    LEDGER_FILE,
    RUN_SETTINGS_FILE,
    SUMMARY_FILE,
    Ledger,
    _exclusive,
    load_ledger,
    write_atomic,
)
from metrics import REGISTRY
from product_profile import ConfigLayout, ProductProfile, ProfileError, load_profile
from protected_flags import (
    ProtectedFlag,
    ProtectedFlagsError,
    protected_violations,
    same_value,
)
from run_settings import (
    RunDir,
    RunSettings,
    RunSettingsError,
    claim_run_dir,
    find_run_dir,
    load_run_settings,
    read_strict_json,
    run_identity,
)

FINDINGS_SCHEMA_VERSION = 1
# The flags a run leaves out from some iteration on, by canonical name, each
# with the user's reason; ``select_flags.py --exclude`` writes it. Unlike the
# settings' ``excluded_flags`` it is no part of the run's identity, so the run
# goes on.
EXCLUDED_DURING_RUN_FILE = "excluded_flags.json"

_FINDINGS_KEYS = ("schema_version", "required", "candidates")
_ENTRY_KEYS = ("flag", "value", "source", "rationale")


class FindingsError(ValueError):
    """A findings file that cannot be read, or whose entries a run cannot
    use."""


@dataclass(frozen=True)
class Seed:
    """A value worth trying for a flag, where it comes from and why."""

    flag: str
    value: Any
    source: str
    rationale: str


@dataclass(frozen=True)
class Findings:
    """What a findings file holds: the flags every iteration of the run sets
    (``required``) and the seeds; ``path`` is the file, ``None`` without
    one."""

    path: Path | None
    required: Mapping[str, Any]
    seeds: tuple[Seed, ...]


@dataclass(frozen=True)
class LoopInputs:
    """Everything one iteration of a run starts from.

    ``user_flags`` are the flags of the user's own config but its device,
    with the user's values, less those a required or protected value sets
    and those an analysis setting replaces; ``user_flags_replaced`` lists,
    as ``{flag, from, to, by}``, each user-set value such a value or an
    analysis setting replaced in iteration 0, ``by`` naming which,
    ``"required"``, ``"protected"`` or ``"analysis"``, and ``to`` null for a
    flag it removed; ``user_flags_pinned`` maps each other flag a required
    or protected value sets, to the user's own value, to what pins it,
    ``"required"`` or ``"protected"``.
    """

    settings: RunSettings
    product_profile: ProductProfile
    product_profile_path: Path
    catalog: list[FlagSpec]
    types: dict[str, str]
    findings: Findings
    zero_config: dict[str, Any]
    fixed_flags: dict[str, Any]
    identity: dict[str, Any]
    run: RunDir
    ledger: Ledger
    user_flags: Mapping[str, Any]
    user_flags_replaced: tuple[dict[str, Any], ...]
    user_flags_pinned: Mapping[str, str] = field(default_factory=dict)
    excluded_during_run: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class BaseState:
    """The next iteration's ``index`` and what it changes: the config and
    flags of iteration ``base_iteration``, or of iteration 0 when that is
    ``None``."""

    index: int
    base_iteration: int | None
    base_config: dict[str, Any]
    base_flags: dict[str, Any]


def _read_json(path: Path, error: type[ValueError], what: str) -> Any:
    """The JSON value of the file *path*, which holds *what*. Raises *error*
    naming *path* when the file cannot be read, holds no JSON, or gives a key
    more than once."""
    try:
        value, repeated = read_strict_json(path)
    except (OSError, ValueError) as exc:
        raise error(f"{path}: cannot read {what}: {exc}") from exc
    if repeated:
        raise error(f"{path}: {'; '.join(repeated)}")
    return value


# -- findings ----------------------------------------------------------------


def _entry_problem(entry: Any) -> str | None:
    """Why *entry* is not a findings entry, ``None`` when it is one."""
    if not isinstance(entry, dict) or set(entry) != set(_ENTRY_KEYS):
        return (
            "an entry must be an object with exactly the keys "
            f"{', '.join(_ENTRY_KEYS)}, got {entry!r}"
        )
    for key in ("flag", "source", "rationale"):
        if not isinstance(entry[key], str) or not entry[key]:
            return f"{key} must be a non-empty string, got {entry[key]!r}"
    return None


def load_findings(path: str | Path | None) -> Findings:
    """The findings of the file *path*, none for ``None``.

    Raises ``FindingsError`` naming *path*, with every problem: a file that
    cannot be read, holds no JSON or gives a key more than once, another
    shape than the schema, a required value of null, and a flag listed more
    than once, in one list or in both.
    """
    if path is None:
        return Findings(None, {}, ())
    path = Path(path).absolute()
    data = _read_json(path, FindingsError, "findings")
    if not isinstance(data, dict):
        raise FindingsError(
            f"{path}: must be a JSON object with the keys {', '.join(_FINDINGS_KEYS)}"
        )
    problems = [f"missing key {key!r}" for key in _FINDINGS_KEYS if key not in data]
    problems += [
        f"unknown key {key!r}; the keys are {', '.join(_FINDINGS_KEYS)}"
        for key in sorted(set(data) - set(_FINDINGS_KEYS))
    ]
    version = data.get("schema_version", FINDINGS_SCHEMA_VERSION)
    integer = isinstance(version, int) and not isinstance(version, bool)
    if not integer or version != FINDINGS_SCHEMA_VERSION:
        problems.append(
            f"schema_version must be {FINDINGS_SCHEMA_VERSION}, got {version!r}"
        )
    entries: dict[str, list[dict[str, Any]]] = {"required": [], "candidates": []}
    for key, kept in entries.items():
        listed = data.get(key, [])
        if not isinstance(listed, list):
            problems.append(f"{key} must be a list of entries, got {listed!r}")
            continue
        for position, entry in enumerate(listed):
            problem = _entry_problem(entry)
            if problem is None:
                kept.append(entry)
            else:
                problems.append(f"{key}[{position}]: {problem}")
    flags = [entry["flag"] for kept in entries.values() for entry in kept]
    problems += [
        f"{flag}: listed more than once"
        for flag in sorted(set(flags))
        if flags.count(flag) > 1
    ]
    problems += [
        f"{entry['flag']}: a required value cannot be null"
        for entry in entries["required"]
        if entry["value"] is None
    ]
    if problems:
        raise FindingsError(f"{path}: {'; '.join(problems)}")
    return Findings(
        path,
        {entry["flag"]: entry["value"] for entry in entries["required"]},
        tuple(Seed(**entry) for entry in entries["candidates"]),
    )


# -- the inputs of an iteration ----------------------------------------------


def _check_profile(
    profile: ProductProfile, path: Path, types: Mapping[str, str]
) -> None:
    """Raise ``ProfileError`` naming *path* when a lever or an analysis
    setting is not a catalog flag or has a value of another type than its
    flag's, or a lever serves an objective that is not a metric."""
    problems: list[str] = []
    for name, lever in profile.levers.items():
        if name not in types:
            problems.append(f"LEVERS: {name!r} is not a flag of the catalog")
            continue
        problems += [
            f"LEVERS: {name!r} serves {objective!r}, which is not a metric; "
            f"the metrics are {', '.join(sorted(REGISTRY))}"
            for objective in lever.objectives
            if objective not in REGISTRY
        ]
        problems += [
            f"LEVERS: {problem}"
            for values in (lever.values, *lever.device_values.values())
            for value in values
            if (problem := type_problem(name, value, types)) is not None
        ]
    for name, value in profile.analysis_settings.items():
        if name not in types:
            problems.append(f"ANALYSIS_SETTINGS: {name!r} is not a flag of the catalog")
        elif (problem := type_problem(name, value, types)) is not None:
            problems.append(f"ANALYSIS_SETTINGS: {problem}")
    if problems:
        raise ProfileError(f"product profile {path}: {'; '.join(problems)}")


def _check_findings(
    findings: Findings, layout: ConfigLayout, types: Mapping[str, str]
) -> None:
    """Raise ``FindingsError`` when a finding does not name its flag
    canonically, or a required value is not of its flag's type."""
    names = [*findings.required, *(seed.flag for seed in findings.seeds)]
    problems = frontend_name_problems(names, layout)
    problems += [
        problem
        for name, value in findings.required.items()
        if (problem := type_problem(name, value, types)) is not None
    ]
    if problems:
        raise FindingsError(f"{findings.path}: {'; '.join(problems)}")


def _with_run_exclusions(
    catalog: list[FlagSpec], settings: RunSettings, profile: ProductProfile
) -> list[FlagSpec]:
    """*catalog* with the run's own exclusions: a flag of ``excluded_flags``
    is excluded with the user's reason. Raises ``ConfigError`` for an
    excluded name the catalog lacks."""
    layout = profile.config_layout
    known = {canonical_name(spec, layout) for spec in catalog}
    unknown = sorted(set(settings.excluded_flags) - known)
    if unknown:
        raise ConfigError(
            "; ".join(
                f"excluded_flags: {name} is not a flag of the {profile.name} catalog"
                for name in unknown
            )
        )
    out: list[FlagSpec] = []
    for spec in catalog:
        name = canonical_name(spec, layout)
        if name in settings.excluded_flags:
            why = settings.excluded_flags[name]
            spec = replace(
                spec,
                relevance=EXCLUDED,
                exclusion_reason=f"excluded for this run (user): {why}",
            )
        out.append(spec)
    return out


def load_excluded_during_run(run_dir: Path) -> dict[str, str]:
    """The flags the run in *run_dir* left out during the run, each with the
    user's reason; none when it has no ``EXCLUDED_DURING_RUN_FILE``. Raises
    ``ConfigError`` naming the file when it is not a JSON object of flag names
    to non-empty reasons."""
    path = run_dir / EXCLUDED_DURING_RUN_FILE
    if not path.exists():
        return {}
    data = _read_json(path, ConfigError, "the flags excluded during the run")
    if not isinstance(data, dict) or not all(
        isinstance(why, str) and why.strip() for why in data.values()
    ):
        raise ConfigError(
            f"{path}: must map each flag the run excluded to the user's reason"
        )
    return dict(data)


def _with_exclusions_during_run(
    catalog: list[FlagSpec],
    excluded: Mapping[str, str],
    profile: ProductProfile,
    origin: str = "--exclude",
) -> list[FlagSpec]:
    """*catalog* with the flags the run excluded during the run, each with the
    user's reason. Raises ``ConfigError`` naming *origin*, where *excluded*
    comes from, for a name the catalog lacks."""
    layout = profile.config_layout
    known = {canonical_name(spec, layout) for spec in catalog}
    unknown = sorted(set(excluded) - known)
    if unknown:
        raise ConfigError(
            "; ".join(
                f"{origin}: {name} is not a flag of the {profile.name} catalog"
                for name in unknown
            )
        )
    return [
        replace(
            spec,
            relevance=EXCLUDED,
            exclusion_reason=f"excluded during the run (user): {excluded[name]}",
        )
        if (name := canonical_name(spec, layout)) in excluded
        else spec
        for spec in catalog
    ]


def exclude_during_run(inputs: LoopInputs, excluded: Mapping[str, str]) -> Path:
    """Add *excluded*, flag names with the user's reasons, to the flags the run
    of *inputs* leaves out from its next proposal on, and return the file that
    holds them. Raises ``ConfigError``, before anything is written, for a run
    that has not started (its settings' ``excluded_flags`` hold those) and for
    a name the catalog lacks."""
    if not inputs.run.resumed:
        raise ConfigError(
            f"{inputs.run.path}: the run has not started; put the flags into the "
            "settings' excluded_flags instead"
        )
    _with_exclusions_during_run(inputs.catalog, excluded, inputs.product_profile)
    path = inputs.run.path / EXCLUDED_DURING_RUN_FILE
    try:
        # Another call may have recorded its flags since *inputs* was loaded.
        with _exclusive(path):
            merged = {**load_excluded_during_run(inputs.run.path), **excluded}
            text = json.dumps(dict(sorted(merged.items())), indent=2) + "\n"
            write_atomic(path, text)
    except OSError as exc:
        raise ConfigError(f"{path}: cannot record the excluded flags: {exc}") from exc
    _summarise_exclusions(inputs.run.path / SUMMARY_FILE, merged)
    return path


def _summarise_exclusions(path: Path, excluded: Mapping[str, str]) -> None:
    """Set the ``excluded_during_run`` of the run summary at *path*, when the
    run has one, to *excluded*: a call that ends the flag run records no
    iteration, so no later write of the summary would add them. Raises
    ``ConfigError`` naming *path* when it cannot be read or written."""
    if not path.exists():
        return
    summary = _read_json(path, ConfigError, "the run summary")
    if not isinstance(summary, dict):
        raise ConfigError(f"{path}: the run summary is not a JSON object")
    summary["excluded_during_run"] = dict(sorted(excluded.items()))
    try:
        write_atomic(path, json.dumps(summary, indent=2))
    except OSError as exc:
        raise ConfigError(f"{path}: cannot record the excluded flags: {exc}") from exc


def _check_protected(
    protected: Mapping[str, ProtectedFlag], types: Mapping[str, str]
) -> None:
    """Raise ``ProtectedFlagsError`` for each protected value that is not of
    its catalog flag's type; none is converted."""
    problems = [
        f"{problem} (protected by {flag.source})"
        for name, flag in sorted(protected.items())
        if flag.value is not None
        and (problem := type_problem(name, flag.value, types)) is not None
    ]
    if problems:
        raise ProtectedFlagsError(*problems)


def _absolute_path(value: str, folder: Path) -> str:
    """*value* as an absolute path: a relative one resolved against *folder*,
    the folder of the config it is in; an absolute one as it is."""
    if Path(value).is_absolute():
        return value
    return os.path.abspath(folder / value)


def _rebase_custom_op_paths(
    config: dict[str, Any], folder: Path, layout: ConfigLayout
) -> dict[str, Any]:
    """*config* with the relative file paths its custom ops name made absolute
    against *folder*, the folder of the config file: each custom op's
    ``op_config``, and the PDLL pattern files of ``custom_ops_patterns``, a
    list per matching point.

    Every iteration copies its config into its own ``iteration_<i>/`` dir and
    its probe runs from there, so a relative path would name a file that is
    not there, and the compiler would drop the custom op. Other values, and
    absolute paths, stay as they are. Raises ``ConfigError`` for a config
    whose flag pass cannot be read."""
    section = flag_section(config, layout)
    if section is None:
        return config
    custom_ops = section.get("custom_ops")
    if isinstance(custom_ops, dict):
        for entry in custom_ops.values():
            if isinstance(entry, dict) and isinstance(entry.get("op_config"), str):
                entry["op_config"] = _absolute_path(entry["op_config"], folder)
    patterns = section.get("custom_ops_patterns")
    if isinstance(patterns, dict):
        for point, files in patterns.items():
            if isinstance(files, list):
                patterns[point] = [
                    _absolute_path(file, folder) if isinstance(file, str) else file
                    for file in files
                ]
    return config


def _file_flag_paths(config: dict[str, Any], layout: ConfigLayout) -> dict[str, str]:
    """The path each file flag of *config* holds, by its name in the
    profile's ``layout.file_flags``. A flag that is bare or empty holds none.
    Raises ``ConfigError`` for a config whose frontend flags cannot be
    read."""
    if not layout.file_flags:
        return {}
    flags = read_flags(config, layout)
    prefix = frontend_prefix(layout)
    return {
        name: value
        for name in layout.file_flags
        if isinstance(value := flags.get(prefix + name), str) and value
    }


def _rebase_file_flags(
    config: dict[str, Any], folder: Path, layout: ConfigLayout
) -> dict[str, Any]:
    """*config* with the relative path of each of the ``layout.file_flags``
    made absolute against *folder*, the folder of the config file, for the
    reason ``_rebase_custom_op_paths`` gives. Every other flag, and the way the
    frontend string writes the flags that stay, are as they were. Raises
    ``ConfigError`` for a config whose frontend flags cannot be read, and for a
    path that no frontend token can hold."""
    paths = _file_flag_paths(config, layout)
    rebased = {
        frontend_prefix(layout) + name: absolute
        for name, path in paths.items()
        if (absolute := _absolute_path(path, folder)) != path
    }
    if not rebased:
        return config
    return apply_flags(config, {**read_flags(config, layout), **rebased}, layout)


def _custom_op_files(
    config: dict[str, Any], layout: ConfigLayout
) -> list[tuple[str, str]]:
    """Each file the custom ops of *config* name, as ``(what names it, path)``:
    the ``op_config`` of each custom op, each PDLL pattern file of
    ``custom_ops_patterns``, and the path of each of the ``layout.file_flags``."""
    section = flag_section(config, layout)
    if section is None:
        return []
    files: list[tuple[str, str]] = [
        (f"the {name} flag", path)
        for name, path in _file_flag_paths(config, layout).items()
    ]
    custom_ops = section.get("custom_ops")
    if isinstance(custom_ops, dict):
        for name, entry in custom_ops.items():
            if isinstance(entry, dict) and isinstance(entry.get("op_config"), str):
                files.append((f"the op_config of custom op {name}", entry["op_config"]))
    patterns = section.get("custom_ops_patterns")
    if isinstance(patterns, dict):
        for point, names in patterns.items():
            if isinstance(names, list):
                files += [
                    (f"the {point} pattern", f) for f in names if isinstance(f, str)
                ]
    return files


def _read_config(path: Path, what: str, layout: ConfigLayout) -> dict[str, Any]:
    """The config of the file *path*, which holds *what*, with its relative
    custom-op and file-flag paths made absolute against the folder of *path*.
    Raises ``ConfigError`` naming each such file that does not exist: the
    compiler would drop that custom op, or fail on that flag, in every probe,
    so no iteration runs with it."""
    config = _read_json(path, ConfigError, what)
    if not isinstance(config, dict):
        raise ConfigError(f"{path}: {what} must be a JSON object")
    try:
        config = _rebase_custom_op_paths(config, path.parent, layout)
        config = _rebase_file_flags(config, path.parent, layout)
        missing = [
            f"{named} names {file}, which does not exist"
            for named, file in _custom_op_files(config, layout)
            if not Path(file).is_file()
        ]
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if missing:
        raise ConfigError(f"{path}: {'; '.join(missing)}")
    return config


def _starting_config(
    path: Path | None, settings: RunSettings, profile: ProductProfile
) -> tuple[dict[str, Any], str]:
    """The config iteration 0 starts from, and what a message calls it."""
    if path is None:
        origin = f"the {profile.name} baseline config"
        return profile.baseline_config(settings.device), origin
    config = _read_config(Path(path), "a starting config", profile.config_layout)
    return config, str(path)


def _user_set(
    path: str | Path | None, layout: ConfigLayout, types: Mapping[str, str]
) -> dict[str, Any]:
    """The flags of the user's config *path* but its device, ``{}`` without
    one."""
    if path is None:
        return {}
    config = _read_config(Path(path), "a user config", layout)
    try:
        flags = read_flags(config, layout, types=types)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    flags.pop(layout.device_field, None)
    return flags


def _device(
    value: Any, settings: RunSettings, profile: ProductProfile, origin: str
) -> str:
    """The run's device, which *value*, the device that *origin* sets, must
    stand for unless it is unset."""
    if value is None:
        return settings.device
    if isinstance(value, str) and profile.resolve_device(value) == settings.device:
        return settings.device
    field = profile.config_layout.device_field
    raise ConfigError(
        f"{origin} sets {field} {value!r}, but the run's device is {settings.device}"
    )


def _protected_as(flag: ProtectedFlag) -> str:
    """How a message says what *flag* protects, and for whom."""
    kept = "unset" if flag.value is None else repr(flag.value)
    return f"protected as {kept} ({flag.source})"


def _as_device(profile: ProductProfile, value: Any) -> Any:
    """*value* of the device field, a shorthand resolved to its device ID."""
    return profile.resolve_device(value) if isinstance(value, str) else value


def _clashes(
    settings: RunSettings, findings: Findings, device: str, profile: ProductProfile
) -> list[str]:
    """Why the required findings and the protected values cannot all hold in
    iteration 0: a flag they set to different values, a flag protected as
    unset that a finding requires, and a *device* field that is not the run's
    device. A device shorthand counts as the device ID it stands for."""
    problems: list[str] = []
    for name, flag in sorted(settings.protected_flags.items()):
        if name not in findings.required:
            continue
        required = findings.required[name]
        if name == device:
            same = _as_device(profile, required) == _as_device(profile, flag.value)
        else:
            same = flag.value is not None and same_value(required, flag.value)
        if flag.value is None or not same:
            problems.append(
                f"{name}: {_protected_as(flag)}, but the findings require {required!r}"
            )
    wanted = settings.device
    if device in findings.required and not same_value(
        _as_device(profile, findings.required[device]), wanted
    ):
        problems.append(
            f"{device}: the findings require {findings.required[device]!r}, but "
            f"the run's device is {wanted}"
        )
    protected = settings.protected_flags.get(device)
    if protected is not None and not same_value(
        _as_device(profile, protected.value), wanted
    ):
        problems.append(
            f"{device}: {_protected_as(protected)}, but the run's device is {wanted}"
        )
    return problems


def _iteration_zero(
    config: dict[str, Any],
    origin: str,
    settings: RunSettings,
    profile: ProductProfile,
    findings: Findings,
    types: Mapping[str, str],
    user_set: Mapping[str, Any],
) -> dict[str, Any]:
    """*config*, which *origin* names, with the flags of iteration 0: its own
    for the run's device, then each user-set flag of *user_set* at the user's
    value, which wins over the starting config's, then the analysis settings, then the required findings
    and the protected values; each of the last three replaces what comes
    before it, and a flag protected as unset is removed. Raises
    ``ConfigError`` for the ``_clashes``, and naming *origin* for flags that
    cannot be read."""
    layout = profile.config_layout
    try:
        flags = read_flags(config, layout, types=types)
    except ConfigError as exc:
        raise ConfigError(f"{origin}: {exc}") from exc
    device = layout.device_field
    flags[device] = _device(flags.get(device), settings, profile, origin)
    problems = _clashes(settings, findings, device, profile)
    if problems:
        raise ConfigError("; ".join(problems))
    flags.update(user_set)
    flags.update(profile.analysis_settings)
    flags.update(findings.required)
    for name, flag in settings.protected_flags.items():
        if flag.value is None:
            flags.pop(name, None)
        else:
            flags[name] = flag.value
    flags[device] = _as_device(profile, flags[device])
    return apply_flags(config, flags, layout)


def _replaced(
    user_set: Mapping[str, Any],
    settings: RunSettings,
    findings: Findings,
    analysis: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    """Each user-set value of *user_set* that a required finding, a protected
    value or an analysis setting of *analysis* replaces, in that precedence,
    as ``{flag, from, to, by}`` with ``by`` ``"required"``, ``"protected"``
    or ``"analysis"``; ``to`` is ``None`` for a flag protected as unset,
    which iteration 0 drops."""
    replaced: list[dict[str, Any]] = []
    for name, value in user_set.items():
        if name in findings.required:
            new, by = findings.required[name], "required"
        elif name in settings.protected_flags:
            new, by = settings.protected_flags[name].value, "protected"
        elif name in analysis:
            new, by = analysis[name], "analysis"
        else:
            continue
        if new is None or not same_value(value, new):
            replaced.append({"flag": name, "from": value, "to": new, "by": by})
    return tuple(replaced)


def _pinned(
    user_set: Mapping[str, Any],
    settings: RunSettings,
    findings: Findings,
    analysis: Mapping[str, Any],
) -> dict[str, str]:
    """Each flag of *user_set* that a required finding or a protected value sets
    to the user's own value, with what sets it: ``"required"`` or
    ``"protected"``. ``_replaced`` lists the other flags they set."""
    replaced = {
        entry["flag"] for entry in _replaced(user_set, settings, findings, analysis)
    }
    return {
        name: "required" if name in findings.required else "protected"
        for name in user_set
        if name not in replaced
        and (name in findings.required or name in settings.protected_flags)
    }


def load_inputs(
    *,
    run_settings: Path,
    profile: Path,
    config: Path | None = None,
    findings: Path | None = None,
    protected_flags: Path | None = None,
    catalog_html: Path | None = None,
    user_config: str | Path | None = None,
    no_user_config: bool = False,
) -> LoopInputs:
    """Everything the next iteration of the run *run_settings* starts from;
    nothing is written.

    *profile* is kept as an absolute path. The user-set flags are those of
    *user_config*, else of *config*, else none; with
    *no_user_config* there are none, and a *user_config* then raises
    ``ConfigError``. Raises
    ``ProfileError``, ``RunSettingsError``, ``FlagCatalogError``,
    ``FindingsError``, ``ProtectedFlagsError``, ``ConfigError`` or
    ``LedgerError`` for an input the run cannot use: a lever or an analysis
    setting the catalog cannot hold, a finding that is not canonical or a
    required value or a protected value of another type than its flag's,
    required and protected values that clash, a config that cannot be read,
    and a ledger that is not a list of records.
    """
    if no_user_config and user_config is not None:
        raise ConfigError(
            f"user_config {user_config} and no_user_config exclude each other: a "
            "run has one user config, or none"
        )
    profile_path = Path(profile).absolute()
    product = load_profile(profile_path)
    settings = load_run_settings(
        run_settings, profile=product, protected_flags_path=protected_flags
    )
    catalog = _with_run_exclusions(
        load_catalog(profile=product, html_path=catalog_html), settings, product
    )
    layout = product.config_layout
    types = flag_types(catalog, layout)
    _check_profile(product, profile_path, types)
    found = load_findings(findings)
    _check_findings(found, layout, types)
    _check_protected(settings.protected_flags, types)
    starting, origin = _starting_config(config, settings, product)
    user_set = {} if no_user_config else _user_set(user_config or config, layout, types)
    zero_config = _iteration_zero(
        starting, origin, settings, product, found, types, user_set
    )
    fixed_flags = read_flags(zero_config, layout, types=types)
    broken = protected_violations(settings.protected_flags, fixed_flags)
    if broken:
        raise ConfigError(
            f"iteration 0 cannot keep the protected flags: {'; '.join(broken)}"
        )
    analysis = product.analysis_settings
    user_flags_replaced = _replaced(user_set, settings, found, analysis)
    replaced = {entry["flag"] for entry in user_flags_replaced}
    user_flags = {
        name: value
        for name, value in user_set.items()
        if name not in replaced
        and name not in found.required
        and name not in settings.protected_flags
    }
    identity = run_identity(settings, fixed_flags=fixed_flags, user_flags=user_flags)
    run = find_run_dir(settings.work_dir, identity)
    during = load_excluded_during_run(run.path) if run.resumed else {}
    catalog = _with_exclusions_during_run(
        catalog, during, product, str(run.path / EXCLUDED_DURING_RUN_FILE)
    )
    return LoopInputs(
        settings=settings,
        product_profile=product,
        product_profile_path=profile_path,
        catalog=catalog,
        types=types,
        findings=found,
        zero_config=zero_config,
        fixed_flags=fixed_flags,
        identity=identity,
        run=run,
        ledger=load_ledger(run.path / LEDGER_FILE),
        user_flags=user_flags,
        user_flags_replaced=user_flags_replaced,
        user_flags_pinned=_pinned(user_set, settings, found, analysis),
        excluded_during_run=during,
    )


def base_state(inputs: LoopInputs) -> BaseState:
    """The next iteration of the run and its base: the best iteration when it
    compiled, else iteration 0, after a failed baseline too. Raises
    ``ConfigError`` naming the best iteration's config when it cannot be read
    or its flags cannot."""
    records = inputs.ledger.records
    index = max((record.index for record in records), default=-1) + 1
    best = inputs.ledger.best(list(inputs.settings.objectives))
    base_iteration: int | None = None
    config = inputs.zero_config
    origin = "the config of iteration 0"
    if best is not None and best.compiled:
        base_iteration = best.index
        path = (
            inputs.run.path
            / f"iteration_{best.index}"
            / inputs.product_profile.config_file
        )
        config = _read_json(path, ConfigError, f"the config of iteration {best.index}")
        origin = str(path)
    try:
        flags = read_flags(
            config, inputs.product_profile.config_layout, types=inputs.types
        )
    except ConfigError as exc:
        raise ConfigError(f"{origin}: {exc}") from exc
    return BaseState(index, base_iteration, config, flags)


def _other_settings(settings: Path, kept: Path) -> str | None:
    """Why a new run cannot keep a copy of the settings file *settings* at
    *kept*: another file is there and holds other bytes; ``None`` when
    nothing, or the same bytes, are there."""
    try:
        if not kept.exists() or kept.read_bytes() == settings.read_bytes():
            return None
    except OSError as exc:
        return f"{kept}: cannot compare it with the run settings {settings}: {exc}"
    return (
        f"{kept} holds other run settings than {settings}; move it away, or "
        "start the run from it"
    )


def _copy_settings(settings: Path, kept: Path) -> None:
    """Copy the bytes of the settings file *settings* to *kept*. Raises
    ``RunSettingsError`` naming both when the copy fails."""
    try:
        shutil.copyfile(settings, kept)
    except OSError as exc:
        raise RunSettingsError(
            f"{kept}: cannot keep a copy of the run settings {settings}: {exc}"
        ) from exc


def claim_run(inputs: LoopInputs) -> RunDir:
    """Claim ``inputs.run``. A new run's directory gets the run's identity
    and a copy of the settings file the run starts from,
    ``RUN_SETTINGS_FILE``; a resumed run gets the copy only when it has none.
    A copy that is there is never touched.

    Raises ``RunSettingsError`` naming the directory when it cannot be
    claimed, another run claiming it first included; when the claim gives
    another directory because the work dir changed since the inputs were
    loaded; when a new run's directory holds a ``RUN_SETTINGS_FILE`` with
    other bytes, before anything is claimed; and when the settings cannot be
    copied. Nothing is retried.
    """
    work_dir = inputs.settings.work_dir
    settings = inputs.settings.path
    if not inputs.run.resumed:
        problem = _other_settings(settings, inputs.run.path / RUN_SETTINGS_FILE)
        if problem is not None:
            raise RunSettingsError(problem)
    try:
        run = claim_run_dir(work_dir, inputs.identity)
    except FileExistsError as exc:
        raise RunSettingsError(
            f"{exc.filename or inputs.run.path}: another run claimed it while "
            "this one started; nothing was retried"
        ) from exc
    except OSError as exc:
        raise RunSettingsError(
            f"{exc.filename or work_dir}: cannot claim a run directory: "
            f"{exc.strerror or exc}"
        ) from exc
    if run.path != inputs.run.path:
        raise RunSettingsError(
            f"{work_dir} changed while this run started: it was to use "
            f"{inputs.run.path}, but claimed {run.path}"
        )
    kept = run.path / RUN_SETTINGS_FILE
    if not kept.exists():
        _copy_settings(settings, kept)
    return run
