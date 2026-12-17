#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Scan Verilog, SystemVerilog, VHDL and HLS C/C++ sources for Versal RTL
design advisory candidates.

Every candidate is a *possible* finding: the agent must open file:line,
confirm or reject it, and record the decision in review.json before
render_report.py turns it into a finding. The scanner never edits sources.

Usage:
    scan_rtl.py [--root DIR] [--out candidates_rtl.json] [--define NAME]...
                [--include-testbenches] [--exclude GLOB]... [PATH ...]

With no PATH the whole --root tree is scanned. Comments, string literals
(outside attributes and parameter values) and inactive `ifdef / #if 0
blocks are removed before matching so commented-out or disabled code never
produces a candidate.
"""

from __future__ import annotations

import argparse
import fnmatch
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrda_common import advisories_by_id, load_registry, write_json  # noqa: E402

VERILOG_EXT = {".v", ".vh", ".sv", ".svh"}
VHDL_EXT = {".vhd", ".vhdl"}
HLS_EXT = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"}
SKIP_DIRS = {".git", ".Xil", "__pycache__", ".venv", "node_modules", "vivado_agentic_ai_reports", ".ipynb_checkpoints"}
SKIP_DIR_SUFFIXES = (".runs", ".cache", ".gen", ".hw", ".ip_user_files", ".sim")
TB_FILE_PATTERNS = ("tb_*", "*_tb.*", "*_tb_*", "*_tbench*", "test_*", "*_test.*", "*testbench*")
TB_DIR_NAMES = {"tb", "tbs", "testbench", "testbenches", "sim", "sims"}

URAM_DEPTH = 4096
URAM_WIDTH = 72
SHALLOW_RAM_DEPTH = 64
LARGE_FSM_STATES = 256
DSP58_A_BITS = 27
DSP58_B_BITS = 24
DSP_COUNTER_BITS = 48

DSP_PRIMS = ("DSP58", "DSP48E5", "DSPFP32", "DSPCPLX")
USPLUS_PRIMS = (
    "DSP48E1", "DSP48E2", "RAMB36E1", "RAMB36E2", "RAMB18E1", "RAMB18E2",
    "FIFO36E1", "FIFO36E2", "FIFO18E1", "FIFO18E2", "URAM288", "URAM288_BASE",
    "CARRY4", "CARRY8", "MMCME3_ADV", "MMCME3_BASE", "MMCME4_ADV", "MMCME4_BASE",
    "PLLE3_ADV", "PLLE3_BASE", "PLLE4_ADV", "PLLE4_BASE",
    "IDELAYE3", "ODELAYE3", "ISERDESE3", "OSERDESE3",
)
XPM_MEMORIES = ("xpm_memory_spram", "xpm_memory_sdpram", "xpm_memory_tdpram",
                "xpm_memory_sprom", "xpm_memory_dprom", "xpm_memory_dpdistram")
CTRL_NAME_RE = re.compile(
    r"(^|_)(state|st|cs|fsm|valid|vld|busy|done|cnt|count|counter|flag|ready|rdy|en|enable)(_|$|[0-9])",
    re.I)
RESET_NAME_RE = re.compile(r"\b(n?a?s?rst\w*|\w*reset\w*|\w*_rst\w*|\w*rstn\w*)\b", re.I)


# --------------------------------------------------------------------- text
def line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def _blank(segment: str) -> str:
    return "".join("\n" if c == "\n" else " " for c in segment)


def strip_comments(text: str, lang: str) -> str:
    """Replace comments with spaces (newlines kept) so offsets are preserved."""
    out = []
    i, n = 0, len(text)
    line_comment = "--" if lang == "vhdl" else "//"
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                if text[j] == "\\" and lang != "vhdl":
                    j += 1
                j += 1
            out.append(text[i:j + 1])
            i = j + 1
            continue
        if text.startswith(line_comment, i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(_blank(text[i:j]))
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(_blank(text[i:j]))
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def blank_strings(text: str) -> str:
    def repl(m):
        return '"' + " " * (len(m.group(0)) - 2) + '"'
    return re.sub(r'"[^"\n]*"', repl, text)


_PP_RE = re.compile(r"^\s*`(ifdef|ifndef|elsif|else|endif|define|undef)\b\s*(\w*)")
_CPP_RE = re.compile(r"^\s*#\s*(ifdef|ifndef|if|elif|else|endif|define|undef)\b\s*(.*)")


def collect_defines(text: str, lang: str) -> set[str]:
    if lang == "verilog":
        return set(re.findall(r"^\s*`define\s+(\w+)", text, re.M))
    if lang == "hls":
        return set(re.findall(r"^\s*#\s*define\s+(\w+)", text, re.M))
    return set()


def apply_preprocessor(text: str, lang: str, defines: set[str]) -> str:
    """Blank lines inside inactive `ifdef (Verilog) or #if (C/C++) branches."""
    if lang == "vhdl":
        return text
    defs = set(defines)
    lines = text.split("\n")
    stack: list[list[bool]] = []  # [branch_active, any_branch_taken]

    def active() -> bool:
        return all(frame[0] for frame in stack)

    for k, line in enumerate(lines):
        m = (_PP_RE if lang == "verilog" else _CPP_RE).match(line)
        if not m:
            if not active():
                lines[k] = ""
            continue
        kind, arg = m.group(1), m.group(2).strip()
        name = re.match(r"\w*", arg).group(0)
        if kind in ("ifdef", "ifndef"):
            cond = (name in defs) == (kind == "ifdef")
            stack.append([cond, cond])
        elif kind == "if":
            cond = not re.fullmatch(r"0+", arg.split("//")[0].strip())
            stack.append([cond, cond])
        elif kind in ("elsif", "elif") and stack:
            frame = stack[-1]
            cond = (not frame[1]) and (name in defs if kind == "elsif" else not re.fullmatch(r"0+", arg.strip()))
            frame[0] = cond
            frame[1] = frame[1] or cond
        elif kind == "else" and stack:
            frame = stack[-1]
            frame[0] = not frame[1]
            frame[1] = True
        elif kind == "endif" and stack:
            stack.pop()
        elif kind == "define" and active():
            defs.add(name)
        elif kind == "undef" and active():
            defs.discard(name)
        lines[k] = ""
    return "\n".join(lines)


def match_close(text: str, open_idx: int, open_ch: str = "(", close_ch: str = ")") -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def split_top(text: str, sep: str = ",") -> list[str]:
    parts, depth, buf = [], 0, []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf))
    return parts


def norm(expr: str) -> str:
    return re.sub(r"\s+", "", expr or "")


def strip_parens(expr: str) -> str:
    e = norm(expr)
    while e.startswith("(") and match_close(e, 0) == len(e) - 1:
        e = e[1:-1]
    return e


def unquote(value: str | None) -> str:
    if value is None:
        return ""
    v = value.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
    return v.strip().lower()


def base_ident(expr: str) -> str:
    m = re.match(r"\s*\(?\s*([A-Za-z_]\w*)", expr or "")
    return m.group(1) if m else ""


_LITERAL_RE = re.compile(
    r"^(\d*'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+|'[01xXzZ]|\d+|[xXoObB]?\"[0-9a-fA-F_]*\"|'[01]')$")


def is_literal(expr: str, consts: set[str] | None = None) -> bool:
    e = strip_parens(expr)
    if not e:
        return False
    if _LITERAL_RE.match(e):
        return True
    if consts and e in consts:
        return True
    if re.fullmatch(r"\(others=>'[01]'\)", e, re.I):
        return True
    if e.startswith("{") and e.endswith("}"):
        inner = e[1:-1]
        rep = re.fullmatch(r"(\w+)\{(.*)\}", inner)
        if rep:
            return is_literal(rep.group(2), consts)
        return all(is_literal(p, consts) for p in split_top(inner))
    return False


# --------------------------------------------------------------- expressions
_TOKEN_RE = re.compile(r"\s*(\d*'[sS]?[dDhHbBoO][0-9a-fA-F_]+|\d+|\$clog2|[A-Za-z_]\w*|\*\*|<<|>>|[-+*/%()])")


