<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Closed controls and static copy views

Two independent structural rules expose ordinary static computation without
introducing input-range assumptions or another loop inliner.

For a Loop with an immutable positive scalar INT64 trip limit and true scalar
BOOL entry condition, the existing bounded control evaluator may prove exactly
one execution. For example, an int32 carry initially zero, incremented to one,
converted exactly to FLOAT and compared with FLOAT one yields false on the first
execution. The rule redirects only this Loop's limit to a fresh constant one and
its body's continuation output to a fresh true constant. The original predicate
remains available to all carry, scan and data users. The iteration limit stops
after one execution, so the changed continuation is unobservable. The compiler's
existing constant-Loop unroller owns cloning, scan stacking and capture handling.

Unknown controls, overridable initializer defaults, overflow-dependent proofs,
zero/false entry and multiple iterations are excluded. A malformed body whose
formal input is also a local initializer is rejected conservatively; this does
not assert such a body is a valid ONNX model. The rule adds no raw range fact.

A separate rule represents a small static full-axis reversal as Gather with
nonnegative descending INT64 indices. Every other axis must remain unchanged;
partial reversals, multiple reversed axes, dynamic or nonconstant parameters and
axes longer than 4096 are excluded. Slice axes and endpoint clamping are checked
against freshly inferred shapes, rather than traced intermediate annotations.
This is a copy permutation, with no change in numeric representation.

The implementation supports root operations and a reversal directly inside a
proved singleton Loop body. It does not recursively specialize arbitrary control
flow. Recipes bind the original root owner, body location, node identity and proof;
the applier derives these again and rejects modified instructions. Generated
constants use the existing global name reservation across graph inputs, outputs,
initializers and nested graphs. Shared source values and all original body nodes
remain unchanged, except the selected Slice becomes the equivalent Gather.

Native mapping obligations remain explicit: the selected compiler must perform
constant Loop unrolling and support the resulting Gather/layout. These are not
requests for a native Loop kernel or guarantees of target coverage, physical
partition counts, ordinary compilation, numerical NPU accuracy or performance.
