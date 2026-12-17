<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Rewrite-plan contract: integer-narrowing-plan/v1

The JSON is an analysis result, not an instruction to modify a model. Its
`scope` is `top-level-local-alternatives`, not a whole-model replacement.
`--plan-only` omits diagnostic facts/observations but preserves blockers. The
rewriter must know ONNX and enforce the preconditions below. `facts` is diagnostic;
recipes contain the information needed to reconstruct the candidate.

## Identity and preconditions

- `source.sha256` hashes the original ONNX file bytes, or the deterministic
  serialization for an in-memory model. `source.opsets` fixes schema versions.
  ONNX text hashes the text file. Bounded external constants and streamed complete-lane indices can support exact
  proofs; `source.external_constants` fingerprints every byte slice used.
- A node identity contains its zero-based graph index, name, domain, op type and
  output names. Match all fields; names alone can be empty or duplicated.
- `accepted_input_contracts` must remain true at execution. Proposed
  `input_requirements` have stable report-local IDs and `accepted:false`.
  A recipe with `requires` cannot run until those specific bounds are confirmed.
  Different local recipes can need different bounds: intersect confirmed
  requirements when composing them; an empty intersection is not a valid model.
- `policy.assume_defined_integer_behavior` records the source contract used
  by the analysis and rewriter. Applying the plan requires explicit acceptance.
  The resulting ONNX expresses the selected operations and casts directly;
  reproducing the source range analysis inside the compiler is not required.
  Unsigned uint32 values above INT32_MAX are not signed-int32 values.

## Retarget one operation

`operation: retarget_integer_ports` preserves the operation, domain and existing
attributes except explicitly listed `attributes` updates (for example Cast's
`to`). `ports` names input/output indices and their replacement element type.
Preserve rank, dimensions, axes, broadcasting, `keepdims`, TopK K, sort order,
`largest`, and selection attributes.

`boundary_casts` gives the exact incoming consumer port or outgoing producer
port. Incoming casts create a private value for that consumer. Outgoing casts
restore the old tensor name/type for **all original uses**, including graph
outputs and unrelated integer/float observers; the inner result gets a fresh
name. Do not mutate a shared initializer or tensor's type globally.

`constant_inputs` replaces only that input edge with the given typed scalar.
For a retargeted integer `Clip`, materialize omitted bounds using the selected
type's endpoints: `Clip<i8>(x, 1, _)` becomes `Clip<i8>(x, 1, 127)`.
This needs no additional range fact: every value of that integer type lies
within those endpoints. The receipt lists the inserted constants under
`materialized_clip_limits`. Leave unselected operations and floating-point
unbounded clamps unchanged, including their behavior for infinities.
For example an int64-min Clip bound becomes int32-min when the data is proven
int32: it is inactive on exactly the same inputs. Other uses keep the original
constant. This is distinct from a narrowing Cast, which would wrap the literal.

A downstream recipe may directly consume an upstream recipe's native int32
result. Remove the intervening restoring/narrowing casts only after checking
both recipes and their accepted contracts. Keep the restoration for remaining
original users. An exact integer widening followed by conversion back to its
source type is identity, also across shape/order-only views. A consumer may compose
these private paths without introducing an int64 internal implementation; preserve
any wide branch still observed elsewhere. A lossy intermediate conversion does not
satisfy this rule. The local alternatives do not promise zero unsupported ops:
remaining int64 producers/consumers must also be implemented or remain fallback.

Keep a boolean Cast directly before ReduceMin or ReduceMax when its input
comes from a view such as Transpose. The Cast can narrow to int32. Its position
lets the compiler recognize the boolean reduction and select its byte kernel
when the reduction is nonempty.

