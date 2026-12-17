# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Protected flags: the flags a run must leave as they are, and the check.

A protected-flags file is a JSON object. It maps the canonical name of each
protected flag to an object with exactly the keys ``value`` and ``source``:
``value`` is the value the flag must keep, or ``null`` when the flag must stay
unset, and ``source`` is a non-empty string that says who protects the flag,
``user`` or the skill that asked. A file that gives a name, or a key of an
entry, more than once is refused, since ``json`` would keep only the last.

A name is canonical as ``config_flags.read_flags`` names flags: a section key
stays as it is, and a frontend flag is ``<first frontend key>:<name>``, for
example ``fe_args:<name>``. A value is typed as ``IterationRecord.flags``
holds it, from the catalog: ``true`` or ``false`` for a bool flag, a number for
an int flag. A bool and a number are different values, although Python has
``True == 1``: ``same_value(a, b)`` compares two flag values so, and code that
compares flag values uses it rather than ``==``. A released flag carries no
mark: whoever builds the protected set leaves it out.

The module imports only the standard library, so another skill imports it with
nothing but the template's scripts on its path::

    sys.path.insert(0, os.environ["VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS"])
    from protected_flags import ProtectedFlag, load_protected_flags, merge_protected_flags, protected_violations

and checks a run's flags with ``protected_violations``; the flags to check can
be those of the ``best`` record in ``optimization_summary.json``.
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ENTRY_KEYS = {"value", "source"}


class ProtectedFlagsError(ValueError):
    """Protected flags that cannot be read, or that contradict each other.

    ``problems`` lists them one by one: a problem found in a file or an object
    starts with where it was found, and a conflict names the sources of both
    entries. The message is the problems, one per line.
    """

    def __init__(self, *problems: str) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class ProtectedFlag:
    """The value a protected flag must keep, ``None`` when it must stay unset,
    and who protects it."""

    value: Any
    source: str


def same_value(a: Any, b: Any) -> bool:
    """Whether *a* and *b* are one flag value; a bool is never a number."""
    return (isinstance(a, bool), a) == (isinstance(b, bool), b)


class _JsonObject(dict[str, Any]):
    """A JSON object as ``load_protected_flags`` reads it: the last value of
    each key, as ``json`` keeps it, and in ``repeated`` the keys given more
    than once."""

    repeated: tuple[str, ...] = ()


def _json_object(pairs: list[tuple[str, Any]]) -> _JsonObject:
    obj = _JsonObject(pairs)
    counts = Counter(key for key, _ in pairs)
    obj.repeated = tuple(sorted(key for key, count in counts.items() if count > 1))
    return obj


def _repeated(obj: Any) -> tuple[str, ...]:
    """The keys *obj* gives more than once, when ``load_protected_flags`` read
    it; none for any other object."""
    return obj.repeated if isinstance(obj, _JsonObject) else ()


def parse_protected_flags(data: Any, *, origin: str) -> dict[str, ProtectedFlag]:
    """The protected flags of *data*, the JSON object of a protected-flags file.

    Raises ``ProtectedFlagsError`` with every problem, each prefixed with
    *origin*: *data* that is not an object, a name that is empty, a name or a
    key of an entry that *data* gives more than once (which only an object
    that ``load_protected_flags`` read can show), and an entry that is not an
    object with exactly the keys ``value`` and ``source``, or whose ``source``
    is not a non-empty string.
    """
    if not isinstance(data, dict):
        raise ProtectedFlagsError(
            f"{origin}: must be a JSON object that maps each protected flag to "
            "its value and source"
        )
    problems: list[str] = []
    flags: dict[str, ProtectedFlag] = {}
    repeated = _repeated(data)
    for name in sorted(data, key=str):
        entry = data[name]
        if name in repeated:
            problems.append(f"{origin}: {name}: given more than once")
        if not isinstance(name, str) or not name:
            problems.append(
                f"{origin}: a protected flag needs a non-empty name, got {name!r}"
            )
        elif not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
            problems.append(
                f"{origin}: {name}: must be an object with exactly the keys value "
                f"and source, got {entry!r}"
            )
        elif _repeated(entry):
            problems.append(
                f"{origin}: {name}: {' and '.join(_repeated(entry))} given more "
                "than once"
            )
        elif not isinstance(entry["source"], str) or not entry["source"]:
            problems.append(
                f"{origin}: {name}: source must be a non-empty string, "
                f"got {entry['source']!r}"
            )
        else:
            flags[name] = ProtectedFlag(entry["value"], entry["source"])
    if problems:
        raise ProtectedFlagsError(*problems)
    return flags


def load_protected_flags(path: str | Path) -> dict[str, ProtectedFlag]:
    """The protected flags of the protected-flags file *path*.

    Raises ``ProtectedFlagsError`` naming *path* for a file that cannot be read
    or holds no valid JSON, and for every problem ``parse_protected_flags``
    finds in it, a key the file gives more than once included.
    """
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"), object_pairs_hook=_json_object
        )
    except (OSError, ValueError) as exc:
        raise ProtectedFlagsError(
            f"{path}: cannot read protected flags: {exc}"
        ) from exc
    return parse_protected_flags(data, origin=str(path))


def merge_protected_flags(
    *sources: Mapping[str, ProtectedFlag]
) -> dict[str, ProtectedFlag]:
    """Every flag one of *sources* protects, by name; a flag that several of
    them protect keeps the entry of the first.

    Raises ``ProtectedFlagsError`` with a problem for each later entry whose
    value differs from the first entry's.
    """
    merged: dict[str, ProtectedFlag] = {}
    problems: list[str] = []
    for name in sorted({name for flags in sources for name in flags}):
        first, *later = (flags[name] for flags in sources if name in flags)
        merged[name] = first
        problems += [
            f"{name}: {first.value!r} ({first.source}) conflicts with "
            f"{second.value!r} ({second.source})"
            for second in later
            if not same_value(first.value, second.value)
        ]
    if problems:
        raise ProtectedFlagsError(*problems)
    return merged


def protected_violations(
    protected: Mapping[str, ProtectedFlag], flags: Mapping[str, Any]
) -> list[str]:
    """How *flags* break *protected*, sorted: one message for each protected
    flag that *flags* sets although it must stay unset, or lacks, or sets to
    another value. A flag that *protected* does not name breaks nothing.
    """
    violations: list[str] = []
    for name, flag in protected.items():
        if flag.value is None:
            changed = name in flags
        else:
            changed = name not in flags or not same_value(flag.value, flags[name])
        if changed:
            expected = "unset" if flag.value is None else repr(flag.value)
            actual = "removed" if name not in flags else f"proposed {flags[name]!r}"
            violations.append(
                f"{name}: protected as {expected} ({flag.source}), {actual}"
            )
    return sorted(violations)
