# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""lattice.py — the value-fact lattices for the index range dataflow analysis.

The analysis attaches a `ValueFact` to every tensor (ir.Value). A `ValueFact`
is a PRODUCT of small lattices, each tracking one independent property:

  * `Interval`   — integer value bounds `[lo, hi]` over `ℤ ∪ {±∞}`.
  * `BoolFact`   — monotone "known-true" flags (`nonneg`, `is_integral`) used for
                   float reasoning (a float that is provably >= 0, or provably
                   has no fractional part).
  * `AffineFact` — provenance `value = scale*input + offset` of a SINGLE model
                   input, when the producing chain is an invertible integer
                   affine map. This powers question folding (the required index
                   range `[0, s)` is inverted back onto the input's range).

Lattice conventions (a MEET-semilattice with an explicit join):

  * `TOP`  = "no information yet" = the widest element. For an interval that is
    `[-inf, +inf]`; for a bool flag that is "unknown"; for affine that is "no
    single-input provenance".
  * `BOTTOM` = "contradiction" (an empty interval). Reaching BOTTOM means the
    forward and backward facts disagree — an impossible value.
  * `meet(a, b)` (a ∧ b, `&`) = the MOST INFORMATION consistent with BOTH: the
    interval INTERSECTION, boolean AND, affine agreement. Used to combine the
    forward fact and the backward fact for a value, and to combine the
    requirements that several consumers place on a shared value.
  * `join(a, b)` (a ∨ b, `|`) = the LEAST element ABOVE both (safe over-approx):
    the interval HULL, boolean AND-of-agreement. Used when a value can arrive
    from several producers (e.g. the two branches feeding a `Concat`/`Where`).
  * `le(a, b)` (a ⊑ b) = "a is at least as informative as b" (a is a subset /
    a implies b). The solver uses strict narrowing (`a < b`) to decide re-queue.

Every operation is MONOTONE: facts only ever narrow (move DOWN the lattice)
during solving, which — together with the finite descending chains induced by
the concrete integer bounds — guarantees termination on a DAG.

This module has NO onnx / onnx-ir dependency so it can be unit-tested in
isolation.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any, cast

# Sentinels for unbounded interval ends. We use math.inf and -math.inf so the
# ordering/aggregation is arithmetic-friendly; integer bounds are kept as ints.
NEG_INF = -math.inf
POS_INF = math.inf


def _is_inf(x: Any) -> bool:
    return x in (POS_INF, NEG_INF)


@dataclasses.dataclass(frozen=True)
class Interval:
    """An inclusive integer interval `[lo, hi]` over `ℤ ∪ {±∞}`.

    `lo`/`hi` are ints for finite ends, or ±inf for unbounded ends. The empty
    interval (lo > hi) is BOTTOM (a contradiction).
    """

    lo: float = NEG_INF  # int or -inf
    hi: float = POS_INF  # int or +inf

    # ---- constructors ------------------------------------------------
    @staticmethod
    def top() -> Interval:
        return Interval(NEG_INF, POS_INF)

    @staticmethod
    def bottom() -> Interval:
        # canonical empty interval
        return Interval(1, 0)

    @staticmethod
    def point(v: int) -> Interval:
        return Interval(v, v)

    @staticmethod
    def at_least(lo: int) -> Interval:
        return Interval(lo, POS_INF)

    @staticmethod
    def at_most(hi: int) -> Interval:
        return Interval(NEG_INF, hi)

    # ---- predicates --------------------------------------------------
    @property
    def is_bottom(self) -> bool:
        return self.lo > self.hi

    @property
    def is_top(self) -> bool:
        return self.lo == NEG_INF and self.hi == POS_INF

    @property
    def nonneg(self) -> bool:
        """Provably >= 0 (a finite or infinite lower bound at least 0)."""
        return (not self.is_bottom) and self.lo != NEG_INF and self.lo >= 0

    @property
    def has_upper(self) -> bool:
        return self.hi != POS_INF

    # ---- lattice ops -------------------------------------------------
    def meet(self, other: Interval) -> Interval:
        """Intersection: the tightest interval contained in both."""
        lo = max(self.lo, other.lo)
        hi = min(self.hi, other.hi)
        return Interval(lo, hi)

    def join(self, other: Interval) -> Interval:
        """Convex hull: the smallest interval containing both. BOTTOM is the
        identity for join (hull with 'no values' is the other)."""
        if self.is_bottom:
            return other
        if other.is_bottom:
            return self
        return Interval(min(self.lo, other.lo), max(self.hi, other.hi))

    def le(self, other: Interval) -> bool:
        """`self ⊑ other`: self is a subset of other (at least as informative).
        BOTTOM ⊑ everything; everything ⊑ TOP."""
        if self.is_bottom:
            return True
        if other.is_bottom:
            return False
        return other.lo <= self.lo and self.hi <= other.hi

    # operator sugar
    __and__ = meet
    __or__ = join

    def __le__(self, other: Interval) -> bool:
        return self.le(other)

    def __repr__(self) -> str:
        if self.is_bottom:
            return "Interval.BOTTOM"

        def _s(x: Any) -> Any:
            return "-inf" if x == NEG_INF else "+inf" if x == POS_INF else str(int(x))

        return f"[{_s(self.lo)}, {_s(self.hi)}]"


# Tri-state monotone boolean: unknown (TOP) can narrow to True. We never track a
# hard False here — "not provable" stays unknown, keeping the analysis a
# may/definitely lattice where only positive facts accumulate.
_UNKNOWN = None


@dataclasses.dataclass(frozen=True)
class BoolFact:
    """A pair of monotone "proven true" flags for float reasoning.

    `nonneg`      — the float value is provably >= 0.
    `is_integral` — the float value provably has no fractional part (so a
                    following float->int Cast is exact and a Floor/Ceil is a
                    no-op). `None` means "not known".
    Meet = OR of knowledge (either source proving it makes it known); Join =
    AND (only keep what BOTH agree on). This matches: combining independent
    proofs strengthens; merging alternative producers weakens.
    """

    nonneg: bool | None = _UNKNOWN
    is_integral: bool | None = _UNKNOWN

    @staticmethod
    def top() -> BoolFact:
        return BoolFact(_UNKNOWN, _UNKNOWN)

    @staticmethod
    def _meet_flag(a: Any, b: Any) -> Any:
        # known-True dominates unknown; two unknowns stay unknown.
        return True if (a is True or b is True) else _UNKNOWN

    @staticmethod
    def _join_flag(a: Any, b: Any) -> Any:
        # keep True only if both are True.
        return True if (a is True and b is True) else _UNKNOWN

    def meet(self, other: BoolFact) -> BoolFact:
        return BoolFact(
            self._meet_flag(self.nonneg, other.nonneg),
            self._meet_flag(self.is_integral, other.is_integral),
        )

    def join(self, other: BoolFact) -> BoolFact:
        return BoolFact(
            self._join_flag(self.nonneg, other.nonneg),
            self._join_flag(self.is_integral, other.is_integral),
        )

    def le(self, other: BoolFact) -> bool:
        # self ⊑ other iff self knows everything other knows (self is lower).
        def _le(a: bool | None, b: bool | None) -> bool:
            # a ⊑ b  when b unknown, or both True.
            return b is _UNKNOWN or a is True

        return _le(self.nonneg, other.nonneg) and _le(
            self.is_integral, other.is_integral
        )

    __and__ = meet
    __or__ = join

    def __le__(self, other: BoolFact) -> bool:
        return self.le(other)


@dataclasses.dataclass(frozen=True)
class AffineFact:
    """`value = scale * input + offset` for a single model input, when the
    producing chain is an invertible integer affine map (scale != 0).

    TOP = no single-input affine provenance (`input is None`). Two different
    inputs meeting collapse to TOP (we cannot name one input). The identity
    affine of the input itself is `(1, 0, input)`.
    """

    scale: int | None = None
    offset: int | None = None
    input: str | None = None

    @staticmethod
    def top() -> AffineFact:
        return AffineFact(None, None, None)

    @staticmethod
    def identity(input_name: str) -> AffineFact:
        return AffineFact(1, 0, input_name)

    @property
    def is_top(self) -> bool:
        return self.input is None

    def compose(self, scale: int, offset: int) -> AffineFact:
        """Apply `y = scale*self + offset`, composing onto the input map."""
        if self.is_top:
            return self
        return AffineFact(
            scale * cast(int, self.scale),
            scale * cast(int, self.offset) + offset,
            self.input,
        )

    def meet(self, other: AffineFact) -> AffineFact:
        # Agreement: identical provenance is kept; disagreement (or either TOP)
        # is only kept if one side is TOP (then take the informative one).
        if self.is_top:
            return other
        if other.is_top:
            return self
        if (self.scale, self.offset, self.input) == (
            other.scale,
            other.offset,
            other.input,
        ):
            return self
        # conflicting concrete provenance -> cannot name a single input
        return AffineFact.top()

    def join(self, other: AffineFact) -> AffineFact:
        # keep only what both agree on
        if self.is_top or other.is_top:
            return AffineFact.top()
        if (self.scale, self.offset, self.input) == (
            other.scale,
            other.offset,
            other.input,
        ):
            return self
        return AffineFact.top()

    def le(self, other: AffineFact) -> bool:
        # self ⊑ other iff other is TOP or they are equal.
        if other.is_top:
            return True
        if self.is_top:
            return False
        return (self.scale, self.offset, self.input) == (
            other.scale,
            other.offset,
            other.input,
        )

    __and__ = meet
    __or__ = join

    def __le__(self, other: AffineFact) -> bool:
        return self.le(other)


@dataclasses.dataclass(frozen=True)
class ValueFact:
    """The product lattice attached to every tensor: an integer `Interval`, a
    float `BoolFact`, and single-input `AffineFact` provenance.

    Component-wise meet/join/le. TOP is the all-TOP product (no information);
    BOTTOM is any product whose interval is BOTTOM (a contradiction)."""

    interval: Interval = dataclasses.field(default_factory=Interval.top)
    boolean: BoolFact = dataclasses.field(default_factory=BoolFact.top)
    affine: AffineFact = dataclasses.field(default_factory=AffineFact.top)

    @staticmethod
    def top() -> ValueFact:
        return ValueFact(Interval.top(), BoolFact.top(), AffineFact.top())

    @property
    def is_bottom(self) -> bool:
        return self.interval.is_bottom

    @property
    def nonneg(self) -> bool:
        """Provably non-negative from EITHER the integer interval or the float
        `nonneg` flag."""
        return self.interval.nonneg or self.boolean.nonneg is True

    def with_interval(self, iv: Interval) -> ValueFact:
        return dataclasses.replace(self, interval=iv)

    def with_boolean(self, bf: BoolFact) -> ValueFact:
        return dataclasses.replace(self, boolean=bf)

    def with_affine(self, af: AffineFact) -> ValueFact:
        return dataclasses.replace(self, affine=af)

    def meet(self, other: ValueFact) -> ValueFact:
        return ValueFact(
            self.interval.meet(other.interval),
            self.boolean.meet(other.boolean),
            self.affine.meet(other.affine),
        )

    def join(self, other: ValueFact) -> ValueFact:
        return ValueFact(
            self.interval.join(other.interval),
            self.boolean.join(other.boolean),
            self.affine.join(other.affine),
        )

    def le(self, other: ValueFact) -> bool:
        return (
            self.interval.le(other.interval)
            and self.boolean.le(other.boolean)
            and self.affine.le(other.affine)
        )

    __and__ = meet
    __or__ = join

    def __le__(self, other: ValueFact) -> bool:
        return self.le(other)


def strictly_narrows(new: ValueFact, old: ValueFact) -> bool:
    """True if `new` is strictly below `old` (new ⊑ old and new != old), i.e.
    the solver learned something and must re-queue dependents."""
    return new.le(old) and not old.le(new)
