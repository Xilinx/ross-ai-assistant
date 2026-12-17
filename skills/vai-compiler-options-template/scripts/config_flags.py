# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""A config's flags under their canonical names, read from it and written back.

A config keeps its flags in one section: the ``layout.section`` dict of the
pass whose ``plugin`` is ``layout.pass_plugin``, ``layout`` being the product
profile's ``ConfigLayout``. Every key of that dict is a flag, except the one
frontend key it uses (the ``layout.frontend_keys`` are aliases), which holds
the frontend flags: a string of ``name=value`` and bare ``name`` tokens, the
only form flexml-compile reads. The string splits into tokens the way
flexml-compile splits it: at whitespace, and nowhere else.

``read_flags`` names every flag canonically, one key per flag: a section key
stays as it is, and a frontend flag is ``<first frontend key>:<name>``.
``apply_flags`` writes such flags back into a copy of the config and keeps what
the config already says as it is written there. Both raise ``ConfigError`` for
a config, or flags, that they cannot read or write unambiguously.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from flag_catalog import FlagSpec
    from product_profile import ConfigLayout

_BOOLS = {
    **dict.fromkeys(("1", "true", "yes", "on"), True),
    **dict.fromkeys(("0", "false", "no", "off"), False),
}
_INT_TYPES = ("int", "int64_t")
# flexml-compile converts an int with strtoll base 0, so a leading zero makes
# it octal (or invalid); only a decimal without one reads as the same number.
_INT = re.compile(r"[+-]?(?:0|[1-9][0-9]*)")
_INT64 = (-(2**63), 2**63 - 1)

# flexml-compile's splitFeExperimentTokens (CLI::detail::split_up) splits at
# runs of C-locale whitespace, and groups a token that starts with one of
# _GROUPING with the words after it; stripQuotesFromValue then removes one
# pair of matching _QUOTES around a value. Nothing is an escape.
_SPACE = re.compile(r"[ \t\n\v\f\r]+")
_GROUPING = "\"'`[(<{"
_QUOTES = "\"'"


class ConfigError(ValueError):
    """A config whose flags cannot be read or written unambiguously."""


def frontend_prefix(layout: ConfigLayout) -> str:
    """How every canonical frontend flag name starts."""
    return f"{layout.frontend_keys[0]}:"


def canonical_name(spec: FlagSpec, layout: ConfigLayout) -> str:
    """The name the flags of a config give the catalog flag *spec*."""
    if spec.source == "fe-args":
        return frontend_prefix(layout) + spec.name
    return spec.name


def flag_types(catalog: Sequence[FlagSpec], layout: ConfigLayout) -> dict[str, str]:
    """The catalog type of every flag, by canonical name."""
    return {canonical_name(spec, layout): spec.type for spec in catalog}


def typed_value(name: str, raw: Any, types: Mapping[str, str]) -> Any:
    """*raw* read as a value of flag *name*'s type in *types*.

    A ``bool`` flag reads ``1``, ``true``, ``yes`` and ``on`` as true and
    ``0``, ``false``, ``no`` and ``off`` as false, in any letter case, as
    flexml-compile does; an ``int`` or ``int64_t`` flag reads a string of
    ASCII digits with an optional sign as that int, unless it has a leading
    zero (flexml-compile reads ``010`` as octal 8) or is outside the int64
    range. Any other value stays *raw*, JSON bools and numbers included.
    """
    return _typed(raw, types.get(name))


def _typed(raw: Any, kind: str | None) -> Any:
    if not isinstance(raw, str):
        return raw
    if kind == "bool":
        return _BOOLS.get(raw.lower(), raw)
    if kind in _INT_TYPES and _INT.fullmatch(raw):
        try:
            number = int(raw)
        except ValueError:  # more digits than int() converts
            return raw
        if _INT64[0] <= number <= _INT64[1]:
            return number
    return raw