```json
{
  "operation": "retarget_integer_ports",
  "node": {"index": 0, "name": "", "domain": "", "op_type": "Add", "outputs": ["y"]},
  "ports": [
    {"direction": "input", "port": 0, "type": "int32", "range": {"min": 0, "max": 79}},
    {"direction": "input", "port": 1, "type": "int32", "range": {"min": 1, "max": 1}},
    {"direction": "output", "port": 0, "type": "int32", "range": {"min": 1, "max": 80}}
  ],
  "constant_inputs": [],
  "boundary_casts": [
    {"tensor": "x", "at": {"node": 0, "input": 0}, "to": "int32"},
    {"tensor": "one", "at": {"node": 0, "input": 1}, "to": "int32"},
    {"tensor": "y", "at": {"after_node": 0, "output": 0}, "from": "int32", "to": "int64", "preserve_all_original_uses": true}
  ],
  "attributes": {}, "fixed_outputs": [], "requires": [], "preserve_other_uses": true
}
```

## Native target preferences

An optional `policy.native_integer_preferences` maps operator names to ordered
native types. The planner applies these preferences to already proven recipes
only. Each changed port's `type`, associated boundary cast and scalar literal
type records the resulting choice. The consumer must honor those per-port
types rather than assuming int32 throughout. Different native producers and
consumers compose through direct conversions; ABI restoration remains private
to users that require the original representation.

The selection checks the ONNX type constraint and every affected data-port
proof. A selection-specific proof permits conversion of unobserved elements
as described below. Index type parameters remain independent of payload
parameters. Reductions are excluded because output bounds alone do not prove
that a narrower accumulator is safe. Preferences are not assertions of kernel
availability and do not accept previously conditional input contracts.

## Fixed ONNX output types

ArgMax/ArgMin/TopK indices and Shape/Size outputs remain int64 in legal ONNX.
`fixed_outputs` records their proven range, an int32 output adapter, and
`requires_backend_fixed_output_lowering:true`. Keep the legal ONNX producer,
insert a private Cast adapter for narrowed consumers, and separately verify the
compiler can lower that producer to a native int32 implementation. A Cast after
an int64-only operator is not itself proof of a native implementation.

`existing_integer_input_conversion` identifies an already legal input Cast.
Keep it, including ONNX wrapping or boolean conversion semantics. It needs no
new assertion that the original int64 values fit the smaller type. Other users
of that int64 model input remain independent.

## GatherND decomposition

`gathernd_to_flat_gather` handles `batch_dims=0`, static indexed dimensions and
static trailing data dimensions, with a fixed nonzero coordinate tuple length.
It records the original indexed extents, row-major strides, replacement data
shape, linear-index reduction and result dtype. The indexed product must fit
signed int32. Either the source contract guarantees valid tuples, or a supplied
range proves every component legal on every indexed axis.

Reconstruct with int32 indices and arithmetic:

```text
small = Cast<int32>(indices)
negative = Less(small, 0)
delta = Where(negative, original_indexed_extents, 0)
normalized = Add(small, delta)
linear = ReduceSum(Mul(normalized, strides), axis=-1, keepdims=0)
flat_data = Reshape(data, data_reshape)
out = Gather(flat_data, linear, axis=0)
```

Use the original extents to normalize negative indices, before physical padding.
`delta` avoids eagerly evaluating `positive_index + extent` in an unselected
Where arm, which could overflow. Preserve the data element type; when
`data_type` requests int32, use private data/output casts to implement it and
restore `restore_output_type`. The output shape follows GatherND's original
index prefix and data suffix. Build reduction axes according to the source
opset. No batch-dimension or dynamic-tail rewrite is implied.

## Validation boundary

The source must be a well-formed ONNX model. Recipes are alternatives under a
stated integer capability policy, not actual VAIML mapping results. An applying
tool must verify schema/type/shape correctness after composition and compare
original versus rewritten execution with legal inputs, including boundaries,
negative indices, wrapping casts, shared observers and sort order. The tests
include independent recipe reconstruction and ONNX ReferenceEvaluator checks.
The bundled application command composes proven recipes; it does not certify
compiler or kernel coverage.


