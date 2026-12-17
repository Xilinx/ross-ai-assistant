<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Implementation

The generic `lattice.py` and `dataflow.py` solve the facts. The worklist
rejects duplicate producers, duplicate node identities and self-cycles, and
wakes backward consumer transfers when their sibling inputs change. The round limit is a conservative failure,
not a partial proof.

The index-only recursive/classification/scan/report entrypoints were replaced
by focused modules:

- `range_analysis.py`: ONNX model facts, integer interval transfers, opted-in
  valid-use constraints, guard-local reasoning, and bidirectional fixed point.
- `rewrite_plan.py`: schema-aware local recipes, sufficient unaccepted input
  contracts, observation requirements and explicit unsupported components.
- `analyze_narrowing.py`: read-only JSON CLI and public `analyze()` API.
- `apply_rewrite_plan.py`: compose proven recipes into a new ONNX model bundle.
- `float_bounds.py`: directed floating bounds for integer bridge proofs.
- `observation_rewrites.py`: closed observation demands and private saturation.
- `lane_overwrites.py` / `structural_rewrites.py`: verified complete-lane updates.
- `shape_facts.py`: recover conservative shapes after runtime shape controls.
- `loop_bounds.py`: prove short constant-control scan lengths and independently
  infer the per-iteration shape, without unrolling the executable loop.
- `model_validation.py` / `extension_schemas.py`: scoped validation and reviewed
  extension type constraints.

This avoids preserving the older assumptions that Concat has its first input's
range, Gather/Scatter are backwards-transparent, or a sign-preserving Cast
always preserves its input value. Integer endpoints and inverse affine
calculations use Python integers, including values above 2^53.

The analysis uses only tensor-wide intervals. It does not track arbitrary
per-element equalities, relational polyhedra, path-dependent input contracts or
general floating-point precision. Equivalent constant lane selections share
facts without narrowing unselected elements. Existing integer-to-float
projections can support exact small-threshold integer observations. A fixed point is only as expressive as those facts;
additional sweeps cannot replace missing relations or transfer functions.

Tests include original lattice/worklist cases, reduced ONNX reproducers,
the generalized spike cases and counterexamples, and an independent minimal
consumer that reconstructs recipes using ONNX APIs. It runs ONNX's reference
evaluator before/after on legal boundary inputs. The bundled application command also has differential tests for composition,
shared observers, external constants and unchanged control-flow captures.

Runtime: ONNX and NumPy. Tests additionally use pytest and onnxscript. No SDK,
board, compiler build or network access is required after installing
those dependencies. Output files use exclusive creation to avoid overwriting
existing evidence; ONNX models and external weights are not modified.