def type_problem(name: str, value: Any, types: Mapping[str, str]) -> str | None:
    """Why *value* is not a value of flag *name*'s type in *types*, ``None``
    when it is one or when *types* has no type for *name*.

    A ``bool`` flag takes a bool, an ``int`` or ``int64_t`` flag an int that is
    not a bool, and a flag of any other type a string; nothing is converted.
    """
    kind = types.get(name)
    if kind is None:
        return None
    if kind == "bool":
        valid, what = isinstance(value, bool), "true or false"
    elif kind in _INT_TYPES:
        valid = isinstance(value, int) and not isinstance(value, bool)
        what = "an integer"
    else:
        valid, what = isinstance(value, str), "a string"
    return None if valid else f"{name} takes {what} ({kind}), got {value!r}"


def _unchanged(raw: Any, value: Any) -> bool:
    """Whether a config holding *raw* already sets *value*: *raw*, read as a
    value of *value*'s type, is *value* (``"1"`` sets true, ``"5"`` sets 5)."""
    if isinstance(value, bool):
        typed = _typed(raw, "bool")
    elif isinstance(value, int):
        typed = _typed(raw, "int")
    else:
        typed = raw
    return type(typed) is type(value) and typed == value


def _flag_pass(
    config: Mapping[str, Any], layout: ConfigLayout
) -> dict[str, Any] | None:
    """The pass of *config* that holds the flags, ``None`` when it has none."""
    passes = config.get("passes", []) if isinstance(config, Mapping) else None
    if not isinstance(passes, list) or not all(isinstance(p, dict) for p in passes):
        raise ConfigError(
            "a config must be an object whose passes are a list of objects"
        )
    found: list[dict[str, Any]] = [
        p for p in passes if p.get("plugin") == layout.pass_plugin
    ]
    if len(found) > 1:
        raise ConfigError(
            f"{len(found)} passes have the plugin {layout.pass_plugin!r}; "
            "the flags belong in one"
        )
    return found[0] if found else None


def _section_of(flag_pass: Mapping[str, Any], layout: ConfigLayout) -> dict[str, Any]:
    section = flag_pass.get(layout.section, {})
    if not isinstance(section, dict):
        raise ConfigError(
            f"the {layout.section} of the {layout.pass_plugin} pass must be an "
            f"object, got {section!r}"
        )
    return section


def flag_section(
    config: Mapping[str, Any], layout: ConfigLayout
) -> dict[str, Any] | None:
    """The flags dict of *config*: the ``layout.section`` of its pass with the
    plugin ``layout.pass_plugin``, ``{}`` when that pass has none, and ``None``
    when *config* has no such pass.

    Raises ``ConfigError`` when several passes have that plugin.
    """
    flag_pass = _flag_pass(config, layout)
    return None if flag_pass is None else _section_of(flag_pass, layout)


def _frontend_key(section: Mapping[str, Any], layout: ConfigLayout) -> str | None:
    """The frontend key *section* uses, ``None`` when it uses none."""
    used = [key for key in layout.frontend_keys if key in section]
    if len(used) > 1:
        raise ConfigError(
            f"the {layout.section} sets {' and '.join(used)}, which are aliases; "
            "keep one"
        )
    return used[0] if used else None


def _unquoted(value: str) -> str:
    """*value* without one pair of matching quotes around it."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in _QUOTES:
        return value[1:-1]
    return value


def _tokens(key: str, value: Any) -> list[tuple[str, Any, str]]:
    """The tokens of the frontend string *value* as flexml-compile reads them,
    each as ``(name, value, token as written)``.

    A token is a word between runs of whitespace: ``name=value``, split at the
    first ``=`` and *value* unquoted, or a bare ``name``, which is true.
    Raises ``ConfigError`` for a *value* that is not a string, for a token
    flexml-compile would group with the words after it, and for one without a
    flag name.
    """
    if not isinstance(value, str):
        raise ConfigError(
            f"{key} is {value!r}: flexml-compile reads {key} only as a JSON "
            "string of name=value tokens"
        )
    tokens: list[tuple[str, Any, str]] = []
    for word in _SPACE.split(value):
        if not word:
            continue
        if word[0] in _GROUPING:
            raise ConfigError(
                f"{key} token {word!r} starts with {word[0]!r}, which makes "
                "flexml-compile read it together with the words after it; "
                "no flag name starts with it"
            )
        name, sep, raw = word.partition("=")
        if not name:
            raise ConfigError(f"{key} token {word!r} names no flag")
        tokens.append((name, _unquoted(raw) if sep else True, word))
    return tokens


def read_flags(
    config: Mapping[str, Any],
    layout: ConfigLayout,
    *,
    types: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Every flag of *config* by its canonical name; ``{}`` without a flag pass.

    A frontend string splits the way flexml-compile splits it, at whitespace
    only: a token ``name=value`` sets ``value``, without one pair of matching
    quotes around it, a bare ``name`` sets true, and of duplicate tokens the
    last one wins. With *types*, as ``flag_types`` gives them, every value is
    typed with ``typed_value``. Raises ``ConfigError`` for a section that sets
    more than one frontend key, for a frontend value that is not a string, and
    for a token that starts with a quote or bracket or has no flag name.
    """
    section = flag_section(config, layout)
    if section is None:
        return {}
    key = _frontend_key(section, layout)
    prefix = frontend_prefix(layout)
    flags: dict[str, Any] = {}
    for name, value in section.items():
        if name != key:
            flags[name] = value
        else:
            flags.update((prefix + flag, raw) for flag, raw, _ in _tokens(key, value))
    return {
        name: typed_value(name, value, types or {}) for name, value in flags.items()
    }


