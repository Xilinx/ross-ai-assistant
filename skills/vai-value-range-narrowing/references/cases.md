<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Reasoning examples and regression coverage

The examples are mathematical integers unless a Cast explicitly changes their
representation. They are self-contained, without dependencies on private models.
The regression tests for these examples are not installed with the skill.

## Input contracts and sink constraints

```text
x : int64[2]                         // no additional bounds
out = Add(x, 1)
```

An int32 Add needs `x` in `[-2147483648,2147483646]`, not just a small final
output annotation. The analyzer proposes that sufficient input range but leaves
its fact at the full int64 interval. After the caller supplies `x:[0,79]`, the
range proof supports private input casts, int32 Add, and int64 output restoration.
An existing input `Cast<int32>(x)` already supplies a legal boundary conversion;
its low-bit semantics do not require x to fit int32 beforehand.

With the opt-in contract that the model will not use unspecified ONNX behavior:

```text
row = Add(Mul(x, 64), z)
y = Gather(table[4096], row)
// row is in [-4096,4095]; this does not imply x>=0 or z>=0.
// If z is additionally [0,63], x is constrained to [-64,63].
```

The generic worklist revisits both directions, including backward transfers
whose sibling input changed. No extra manually ordered propagation phases are
needed. Per-tensor intervals cannot express arbitrary correlations between two
unrestricted coordinates. The report asks for those input intervals instead.

## Count chains, comparisons and TopK

```text
mask : bool[B,N,C]                   // [0,1]
wide = Cast<int64>(mask)             // [0,1]
any = ReduceMax(wide, axis=2)        // [0,1], provided C>0
counts = ReduceSum(any, axis=1)      // [0,N]
predicate = GreaterOrEqual(counts, threshold)
values, indices = TopK(counts, K)
```

Use int32 for both reduction input and output. Counts up to 676 or 70000 fit;
a potentially larger count must not silently use a smaller accumulator. A
shared count stays numerical: no count-to-predicate substitution removes the
value observed by TopK. Keep `keepdims`, K, `largest`, and sorting attributes.
TopK indices are bounded by its input axis length, not by K. Full-sort and
slice/reshape consumers retain their ONNX semantics.

Exact signed-int32 comparisons also cover uint16-derived values and scalar
constants that lose precision in bf16. Native library support is a separate
question from this integer-range/type proof.

## Joins, selected elements and guard-local facts

```text
joined = Concat(a:[0,10], b:[100,120])   // [0,120], not intersection
selected = Slice(source, 1, 2)          // a forward source bound survives
// A bound on selected does not bound unselected elements of source.

valid = And(GreaterOrEqual(x,0), Less(x,80))
out = Where(valid, Mul(x,42), -1)        // [-1,3318]
raw = Identity(x)                       // x itself remains unrestricted
```

Where and overwrite Scatter join all possible value sources; Pad joins its
constant with the source. Additive Scatter bounds account for duplicate updates.
Split/Concat preserve forward facts without treating one selected slice as a
bound on the entire source.

A guard constrains the matching elements only. The analyzer can evaluate
integer elementwise arithmetic under a complete guard without changing global
facts. It does not carry that guard through Transpose/Reshape to different
elements. An upper-only guard cannot invent nonnegativity. The range of `out`
does not yet supply a private int32 implementation of unrestricted upstream
arithmetic or its original validity test.

## Clip observations and exact observers

```text
q64 = input
out = Clip((q64 + 1) * 42, 0, 3402)
raw = Cast<float>(q64)
```

For that Clip observation, saturating q64 to `[-1,80]` can suffice under the
source no-unspecified-behavior contract. This is an **observation interval**,
not a fact that q64 originally lies there. Different observers' saturation
intervals join by hull; an exact raw observer keeps its original path.

The engine reports the observation and other users. It emits no automatic
saturation recipe: implementing the clamp on the available types and proving
every replacement intermediate are still necessary. In particular, narrowing
before the multiply must not introduce overflow, and an internal int64 Clip is
not a solution for a target without int64 computation.

Existing integer-to-float observers remain explicit Casts with the original
result type. The independent execution tests include values around 2^24 to
check that preserving the integer value also preserves its original fp32 export.
There is no precision-reduction rule for floating-point arithmetic.

An existing float projection can answer a small integer-threshold observation:

```text
count : int64[B]                         // no extra input range
floating = Cast<float>(Unsqueeze(count)) // already used by another observer
mask = Less(constant[0,1,...,31], Reshape(count))
// Rewrite mask using Reshape(floating) and float thresholds.
```

Thresholds and their adjacent integers are exact even in bf16. Monotonic
conversion preserves the comparison for the entire int64 domain, including
values outside int32. A slot count of 32 does not prove count is in [0,32].
The recipe reuses the existing conversion and retains its other users.

## Wrap semantics and negative indices

```text
Cast<int8>(int64(200))  == -56
Cast<uint8>(int64(-1)) == 255
Cast<bool>(int64(2))   == true
```

A narrowing Cast does not preserve an arbitrary source range or its affine
provenance. A sink constraint can propagate through a proven exact widening
Cast, but not backwards through wrapping. Integer division truncates toward
zero; Mod follows its ONNX `fmod` attribute.