## Selection and existing float observations

A `selection_proof` permits a private conversion of an integer data source when
all selected output elements fit int32, even if unselected source elements would
wrap. Conversion commutes with selection. This does not narrow the source fact
and cannot be used for sorting or ordering decisions.

`integer_compare_via_existing_float_projection` names the comparison, varying
operand port, an existing earlier integer-to-float Cast of the same ordered
elements, its dtype, and a reshape to the comparison operand's shape. Convert
the constant operand to that dtype and retain the comparison's operand order.
The proof checks constant integer thresholds in [-255,255], with each threshold
and its neighbors exactly representable at minimum bf16 precision. Monotonic
integer-to-float conversion therefore cannot cross a comparison boundary. No
bound on the original count is required. Transposed elements and unrelated
projections are rejected. Other uses of the integer source remain unchanged.

## Application

`apply_rewrite_plan.py` verifies the source protobuf hash, proof-relevant external
constant hashes, node identities, and the explicit source-behavior contract.
It applies only proven recipes without outstanding requirements. It preserves
model ABI, reuses native results between recipes, restores original types for
other users, and removes dead standard ONNX nodes. Custom operators and lexical
captures inside unchanged control flow are retained.

Integer conversions of immutable literals are materialized as typed initializer
data. Independent consumers can share that storage without sharing an executable
Cast node; observers of the original wide literal retain its original value and
type. An initializer that is also a graph input is an overridable default. It
does not supply a constant value or an accepted input range, and its runtime
overrides must remain effective in the rewritten model.
Shape inference also hides these defaults, including when clearing traced
annotations, so a default reshape size cannot prove a runtime arithmetic range.

External tensor locations, offsets and lengths are preserved by default, without
reading or copying unchanged parameter payloads. The receipt records
`external_data_mode: "reference"` and `external_data_directory`, the original
external-data root (including an explicit `--external-data-dir` override). A
consumer must use that root when the output protobuf is in another directory;
loading the output path alone does not provide it. Keep the original files
available. Proof validation and literal conversion can still require bounded
numeric reads.

Use `--external-data-mode copy` to create a standalone bundle. The Python API
and CLI also offer `bind` mode for an executor that supplies read-only mounts at
the returned destinations;
empty placeholders alone are not a runnable model bundle. This mode is for
large validation runs, not model distribution. Schema checking uses unchanged
external initializers as typed inputs in a separate validation copy. The saved
model still references its original weight values.

Do not interpret successful application or zero unsupported capability results
as successful DSE, backend generation, AIE compilation or execution. Record
those checks separately.

## Fixed ONNX input types

`fixed_inputs` records legal int64 index ports whose values fit int32 and whose
indexed extent fits signed int32. Keep an int32-to-int64 schema adapter at that
port while retargeting independent data/update ports. The recipe carries
`requires_backend_fixed_input_lowering:true`: the compiler must implement the
index operation natively or fold the adapter. Schema-correct casts alone do not
prove coverage. Negative legal indices retain their original meaning.

## Staged rewrites

`pre_rewrites` describes a proven structural or observational transformation.
`after_pre_rewrites` is the complete plan for that transformed graph, including
its hash and remaining contracts. Apply stages in order; do not mix facts or node
indices from different stages. For a user-facing prompt, follow
`after_pre_rewrites` to the final stage and report that stage's
`input_requirements`, `input_queries` and unaccepted `input_contract_alternatives`.
Earlier-stage requests describe the graph before the selected pre-rewrites;
they are not additional requirements for the final recipes. An empty final list
means no additional request of that kind under the recorded accepted contracts,
not that trial contracts have become accepted facts. Requirements and queries
are independent: an empty `input_queries` list does not discharge nonempty
`input_requirements` or make conditional recipes proven.

