<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Complete channel-suffix overwrites

An exclusive chain of constant-index `ScatterND` operations can sometimes be
represented as copies without a scatter kernel. For a positive-zero FLOAT32
seed `[1,C,H,W]`, require exactly one overwrite for every channel `k`:

```
indices[k] = [(0,k,row,col) for row in 0..H-1 for col in k..W-1]
updates[k] : FLOAT32[1,1,H,W-k]
```

The indices must have shape `[1,1,H,W-k,4]` and exactly this tuple order. The
replacement left-pads each update with `k` positive zeros and concatenates the
channels along axis 1. For example, a `[1,3,2,5]` seed becomes:

```
Concat(U0, PadLeft(U1,1), PadLeft(U2,2), axis=1)
```

This preserves arbitrary FLOAT32 payloads, including signed zero, infinities and
NaN bit patterns. It introduces no arithmetic, numerical input promise or
assumption that the model will not use unspecified ONNX behavior. Existing
Q/DQ operations and their parameters remain untouched. The unmodified source
interface and all other observers remain authoritative.

The initial scope is standard ONNX opsets 13–18, batch-one rank-four FLOAT32
payloads, positive static dimensions, at most 256 channels and `C <= W`. The
seed and total grid proofs are each bounded to 64 MiB. Grid constants use the
existing constant-read budget. A larger external zero seed uses the existing
bounded streaming proof; the receipt records the actual byte count and digest.
A zero comparison alone is insufficient: negative-zero seed bits are rejected.
An initializer that is also a graph input is overridable and is not a constant.

Only default overwrite semantics are accepted. An explicit `reduction="none"`
is allowed only when the source opset declares that attribute. Unknown
attributes, incomplete or reordered grids, duplicate/negative destinations,
wrong update shapes and shared/exported/captured intermediate chain results
are rejected. The application recomputes the complete recipe and compares its
proof, shapes, indices, seed and obligations against the plan before emitting
any replacement. The final result retains its original name and observers.

The recipe records `native_mapping_obligations` for Pad/Concat geometry,
quantized matching and compiler-selected storage. `selected_target_storage`
remains unknown and `coverage_certified` is false: source-level copy equivalence
does not qualify a compiler's floating storage choice or prove native coverage.
Compare the actual three capability API fields on the intended compiler and
configuration, then run the required execution checks for the changed model.
