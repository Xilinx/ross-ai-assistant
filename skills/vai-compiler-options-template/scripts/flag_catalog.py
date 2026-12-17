# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Load the catalog of legal non-default configuration flags.

At runtime the catalog combines, for the product profile it is given:
  1. The product's documented compiler configuration fields (always present).
  2. Frontend flags from the product's flag catalog page: the public ones, or
     all of them when the profile's ``CATALOG_SCOPE`` is ``"all"``.

The EP config / driver keys ``fe_args`` and ``fe_experiment`` are aliases;
likewise ``group_args`` and ``experiments``. Logs may use either spelling.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any

from metrics import canonical_objectives

if TYPE_CHECKING:
    from product_profile import ProductProfile


# Relevance levels. A flexml-compile run is expensive, so a flag is only worth
# proposing if it can plausibly change the compiled result for THIS model.
PROPOSABLE = "proposable"
NEEDS_CONSENT = "needs-consent"  # only with the user's explicit agreement
EXCLUDED = "excluded"  # never proposed


@dataclass
class FlagSpec:
    name: str
    source: str  # "config" | "fe-args" | "dmac-fe-opt"
    type: str  # "bool" | "int" | "str" | "list[str]" | ...
    default: Any
    description: str
    path: str  # repo-relative source material to cite
    relevance: str = PROPOSABLE
    exclusion_reason: str = ""  # cited reason; required when not PROPOSABLE
    goal_conflicts: tuple[str, ...] = ()  # objectives this flag works against
    use_case: str = ""  # skill routing token from fe-experiment YAML (when public)


def flags_for_use_case(use_case: str, catalog: list[FlagSpec]) -> list[str]:
    """Flag names whose public catalog entry carries ``use_case``."""
    return sorted(
        spec.name
        for spec in catalog
        if spec.source == "fe-args" and spec.use_case == use_case
    )


def classify(spec: FlagSpec, profile: ProductProfile) -> FlagSpec:
    """Apply the product's relevance policy to a freshly parsed flag."""
    if spec.name in profile.excluded_flags:
        return replace(
            spec,
            relevance=EXCLUDED,
            exclusion_reason=profile.excluded_flags[spec.name],
        )
    if spec.name in profile.needs_consent_flags:
        return replace(
            spec,
            relevance=NEEDS_CONSENT,
            exclusion_reason=profile.needs_consent_flags[spec.name],
        )
    if spec.name in profile.goal_conflicts:
        return replace(spec, goal_conflicts=profile.goal_conflicts[spec.name])
    return spec


def config_fields(profile: ProductProfile) -> list[FlagSpec]:
    """The product's documented compiler configuration fields, classified."""
    return [
        classify(
            FlagSpec(
                name=field.name,
                source="config",
                type=field.type,
                default=field.default,
                description=field.description,
                path=field.path,
            ),
            profile,
        )
        for field in profile.config_fields
    ]


def held_back(
    spec: FlagSpec,
    *,
    objectives: list[str] | tuple[str, ...] = (),
    autonomous: bool = True,
) -> str | None:
    """Why the relevance policy keeps *spec* out of a run with *objectives*,
    ``None`` when it is worth a compile there: an excluded flag, a flag that
    needs consent in an autonomous run, and a flag that works against one of
    *objectives*, each with the reason to cite."""
    if spec.relevance == EXCLUDED:
        return f"excluded: {spec.exclusion_reason}"
    if spec.relevance == NEEDS_CONSENT and autonomous:
        return (
            "needs consent, which an autonomous run cannot ask for: "
            f"{spec.exclusion_reason}"
        )
    conflicts = sorted(
        set(canonical_objectives(spec.goal_conflicts))
        & set(canonical_objectives(objectives))
    )
    if conflicts:
        return f"works against the objective {', '.join(conflicts)}"
    return None


def proposable(
    catalog: list[FlagSpec],
    *,
    objectives: list[str] | tuple[str, ...] = (),
    autonomous: bool = True,
) -> list[FlagSpec]:
    """Flags worth spending a compile on for these objectives: those
    ``held_back`` lets through.

    Drops excluded flags always, consent-gated flags in autonomous mode, and
    flags that work against one of the selected objectives.
    """
    return [
        spec
        for spec in catalog
        if held_back(spec, objectives=objectives, autonomous=autonomous) is None
    ]


