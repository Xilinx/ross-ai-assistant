---
name: vai-value-range-narrowing
description: Analyze ONNX integer value ranges, identify missing input range contracts,
  and propose schema-correct int32 operator or DAG rewrites. Use for int64 index/count/arithmetic
  chains and compiler narrowing investigations; not floating-point or fixed-point
  precision optimization, quantization tuning, or proof of actual kernel coverage.
allowed-tools: Bash, Read, Grep, Glob, Write, Edit
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
---
<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Value-range based narrowing

Analyze integer ONNX computation for a compiler with native int32 and smaller
integer operations, and int64 conversion at model inputs/outputs. Preserve the
model's declared interface. Actual kernel availability, layout, dynamic-shape
support and performance need separate compiler checks.

Run the read-only analyzer with Python 3.10+ and the dependencies in
`skill_requirements.txt`. Keep outputs in the task's `.idea/` directory.

```bash
python scripts/analyze_narrowing.py model.onnx --output .idea/narrowing.json
```

## Confirm input contracts

**Ask the user before applying any rewrite.** Confirm that rewriting the
ONNX model is acceptable (new graph beside the original). Input guarantees
and a parent hand-off's run consent are not enough by themselves.
**Also ask before applying any rewrite that requires a new input guarantee.**
Use `input_requirements`, `input_contract_alternatives` and `input_queries` to
explain what fact is missing and which rewrite it would unlock. Continue with
independently proven recipes while the contract is unconfirmed.

```bash
python scripts/analyze_narrowing.py model.onnx \
  --input-types '{"coordinates":"uint16"}' \
  --input-ranges '{"offset":{"min":0,"max":79}}' --plan-only
```

Paths above are relative to this skill directory. Use absolute task-output
paths when invoking from another working directory. ONNX text is accepted too.
`--plan-only` emits the compact rewrite handoff without diagnostic facts or
observation demands; unresolved nodes and required contracts remain visible.
Both override arguments accept a JSON object or a JSON filename. They assert
legal input values; they neither change the ONNX file nor configure a compiler.
`--input-types` intersects the named integer type's legal values with the ONNX
input type. A uint32 assertion does **not** prove signed-int32 representability.

Keep these distinctions when interpreting the JSON:

- `facts` are proven using the model and explicitly supplied contracts.
- `input_requirements` are **unaccepted**, sufficient contracts for particular
  recipes. `input_queries` names inputs when a useful numerical
  answer cannot be derived, such as independently varying coordinate terms.
- `input_contract_alternatives` are trial contracts, such as nonnegative
  coordinates, that were checked to unlock the listed recipes. They remain
  unaccepted and never change the original facts. They are sufficient options,
  not proof that the input has that range or that this is the only solution.
- `recipes` identify a local operation/DAG, exact port types, edge-local
  constants and interface casts. A `proven` recipe has a range proof, not a
  kernel-coverage certification. Keep `requires` and fixed-input/fixed-output backend
  obligations when handing it to a rewriter. See [the plan contract](references/rewrite-plan.md).
- `observation_demands` / `observation_groups` describe what a Clip consumer
  observes, including backward Add/Sub/positive-Mul reasoning. These are not
  actual source bounds or executable recipes. A private saturation rewrite
  still needs a supported clamp, safe intermediates and preserved exact users.
- `blocked` distinguishes unproved ranges, schema/decomposition gaps, dynamic
  shapes, control flow and operations outside the reviewed integer semantics.
  Report these limitations instead of treating them as mapped.

Only enable `--assume-defined-integer-behavior` when the caller accepts that the
model **will not use unspecified ONNX behavior**. It permits legal index-use
bounds and mathematical source-integer reasoning. It never makes an overflowing
int32 replacement valid, implies nonnegative indices, or licenses a lossy cast.
Without the option, no such source contract is assumed. See
[examples and limits](references/cases.md).

Give the user: the remaining integer blockers; specific missing input facts;
and proven/conditional rewrite candidates. Explain that a bounded final index
or Clip does not necessarily bound its inputs. Existing input casts may already
provide the required narrowing, including intentional low-bit wrapping.

