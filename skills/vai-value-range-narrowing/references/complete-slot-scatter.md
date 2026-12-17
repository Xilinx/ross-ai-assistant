<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Complete slot ScatterND observation

The structural recipe handles a static floating overwrite:

```text
data:    float[1,64,R,C]       R*C = 24
updates: float[1,R,C]
indices: int64[1,R,C,4] = Concat(batch_zero, repeated_slot, row_grid, column_grid)
out = ScatterND(data, indices, updates, reduction="none")
```

The constant fields must enumerate every row and column in row-major order.
Row and column fields can be separate or an interleaved two-component constant.
The slot field must be copied from a single signed i32/i64 element using
reviewed static shape operations. An exact i32-to-i64 extension of the assembled
grid is allowed. Ranges alone cannot establish the ordered-grid proof.

The caller must explicitly accept source-defined behavior. The original
ScatterND requires a legal slot in `[-64,63]`; this is a consumer-specific
execution obligation, not a discovered input range or an accepted numeric
input contract. No raw slot, grid, payload or independent observer is narrowed
or replaced. Invalid source slots are outside this recipe's stated domain.

Each legal slot selects a complete, nonduplicated row after flattening to
`[64,24]`. Normalize negative slots against **64**, then pad data to `[128,32]`.
Use two update rows: the normalized real row and a zero update to dummy row64.
The real row is always0..63, so the two updates are disjoint. Crop the result to
`[64,24]` and restore the original shape. The padding and crop preserve arbitrary
source data, all update values and their element order. The recipe does not
require a zero base tensor.

The static geometry meets the intended ScatterND2D transport constraints:
height128, width32 for sixteen-bit floating storage, and an even scalar count
for unsigned sixteen-bit indices. These constraints describe a candidate
implementation, not certified coverage. The ONNX graph retains FLOAT payloads;
any compiler floating storage choice remains a separate policy and validation.

The private index computation uses exact small integers through FLOAT. All
valid slots, zero,64 and intermediate normalized indices are exactly represented
in f32, f16 and bf16. Runtime integer conversion, native operation availability,
Pad/Slice placement, overlay compatibility and execution still need qualification.
The rule records these obligations with `coverage_certified=false`.

ONNX ScatterND retains its required int64 indices port. The graph constructs a
uint16 pair, reshapes it to `[2,1]`, then exactly extends it to int64. A narrowly
recognized padded-row signature preserves this existing schema extension from
generic int32 rematerialization. The analyzer reports the preservation hint;
the applier independently reconstructs it and records the skipped recipe IDs.
Hints cannot preserve unrelated wide conversions, provide range facts or
certify a native mapping. Shared and captured source values remain live.