Describe the rewrite as the ordered `pre_rewrites` at each stage followed by the
final stage's recipes. Keep each stage's source hash, node identities and
report-local requirement IDs attached to that stage; do not flatten or combine
IDs across stages. The full JSON retains the earlier stages for proof and
application, even when a human summary shows only final outstanding requests.
`--plan-only` strips diagnostic facts recursively,
retaining recipes, required contracts, queries, blockers and backend obligations.

`saturate_float_integer_observation` records the source Cast identity, private
floating clamp interval, affected nodes, exact float observers and preserved
terminals. All paths must end in closed clamps, complete guards, filtered legal
indices or exact observers. Clamp endpoints round outward in the source floating
type. Every resulting native integer intermediate must independently fit int32.
The source no-unspecified-behavior contract does not permit replacement overflow.

An exact integer-to-float observer can bypass the integer chain only when the
floating source is integral, any widening is exact, and at most one supported
correctly rounded affine operation is crossed. Normalize zero with an explicit
Equal/Where so integer zero becomes positive floating zero; signed zero and
reciprocal infinity are observable. Reject nonintegral sources, earlier precision
loss and unsupported multiple arithmetic steps.

`full_lane_scatter_to_concat` requires a complete unique enumeration of the
indexed prefix at one last-axis lane. `select_overwritten_lane` follows the exact
updated/original lane through order-preserving views. These proofs do not bound
untouched lanes. Streamed external index tuples must satisfy the full enumeration
and byte fingerprint checks; sampling is insufficient.

`boundary_conversion_through_movement` moves an existing pointwise Cast through
views or selections to a model input, preserving intentional integer wrapping
and other wide users. It does not cross arithmetic or sorting. Prefer a proven
native producer when its selected value already fits int32. Shared input paths
requiring different physical types remain a compiler boundary-matching concern.

`nested_subgraphs` reports typed body analysis and parent-derived capture bounds.
It is analysis only: the consumer preserves bodies and lexical captures rather
than claiming control-flow lowering. Unknown extension operators likewise need
separate reviewed semantics and native mapping. In particular, an operator that
returns zero for out-of-range indices cannot inherit Gather's valid-index fact.

`application.action = preserve_schema_shape_control` leaves a proven recipe
unapplied when its entire connected int64 Shape/Size-derived region is used only
for shape, axis, repeat or Slice-bound controls. The proof remains available;
the action avoids inserting narrow/restore adapters around structural CPU work.
The consumer rechecks the source graph rather than trusting the hint and lists
these decisions in `preserved_schema_shape_controls`. A graph output, lexical
capture, data observer or Gather/Scatter index use disqualifies the component.
This neither specializes runtime sizes nor asserts NPU support for dynamic shapes.

The same action preserves private int64 Cast/Concat/view components used only
as Resize sizes, even when geometry comes directly from an integer input:

```text
%image_size : int32[2]
%wide = Cast<int64>(%image_size)
%sizes = Concat([1, 1] : int64[2], %wide)
%output = Resize(%data, sizes=%sizes)
```

Keep this schema-int64 control path instead of introducing an int32 Concat
followed by a new int64 restore. This policy does not preserve arithmetic or
Gather producers: an existing widening Cast can delimit the host control tail
from independently narrowed computation. Roots must be integer inputs,
constants, or narrow values entering through that Cast. Exported values,
lexical captures and data/index observers stop this preservation.

`filtered_additive_scatter` removes a private ordered row-compaction region:

```text
q = Cast<int64>(floating_coordinates)
valid = And(0 <= q.x < X, 0 <= q.y < Y, 0 <= q.z < Z)
rows = Transpose(NonZero(valid))
selected = GatherND(Concat(q, zero_column), rows)
index = linear_integer_expression(selected)
out = ScatterElements(zero_canvas, Expand(index), GatherND(payload, rows), add)
```