Apply proven recipes to a new model with the bundled consumer:

```bash
python scripts/apply_rewrite_plan.py model.onnx .idea/narrowing.json \
  --output .idea/rewritten/model.onnx
```

When the plan used `--assume-defined-integer-behavior`, explicitly pass the same
option to the consumer. Conditional recipes are skipped. Supply
`--external-data-dir` to either command when external weights are stored outside
the model directory. The analyzer reads bounded integer constants from external
data (16 MiB per wide-integer tensor, 64 KiB for other numeric tensors,
64 MiB total). Complete-lane index proofs may additionally stream 512 MiB;
additive-scatter zero-seed proofs stream up to 64 MiB per seed.
Proof-relevant bytes are fingerprinted. Floating parameters used only by
uninterpreted matrix/convolution operators stay external even when small.
Shared numerical observers, public outputs and lexical captures retain the
bounded reader. Large parameter blobs stay lazy. By default the consumer preserves unchanged
external tensor references without reading or copying their payloads. Its receipt
provides `external_data_directory`; when the output protobuf is in another
directory, the consumer must resolve external references against that original
root. Keep those files available. Use `--external-data-mode copy` explicitly for
a standalone bundle. Bounded reads needed to verify numerical proofs or convert
literals remain separate from unchanged parameter storage.