def excluded_flags(catalog: list[FlagSpec]) -> list[FlagSpec]:
    """Flags the policy holds back, each with the reason to cite for it."""
    return [spec for spec in catalog if spec.relevance != PROPOSABLE]


# --------------------------------------------------------------------------
# fe-args.html parsing (bundled catalog source)
# --------------------------------------------------------------------------


class _FeExperimentHTMLParser(HTMLParser):
    """Extract frontend flag rows from the shipped public HTML catalog.

    Each flag is a ``<tr id="fe-flag-NAME">``. Columns are resolved from the
    table's ``<th>`` headers rather than by position: an earlier standalone HTML
    generator gained a "Kind" column as the SECOND cell, which shifts every later
    column right by one. A positional parse would silently read availability as
    the description and the description as the type, producing a plausible but
    wrong catalog.
    """

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, list[str]]] = []
        self.headers: list[str] = []
        self._row_id = ""
        self._in_row = False
        self._in_cell = False
        self._in_head_row = False
        self._headers_done = False
        self._cells: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "tr":
            rid = attr.get("id") or ""
            self._in_row = rid.startswith("fe-flag-")
            self._row_id = rid
            self._in_head_row = False
            self._cells = []
        elif tag == "th" and not self._headers_done:
            # Only the first header row is read; later tables (e.g. the removed
            # flags one) repeat the same layout.
            self._in_head_row = True
            self._in_cell = True
            self._buf = []
        elif tag == "td" and self._in_row:
            self._in_cell = True
            self._buf = []
        elif tag == "br" and self._in_cell:
            self._buf.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._in_cell:
            self._in_cell = False
            text = "".join(self._buf).strip()
            if tag == "th":
                self.headers.append(" ".join(text.split()).lower())
            else:
                self._cells.append(text)
        elif tag == "tr":
            if self._in_head_row:
                self._in_head_row = False
                self._headers_done = True
            if self._in_row:
                self._in_row = False
                self.rows.append((self._row_id, self._cells))

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._buf.append(data)


# Header text -> the FlagSpec field it feeds. Fallback positions are the legacy
# (pre-Kind-column) layout, kept so older shipped docs still parse.
_LEGACY_COLUMNS = {"description": 2, "type": 3}


def _column_map(headers: list[str]) -> dict[str, int]:
    """Resolve column indices from the table headers, with a legacy fallback.

    A header we do not find keeps its legacy position; "kind" and
    "availability" have no legacy position, so the absence of one simply means
    the doc cannot be filtered by it.
    """
    columns = dict(_LEGACY_COLUMNS)
    for name in ("kind", "availability", "description", "type"):
        if name in headers:
            columns[name] = headers.index(name)
    return columns