Its spec names the source Scatter, floating projection, axis bounds, linear
expression, private intermediates and zero-seed proof. Each coordinate is
privately clipped to `[-1, upper]` before conversion to int32. Integer endpoints
preserve truncation and the complete validity predicate, including values in
`(-1, 0)`. All private arithmetic, including rejected rows, must fit int32;
accepted destinations must fit the original canvas. The replacement sends
rejected updates to one additional row and slices that row away. Original row
order and payload values are retained without multiplying payloads by masks.

This recipe requires the explicit defined-integer-behavior contract. Compacted
values cannot escape the region; shared original coordinates and predicates
remain observable. External positive-zero seeds are streamed up to 64 MiB and
fingerprinted in the recipe. Application rederives this proof, including seed
bytes, before emitting the graph. Native integer selectors, casts and scatter
shapes still require compiler qualification.

### Private guarded-coordinate observations

With the explicit contract that the model will not use unspecified ONNX
behavior, the `guarded_coordinate_observation` structural rule can clone a bounded private
observation of float-derived integer coordinates. For example:

```text
q = Cast<i64>(coordinates)
x, y = constant_columns(Reshape(q))
valid = (0 <= x && x < 16) && (0 <= y && y < 32)
index = Where(valid, x * 32 + y, 512)
```

The rule traces only static, constant-controlled views and column selections.
It requires complete conjunctive lower and upper integer bounds, exact scalar
constant limits and safe int32 arithmetic for every replacement intermediate.
Its private floating paths clip at one integer outside each accepted interval
before truncating to int32. Thus a negative fraction such as `-0.5` still
truncates to zero. Multiple bounds are intersected for the complete conjunction;
shared individual predicates retain their original computation.

The transformation replaces only this Where observation. Other raw coordinate
or arithmetic exports, shared users and lexical captures remain unchanged. The
Where result retains its declared int64 interface. A partition exporting raw
unbounded coordinates without the complete guard context does not obtain a
new range proof from this rule. No input range contract is introduced.

The source ONNX equivalence proof is separate from native precision and kernel
qualification. Each rule and rewrite receipt includes
`native_mapping_obligations` with a
`private_clip_endpoint_storage_precision` entry: exact endpoint values,
`source_precision_proven`, candidate-type `exact_in` flags,
`selected_target_storage: null`, and `coverage_certified: false`. A compiler's
chosen physical floating type must represent every endpoint exactly. For
example, a float32 endpoint 259 rounds to 260 in bfloat16; 65536 overflows float16.
Neither case is certified by a float32 source proof. The target profile does not
silently supply a floating storage policy. Inspect these obligations and qualify
actual compiler mapping separately before treating a rewrite as a native target.

### Private four-class OneHot floating observations

`observed_four_class_onehot` replaces a floating observation of a four-class
OneHot with equality masks:

```text
hot = OneHot(index:i64[1,1], depth=4, values=[0,1], axis=-1)
observed = Cast<f32>(hot)
// Replace only observed:
x = Reshape(Cast<f32>(index), [1,1,1])
observed = Cast<f32>(Equal(x,[0,1,2,3]) OR Equal(x,[-4,-3,-2,-1]))
```

The rule also accepts int32 indices and an exact int32/int64 adapter between
OneHot and its floating observer. It preserves independent index, OneHot and
adapter users. Negative classes and every out-of-range all-off result remain
defined; no input range or unspecified-behavior contract is needed.

The spec identifies `node`, `onehot`, `indices`, `indices_type` and the optional
`adapter`. Application rederives the complete proof before emitting the private
path. Its `integer_class_equality_projection` native obligation records the
keys, their neighbors, supported floating representations and the required
runtime input-conversion property. These values must stay distinguishable in
the selected physical representation. Native conversion, comparison broadcast
and boolean-output conversion still need compiler qualification.


## Source order and application receipts

The source digest and recipe node indices always refer to the original ONNX
bytes and original node list. The consumer emits nodes in dependency order,
using original indices to break ties. It records the top-level original indices
in `source_node_emission_order` and whether that list changed in
`source_node_order_changed`. A valid already ordered source keeps its order.
Nested copied subgraphs are ordered within their lexical scopes; captured outer
values remain dependencies, including graph outputs that directly name them.