For an isolated runner, `--external-data-mode bind` creates empty placeholders
and records each source/destination pair. Mount the source files read-only at
those destinations before loading the rewritten model; unmounted placeholders
are not executable weights. The consumer preserves original model inputs,
outputs, shared users and float exports. It composes native producers directly and moves
private conversions through views when native producer composition is unavailable.
Boolean-to-integer conversions can likewise move before shape/order-only views;
independent boolean users keep their original values. The application receipt
records these movements; they add no range assumptions or compiler range facts.
If the caller has explicit placement directives, pass their original node names
as a JSON list using `--preserve-node-names names.json`. Those nodes keep their
original definitions and schema types; other proven recipes can still apply.
Missing or ambiguous names are errors. Composite rewrites that change a named
node are rejected before output is written. This does not translate compiler-
generated names or establish that a placement directive matched the compiler;
retain and qualify the original caller configuration separately.
Short loops with constant controls can prove scan shapes; unknown controls and
integer overflow do not establish a bound. Control-flow bodies have separate
analysis-only reports and are not rewritten;
their captured outer values are preserved. See [application details](references/rewrite-plan.md#application).

Exact integer DAG simplifications run before target typing: paired comparison/Where
clamps become Min/Max or Clip, and a positive-divisor floor correction is removed
only when the existing nonnegative-input proof makes it identically zero. Shared
users and values captured by control-flow subgraphs remain intact. These recipes
add no compiler range facts.

A guarded NonZero/GatherND row filter feeding one additive ScatterElements can
be replaced with static rows and one cropped rejection row. Private endpoint
clamps keep its arithmetic in int32. The explicit source contract, private-use
checks and native-mapping obligations are described in
[staged rewrites](references/rewrite-plan.md#staged-rewrites).

A narrow comparison recipe can reuse an existing integer-to-float projection:
integer thresholds and both adjacent integers must be exactly representable at
minimum bf16 precision. This preserves the integer predicate without asserting
an input count range. It is not a general floating-point optimization.

The analyzer includes conservative floating numeric bounds solely to justify
integer casts. It can stage private saturation rewrites when every use is a
preserved clamp, predicate, guarded index or exact float observer. Demands join
by hull; they never become source facts. Exact float observers preserve positive
zero from integer conversion. Full-lane ScatterND overwrite proofs can expose
otherwise hidden bounded selections. See [staged rewrites](references/rewrite-plan.md#staged-rewrites).

Runtime shape-control inputs are not specialized from traced output annotations.
Shape/Size-derived int64 calculations used exclusively for tensor geometry stay
in their schema representation: narrowing them would add adapters around CPU
shape computation. Private int64 Cast/Concat/view chains feeding only Resize
sizes also stay in their schema representation, including runtime input sizes.
Their proofs remain in the plan with an explicit preservation
action. Exported values, lexical captures and data/index observers keep the
normal native recipe choices.
Unknown source extensions stay unchanged. Standard ONNX regions retain checker
validation; preserved unknown default-domain nodes have an explicit, narrower
validation scope. When `onnxruntime` is installed, ORT execution adds evidence
where kernels exist; `onnxruntime` is optional and is not listed in
`skill_requirements.txt`. Do not disable the checker globally or treat an ORT
missing-kernel error as a range failure.

The skill does not authorize publication. Schema validation and reference
execution do not certify compiler mapping or complete hardware compilation.

[Implementation notes](references/implementation.md).

## Qualify the rewritten model against compiler intent

Use the analyzer's built-in `int32` policy. Compile the original and rewritten
models with `get_capability` on the same compiler, with the same configuration.
Skip a rerun when successful capability evidence from the same compiler and
configuration already shows zero unsupported operations. Rerun recorded compiler failures and report the
original and rewritten outcomes independently.

The target is native integer computation with conversion at graph boundaries,
not merely replacing int64 annotations or obtaining a checker-valid graph.
Compose proven recipes into native islands. Keep schema-required int64 ports
legal and identify their compiler-lowering obligations explicitly; do not
interpret a schema adapter as a request for an int64 compute kernel.

Start with the largest observed remaining gaps. Compare original and rewritten
models on the same candidate compiler, with the same configuration and accepted
input contracts. Also compare on an unchanged compiler to separate rewrite gains
from compiler improvements. Inspect unsupported node identities and reasons;
equal counts can hide a newly lost operation. Preserve private evidence in `.idea/`.

For each remaining gap, distinguish an unproved input contract, an avoidable
rewrite conversion, a schema-required adapter needing compiler canonicalization,
and independent kernel/layout/dynamic-shape support. Reduce avoidable conversions
to a self-contained regression before changing the consumer. Preserve shared
wide observers. Exact integer widening followed by conversion back may disappear,
including across shape/order-only views; lossy round trips and arithmetic do not
inherit that rule. Do not add range assumptions just to improve coverage.

A [complete-slot ScatterND recipe](references/complete-slot-scatter.md) can replace
an ordered full-grid overwrite with a padded row update. It requires explicit
source-defined behavior, preserves shared values and the public schema, and
records native geometry/index-transport obligations without adding input ranges.

[Closed controls and static copy views](references/closed-controls-and-copy-views.md)
can normalize a proved singleton Loop for the compiler's existing unroller and
represent a small full-axis reverse as Gather. These rules preserve all data
observers, add no input ranges, and keep native unrolling/layout obligations
separate from ONNX equivalence.

[Complete channel-suffix overwrites](references/complete-channel-suffix-scatter.md)
can replace an exclusive, fully constant-index FLOAT32 ScatterND chain with
positive-zero padding and channel concatenation. They preserve existing Q/DQ
and raw interfaces, reject shared intermediate results, and require no new
input contract. Native Pad/Concat mapping remains a separate obligation.

For explicitly reviewed, exact-context CPU binding feedback, a separate opt-in
selection step preserves source-width carriers where narrowing has no observed
native benefit. It leaves the analyzer proofs and default target profile intact:

```bash
python scripts/select_cpu_schema_bindings.py model.onnx baseline-plan.json \
  --feedback feedback.json --application-context context.json \
  --output selected-plan.json
python scripts/apply_rewrite_plan.py model.onnx selected-plan.json \
  --application-context context.json --output .idea/rewritten/model.onnx
```

Pass the same accepted defined-behavior option and external-data directory when
required by the predecessor. Feedback and application contexts are immutable
JSON artifacts; their required fields and review limits are documented in the
[CPU binding plan contract](references/rewrite-plan.md#reviewed-cpu-schema-binding-choices).
This does not certify kernel coverage or permit a whole-model fallback.