def _merged(base: Mapping[str, Any], flags: Mapping[str, Any]) -> dict[str, Any]:
    """*flags* written over the entries of *base*, which keep their order.

    An entry that already sets its flag's value stays as it is; another takes
    the flag's value, or goes for ``None`` and for a flag left out. Flags
    *base* lacks follow in sorted order.
    """
    merged: dict[str, Any] = {}
    for name, raw in base.items():
        if name not in flags:
            continue
        if _unchanged(raw, flags[name]):
            merged[name] = raw
        elif flags[name] is not None:
            merged[name] = flags[name]
    for name in sorted(set(flags) - set(base)):
        if flags[name] is not None:
            merged[name] = flags[name]
    return merged


def _token(key: str, name: str, value: Any) -> str:
    """``name=value`` as one token that flexml-compile reads back as *value*.

    A bool is written ``true`` or ``false``, an empty string ``""``, and a
    value that starts and ends with the same quote inside the other quote, so
    that unquoting leaves it whole; anything else as it is.
    """
    if not isinstance(value, (str, int, float)):
        raise ConfigError(
            f"{key} cannot hold {name}={value!r}: a frontend flag takes a bool, "
            "a number or a string"
        )
    text = ("true" if value else "false") if isinstance(value, bool) else str(value)
    if _SPACE.search(text):
        raise ConfigError(
            f"{key} cannot hold {name}={value!r}: flexml-compile splits frontend "
            "values at whitespace"
        )
    if not text:
        written = '""'
    elif _unquoted(text) != text:
        other = _QUOTES.replace(text[0], "")
        written = f"{other}{text}{other}"
    else:
        written = text
    token = f"{name}={written}"
    try:
        read = _tokens(key, token)
    except ConfigError:
        read = []
    if read != [(name, text, token)]:
        raise ConfigError(
            f"{key} cannot hold {name}={value!r}: flexml-compile would not read "
            "it back as one token"
        )
    return token


def _merged_frontend(key: str, value: Any, flags: Mapping[str, Any]) -> Any:
    """The frontend string *value* of *key* with *flags*, named without the
    prefix, written over it."""
    tokens = _tokens(key, value)
    last = {name: (index, raw) for index, (name, raw, _) in enumerate(tokens)}
    words: list[str] = []
    for index, (name, _, written) in enumerate(tokens):
        if name not in flags:
            continue
        last_index, raw = last[name]
        if _unchanged(raw, flags[name]):
            words.append(written)
        elif index == last_index and flags[name] is not None:
            words.append(_token(key, name, flags[name]))
    words += [
        _token(key, name, flags[name])
        for name in sorted(set(flags) - set(last))
        if flags[name] is not None
    ]
    if words == [written for _, _, written in tokens]:
        return value
    return " ".join(words)