Ordering does not introduce a numeric input contract or bypass validation.
Missing values, duplicate definitions and dependency cycles reject application.
Optional empty node outputs and graph-input/initializer overlap remain valid.
The original model is never rewritten in place; its digest remains the source
provenance in the rewritten model and receipt.

## Float32 observations through integer copies

`float32_copy_observation` commutes an existing float32 Cast through a private
chain of Expand, Tile and Unsqueeze data ports:

```text
wide = Unsqueeze(Tile(sizes:i64[1,2], [1,2]), [1])
observed = Cast<f32>(wide)
// Private replacement for observed only:
f = Cast<f32>(sizes) // identical Cast attributes and rounding
observed = Unsqueeze(Tile(f, [1,2]), [1])
```

Copies select or replicate elements independently of their values. The original
conversion may round large integers; moving that same conversion introduces no
additional rounding and needs no int32 input assertion. Raw integer observers,
public interfaces and lexical captures retain their original paths.

The initial scope starts at a statically shaped int64 graph input, uses only
immutable int64 controls, and permits up to eight copy nodes, rank eight and
1,048,576 elements per tensor. Positive geometry is rederived from the declared
input and controls; traced intermediate shapes are not a proof. Arithmetic,
selectors, other casts, control flow, custom domains and unknown attributes are
barriers. Inputs already proved to fit int32 keep the existing integer rewrite
path. This is a conservative application choice, not a kernel-availability fact.

The spec records the Cast fingerprint, source interface shape, ordered copy
fingerprints and complete control values/hashes. Application rederives this
spec before emitting private copies; capture-aware dead-code removal retains
all original wide users. The `preserve_existing_float32_conversion` native
obligation requires the same source conversion and rounding. It does not
certify input conversion, float kernel/layout support, or substituting a
narrower physical floating type. Qualify those properties on the actual target.

Check the executed conversion sequence, rather than inferring it from the final
hardware dtype. An int64-to-bf16 runtime may round to float32 before bf16,
preserving the float32 step. Direct integer-to-bf16 rounding can differ. Confirm
the implementation and rounding mode; the subsequent floating precision still
needs separate target qualification.

An opt-in target may attach the following representation instruction to a
proven integer-port recipe:

```json
{"logical_representation":{"type":"int32","native_type":"uint16","rule":"exact_u16_extension_positive_constant_divmod"}}
```

Here `ports.type` and boundary casts describe emitted ONNX int32 computation;
`native_type` records the intended physical implementation. The rule fixes the
dividend and immutable positive scalar divisor at input ports 0 and 1. It
requires an exact uint16 extension on the dividend, preserves the int32 result
for schema consumers, and leaves a separate `target_assessment.backend_obligation`.
Application validates the bound profile rule, source identity, port proofs,
constant divisor and complete instruction before emitting it. The receipt's
`logical_representations` list records only applied instructions. It does not
certify backend folding, zero conversion cost or actual mapping.

Selected copy/view recipes reached from the validated arithmetic result can
carry the same instruction without an additional dividend witness. Their
origin is derived from source SSA, not a trusted path string. The source view
name/control operands remain unchanged, and their output is a logical int32
carrier. Application rejects an instruction on a view without that origin.

## Reviewed CPU schema binding choices

An optional `policy.cpu_schema_bindings` (`cpu-schema-bindings/v1`) selects
source-width schema carriers without changing numerical facts. It records
immutable `{path, sha256}` JSON references named `baseline_plan`, `feedback`
and `application_context`, plus `actions`. Each action names the original
`recipe` and `node`, a source-node-index `path` from a reviewed terminal,
`preserved_ports` pairs (`input`/`output`, index), and
`preserved_fixed_outputs`. Every original proof remains visible. Application
independently checks each bounded source DATA path/schema binding and the exact
allowed representation delta from the predecessor; it does not replay the
selection optimizer. Altered facts, contracts, unrelated recipes or a selection
that restores the whole model are rejected.