class _FeExperimentDetailParser(HTMLParser):
    """Parse the per-flag detail blocks of the rendered fe-args page.

    The published documentation site renders each flag as::

        <div class=fe-flag data-type=|bool| data-kind=|option| data-status=|Available|>
          <h3 id=fe-flag-NAME>...</h3>
          <p>full description</p>
          <dl class=fe-meta>... <dt>Defaults</dt><dd>
            <div class=fe-def><code>otherwise</code>...<code class=fe-val>False</code></div>
          </dd></dl>
        </div>

    which is strictly better than the summary table above it: the table truncates
    descriptions with an ellipsis, while these blocks carry the full text *and*
    the real default values. ``data-*`` attributes are wrapped in ``|`` as
    delimiters by the template, so they are stripped here.

    The public-only build that ships in the TA (``--only-public-facing``) omits
    ``data-public`` and ``data-kind`` together, so a block carrying neither is
    public. The full build marks non-public blocks with an empty ``data-public``.
    """

    def __init__(self) -> None:
        super().__init__()
        self.flags: list[dict[str, Any]] = []
        self._cur: dict[str, Any] | None = None
        self._depth = 0
        self._buf: list[str] = []
        self._in_desc = False
        self._in_def = False
        self._def_codes: list[str] = []
        self._in_code = False
        self._label = ""
        self._in_dt = False
        self._in_title = False

    @staticmethod
    def _unpipe(value: str | None) -> str:
        return (value or "").strip().strip("|").strip()

    @staticmethod
    def _classes(attr: dict[str, str | None]) -> set[str]:
        return set((attr.get("class") or "").split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        classes = self._classes(attr)
        if tag == "div":
            if self._cur is None and "fe-flag" in classes:
                self._cur = {
                    "type": self._unpipe(attr.get("data-type")) or "bool",
                    "kind": self._unpipe(attr.get("data-kind")).lower(),
                    "public": (
                        self._unpipe(attr.get("data-public")).lower() == "true"
                        if "data-public" in attr or "data-kind" in attr
                        else True
                    ),
                    "use_case": self._unpipe(attr.get("data-use-case")),
                    "status": self._unpipe(attr.get("data-status")).lower(),
                    "name": "",
                    "anchor": "",
                    "description": "",
                    "default": None,
                }
                self._depth = 1
                return
            if self._cur is not None:
                self._depth += 1
                if "fe-def" in classes:
                    self._in_def = True
                    self._def_codes = []
        elif self._cur is None:
            return
        elif tag == "h3":
            ident = attr.get("id") or ""
            if ident.startswith("fe-flag-"):
                # The anchor is ``fe-flag-<name>`` with the flag's exact casing
                # preserved (the generator emits the name verbatim, not a
                # lower-cased slug), so it is directly citable and guessable.
                # The flag name itself still comes from the title link text
                # below rather than from stripping this prefix.
                self._cur["anchor"] = ident
                self._cur.setdefault("name", "")
        elif tag == "a" and "fe-flag-title" in classes:
            # The link text preserves the flag's real capitalisation.
            self._in_title = True
            self._buf = []
        elif tag == "span" and self._in_def and "fe-empty" in classes:
            # An empty default renders as "(empty)", not as a value <code>.
            self._def_codes.append("")
        elif tag == "p" and not self._cur["description"]:
            self._in_desc = True
            self._buf = []
        elif tag == "dt":
            self._in_dt = True
            self._buf = []
        elif tag == "code" and self._in_def:
            self._in_code = True
            self._buf = []
        elif tag == "br" and self._in_desc:
            self._buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._cur is None:
            return
        if tag == "a" and self._in_title:
            self._in_title = False
            self._cur["name"] = "".join(self._buf).strip()
        elif tag == "p" and self._in_desc:
            self._in_desc = False
            self._cur["description"] = " ".join("".join(self._buf).split())
        elif tag == "dt" and self._in_dt:
            self._in_dt = False
            self._label = "".join(self._buf).strip().lower()
        elif tag == "code" and self._in_code:
            self._in_code = False
            self._def_codes.append("".join(self._buf).strip())
        elif tag == "div":
            if self._in_def and len(self._def_codes) >= 2:
                # `otherwise` is the fallback default, matching the YAML loader.
                if self._def_codes[0].lower() == "otherwise":
                    self._cur["default"] = _coerce_default(self._def_codes[1])
            if self._in_def:
                self._in_def = False
            self._depth -= 1
            if self._depth == 0:
                if self._cur["name"]:
                    self.flags.append(self._cur)
                self._cur = None

    def handle_data(self, data: str) -> None:
        if self._in_desc or self._in_dt or self._in_code or self._in_title:
            self._buf.append(data)


def _coerce_default(raw: str) -> Any:
    """Turn a rendered default back into a Python value."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text in ("True", "False"):
        return text == "True"
    try:
        return int(text)
    except ValueError:
        return text


def _full_catalog(profile: ProductProfile) -> bool:
    """Whether *profile* proposes from every flag of its catalog page
    (``CATALOG_SCOPE`` ``"all"``) rather than from the public ones only."""
    return profile.catalog_scope == "all"


def _withdrawn(availability: str) -> bool:
    """Whether a table's availability cell says the flag is gone."""
    text = availability.lower()
    return "removed" in text or "unavailable" in text


def _load_from_detail_blocks(
    html_path: Path, profile: ProductProfile
) -> list[FlagSpec]:
    parser = _FeExperimentDetailParser()
    parser.feed(html_path.read_text(encoding="utf-8", errors="replace"))
    every_block = _full_catalog(profile)
    flags: list[FlagSpec] = []
    for entry in parser.flags:
        if not (every_block or entry.get("public")):
            continue
        if entry["status"] and entry["status"] != "available":
            continue
        flags.append(
            classify(
                FlagSpec(
                    name=entry["name"],
                    source="fe-args",
                    type=entry["type"],
                    default=entry["default"],
                    description=entry["description"],
                    path=f"{html_path}#{entry['anchor']}",
                    use_case=entry.get("use_case") or "",
                ),
                profile,
            )
        )
    return flags


def load_option_flags_from_html(
    html_path: str | Path, *, profile: ProductProfile
) -> list[FlagSpec]:
    """Parse the frontend flags of the profile's flag catalog page.

    Two renderings exist and both are supported: the documentation site emits
    per-flag detail blocks (preferred -- full descriptions and real defaults),
    while older standalone builds emit a single summary table.

    With the profile's ``CATALOG_SCOPE`` ``"public"``, only the public entries
    are returned: where the rendering exposes ``data-public=|true|``, those
    blocks, and in a table with a kind column, the ``public-option`` rows. A
    summary table without a kind column cannot be filtered, so every
    documented flag is returned. With ``"all"``, every block and every row is
    returned. Either way a block whose status is not Available, a
    ``(removed)`` row and a row whose availability says removed or unavailable
    are left out.

    Defaults come back as real values from the detail blocks; the table
    rendering does not carry them, so there they stay ``None``. ``path`` always
    cites the exact doc anchor.
    """
    html_path = Path(html_path)
    detailed = _load_from_detail_blocks(html_path, profile)
    if detailed:
        return detailed

    parser = _FeExperimentHTMLParser()
    parser.feed(html_path.read_text(encoding="utf-8", errors="replace"))
    columns = _column_map(parser.headers)
    desc_col = columns.get("description")
    type_col = columns.get("type")
    kind_col = columns.get("kind")
    availability_col = columns.get("availability")
    every_kind = _full_catalog(profile)

    flags: list[FlagSpec] = []
    for row_id, cells in parser.rows:
        if not cells or "(removed)" in cells[0]:
            continue
        if desc_col is None or type_col is None or len(cells) <= type_col:
            continue
        if availability_col is not None and len(cells) > availability_col:
            if _withdrawn(cells[availability_col]):
                continue
        if not every_kind and kind_col is not None and len(cells) > kind_col:
            if cells[kind_col].strip().lower() != "public-option":
                continue
        name = row_id[len("fe-flag-") :]
        flags.append(
            classify(
                FlagSpec(
                    name=name,
                    source="fe-args",
                    type=cells[type_col].strip() or "bool",
                    default=None,
                    description=" ".join(cells[desc_col].split()),
                    path=f"{html_path}#{row_id}",
                ),
                profile,
            )
        )
    return flags


class FlagCatalogError(RuntimeError):
    """The flag catalog could not be read.

    This is a tooling error. It is never evidence that no frontend flag
    exists, so callers must surface it instead of continuing without the flags.
    """


def load_catalog(
    *,
    profile: ProductProfile,
    html_path: str | Path | None = None,
) -> list[FlagSpec]:
    """Assemble the product's flag catalog: its config fields + its page.

    Precedence: explicit ``html_path`` -> the page ``profile.find_catalog``
    locates. Raises ``FlagCatalogError`` when no page is found or a found page
    yields no flag of the profile's ``CATALOG_SCOPE``; the error calls the
    catalog the public or the full flag catalog, after that scope.
    """
    if _full_catalog(profile):
        catalog, found = "full flag catalog", "flags"
    else:
        catalog, found = "public flag catalog", "public flags"
    if html_path is not None and not Path(html_path).is_file():
        raise FlagCatalogError(f"{catalog} {html_path} does not exist")
    path = Path(html_path) if html_path is not None else profile.find_catalog()
    if path is None:
        raise FlagCatalogError(f"{catalog} {profile.catalog_not_found_hint()}")
    flags = load_option_flags_from_html(path, profile=profile)
    if not flags:
        raise FlagCatalogError(
            f"{catalog} {path} parsed to 0 {found}; the page "
            "format is not recognised by flag_catalog.py"
        )
    return config_fields(profile) + flags