def eval_expr(expr: str, params: dict[str, int]) -> int | None:
    """Evaluate a constant integer expression with a small tokenizer (no dynamic code execution)."""
    tokens, pos = [], 0
    expr = expr.strip()
    while pos < len(expr):
        m = _TOKEN_RE.match(expr, pos)
        if not m:
            return None
        tokens.append(m.group(1))
        pos = m.end()
        while pos < len(expr) and expr[pos].isspace():
            pos += 1
    idx = [0]

    def peek():
        return tokens[idx[0]] if idx[0] < len(tokens) else None

    def take():
        tok = peek()
        idx[0] += 1
        return tok

    def atom():
        tok = take()
        if tok is None:
            raise ValueError
        if tok == "(":
            val = shift()
            if take() != ")":
                raise ValueError
            return val
        if tok == "-":
            return -atom()
        if tok == "+":
            return atom()
        if tok == "$clog2":
            if take() != "(":
                raise ValueError
            val = shift()
            if take() != ")":
                raise ValueError
            return max(0, math.ceil(math.log2(val))) if val > 0 else 0
        if re.fullmatch(r"\d+", tok):
            return int(tok)
        m2 = re.fullmatch(r"\d*'[sS]?([dDhHbBoO])([0-9a-fA-F_]+)", tok)
        if m2:
            base = {"d": 10, "h": 16, "b": 2, "o": 8}[m2.group(1).lower()]
            return int(m2.group(2).replace("_", ""), base)
        if tok in params and params[tok] is not None:
            return params[tok]
        raise ValueError

    def power():
        val = atom()
        if peek() == "**":
            take()
            return val ** power()
        return val

    def term():
        val = power()
        while peek() in ("*", "/", "%"):
            op = take()
            rhs = power()
            val = val * rhs if op == "*" else (val // rhs if op == "/" else val % rhs)
        return val

    def arith():
        val = term()
        while peek() in ("+", "-"):
            op = take()
            rhs = term()
            val = val + rhs if op == "+" else val - rhs
        return val

    def shift():
        val = arith()
        while peek() in ("<<", ">>"):
            op = take()
            rhs = arith()
            val = val << rhs if op == "<<" else val >> rhs
        return val

    try:
        value = shift()
        return value if idx[0] == len(tokens) else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


# ------------------------------------------------------------------- models
@dataclass
class Instance:
    prim: str
    name: str
    start: int
    params: dict
    ports: dict
    param_lines: dict = field(default_factory=dict)
    port_lines: dict = field(default_factory=dict)


@dataclass
class Memory:
    name: str
    start: int
    depth: int | None
    width: int | None
    attrs: dict
    attr_start: int


@dataclass
class Unit:
    """A Verilog module or a VHDL entity+architecture."""
    name: str
    start: int
    end: int
    head_start: int  # start of attributes that precede the module keyword
    attrs: dict = field(default_factory=dict)


@dataclass
class SourceFile:
    path: Path
    rel: str
    lang: str
    raw: str
    code: str = ""   # comments + inactive branches removed, strings kept
    nost: str = ""   # code with string contents blanked
    lines: list = field(default_factory=list)
    units: list = field(default_factory=list)
    params: dict = field(default_factory=dict)

    def snippet(self, lineno: int) -> str:
        if 1 <= lineno <= len(self.lines):
            return self.lines[lineno - 1].strip()
        return ""

    def context(self, lineno: int, before: int = 2, after: int = 4) -> str:
        lo, hi = max(1, lineno - before), min(len(self.lines), lineno + after)
        return "\n".join(self.lines[k - 1].rstrip() for k in range(lo, hi + 1))


def parse_attrs(text: str) -> dict:
    """Parse the contents of one or more (* ... *) blocks into {name: value}."""
    out = {}
    for block in re.findall(r"\(\*(.*?)\*\)", text, re.S):
        for item in split_top(block):
            m = re.match(r"\s*(\w+)\s*(?:=\s*(.+?))?\s*$", item, re.S)
            if m:
                out[m.group(1).lower()] = unquote(m.group(2) or "1")
    return out


def preceding_attrs(code: str, idx: int) -> tuple[dict, int]:
    """Collect (* ... *) blocks immediately before idx (whitespace only between)."""
    start = idx
    chunks = []
    k = idx - 1
    while k >= 1:
        while k >= 0 and code[k].isspace():
            k -= 1
        if k < 1 or code[k] != ")" or code[k - 1] != "*":
            break
        open_idx = code.rfind("(*", 0, k - 1)
        if open_idx < 0:
            break
        chunks.insert(0, code[open_idx:k + 1])
        start = open_idx
        k = open_idx - 1
    return parse_attrs(" ".join(chunks)), start


def verilog_params(text: str) -> dict:
    params: dict[str, int | None] = {}
    raw: list[tuple[str, str]] = []
    for m in re.finditer(r"\b(?:parameter|localparam)\b", text):
        i = m.end()
        depth = 0
        j = i
        while j < len(text):
            ch = text[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch == ";" and depth == 0:
                break
            j += 1
        region = text[i:j]
        for part in split_top(region):
            pm = re.search(r"([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*=\s*(.+)$", part.strip(), re.S)
            if pm and not re.match(r"\s*(parameter|localparam)\b", pm.group(2)):
                raw.append((pm.group(1), pm.group(2).strip()))
    for _ in range(3):
        for name, expr in raw:
            if params.get(name) is None:
                params[name] = eval_expr(expr, params)
    return params


def vhdl_params(text: str) -> dict:
    params: dict[str, int | None] = {}
    raw = re.findall(
        r"\b(?:constant\s+)?(\w+)\s*:\s*(?:integer|natural|positive)(?:\s+range[^:;]*)?\s*:=\s*([^;)\n]+)",
        text, re.I)
    for _ in range(3):
        for name, expr in raw:
            if params.get(name) is None:
                params[name] = eval_expr(expr.replace("**", "**"), params)
    return params


def range_size(rng: str, params: dict) -> int | None:
    rng = rng.strip().strip("[]()")
    m = re.match(r"(.+?)\s*(?::|\bto\b|\bdownto\b)\s*(.+)$", rng, re.I)
    if m:
        a, b = eval_expr(m.group(1), params), eval_expr(m.group(2), params)
        if a is None or b is None:
            return None
        return abs(a - b) + 1
    single = eval_expr(rng, params)
    return single


# ------------------------------------------------------------ verilog model
def verilog_units(sf: SourceFile) -> list[Unit]:
    units = []
    for m in re.finditer(r"^\s*(?:macro)?module\s+(\w+)", sf.nost, re.M):
        kw = sf.nost.index("module", m.start())
        end = sf.nost.find("endmodule", m.end())
        end = len(sf.nost) if end < 0 else end + len("endmodule")
        attrs, head = preceding_attrs(sf.code, kw)
        units.append(Unit(m.group(1), kw, end, head, attrs))
    return units


def find_verilog_instances(sf: SourceFile, names: tuple[str, ...] | None = None,
                           pattern: str | None = None) -> list[Instance]:
    if names:
        pattern = r"\b(" + "|".join(re.escape(n) for n in names) + r")\b"
    rx = re.compile(pattern + r"\s*(#\s*\()?")
    out = []
    keywords = {"module", "macromodule", "endmodule", "input", "output", "wire", "reg", "logic"}
    for m in rx.finditer(sf.nost):
        prim = m.group(1)
        before = sf.nost[max(0, m.start() - 20):m.start()]
        if re.search(r"\b(module|macromodule)\s*$", before):
            continue
        pos = m.end()
        params, param_lines = {}, {}
        if m.group(2):
            open_idx = m.end() - 1
            close = match_close(sf.nost, open_idx)
            if close < 0:
                continue
            params, param_lines = _named_assoc(sf, open_idx + 1, close)
            pos = close + 1
        im = re.compile(r"\s*([A-Za-z_]\w*)\s*(\[[^\]]*\])?\s*\(").match(sf.nost, pos)
        if not im or im.group(1) in keywords:
            continue
        open_idx = im.end() - 1
        close = match_close(sf.nost, open_idx)
        if close < 0:
            continue
        ports, port_lines = _named_assoc(sf, open_idx + 1, close)
        out.append(Instance(prim, im.group(1), m.start(), params, ports, param_lines, port_lines))
    return out


def _named_assoc(sf: SourceFile, lo: int, hi: int) -> tuple[dict, dict]:
    vals, lines = {}, {}
    seg_code = sf.code[lo:hi]
    for am in re.finditer(r"\.\s*(\w+)\s*\(", seg_code):
        open_idx = lo + am.end() - 1
        close = match_close(sf.nost, open_idx)
        if close < 0 or close > hi:
            continue
        vals[am.group(1).upper()] = sf.code[open_idx + 1:close].strip()
        lines[am.group(1).upper()] = line_of(sf.code, lo + am.start())
    return vals, lines


def verilog_memories(sf: SourceFile, unit: Unit) -> list[Memory]:
    out = []
    body = sf.nost[unit.start:unit.end]
    rx = re.compile(
        r"\b(?:reg|logic|bit)\b\s*(?:signed\s*)?((?:\[[^\]]+\]\s*)*)([A-Za-z_]\w*)\s*((?:\[[^\]]+\]\s*)+)\s*[;=]")
    for m in rx.finditer(body):
        start = unit.start + m.start()
        packed = re.findall(r"\[([^\]]+)\]", m.group(1))
        unpacked = re.findall(r"\[([^\]]+)\]", m.group(3))
        width = 1
        for rng in packed:
            size = range_size(rng, sf.params)
            width = None if (size is None or width is None) else width * size
        depth = range_size(unpacked[0], sf.params)
        attrs, attr_start = preceding_attrs(sf.code, start)
        out.append(Memory(m.group(2), start, depth, width, attrs, attr_start))
    return out


def verilog_blocks(sf: SourceFile, unit: Unit) -> list[tuple[int, int, bool]]:
    """(start, end, clocked) spans of always blocks inside a module."""
    body = sf.nost
    starts = [m.start() for m in re.finditer(r"\balways(?:_ff|_comb|_latch)?\b", body[unit.start:unit.end])]
    boundary = re.compile(r"\b(always(?:_ff|_comb|_latch)?|assign|initial|endmodule|generate|endgenerate|function|task)\b")
    out = []
    for s in starts:
        s += unit.start
        nxt = boundary.search(body, s + 6)
        end = min(nxt.start() if nxt else unit.end, unit.end)
        head = body[s:s + 80]
        clocked = bool(re.match(r"always_ff\b", head) or re.match(r"always\s*@\s*\(\s*(posedge|negedge)", head))
        out.append((s, end, clocked))
    return out


# --------------------------------------------------------------- vhdl model
def vhdl_units(sf: SourceFile) -> list[Unit]:
    units = []
    text = sf.nost
    for m in re.finditer(r"\barchitecture\s+(\w+)\s+of\s+(\w+)\s+is\b", text, re.I):
        end_m = re.compile(r"\bend\s+(architecture\b|" + re.escape(m.group(1)) + r"\b)", re.I).search(text, m.end())
        end = end_m.end() if end_m else len(text)
        ent = re.search(r"\bentity\s+" + re.escape(m.group(2)) + r"\s+is\b", text, re.I)
        start = ent.start() if ent and ent.start() < m.start() else m.start()
        units.append(Unit(m.group(2), start, end, start, {}))
    return units


def vhdl_attributes(sf: SourceFile, unit: Unit) -> dict:
    """{target_name_lower: {attr: value}} for attribute specifications."""
    out: dict[str, dict] = {}
    for m in re.finditer(r"\battribute\s+(\w+)\s+of\s+([\w\s,]+?)\s*:\s*\w+\s+is\s+(\"[^\"]*\"|\w+)\s*;",
                         sf.code[unit.start:unit.end], re.I):
        for target in m.group(2).split(","):
            out.setdefault(target.strip().lower(), {})[m.group(1).lower()] = unquote(m.group(3))
    return out


def vhdl_memories(sf: SourceFile, unit: Unit) -> list[Memory]:
    text = sf.nost[unit.start:unit.end]
    types = {}
    for m in re.finditer(r"\btype\s+(\w+)\s+is\s+array\s*\((.+?)\)\s+of\s+([^;]+);", text, re.I | re.S):
        depth = range_size(m.group(2), sf.params)
        wm = re.search(r"\((.+)\)", m.group(3))
        width = range_size(wm.group(1), sf.params) if wm else 1
        types[m.group(1).lower()] = (depth, width)
    attrs = vhdl_attributes(sf, unit)
    out = []
    for m in re.finditer(r"\bsignal\s+([\w\s,]+?)\s*:\s*(\w+)\s*(?::=[^;]*)?;", text, re.I):
        tname = m.group(2).lower()
        if tname not in types:
            continue
        for name in m.group(1).split(","):
            name = name.strip()
            depth, width = types[tname]
            out.append(Memory(name, unit.start + m.start(), depth, width, attrs.get(name.lower(), {}),
                              unit.start + m.start()))
    return out


def vhdl_processes(sf: SourceFile, unit: Unit) -> list[tuple[int, int, bool]]:
    out = []
    text = sf.nost
    for m in re.finditer(r"\bprocess\b", text[unit.start:unit.end], re.I):
        s = unit.start + m.start()
        if re.search(r"\bend\s*$", text[max(0, s - 10):s], re.I):
            continue
        e = re.compile(r"\bend\s+process\b", re.I).search(text, s)
        end = e.end() if e else unit.end
        body = text[s:end]
        clocked = bool(re.search(r"rising_edge|falling_edge|'event", body, re.I))
        out.append((s, end, clocked))
    return out


def find_vhdl_instances(sf: SourceFile, names: tuple[str, ...] | None = None,
                        pattern: str | None = None) -> list[Instance]:
    if names:
        pattern = "(" + "|".join(re.escape(n) for n in names) + ")"
    rx = re.compile(r"\b(\w+)\s*:\s*(?:entity\s+\w+\.|component\s+)?" + pattern +
                    r"\b(?:\s*\(\s*\w+\s*\))?\s*(generic|port)\s+map\b", re.I)
    out = []
    for m in rx.finditer(sf.nost):
        params, ports, plines, portlines = {}, {}, {}, {}
        pos = m.start(m.lastindex)
        for kind in ("generic", "port"):
            gm = re.compile(r"\s*" + kind + r"\s+map\s*\(", re.I).match(sf.nost, pos)
            if not gm:
                continue
            open_idx = gm.end() - 1
            close = match_close(sf.nost, open_idx)
            if close < 0:
                break
            vals, lines = {}, {}
            offset = open_idx + 1
            for part in split_top(sf.code[open_idx + 1:close]):
                am = re.match(r"\s*(\w+)\s*=>\s*(.+?)\s*$", part, re.S)
                if am:
                    vals[am.group(1).upper()] = am.group(2).strip()
                    lines[am.group(1).upper()] = line_of(sf.code, offset + len(part) - len(part.lstrip()))
                offset += len(part) + 1
            if kind == "generic":
                params, plines = vals, lines
            else:
                ports, portlines = vals, lines
            pos = close + 1
        prim = m.group(2)
        out.append(Instance(prim.upper() if prim.upper() in DSP_PRIMS + USPLUS_PRIMS else prim,
                            m.group(1), m.start(), params, ports, plines, portlines))
    return out


def find_instances(sf: SourceFile, names: tuple[str, ...]) -> list[Instance]:
    if sf.lang == "verilog":
        return find_verilog_instances(sf, names)
    if sf.lang == "vhdl":
        return find_vhdl_instances(sf, names)
    return []


def unit_memories(sf: SourceFile, unit: Unit) -> list[Memory]:
    return verilog_memories(sf, unit) if sf.lang == "verilog" else vhdl_memories(sf, unit)


def unit_blocks(sf: SourceFile, unit: Unit):
    return verilog_blocks(sf, unit) if sf.lang == "verilog" else vhdl_processes(sf, unit)


def unit_of(sf: SourceFile, idx: int) -> Unit | None:
    for u in sf.units:
        if u.start <= idx <= u.end:
            return u
    return None


# --------------------------------------------------------------- scan state
class Scan:
    def __init__(self, files: list[SourceFile], registry: dict):
        self.files = files
        self.registry = registry
        self.candidates: list[dict] = []
        self._seen: set[tuple] = set()

    @property
    def rtl(self):
        return [f for f in self.files if f.lang in ("verilog", "vhdl")]

    @property
    def hls(self):
        return [f for f in self.files if f.lang == "hls"]

    def add(self, adv: str, rule: str, sf: SourceFile, idx_or_line: int, message: str, by_line: bool = False):
        lineno = idx_or_line if by_line else line_of(sf.code, idx_or_line)
        key = (adv, sf.rel, lineno)
        if key in self._seen:
            return
        self._seen.add(key)
        self.candidates.append({
            "id": adv, "rule": rule, "file": sf.rel, "line": lineno,
            "snippet": sf.snippet(lineno), "context": sf.context(lineno), "message": message,
        })


# ------------------------------------------------------------- helpers
_PRODUCT_RE = re.compile(r"([A-Za-z_]\w*(?:\[[^\]]*\])?)\s*\*\s*([A-Za-z_]\w*(?:\[[^\]]*\])?)")


def product_pairs(text: str) -> set[frozenset]:
    pairs = set()
    for m in _PRODUCT_RE.finditer(text):
        a, b = base_ident(m.group(1)), base_ident(m.group(2))
        if a and b and a != b:
            pairs.add(frozenset((a.lower(), b.lower())))
    return pairs


def has_cross_products(text: str) -> bool:
    pairs = [tuple(p) for p in product_pairs(text) if len(p) == 2]
    pset = set(frozenset(p) for p in pairs)
    names = sorted({n for p in pairs for n in p})
    for a in names:
        for b in names:
            if b <= a:
                continue
            for c in names:
                if c in (a, b):
                    continue
                for d in names:
                    if d in (a, b, c) or d <= c:
                        continue
                    need = [frozenset((a, c)), frozenset((b, d)), frozenset((a, d)), frozenset((b, c))]
                    if all(n in pset for n in need):
                        return True
    return False


_MULT_RE = re.compile(r"([\w\])]+)\s*\*(?!\*)\s*([\w(]+)")


def has_multiply(text: str) -> bool:
    """True when a run-time multiply appears (index arithmetic and constants excluded)."""
    for line in text.split("\n"):
        if re.search(r"\b(parameter|localparam|constant|generic)\b|^\s*\.\w+\s*\(", line, re.I):
            continue
        if re.search(r"\(\*|\*\)", line):
            continue
        line = re.sub(r"\[[^\[\]]*\]", "", re.sub(r"\[[^\[\]]*\]", "", line))
        line = re.sub(r"\bfor\s*\(.*", "", line)
        for m in _MULT_RE.finditer(line):
            if re.fullmatch(r"\d+", m.group(1)) and re.fullmatch(r"\d+", m.group(2)):
                continue
            return True
    return False


def assigned_names(text: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?(?:<=|=)(?!=)", text)}


def product_targets(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?(?:<=|=)(?!=)\s*([^;]*);", text):
        if has_multiply(m.group(2)):
            out.add(m.group(1))
    return out


def dsp_datapath(text: str, hops: int = 2) -> set[str]:
    """Product targets plus signals that add or subtract them (accumulators, post-adders)."""
    out = product_targets(text)
    assigns = re.findall(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?(?:<=|=)(?!=)\s*([^;]*);", text)
    for _ in range(hops):
        grown = {lhs for lhs, rhs in assigns
                 if re.search(r"[+-]", rhs) and any(ident_in(rhs, p) for p in out)}
        if grown <= out:
            break
        out |= grown
    return out


def ident_in(expr: str, name: str) -> bool:
    return bool(re.search(r"\b" + re.escape(name) + r"\b", expr or ""))


def is_zero_param(value: str | None) -> bool:
    if value is None:
        return False
    v = strip_parens(value).strip('"').lower()
    return v in ("0", "1'b0", "'0", "false") or bool(re.fullmatch(r"\d*'[bdh]0+", v))


def is_ultra(attrs: dict) -> bool:
    return attrs.get("ram_style") == "ultra"


def xpm_int(inst: Instance, key: str, params: dict, default: int | None = None) -> int | None:
    if key not in inst.params:
        return default
    v = inst.params[key].strip().strip('"')
    return eval_expr(v, params)


def xpm_str(inst: Instance, key: str, default: str = "") -> str:
    return unquote(inst.params.get(key, default))


def xpm_instances(sf: SourceFile) -> list[Instance]:
    if sf.lang == "verilog":
        return find_verilog_instances(sf, XPM_MEMORIES)
    return find_vhdl_instances(sf, XPM_MEMORIES)


# ==================================================================== rules
def d1_pattern_detect_ifelse(scan: Scan):
    v_rx = re.compile(
        r"\bif\s*\(\s*([\w\[\]:.]+)\s*==\s*([^)]+?)\)\s*(?:begin\s*)?([A-Za-z_]\w*)\s*<=\s*(1'b1|1|'1|1'b0|0|'0)\s*;"
        r"\s*(?:end\s*)?else\s*(?:begin\s*)?\3\s*<=\s*(1'b1|1|'1|1'b0|0|'0)\s*;")
    h_rx = re.compile(
        r"\bif\s+\(?\s*([\w().]+?)\s*=\s*([^;]+?)\)?\s+then\s+([A-Za-z_]\w*)\s*<=\s*'([01])'\s*;"
        r"\s*else\s+\3\s*<=\s*'([01])'\s*;\s*end\s+if", re.I)
    for sf in scan.rtl:
        rx = v_rx if sf.lang == "verilog" else h_rx
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if not has_multiply(body) and not re.search(r"\bDSP58\b|\bDSP48E5\b", body):
                continue
            products = dsp_datapath(body)
            for m in rx.finditer(body):
                if base_ident(m.group(1)) not in products and not re.search(r"(acc|prod|mult|sum|p_|_p\b)", m.group(1), re.I):
                    continue
                scan.add("VRDA-D1", "d1_pattern_detect_ifelse", sf, u.start + m.start(),
                         f"Equality on '{m.group(1)}' coded as if/else setting '{m.group(3)}'.")


def d2_complex_mult_split(scan: Scan):
    rx = re.compile(r"\b([A-Za-z_]\w*)\s*<=\s*\(?\s*([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\s*\)?\s*;")
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if re.search(r"\bDSPCPLX\b", body, re.I):
                continue
            prods = {}
            for m in rx.finditer(body):
                prods.setdefault(frozenset((m.group(2).lower(), m.group(3).lower())), (m.group(1), m.start()))
            if len(prods) < 4:
                continue
            names = sorted({n for p in prods for n in p})
            hit = None
            for a in names:
                for b in names:
                    for c in names:
                        for d in names:
                            if len({a, b, c, d}) < 4:
                                continue
                            need = [frozenset((a, c)), frozenset((b, d)), frozenset((a, d)), frozenset((b, c))]
                            if all(n in prods for n in need):
                                m1, m2 = prods[need[0]][0], prods[need[1]][0]
                                if re.search(rf"\b{m1}\s*-\s*{m2}\b|\b{m2}\s*-\s*{m1}\b", body):
                                    hit = min(prods[n][1] for n in need)
                                    break
                        if hit is not None:
                            break
                    if hit is not None:
                        break
                if hit is not None:
                    break
            if hit is not None:
                scan.add("VRDA-D2", "d2_complex_mult_split", sf, u.start + hit,
                         "Four real products of a complex multiply are registered separately before the sums.")


def d3_behavioral_negate(scan: Scan):
    v_rx = re.compile(r"\?\s*-\s*([^:;?]+?)\s*:\s*([^;?]+?)\s*;|\?\s*([^:;?]+?)\s*:\s*-\s*([^;?]+?)\s*;")
    h_rx = re.compile(r"<=\s*-\s*([^;]+?)\s+when\s+[^;]+?\s+else\s+([^;]+?)\s*;", re.I)
    for sf in scan.rtl:
        rx = v_rx if sf.lang == "verilog" else h_rx
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            products = product_targets(body)
            for m in rx.finditer(body):
                groups = [g for g in m.groups() if g is not None]
                left, right = strip_parens(groups[0]), strip_parens(groups[1])
                if left != right:
                    continue
                if "*" in left or base_ident(left) in products:
                    scan.add("VRDA-D3", "d3_behavioral_negate", sf, u.start + m.start(),
                             f"Select between '{left}' and its negation.")


def d5_mixed_cascade(scan: Scan):
    for sf in scan.rtl:
        insts = find_instances(sf, ("DSP58", "DSP48E5"))
        for inst in insts:
            u = unit_of(sf, inst.start)
            if not u:
                continue
            body = sf.nost[u.start:u.end]
            targets = product_targets(body)
            for port in ("PCIN", "ACIN", "BCIN", "C", "A", "B"):
                expr = inst.ports.get(port, "")
                hit = next((t for t in targets if ident_in(expr, t)), None)
                if hit:
                    scan.add("VRDA-D5", "d5_mixed_cascade", sf, inst.start,
                             f"Inferred multiplier result '{hit}' drives {inst.prim} port {port}.")
                    break


def d6_p_to_c_no_preg(scan: Scan):
    for sf in scan.rtl:
        for inst in find_instances(sf, ("DSP58", "DSP48E5")):
            if not is_zero_param(inst.params.get("PREG")):
                continue
            p_sig, c_expr = base_ident(inst.ports.get("P", "")), inst.ports.get("C", "")
            if not p_sig or not c_expr:
                continue
            linked = ident_in(c_expr, p_sig)
            if not linked:
                for m in re.finditer(r"\b(?:assign\s+)?([A-Za-z_]\w*)\s*(?:<=|=)\s*([^;]+);", sf.nost):
                    if ident_in(c_expr, m.group(1)) and ident_in(m.group(2), p_sig) and "assign" in m.group(0):
                        linked = True
                        break
            if linked:
                scan.add("VRDA-D6", "d6_p_to_c_no_preg", sf, inst.start,
                         f"{inst.prim} with PREG=0 feeds P ('{p_sig}') back into C.")


def d7_wide_dsp_counter(scan: Scan):
    for sf in scan.rtl:
        widths = {}
        if sf.lang == "verilog":
            for m in re.finditer(r"\b(?:reg|wire|logic)\b\s*(?:signed\s*)?\[([^\]]+)\]\s*([A-Za-z_]\w*)", sf.nost):
                widths[m.group(2)] = (range_size(m.group(1), sf.params), m.start())
            insts = find_verilog_instances(sf, pattern=r"\b(c_counter_binary\w*)\b")
        else:
            for m in re.finditer(r"\bsignal\s+(\w+)\s*:\s*(?:std_logic_vector|unsigned|signed)\s*\((.+?)\)\s*[;:]",
                                 sf.nost, re.I):
                widths[m.group(1)] = (range_size(m.group(2), sf.params), m.start())
            insts = find_vhdl_instances(sf, pattern=r"(c_counter_binary\w*)")
        for inst in insts:
            q = base_ident(inst.ports.get("Q", ""))
            if q in widths and (widths[q][0] or 0) > DSP_COUNTER_BITS:
                scan.add("VRDA-D7", "d7_wide_dsp_counter", sf, inst.start,
                         f"Binary Counter IP output '{q}' is {widths[q][0]} bits (DSP counters support {DSP_COUNTER_BITS}).")
        for u in sf.units:
            if sf.lang == "verilog":
                for mem_m in re.finditer(r"\b(?:reg|logic)\b\s*(?:signed\s*)?\[([^\]]+)\]\s*([A-Za-z_]\w*)\s*[;=]",
                                         sf.nost[u.start:u.end]):
                    start = u.start + mem_m.start()
                    attrs, _ = preceding_attrs(sf.code, start)
                    width = range_size(mem_m.group(1), sf.params) or 0
                    name = mem_m.group(2)
                    module_dsp = u.attrs.get("use_dsp") == "yes"
                    if width > DSP_COUNTER_BITS and (attrs.get("use_dsp") == "yes" or module_dsp) and \
                            re.search(rf"\b{name}\s*<=\s*{name}\s*\+\s*", sf.nost[u.start:u.end]):
                        scan.add("VRDA-D7", "d7_wide_dsp_counter", sf, start,
                                 f"{width}-bit counter '{name}' with use_dsp = \"yes\".")
            else:
                attrs = vhdl_attributes(sf, u)
                body = sf.nost[u.start:u.end]
                for name, (width, pos) in widths.items():
                    if not (u.start <= pos <= u.end) or (width or 0) <= DSP_COUNTER_BITS:
                        continue
                    if attrs.get(name.lower(), {}).get("use_dsp") == "yes" and \
                            re.search(rf"\b{name}\s*<=\s*{name}\s*\+", body, re.I):
                        scan.add("VRDA-D7", "d7_wide_dsp_counter", sf, pos,
                                 f"{width}-bit counter '{name}' with use_dsp = \"yes\".")


def d8_adder_use_dsp(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if sf.lang == "verilog":
                if u.attrs.get("use_dsp") == "yes" and not has_multiply(body) and re.search(r"[\w)\]]\s*[-+]\s*[\w(]", body):
                    scan.add("VRDA-D8", "d8_adder_use_dsp", sf, u.head_start,
                             f"Module '{u.name}' has use_dsp = \"yes\" but contains only add/subtract logic.")
                for m in re.finditer(r"\b(?:reg|wire|logic)\b\s*(?:signed\s*)?(?:\[[^\]]+\]\s*)?([A-Za-z_]\w*)\s*[;=]", body):
                    start = u.start + m.start()
                    attrs, attr_start = preceding_attrs(sf.code, start)
                    if attrs.get("use_dsp") != "yes":
                        continue
                    rhs = " ".join(a.group(1) for a in re.finditer(
                        rf"\b{re.escape(m.group(1))}\s*(?:<=|=)(?!=)\s*([^;]+);", body))
                    if rhs and not has_multiply(rhs) and re.search(r"[-+]", rhs):
                        scan.add("VRDA-D8", "d8_adder_use_dsp", sf, attr_start,
                                 f"'{m.group(1)}' has use_dsp = \"yes\" but is only added or subtracted.")
            else:
                for target, attrs in vhdl_attributes(sf, u).items():
                    if attrs.get("use_dsp") != "yes":
                        continue
                    am = re.search(r"\battribute\s+use_dsp\s+of\s+" + re.escape(target) + r"\b", sf.code[u.start:u.end], re.I)
                    if not am:
                        continue
                    rhs = " ".join(a.group(1) for a in re.finditer(
                        rf"\b{re.escape(target)}\s*<=\s*([^;]+);", body, re.I))
                    scope_body = rhs if rhs else body
                    if not has_multiply(scope_body) and re.search(r"[-+]", scope_body):
                        scan.add("VRDA-D8", "d8_adder_use_dsp", sf, u.start + am.start(),
                                 f"'{target}' has use_dsp = \"yes\" but is only added or subtracted.")


def d9_int8_constant_operand(scan: Scan):
    for sf in scan.rtl:
        consts = {k for k, v in sf.params.items()}
        for inst in find_instances(sf, ("DSP58",)):
            if xpm_str(inst, "DSP_MODE") != "int8":
                continue
            for port in ("A", "B", "D"):
                if port in inst.ports and is_literal(inst.ports[port], consts):
                    scan.add("VRDA-D9", "d9_int8_constant_operand", sf, inst.start,
                             f"DSP58 in INT8 mode has port {port} tied to a constant.")
                    break
        if sf.lang != "verilog":
            continue
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if not has_multiply(body):
                continue
            const_wires = {m.group(1) for m in re.finditer(r"\bassign\s+([A-Za-z_]\w*)\s*=\s*([^;]+);", body)
                           if is_literal(m.group(2), consts)}
            consts_all = consts | const_wires
            operands = {base_ident(x) for pr in product_pairs(body) for x in pr}
            for m in re.finditer(r"\b(?:reg|logic)\b\s*(?:signed\s*)?(?:\[[^\]]+\]\s*)?([A-Za-z_]\w*)\s*;", body):
                name = m.group(1)
                if name.lower() not in operands:
                    continue
                rhs = [a.group(1) for a in re.finditer(rf"\b{name}\s*<=\s*([^;]+);", body)]
                nonzero = [r for r in rhs if not is_literal(r) or strip_parens(r) not in ("0", "'0")]
                if nonzero and all(is_literal(r, consts_all) for r in nonzero) and \
                        any(not _LITERAL_RE.match(strip_parens(r)) or strip_parens(r) in consts_all for r in nonzero):
                    attrs, _ = preceding_attrs(sf.code, u.start + m.start())
                    if "keep" in attrs or "dont_touch" in attrs:
                        continue
                    scan.add("VRDA-D9", "d9_int8_constant_operand", sf, u.start + m.start(),
                             f"Multiplier operand register '{name}' is only loaded from a constant.")


def d10_hls_dsp_width(scan: Scan):
    mul2 = r"mul_add|mul_sub|mul_rev_sub"
    mul3 = r"add_mul_add|add_mul_sub|add_mul_rev_sub|sub_mul_add|sub_mul_sub|sub_mul_rev_sub"
    for sf in scan.hls:
        if not re.search(r"hls::dsp58|namespace\s+hls::dsp58|dsp58::", sf.nost):
            continue
        decls = [(m.start(), m.group(3), int(m.group(2))) for m in
                 re.finditer(r"\bap_(u?)int\s*<\s*(\d+)\s*>\s*&?\s*([A-Za-z_]\w*)", sf.nost)]
        for m in re.finditer(r"\b(" + mul3 + "|" + mul2 + r")\s*(?:<[^>;]*>)?\s*\(", sf.nost):
            close = match_close(sf.nost, m.end() - 1)
            if close < 0:
                continue
            widths = {name: w for pos, name, w in decls if pos < m.start()}
            args = [base_ident(a) for a in split_top(sf.nost[m.end():close])]
            limits = [DSP58_A_BITS, DSP58_A_BITS, DSP58_B_BITS] if re.fullmatch(mul3, m.group(1)) else [DSP58_A_BITS, DSP58_B_BITS]
            ports = ["D", "A", "B"] if len(limits) == 3 else ["A", "B"]
            for arg, limit, port in zip(args, limits, ports):
                if arg in widths and widths[arg] > limit:
                    scan.add("VRDA-D10", "d10_hls_dsp_width", sf, m.start(),
                             f"{m.group(1)} operand '{arg}' is {widths[arg]} bits; DSP58 port {port} is {limit} bits.")
                    break


def c1_cplx_output_unregistered(scan: Scan):
    v_rx = re.compile(r"(?:\bassign\s+)?\b([A-Za-z_]\w*)\s*=(?![=])\s*\(?\s*([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\s*\)?\s*-\s*\(?\s*([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\s*\)?\s*;")
    h_rx = re.compile(r"\b([A-Za-z_]\w*)\s*<=\s*(?:resize\s*\()?\s*\(?\s*([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\s*\)?\s*-\s*\(?\s*([A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)", re.I)
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if not has_cross_products(body):
                continue
            blocks = unit_blocks(sf, u)
            rx = v_rx if sf.lang == "verilog" else h_rx
            for m in rx.finditer(body):
                pos = u.start + m.start()
                inside_clocked = any(s <= pos < e and clocked for s, e, clocked in blocks)
                if inside_clocked:
                    continue
                if sf.lang == "vhdl" and any(s <= pos < e for s, e, _ in blocks):
                    continue
                a, b, c, d = (x.lower() for x in m.group(2, 3, 4, 5))
                if frozenset((a, d)) in product_pairs(body) or frozenset((a, c)) in product_pairs(body):
                    scan.add("VRDA-C1", "c1_cplx_output_unregistered", sf, pos,
                             f"Complex product '{m.group(1)}' is formed combinationally with no output register.")
        for inst in find_instances(sf, ("DSPCPLX",)):
            for p in ("PREG_RE", "PREG_IM"):
                if is_zero_param(inst.params.get(p)):
                    scan.add("VRDA-C1", "c1_cplx_output_unregistered", sf, inst.start,
                             f"DSPCPLX '{inst.name}' has {p}=0.")
                    break


def _complex_units(scan: Scan) -> set[str]:
    out = set()
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if re.search(r"\bDSPCPLX\b", body, re.I) or has_cross_products(body):
                out.add(u.name.lower())
    return out


def c3_keep_hierarchy_cplx(scan: Scan):
    cplx = _complex_units(scan)
    if not cplx:
        return
    yes = ("yes", "true", "1")
    for sf in scan.rtl:
        for u in sf.units:
            if sf.lang == "verilog":
                if u.name.lower() in cplx and u.attrs.get("keep_hierarchy") in yes:
                    scan.add("VRDA-C3", "c3_keep_hierarchy_cplx", sf, u.head_start,
                             f"keep_hierarchy on complex-multiply module '{u.name}'.")
                body = sf.nost[u.start:u.end]
                for name in cplx:
                    for m in re.finditer(rf"\b{name}\b\s*(?:#\s*\(|[A-Za-z_]\w*\s*\()", body, re.I):
                        attrs, attr_start = preceding_attrs(sf.code, u.start + m.start())
                        if attrs.get("keep_hierarchy") in yes:
                            scan.add("VRDA-C3", "c3_keep_hierarchy_cplx", sf, attr_start,
                                     f"keep_hierarchy on an instance of complex-multiply module '{name}'.")
            else:
                text = sf.code[u.start:u.end]
                for m in re.finditer(r"\battribute\s+keep_hierarchy\s+of\s+(\w+)\s*:\s*(\w+)\s+is\s+\"?(\w+)\"?", text, re.I):
                    if m.group(3).lower() not in yes:
                        continue
                    target, kind = m.group(1).lower(), m.group(2).lower()
                    hit = (kind in ("architecture", "entity") and u.name.lower() in cplx) or \
                          (kind == "label" and any(re.search(rf"\b{target}\s*:\s*(?:entity\s+\w+\.)?{c}\b", text, re.I) for c in cplx))
                    if hit:
                        scan.add("VRDA-C3", "c3_keep_hierarchy_cplx", sf, u.start + m.start(),
                                 f"keep_hierarchy on complex-multiply logic ('{m.group(1)}').")


def c4_cascade_c_port(scan: Scan):
    cascade_ports = ("ACIN_RE", "ACIN_IM", "BCIN_RE", "BCIN_IM", "PCIN_RE", "PCIN_IM")
    for sf in scan.rtl:
        consts = set(sf.params)
        for inst in find_instances(sf, ("DSPCPLX",)):
            used = [p for p in cascade_ports if inst.ports.get(p, "").strip() and not is_literal(inst.ports[p], consts)]
            if not used:
                continue
            for cport in ("C_RE", "C_IM"):
                expr = inst.ports.get(cport)
                if expr is None or not expr.strip() or expr.strip().lower() == "open" or not is_literal(expr, consts):
                    state = "unconnected" if (expr is None or not expr.strip() or expr.strip().lower() == "open") else f"driven by '{expr.strip()}'"
                    scan.add("VRDA-C4", "c4_cascade_c_port", sf, inst.start,
                             f"DSPCPLX '{inst.name}' uses cascade inputs ({', '.join(used)}) with {cport} {state}.")
                    break
            cascade_nets = {base_ident(inst.ports.get(p, "")) for p in cascade_ports + ("ACOUT_RE", "ACOUT_IM", "BCOUT_RE", "BCOUT_IM", "PCOUT_RE", "PCOUT_IM")}
            cascade_nets.discard("")
            for net in cascade_nets:
                if sf.lang == "verilog":
                    dm = re.search(rf"\b(?:wire|logic|reg)\b[^;]*\b{net}\b\s*[;\[,]", sf.nost)
                    if dm:
                        attrs, attr_start = preceding_attrs(sf.code, dm.start())
                        if attrs.get("dont_touch") in ("yes", "true", "1"):
                            scan.add("VRDA-C4", "c4_cascade_c_port", sf, attr_start,
                                     f"dont_touch on DSPCPLX cascade net '{net}'.")
                else:
                    am = re.search(rf"\battribute\s+dont_touch\s+of\s+{net}\b[^;]*\"?(true|yes)\"?", sf.code, re.I)
                    if am:
                        scan.add("VRDA-C4", "c4_cascade_c_port", sf, am.start(),
                                 f"dont_touch on DSPCPLX cascade net '{net}'.")


def c5_hls_cplx_no_cascade(scan: Scan):
    for sf in scan.hls:
        if not re.search(r"hls::dspcplx|dspcplx::", sf.nost) or re.search(r"\bcascade\s*<", sf.nost):
            continue
        results = {}
        for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=\s*(?:hls::)?(?:dspcplx::)?(mul_add|mul_sub|mul)\s*(?:<[^>;]*>)?\s*\(([^;]*)\)\s*;", sf.nost):
            args = {base_ident(a) for a in split_top(m.group(3))}
            if m.group(2).startswith("mul_") and any(r in args for r in results):
                scan.add("VRDA-C5", "c5_hls_cplx_no_cascade", sf, m.start(),
                         f"dspcplx {m.group(2)} result chained through fabric instead of cascade<>.")
            results[m.group(1)] = m.start()


def m1_uram_cascade_latency(scan: Scan):
    for sf in scan.rtl:
        for inst in xpm_instances(sf):
            if xpm_str(inst, "MEMORY_PRIMITIVE") != "ultra":
                continue
            size = xpm_int(inst, "MEMORY_SIZE", sf.params)
            widths = [w for w in (xpm_int(inst, k, sf.params) for k in ("WRITE_DATA_WIDTH_A", "READ_DATA_WIDTH_A", "READ_DATA_WIDTH_B")) if w]
            if not size or not widths:
                continue
            depth = size // max(widths)
            height = xpm_int(inst, "CASCADE_HEIGHT", sf.params, 0) or math.ceil(depth / URAM_DEPTH)
            lats = [v for v in (xpm_int(inst, k, sf.params) for k in ("READ_LATENCY_A", "READ_LATENCY_B")) if v is not None]
            if height >= 4 and lats and min(lats) < 4:
                scan.add("VRDA-M1", "m1_uram_cascade_latency", sf, inst.start,
                         f"UltraRAM cascade about {height} deep with READ_LATENCY {min(lats)} (needs 4 or more).")


def m2_asym_ram_too_deep(scan: Scan):
    for sf in scan.rtl:
        for inst in xpm_instances(sf):
            wa = xpm_int(inst, "WRITE_DATA_WIDTH_A", sf.params)
            rb = xpm_int(inst, "READ_DATA_WIDTH_B", sf.params) or xpm_int(inst, "READ_DATA_WIDTH_A", sf.params)
            size = xpm_int(inst, "MEMORY_SIZE", sf.params) or 0
            aw = max([v for v in (xpm_int(inst, k, sf.params) for k in ("ADDR_WIDTH_A", "ADDR_WIDTH_B")) if v] or [0])
            if wa and rb and wa != rb and (aw > 31 or size >= 2 ** 31):
                scan.add("VRDA-M2", "m2_asym_ram_too_deep", sf, inst.start,
                         f"Asymmetric XPM memory ({wa}/{rb} bits) with address width {aw} or size {size} bits.")
        for u in sf.units:
            p = {k.upper(): v for k, v in sf.params.items()}
            wa, wb = p.get("WIDTHA"), p.get("WIDTHB")
            if not (wa and wb and wa != wb):
                continue
            body = sf.nost[u.start:u.end]
            if not unit_memories(sf, u):
                continue
            aw = max(p.get("ADDRWIDTHA") or 0, p.get("ADDRWIDTHB") or 0)
            total = max((p.get("SIZEA") or 0) * wa, (p.get("SIZEB") or 0) * wb)
            if aw > 31 or total >= 2 ** 31:
                m = re.search(r"\bADDRWIDTH[AB]\b", body, re.I) or re.search(r"\bSIZE[AB]\b", body, re.I)
                scan.add("VRDA-M2", "m2_asym_ram_too_deep", sf, u.start + (m.start() if m else 0),
                         f"Asymmetric RAM '{u.name}' with address width {aw} / total {total} bits.")


_NOWRITE_GUARD = re.compile(
    r"\belse\b|\bif\s*\(\s*(?:~|!)\s*\|?\s*\(?\s*\w*we\w*|\bif\s*\(\s*\w*we\w*\s*==\s*(?:0|'0|\d+'[bhd]0+)\s*\)|"
    r"\bif\s*\(\s*~\|\s*\w*we\w*|\bif\s+\w*we\w*\s*=\s*(?:'0'|\(others\s*=>\s*'0'\))", re.I)


def _read_is_no_change(sf: SourceFile, read_line: int) -> bool:
    for k in range(read_line - 1, max(0, read_line - 4), -1):
        text = blank_strings(strip_comments(sf.lines[k - 1] if k >= 1 else "", sf.lang))
        if k == read_line - 1:
            pre = text.split("<=")[0]
            if _NOWRITE_GUARD.search(pre):
                return True
            continue
        if _NOWRITE_GUARD.search(text):
            return True
        if re.search(r"<=", text):
            break
    return False


def _mem_ops(sf: SourceFile, unit: Unit, mem: Memory):
    body = sf.nost[unit.start:unit.end]
    name = re.escape(mem.name)
    idx_open, idx_close = (r"\[", r"\]") if sf.lang == "verilog" else (r"\(", r"\)")
    writes, reads = [], []
    for m in re.finditer(rf"\b{name}\s*{idx_open}\s*(?:to_integer\s*\(\s*(?:unsigned\s*\()?)?\s*([A-Za-z_]\w*)[^;]*?(?:<=|=)(?!=)", body, re.I):
        stmt_head = body[m.start():m.end()]
        if stmt_head.count("<=") + stmt_head.count("=") == 0:
            continue
        lhs = stmt_head.rsplit("<=", 1)[0] if "<=" in stmt_head else stmt_head.rsplit("=", 1)[0]
        if re.search(r"\bif\b|\(|==", lhs.split(mem.name, 1)[0]):
            continue
        byte = bool(re.search(rf"{idx_close}\s*{idx_open}", lhs)) or bool(re.search(r"\+:", lhs))
        writes.append((m.group(1), unit.start + m.start(), byte))
    for m in re.finditer(rf"\b([A-Za-z_]\w*)\s*<=\s*{name}\s*{idx_open}\s*(?:to_integer\s*\(\s*(?:unsigned\s*\()?)?\s*([A-Za-z_]\w*)", body, re.I):
        reads.append((m.group(2), unit.start + m.start(), m.group(1)))
    return writes, reads


def m3_uram_bytewrite_mode(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            for mem in unit_memories(sf, u):
                if not is_ultra(mem.attrs):
                    continue
                writes, reads = _mem_ops(sf, u, mem)
                byte_idx = {w[0] for w in writes if w[2]}
                for idx, pos, _ in reads:
                    if idx in byte_idx and not _read_is_no_change(sf, line_of(sf.code, pos)):
                        scan.add("VRDA-M3", "m3_uram_bytewrite_mode", sf, pos,
                                 f"Byte-write UltraRAM '{mem.name}' is read on the write port while writing (not NO_CHANGE).")
        for inst in xpm_instances(sf):
            if xpm_str(inst, "MEMORY_PRIMITIVE") != "ultra" or inst.prim.lower() not in ("xpm_memory_spram", "xpm_memory_tdpram"):
                continue
            bw = xpm_int(inst, "BYTE_WRITE_WIDTH_A", sf.params)
            ww = xpm_int(inst, "WRITE_DATA_WIDTH_A", sf.params)
            if bw and ww and bw < ww and xpm_str(inst, "WRITE_MODE_A", "read_first") != "no_change":
                scan.add("VRDA-M3", "m3_uram_bytewrite_mode", sf, inst.start,
                         f"Byte-write UltraRAM XPM with WRITE_MODE_A {xpm_str(inst, 'WRITE_MODE_A', 'read_first')}.")


def m4_hls_uram_t2p(scan: Scan):
    for sf in scan.hls:
        for m in re.finditer(r"^[ \t]*#\s*pragma\s+HLS\s+(bind_storage|resource)\b([^\n]*)", sf.code, re.I | re.M):
            text = m.group(2).lower()
            if ("ram_t2p" in text and "uram" in text) or "ram_t2p_uram" in text:
                scan.add("VRDA-M4", "m4_hls_uram_t2p", sf, m.start() + len(m.group(0)) - len(m.group(0).lstrip()),
                         "HLS storage bound to true dual-port UltraRAM.")


def m5_uram_tdp_mode(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            for mem in unit_memories(sf, u):
                if not is_ultra(mem.attrs):
                    continue
                writes, reads = _mem_ops(sf, u, mem)
                if len({w[0] for w in writes}) < 2:
                    continue
                widx = {w[0] for w in writes}
                for idx, pos, _ in reads:
                    if idx in widx and not _read_is_no_change(sf, line_of(sf.code, pos)):
                        scan.add("VRDA-M5", "m5_uram_tdp_mode", sf, pos,
                                 f"True dual-port UltraRAM '{mem.name}' port reads outside the no-write branch.")
        for inst in xpm_instances(sf):
            if inst.prim.lower() != "xpm_memory_tdpram" or xpm_str(inst, "MEMORY_PRIMITIVE") != "ultra":
                continue
            for k in ("WRITE_MODE_A", "WRITE_MODE_B"):
                if k in inst.params and xpm_str(inst, k) != "no_change":
                    scan.add("VRDA-M5", "m5_uram_tdp_mode", sf, inst.start,
                             f"True dual-port UltraRAM XPM with {k} {xpm_str(inst, k)}.")
                    break


def m6_uram_no_ram_decomp(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            for mem in unit_memories(sf, u):
                if not is_ultra(mem.attrs) or "ram_decomp" in mem.attrs:
                    continue
                if (mem.depth or 0) > URAM_DEPTH or (mem.width or 0) > URAM_WIDTH:
                    scan.add("VRDA-M6", "m6_uram_no_ram_decomp", sf, mem.start,
                             f"UltraRAM '{mem.name}' ({mem.depth}x{mem.width}) needs several URAM288E5 and has no RAM_DECOMP.")


def _guard_idents(sf: SourceFile, block: tuple[int, int, bool], pos: int) -> set[str]:
    text = sf.nost[block[0]:pos]
    idents = set()
    if sf.lang == "verilog":
        for m in re.finditer(r"\bif\s*\(", text):
            close = match_close(text, m.end() - 1)
            cond = text[m.end():close] if close > 0 else ""
            idents |= set(re.findall(r"[A-Za-z_]\w*", cond))
    else:
        for m in re.finditer(r"\b(?:els)?if\b(.+?)\bthen\b", text, re.I | re.S):
            idents |= {w for w in re.findall(r"[A-Za-z_]\w*", m.group(1))
                       if w.lower() not in ("rising_edge", "falling_edge", "and", "or", "not")}
    clk = set(re.findall(r"(?:posedge|negedge|rising_edge\s*\(|falling_edge\s*\()\s*(\w+)", text, re.I))
    return {i for i in idents if i not in clk and not re.fullmatch(r"\d+|b|h|d", i)}


def m7_uram_enable_mismatch(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            blocks = unit_blocks(sf, u)
            for mem in unit_memories(sf, u):
                if not is_ultra(mem.attrs):
                    continue
                writes, reads = _mem_ops(sf, u, mem)
                if not writes or not reads or len({w[0] for w in writes}) > 1:
                    continue
                wpos = writes[0][1]
                wblock = next((b for b in blocks if b[0] <= wpos < b[1]), None)
                for idx, rpos, _ in reads:
                    rblock = next((b for b in blocks if b[0] <= rpos < b[1]), None)
                    if not wblock or not rblock or rblock == wblock:
                        continue
                    wg = _guard_idents(sf, wblock, wpos)
                    rg = _guard_idents(sf, rblock, rpos)
                    extra = sorted(rg - wg)
                    if extra:
                        scan.add("VRDA-M7", "m7_uram_enable_mismatch", sf, rpos,
                                 f"UltraRAM '{mem.name}' read is guarded by {', '.join(extra)} which the write path does not use.")


def m8_mem_rmw_feedback(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            for mem in unit_memories(sf, u):
                name = re.escape(mem.name)
                open_ch, close_ch = ("[", "]") if sf.lang == "verilog" else ("(", ")")
                for m in re.finditer(rf"\b{name}\s*\{open_ch}", body, re.I):
                    close = match_close(body, m.end() - 1, open_ch, close_ch)
                    if close < 0:
                        continue
                    stmt = re.match(r"\s*(?:\[[^\]]*\]\s*)?<=\s*([^;]*);", body[close + 1:])
                    if not stmt:
                        continue
                    widx = norm(body[m.end():close])
                    for rm in re.finditer(rf"\b{name}\s*\{open_ch}", stmt.group(1), re.I):
                        rclose = match_close(stmt.group(1), rm.end() - 1, open_ch, close_ch)
                        if rclose > 0 and norm(stmt.group(1)[rm.end():rclose]) == widx:
                            scan.add("VRDA-M8", "m8_mem_rmw_feedback", sf, u.start + m.start(),
                                     f"Write to '{mem.name}' reads the same address in one statement.")
                            break


def m9_shallow_ram_block(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            for mem in unit_memories(sf, u):
                if mem.attrs.get("ram_style") == "block" and mem.depth and mem.depth <= SHALLOW_RAM_DEPTH:
                    scan.add("VRDA-M9", "m9_shallow_ram_block", sf, mem.start,
                             f"{mem.depth}-word memory '{mem.name}' forced to block RAM.")
        for inst in xpm_instances(sf):
            if xpm_str(inst, "MEMORY_PRIMITIVE") != "block":
                continue
            size = xpm_int(inst, "MEMORY_SIZE", sf.params)
            width = max([w for w in (xpm_int(inst, k, sf.params) for k in ("WRITE_DATA_WIDTH_A", "READ_DATA_WIDTH_A", "READ_DATA_WIDTH_B")) if w] or [0])
            if size and width and size // width <= SHALLOW_RAM_DEPTH:
                scan.add("VRDA-M9", "m9_shallow_ram_block", sf, inst.start,
                         f"{size // width}-word XPM memory with MEMORY_PRIMITIVE block.")


def a1_legacy_carry(scan: Scan):
    for sf in scan.rtl:
        for inst in find_instances(sf, ("CARRY4", "CARRY8")):
            scan.add("VRDA-A1", "a1_legacy_carry", sf, inst.start, f"{inst.prim} primitive '{inst.name}' instantiated.")


def s1_counter_after_if(scan: Scan):
    h_rx = re.compile(r"\bif\s+\(?\s*([A-Za-z_]\w*)\s*=\s*[^;]+?then\s+\1\s*<=\s*[^;]+;\s*end\s+if\s*;\s*\1\s*<=\s*\1\s*[-+]\s*1\s*;", re.I)
    v_rx = re.compile(r"\bif\s*\(\s*([A-Za-z_]\w*)\s*==\s*[^)]+\)\s*(?:begin\s*)?\1\s*<=\s*[^;]+;\s*(?:end\s*)?(?!else)\1\s*<=\s*\1\s*[-+]\s*1\s*;")
    for sf in scan.rtl:
        rx = v_rx if sf.lang == "verilog" else h_rx
        for m in rx.finditer(sf.nost):
            inc = re.compile(rf"\b{re.escape(m.group(1))}\s*<=\s*{re.escape(m.group(1))}\s*[-+]", re.I).search(sf.nost, m.start())
            scan.add("VRDA-S1", "s1_counter_after_if", sf, inc.start() if inc else m.start(),
                     f"Unconditional increment of '{m.group(1)}' follows its wrap check (no else).")


def _enum_item_count(item: str, params: dict) -> int:
    """SystemVerilog enum items may be ranges: NAME[N] or NAME[M:N]."""
    m = re.match(r"\s*\w+\s*\[([^\]:]+)(?::([^\]]+))?\]", item)
    if not m:
        return 1
    lo, hi = eval_expr(m.group(1), params), eval_expr(m.group(2), params) if m.group(2) else None
    if lo is None:
        return 1
    return lo if hi is None else abs(hi - lo) + 1


def s2_large_fsm_encoding(scan: Scan):
    for sf in scan.rtl:
        has_attr = bool(re.search(r"\bfsm_encoding\b", sf.code, re.I))
        if has_attr:
            continue
        if sf.lang == "verilog":
            for m in re.finditer(r"\btypedef\s+enum\b[^{]*\{([^}]*)\}\s*(\w+)", sf.nost):
                count = sum(_enum_item_count(item, sf.params) for item in split_top(m.group(1)))
                if count >= LARGE_FSM_STATES:
                    scan.add("VRDA-S2", "s2_large_fsm_encoding", sf, m.start(),
                             f"Enum '{m.group(2)}' has {count} states and no fsm_encoding.")
            for u in sf.units:
                body = sf.nost[u.start:u.end]
                names = [(mm.group(1), mm.start()) for mm in re.finditer(r"\b(?:localparam|parameter)\b[^;]*?\b((?:S|ST|STATE)_\w+)\s*=", body)]
                names += [(mm.group(1), mm.start()) for mm in re.finditer(r",\s*((?:S|ST|STATE)_\w+)\s*=", body)]
                if len({n for n, _ in names}) >= LARGE_FSM_STATES:
                    scan.add("VRDA-S2", "s2_large_fsm_encoding", sf, u.start + min(p for _, p in names),
                             f"{len({n for n, _ in names})} state constants and no fsm_encoding.")
        else:
            for m in re.finditer(r"\btype\s+(\w+)\s+is\s*\(([^;]*)\)\s*;", sf.nost, re.I):
                if "array" in m.group(0).lower():
                    continue
                count = len(split_top(m.group(2)))
                if count >= LARGE_FSM_STATES:
                    scan.add("VRDA-S2", "s2_large_fsm_encoding", sf, m.start(),
                             f"State type '{m.group(1)}' has {count} states and no fsm_encoding.")


def s3_ctrl_reg_no_init(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            blocks = unit_blocks(sf, u)
            if sf.lang == "verilog":
                decls = [(m.group(1), u.start + m.start()) for m in re.finditer(
                    r"\b(?:reg|logic|bit)\b\s*(?:signed\s*)?(?:\[[^\]]+\]\s*)?([A-Za-z_]\w*)\s*;", body)]
                decls += [(n, u.start + m.start()) for m in re.finditer(
                    r"\boutput\s+(?:reg|logic)\b\s*(?:signed\s*)?(?:\[[^\]]+\]\s*)?([A-Za-z_]\w*)\s*[,;)]", body)
                    for n in [m.group(1)]]
                init_names = set(re.findall(r"\binitial\b[^;]*?\b([A-Za-z_]\w*)\s*=", body))
            else:
                decls = []
                for m in re.finditer(r"\bsignal\s+([\w\s,]+?)\s*:\s*[^;:]+;", body, re.I):
                    for n in m.group(1).split(","):
                        decls.append((n.strip(), u.start + m.start()))
                init_names = set()
            for name, pos in decls:
                if not CTRL_NAME_RE.search(name) or name in init_names:
                    continue
                assigned_in = [b for b in blocks if re.search(rf"\b{re.escape(name)}\s*<=", sf.nost[b[0]:b[1]], re.I)]
                clocked = [b for b in assigned_in if b[2]]
                if not clocked:
                    continue
                if any(re.search(r"\bif\s*\(?\s*(?:!|~|not\s+)?\s*\(?\s*" + RESET_NAME_RE.pattern + r"\s*(?:==|=|\)|\bthen\b)",
                                 sf.nost[b[0]:b[1]], re.I) for b in clocked):
                    continue
                if re.search(r"(posedge|negedge)\s+\w*(rst|reset)\w*", " ".join(sf.nost[b[0]:b[0] + 80] for b in clocked), re.I):
                    continue
                scan.add("VRDA-S3", "s3_ctrl_reg_no_init", sf, pos,
                         f"Control register '{name}' has no reset branch and no initial value.")


def s4_duplicate_module(scan: Scan):
    defs: dict[str, list[tuple[SourceFile, int]]] = {}
    for sf in scan.rtl:
        if sf.lang == "verilog":
            for u in sf.units:
                defs.setdefault(u.name.lower(), []).append((sf, u.start))
        else:
            for m in re.finditer(r"\bentity\s+(\w+)\s+is\b", sf.nost, re.I):
                defs.setdefault(m.group(1).lower(), []).append((sf, m.start()))
    for name, places in defs.items():
        files = {sf.rel for sf, _ in places}
        if len(files) < 2:
            continue
        first = places[0][0].rel
        for sf, pos in places[1:]:
            if sf.rel != first:
                scan.add("VRDA-S4", "s4_duplicate_module", sf, pos,
                         f"Module/entity '{name}' is also defined in {first}.")


def s6_single_process_fsm(scan: Scan):
    for sf in scan.rtl:
        for u in sf.units:
            for s, e, clocked in unit_blocks(sf, u):
                if not clocked:
                    continue
                text = sf.nost[s:e]
                rx = r"\bcase\s*\(\s*(\w*state\w*)\s*\)" if sf.lang == "verilog" else r"\bcase\s+(\w*state\w*)\s+is\b"
                for m in re.finditer(rx, text, re.I):
                    var = m.group(1)
                    if re.search(rf"\b{re.escape(var)}\s*<=", text[m.end():], re.I):
                        scan.add("VRDA-S6", "s6_single_process_fsm", sf, s + m.start(),
                                 f"State register '{var}' is decoded and assigned in one clocked block.")


def s7_hls_latch_function(scan: Scan):
    sig = re.compile(r"^[ \t]*(?:static\s+|inline\s+)*[\w:<>,\s\*&]+?[\s\*&]([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{", re.M)
    for sf in scan.hls:
        if re.search(r"\bint\s+main\s*\(", sf.nost):
            continue
        for m in sig.finditer(sf.nost):
            fname = m.group(1)
            if fname in ("if", "for", "while", "switch", "main"):
                continue
            open_idx = m.end() - 1
            close = match_close(sf.nost, open_idx, "{", "}")
            if close < 0:
                continue
            body = sf.nost[open_idx + 1:close]
            raw_body = sf.code[open_idx + 1:close]
            if re.search(r"#\s*pragma\s+HLS\s+(inline(?!\s+off)|pipeline|interface)", raw_body, re.I):
                continue
            if not re.search(r"\bif\s*\(", body) or re.search(r"\belse\b", body):
                continue
            outs = []
            for p in split_top(m.group(2)):
                if "const" in p:
                    continue
                pm = re.search(r"([&*])\s*([A-Za-z_]\w*)\s*(\[[^\]]*\])?\s*$", p.strip())
                if pm:
                    outs.append(pm.group(2))
            for out in outs:
                uncond = False
                cond = False
                depth = 0
                k = 0
                prev_if = False
                for tok in re.finditer(r"[{}]|\bif\s*\(|(?:\*\s*)?\b" + re.escape(out) + r"\b\s*(?:\[[^\]]*\]\s*)?=(?!=)|;", body):
                    t = tok.group(0)
                    if t == "{":
                        depth += 1
                    elif t == "}":
                        depth -= 1
                    elif t.startswith("if"):
                        close_if = match_close(body, tok.end() - 1)
                        prev_if = True
                        k = close_if
                    elif t == ";":
                        if tok.start() > k:
                            prev_if = False
                    else:
                        if depth == 0 and not (prev_if and tok.start() > k and not body[k + 1:tok.start()].strip().startswith("{") and body[k + 1:tok.start()].strip() == ""):
                            uncond = True
                        else:
                            cond = True
                if cond and not uncond:
                    scan.add("VRDA-S7", "s7_hls_latch_function", sf, m.start() + len(m.group(0)) - len(m.group(0).lstrip()),
                             f"Function '{fname}' writes output '{out}' only under an if with no else and no INLINE/PIPELINE.")
                    break


def s8_vhdl_depth1_addr(scan: Scan):
    rx = re.compile(r"(ceil\s*\(\s*log2\s*\(\s*real\s*\(\s*(\w+)\s*\)\s*\)\s*\)|clogb2\s*\(\s*(\w+)\s*-\s*1\s*\)|log2ceil\s*\(\s*(\w+)\s*\))", re.I)
    one_maps: set[str] = set()
    for sf in scan.rtl:
        if sf.lang == "vhdl":
            one_maps |= {m.group(1).lower() for m in re.finditer(r"\b(\w+)\s*=>\s*1\b", sf.nost)}
    for sf in scan.rtl:
        if sf.lang != "vhdl":
            continue
        for m in rx.finditer(sf.nost):
            depth_name = next(g for g in m.groups()[1:] if g)
            line_text = sf.nost[sf.nost.rfind("\n", 0, m.start()) + 1:sf.nost.find("\n", m.end())]
            if re.search(r"maximum\s*\(\s*1\s*,|integer'high\s*\(\s*1|max\s*\(\s*1\s*,", line_text, re.I):
                continue
            default_one = sf.params.get(depth_name) == 1
            if default_one or depth_name.lower() in one_maps:
                scan.add("VRDA-S8", "s8_vhdl_depth1_addr", sf, m.start(),
                         f"Address width {norm(m.group(1))} is 0 when {depth_name} = 1.")


def g2_usplus_primitives(scan: Scan):
    for sf in scan.rtl:
        for inst in find_instances(sf, USPLUS_PRIMS):
            scan.add("VRDA-G2", "g2_usplus_primitives", sf, inst.start,
                     f"UltraScale+ primitive {inst.prim} ('{inst.name}') instantiated.")


RULES = {f.__name__: f for f in (
    d1_pattern_detect_ifelse, d2_complex_mult_split, d3_behavioral_negate, d5_mixed_cascade,
    d6_p_to_c_no_preg, d7_wide_dsp_counter, d8_adder_use_dsp, d9_int8_constant_operand, d10_hls_dsp_width,
    c1_cplx_output_unregistered, c3_keep_hierarchy_cplx, c4_cascade_c_port, c5_hls_cplx_no_cascade,
    m1_uram_cascade_latency, m2_asym_ram_too_deep, m3_uram_bytewrite_mode, m4_hls_uram_t2p, m5_uram_tdp_mode,
    m6_uram_no_ram_decomp, m7_uram_enable_mismatch, m8_mem_rmw_feedback, m9_shallow_ram_block,
    a1_legacy_carry, s1_counter_after_if, s2_large_fsm_encoding, s3_ctrl_reg_no_init, s4_duplicate_module,
    s6_single_process_fsm, s7_hls_latch_function, s8_vhdl_depth1_addr, g2_usplus_primitives,
)}


# ------------------------------------------------------------- applicability
def applicability(scan: Scan) -> dict:
    flags = {"always": True, "dsp": False, "dspcplx": False, "memory": False, "uram": False,
             "hls": bool(scan.hls), "vhdl": any(f.lang == "vhdl" for f in scan.files), "fsm": False, "migration": False}
    evidence: dict[str, list[str]] = {k: [] for k in flags}

    def mark(key, sf, idx, why):
        flags[key] = True
        if len(evidence[key]) < 3:
            evidence[key].append(f"{sf.rel}:{line_of(sf.code, idx)} {why}")

    for sf in scan.rtl:
        for u in sf.units:
            body = sf.nost[u.start:u.end]
            if has_multiply(body):
                m = re.search(r"[\w\])]\s*\*(?!\*)\s*[\w(]", body)
                mark("dsp", sf, u.start + (m.start() if m else 0), "multiply")
            if has_cross_products(body):
                mark("dspcplx", sf, u.start, "complex multiply")
            for mem in unit_memories(sf, u):
                mark("memory", sf, mem.start, f"array {mem.name}")
                if is_ultra(mem.attrs):
                    mark("uram", sf, mem.start, f"ram_style ultra on {mem.name}")
            rx = r"\bcase\s*\(\s*\w*state\w*\s*\)" if sf.lang == "verilog" else r"\bcase\s+\w*state\w*\s+is\b|\btype\s+\w*state\w*\s+is\s*\("
            fm = re.search(rx, body, re.I) or re.search(r"\btypedef\s+enum\b[^;]*\w*state\w*", body, re.I)
            if fm:
                mark("fsm", sf, u.start + fm.start(), "state machine")
            if "use_dsp" in u.attrs:
                mark("dsp", sf, u.head_start, "use_dsp attribute")
        for inst in find_instances(sf, DSP_PRIMS + ("DSP48E1", "DSP48E2")):
            mark("dsp", sf, inst.start, inst.prim)
            if inst.prim == "DSPCPLX":
                mark("dspcplx", sf, inst.start, "DSPCPLX")
        for inst in xpm_instances(sf):
            mark("memory", sf, inst.start, inst.prim)
            if xpm_str(inst, "MEMORY_PRIMITIVE") == "ultra":
                mark("uram", sf, inst.start, "XPM ultra")
        for inst in find_instances(sf, ("URAM288", "URAM288_BASE", "URAM288E5", "RAMB36E5", "RAMB18E5",
                                        "RAMB36E2", "RAMB18E2", "RAMB36E1", "RAMB18E1")):
            mark("memory", sf, inst.start, inst.prim)
            if inst.prim.startswith("URAM"):
                mark("uram", sf, inst.start, inst.prim)
        for inst in find_instances(sf, USPLUS_PRIMS):
            mark("migration", sf, inst.start, inst.prim)
    for sf in scan.hls:
        if re.search(r"hls::dsp58|dsp58::", sf.nost):
            mark("dsp", sf, 0, "hls::dsp58")
        if re.search(r"hls::dspcplx|dspcplx::", sf.nost):
            mark("dspcplx", sf, 0, "hls::dspcplx")
        bm = re.search(r"impl\s*=\s*uram|_uram\b", sf.code, re.I)
        if bm:
            mark("uram", sf, bm.start(), "HLS UltraRAM binding")
            mark("memory", sf, bm.start(), "HLS UltraRAM binding")
    return {"flags": flags, "evidence": evidence}


def inventory(scan: Scan) -> dict:
    """Primitive instantiation counts (post_synth_checks.tcl compares DSPCPLX with the netlist)."""
    counts: dict[str, int] = {}
    for sf in scan.rtl:
        for inst in find_instances(sf, DSP_PRIMS + USPLUS_PRIMS + ("URAM288E5", "RAMB36E5", "RAMB18E5", "LOOKAHEAD8")):
            counts[inst.prim] = counts.get(inst.prim, 0) + 1
        for inst in xpm_instances(sf):
            counts[inst.prim.lower()] = counts.get(inst.prim.lower(), 0) + 1
    return dict(sorted(counts.items()))


# ------------------------------------------------------------------ driver
def detect_lang(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in VERILOG_EXT:
        return "verilog"
    if ext in VHDL_EXT:
        return "vhdl"
    if ext in HLS_EXT:
        return "hls"
    return None


def is_testbench(rel: Path) -> bool:
    name = rel.name.lower()
    if any(fnmatch.fnmatch(name, pat) for pat in TB_FILE_PATTERNS):
        return True
    return any(part.lower() in TB_DIR_NAMES for part in rel.parts[:-1])


def collect_files(root: Path, paths: list[str], include_tb: bool, excludes: list[str]):
    selected, skipped = [], []
    targets = [Path(p) if Path(p).is_absolute() else root / p for p in paths] or [root]
    seen = set()
    for target in targets:
        if target.is_file():
            candidates = [target]
        else:
            candidates = []
            for p in sorted(target.rglob("*")):
                rel_parts = p.relative_to(target).parts
                if any(part in SKIP_DIRS or part.endswith(SKIP_DIR_SUFFIXES) for part in rel_parts[:-1]):
                    continue
                if p.is_file():
                    candidates.append(p)
        for p in candidates:
            lang = detect_lang(p)
            if not lang or p in seen:
                continue
            seen.add(p)
            try:
                rel = p.resolve().relative_to(root.resolve())
            except ValueError:
                rel = p
            if any(fnmatch.fnmatch(str(rel), pat) for pat in excludes):
                skipped.append({"path": str(rel), "reason": "excluded"})
                continue
            if not include_tb and is_testbench(rel):
                skipped.append({"path": str(rel), "reason": "testbench"})
                continue
            selected.append((p, str(rel), lang))
    return selected, skipped


def load_sources(selected, extra_defines: list[str]) -> tuple[list[SourceFile], set[str]]:
    files = []
    for path, rel, lang in selected:
        raw = path.read_text(encoding="utf-8", errors="replace")
        files.append(SourceFile(path, rel, lang, raw, lines=raw.split("\n")))
    defines = set(extra_defines)
    for sf in files:
        defines |= collect_defines(strip_comments(sf.raw, sf.lang), sf.lang)
    for sf in files:
        code = strip_comments(sf.raw, sf.lang)
        code = apply_preprocessor(code, sf.lang, defines)
        sf.code = code
        sf.nost = blank_strings(code)
        if sf.lang == "verilog":
            sf.params = verilog_params(sf.nost)
            sf.units = verilog_units(sf)
        elif sf.lang == "vhdl":
            sf.params = vhdl_params(sf.nost)
            sf.units = vhdl_units(sf)
    return files, defines


def run_scan(root: Path, paths: list[str], include_tb: bool = False, excludes: list[str] | None = None,
             defines: list[str] | None = None) -> dict:
    registry = load_registry()
    by_id = advisories_by_id(registry)
    selected, skipped = collect_files(root, paths, include_tb, excludes or [])
    files, all_defines = load_sources(selected, defines or [])
    scan = Scan(files, registry)
    rules_needed = sorted({a["detect_rule"] for a in registry["advisories"] if a["detect_mode"] in ("rtl", "hls", "rtl+synth")})
    missing = [r for r in rules_needed if r not in RULES]
    errors = []
    for name in rules_needed:
        if name not in RULES:
            continue
        try:
            RULES[name](scan)
        except Exception as exc:  # a broken rule must not hide the others
            errors.append({"rule": name, "error": f"{type(exc).__name__}: {exc}"})
    order = {a["id"]: k for k, a in enumerate(registry["advisories"])}
    scan.candidates.sort(key=lambda c: (order.get(c["id"], 999), c["file"], c["line"]))
    for k, cand in enumerate(scan.candidates, 1):
        cand["key"] = f"RTL-{k:04d}"
        cand["severity"] = by_id[cand["id"]]["severity"]
        cand["category"] = by_id[cand["id"]]["category"]
    return {
        "tool": "scan_rtl.py",
        "schema_version": 1,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "root": str(root.resolve()),
        "files": [{"path": sf.rel, "language": sf.lang, "lines": len(sf.lines)} for sf in files],
        "skipped_files": skipped,
        "defines": sorted(all_defines),
        "applicability": applicability(scan),
        "inventory": inventory(scan),
        "rules_run": [r for r in rules_needed if r in RULES],
        "rules_missing": missing,
        "rule_errors": errors,
        "candidates": [{k: c[k] for k in ("key", "id", "severity", "category", "rule", "file", "line",
                                           "snippet", "context", "message")} for c in scan.candidates],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", help="files or directories to scan (default: --root)")
    ap.add_argument("--root", default=".", help="workspace root; reported paths are relative to it")
    ap.add_argument("--out", default="candidates_rtl.json")
    ap.add_argument("--define", action="append", default=[], help="treat a Verilog/C macro as defined")
    ap.add_argument("--exclude", action="append", default=[], help="glob of files to skip (relative to --root)")
    ap.add_argument("--include-testbenches", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root)
    result = run_scan(root, args.paths, args.include_testbenches, args.exclude, args.define)
    write_json(args.out, result)
    flags = [k for k, v in result["applicability"]["flags"].items() if v]
    print(f"scanned {len(result['files'])} files ({len(result['skipped_files'])} skipped); "
          f"{len(result['candidates'])} candidates; applicable: {', '.join(flags)}")
    if result["rules_missing"] or result["rule_errors"]:
        print(f"WARNING: missing rules {result['rules_missing']}, errors {result['rule_errors']}", file=sys.stderr)
        return 2
    if not result["files"]:
        print("ERROR: no RTL or HLS sources found", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