def _merged_section(
    base: Mapping[str, Any], flags: Mapping[str, Any], layout: ConfigLayout
) -> dict[str, Any]:
    """The flag section *base* with *flags* written over it."""
    prefix = frontend_prefix(layout)
    frontend = {
        name[len(prefix) :]: value
        for name, value in flags.items()
        if name.startswith(prefix)
    }
    new = {name: value for name, value in flags.items() if not name.startswith(prefix)}
    key = _frontend_key(base, layout)
    if key is not None:
        new[key] = _merged_frontend(key, base[key], frontend)
    elif any(value is not None for value in frontend.values()):
        first = layout.frontend_keys[0]
        new[first] = _merged_frontend(first, "", frontend)
    return _merged(base, new)


def _unholdable(name: str) -> str | None:
    """Why no frontend token can hold the flag name *name*, ``None`` when one
    can."""
    if not name:
        return "cannot be empty"
    if "=" in name:
        return "cannot hold '=', which ends a name in a token"
    if _SPACE.search(name):
        return "cannot hold whitespace, at which flexml-compile splits tokens"
    if name[0] in _GROUPING:
        return (
            f"cannot start with {name[0]!r}, which makes flexml-compile read the "
            "token together with the words after it"
        )
    return None


def frontend_name_problems(names: Iterable[str], layout: ConfigLayout) -> list[str]:
    """One message for each of *names*, in sorted order, that does not name a
    frontend flag as ``<first frontend key>:<name>`` with a name one token can
    hold: a bare frontend key, a name after a frontend key that is empty or
    holds ``=`` or whitespace or starts with a quote or bracket, and a name
    after another frontend key. Each message names the canonical spelling."""
    first = layout.frontend_keys[0]
    canonical = f"{first}:<name>"
    problems: list[str] = []
    for key in sorted(set(names)):
        prefix, sep, name = key.partition(":")
        if key in layout.frontend_keys:
            problems.append(
                f"flags key {key!r} holds frontend flag tokens: split it into one "
                f"{canonical} key per flag"
            )
        elif sep and prefix in layout.frontend_keys:
            reason = _unholdable(name)
            if reason is not None:
                problems.append(
                    f"flags key {key!r}: a frontend flag is named {canonical}, "
                    f"and <name> {reason}"
                )
            elif prefix != first:
                problems.append(
                    f"flags key {key!r}: a frontend flag is named {canonical}, "
                    f"here {first}:{name}"
                )
    return problems


def _check_canonical(flags: Mapping[str, Any], layout: ConfigLayout) -> None:
    """Raise ``ConfigError`` with the first of the ``frontend_name_problems``
    of *flags*."""
    problems = frontend_name_problems(flags, layout)
    if problems:
        raise ConfigError(problems[0])


def apply_flags(
    config: Mapping[str, Any], flags: Mapping[str, Any], layout: ConfigLayout
) -> dict[str, Any]:
    """A deep copy of *config* in which only the flag section is rewritten, to
    hold exactly *flags*, named as ``read_flags`` names them.

    A flag that *flags* leaves out or maps to ``None`` is removed, except a
    section key whose value is already JSON null: mapped to ``None``, it is
    unchanged and stays. What the section already says stays as it is
    written: a key or frontend token whose value, read as the new value's
    type, is the new value (``"1"`` for true, ``"5"`` for 5), and a whole
    frontend string when none of its tokens changes. A changed token is
    rewritten where it takes effect, at the last of its duplicates, and flags
    the section lacks follow in sorted order. The frontend string stays under
    the key it has, else goes under ``layout.frontend_keys[0]``. Raises
    ``ConfigError`` for a config that ``read_flags`` refuses, for a frontend
    flag that is not named canonically, for flags with no flag pass to hold
    them, and for a value no frontend token can hold.
    """
    _check_canonical(flags, layout)
    out = copy.deepcopy(config)
    flag_pass = _flag_pass(out, layout)
    base = {} if flag_pass is None else _section_of(flag_pass, layout)
    section = _merged_section(base, flags, layout)
    if flag_pass is None:
        if section:
            raise ConfigError(
                f"no pass has the plugin {layout.pass_plugin!r} to hold the "
                f"flags {sorted(section)}"
            )
    elif section or layout.section in flag_pass:
        flag_pass[layout.section] = section
    return dict(out)