Negative indices remain legal when ONNX permits them. The static GatherND
recipe normalizes them against the original dimensions before flattening;
physical buffer padding must not redefine what -1 means. It uses an int32
Gather DAG because GatherND itself fixes indices to int64 in its schema.

## Coverage and remaining components

| Encountered class | Current treatment / regression |
| --- | --- |
| Tight int64 input boundary; uint16/uint32 input limits | Sufficient requests, accepted type intersections, no automatic acceptance; `test_proposed_input_bound_is_not_a_proof`, `test_uint32_is_not_signed_int32_proof`. |
| Nonnegative flattened coordinates and equivalent Gather/Slice lanes | Trial nonnegative contracts unlock sink proofs; selected bounds do not restrict unused columns. |
| Existing float count projection and small constant thresholds | Exact comparison rewrite without an input count bound; full-domain boundary tests. |
| Shared ArgMax input and unrelated Gather | Index-output fact does not narrow the shared data input; `test_shared_input_argmax_does_not_narrow_unrelated_gather_indices`. |
| Forward/backward affine arithmetic and flattened coordinates | Exact integer inversion, sibling rescheduling, valid signed sink bounds; `test_sink_backprop_linear_index_requires_both_coordinates`. |
| Boolean maximum/count, count threshold, shared count values, rank and full TopK sort | Exact int32 ports, correct accumulator/count bounds and preserved attributes; count/TopK tests. |
| uint16 comparisons and raw scalar offsets | Signed-int32 computation keeps negative offsets and exact integer comparisons; comparison-family/offset tests. |
| Split/Slice/Concat and selected-source soundness | Forward bounds, hull joins and no whole-source inference from a selection; Split/Concat/Slice tests. |
| Complete and incomplete coordinate guards | Selected-result proof only; unrestricted raw producers remain. Private guarded DAG rewriting is not emitted. |
| Clip observation demand and multiple observers | Backward constant affine demands, hull joins, private-path requirements; no range fact or saturation rewrite invented. |
| Cast wrapping, bool conversion and integer-derived float exports | Explicit conversion semantics and observer preservation; native ONNX differential recipe tests. |
| Static GatherND tuples and negative constants | Int32 flatten/Gather recipe; dynamic indexed extents, dynamic tails and nonzero batch_dims remain explicit decomposition gaps. |
| ScatterElements overwrite/add | Join/duplicate-update bounds and int32 port recipes. Backend row-copy/scatter performance choices remain separate. |
| ScatterND with fixed int64 index schema | Blocked pending a reviewed int32 decomposition covering slice updates, duplicates and reduction semantics. Casting back to int64 is not called an int32 implementation. |
| Dynamic Range/reduction extents, empty reductions, NonZero and control flow | Bound what is known; do not promise unsupported dynamic shapes or infer unreviewed identities. Analyze nested control-flow graphs separately. |
| Bounded floating coordinates, f64 conversion, Q/DQ rounding, floating MatMul/LayerNorm | Outside this integer analysis; no precision, quantization or fixed-point rewrite proposed. Integer uses after an unproved float conversion stay unproved. |
| Buffer alignment, DMA padding, tiler/partitioner failures | Not range/type questions. These remain backend/compiler qualification, even when this analysis proves the integer ports. |

Every original PR-176 ONNX reproducer is retained. Its old unconditional
NPU/flag verdicts were replaced: this tool certifies range/type preconditions,
not compiler coverage, positivity flags or end-to-end execution.

## Runtime output sizes

A NonMaxSuppression output has at most `batch * classes * boxes` rows. Shape
bounds can propagate through its column selections, pointwise operations and
shape-preserving Q/DQ without claiming a constant detection count. TopK indices
are bounded by the selected input dimension's upper bound, not by K. The dynamic
output still needs compiler/runtime support.

A Loop scan output with an unrestricted runtime trip count has no finite int32
shape guarantee merely because its trace showed a small batch. Do not use its
sampled value-info shape to prove downstream Shape-to-int32 conversions. A loop
bound/invariant or a retained dynamic implementation is required.

A runtime Resize sizes input likewise cannot be replaced by a traced output
annotation. Preserve the executable interface and recover only shape facts
justified by operation semantics.

## Positive quotient/remainder DAG

For integer `x >= 0` and a positive scalar constant `c`, the analyzer can expose
this exact identity before choosing port widths:

```text
q = Div(x, c)
p = Mul(q, c)       // Mul(c, q) is equivalent
r = Sub(x, p)
```

The replacement is `r = Mod(x, c, fmod=0)`. It requires the same `x` and the
same positive constant in both operations, compatible integer types and shapes,
and a proven nonnegative source bound. It declines zero/negative divisors,
negative or unproved inputs, and mismatched operands. The quotient and product
lie between zero and `x`, so this identity introduces no source overflow.
The existing analysis then proves the replacement port widths; no compiler range
annotations are emitted. Shared quotient/product observers remain unchanged.
Only matched source operations with no remaining uses are removed.