Feedback (`cpu-schema-feedback/v1`) binds `root_source_sha256`, `stage_path`
(a sequence of `after_pre_rewrites` keys), `stage_source_sha256`, the existing
measured `profile_sha256`, and canonical-JSON `accepted_input_contracts_sha256`.
Optional `application_profile_sha256` defaults to that measured profile and
must equal the selected baseline plan's profile. It never relabels the profile
under which the observations were measured.
`caller` contains `configuration_sha256` and `context_sha256` for the complete
recorded options and CAPI/cwd/external-data/device context; both hashes must
be nonempty 64-character lowercase hexadecimal SHA256 values. `measured_target`
contains `compiler_source` and `core_sha256`; `measured_candidate_sha256` retains
the observed rewritten model identity. `evidence` lists immutable JSON
references. These diagnostic references require external review; checking their
hashes does not establish the truth of their observations.

Each `terminal_bindings` row includes an existing `node` identity,
`preserve_source_ports`, `kind` (`schema_type_variable` or
`fixed_schema_output_shadow`), and `observation`: `original_owner` and
`candidate_owner` must be `CPU`, `new_native_gain` must be false, and
`original_reason`/`candidate_reason` retain the actual diagnostics. Reasons are
not matched against hardcoded error strings. The selector seeds only reviewed
GatherElements INDEX terminals. Additional Gather DATA/result and fixed TopK
index-shadow rows authorize traversal at those upstream boundaries; they do
not independently seed CLI selection.
`ownership_evidence` maps unambiguous source node names to reviewed
`all_uses_known: true` and `new_native_gain: false`. Unknown/shared native-use
observers on affected outputs hold the path; they are not silently widened.
Only outputs in the preserved schema binding are inspected: no outputs for a
GatherElements INDEX-only binding, DATA output zero for views/Gather, and
index output one for a fixed TopK index shadow. Unchanged float/DATA outputs
do not require fabricated ownership observations. Arithmetic, custom
operators and unsupported schema bindings stop traversal. Control operands,
independently selected index arithmetic, wide exports and lexical captures
retain their existing semantics. Coupled logical-carrier instructions,
rematerialized DATA constants and fixed-input obligations are not overridden.

The application context (`cpu-schema-application-context/v1`) binds the
`feedback` file reference, identical `caller`, and intended `target` compiler
and core. `feedback_reuse.mode` is `same_target` when compiler/core and profile
are unchanged, or legacy `reviewed_cross_compiler` with an immutable `review`
JSON reference when only compiler/core changes. These legacy paths retain
their existing behavior.

Changing the application profile requires `reviewed_target_change` and an
immutable `review` JSON reference. This mode also supports compiler changes.
The review has `schema_version: "cpu-schema-target-change-review/v1"` and must
echo exactly `root_source_sha256`, `stage_path`, `stage_source_sha256`,
`accepted_input_contracts_sha256`, `caller`, `measured_profile_sha256`,
`application_profile_sha256`, `measured_target`, `application_target`, and
`coverage_certified: false`. Profile/caller/core hashes are 64-character
lowercase hexadecimal SHA256; compiler source identities in this new mode
are full 40-character lowercase hexadecimal Git commit hashes. For example,
feedback retains its measured profile hash and adds the prospective application
profile hash; the review echoes both hashes, and `application_target` echoes
the context's `target`. A review of different caller options, source, contracts
or stage cannot authorize reuse. No optimizer or numerical proof is replaced
by this review, and native mapping/cost on the prospective target still needs
fresh qualification. Cross-target reuse is an explicit choice, not proof of
compiler compatibility.
`coverage_certified` remains false. The caller must explicitly pass this same
context to application. No default target preferences or range facts change.
