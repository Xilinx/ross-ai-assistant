# Custom operator workflow

Entry point: `/vai-custom-op`

Implements one or more custom operators end to end and integrates them into
your build. The workflow plans which ONNX nodes each custom operator covers,
writes the artifacts that make up each operator (the AIE C++ kernel, the Python
tiler, the YAML configuration, and a PDLL
([PDL Language](https://mlir.llvm.org/docs/PDLL/), the MLIR pattern rewrite
language) pattern that matches the operator in your model), wires them into your
compilation and runtime configuration, validates the result in simulation and,
when a board is available, on hardware, and optimizes the kernel using measured
data.

The points in [Board access](index.md#board-access) apply to this workflow. For the manual
procedure this workflow automates, see the
[Custom operators](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/additional_information/custom_ops/custom_ops_introduction.html) section of the Vitis AI
documentation.

## Start with a generic prompt

Describe your goal. You do not need to specify which nodes to replace or the
command-line syntax. The assistant identifies the bottlenecks:

```text
Take this onnx model <path-to-model> and get the best performance possible and
ensure accuracy does not drop. Compile the model using the docker image
<vitis-ai-docker-image>. Benchmark the compiled model on the board with
ml_vart at <board-ip> using credentials <user>:<password>.
```

The assistant profiles the model, decides which parts are worth a custom
operator, shows you the plan, and then implements, validates, and benchmarks
each operator.

> **Note**
>
> If the assistant does not use the expected workflow, force it by starting the
> prompt with `/<skill name>`; for this workflow, `/vai-custom-op`.

### What to put in the prompt

* **The model**, and its `vitisai_config.json` if you already have one.
* **The goal**: operators that fall back to the CPU, lower inference time, or a
  specific operator or region.
* **How to measure**: the board to run on, and the benchmark to use.
* **The accuracy you accept**, for example "bit-exact with the CPU reference" or
  "a relative tolerance of 5%".
* **How to compile**, for example the Docker image.
* **Limits**, for example "show me the plan before implementing it" or "at most
  3 iterations".

### More prompts

Operators that fall back to the CPU:

```text
Some operators of <path-to>/model.onnx run on the CPU when compiled with
<path-to>/vitisai_config.json. Find them, implement them as custom ops, and
check that the whole model runs on the NPU and its output matches the CPU
reference.
```

The slowest part of a model:

```text
Profile <path-to>/model.onnx on the board at <board-ip>, find the operators
that take the most time, and replace them with custom ops if that makes the
model faster. Report the inference time before and after.
```

One operator you already know is slow:

```text
The Softmax after the attention MatMul in <path-to>/model.onnx takes most of
the inference time on the board. Implement it as a faster custom op, and
absorb the Transposes around it if that helps.
```

A region to fuse:

```text
Fuse everything between Conv_7 and Softmax_2 in <path-to>/model.onnx into as
few custom ops as makes sense. Show me the plan before implementing it.
```

Every instance of an operator type:

```text
Replace all AffineGrid nodes of <path-to>/model.onnx by a custom op. The
compilation configuration is <path-to>/vitisai_config.json.
```

A quantized model:

```text
<path-to>/model_vint8.onnx is quantized to INT8. Implement Conv_12 and the
Relu that follows it as one INT8 custom op, absorbing the surrounding
DequantizeLinear and QuantizeLinear nodes. Results must be bit-exact with the
CPU reference.
```

No board available:

```text
I have no board. Implement the GridSample nodes of <path-to>/model.onnx as
custom ops and validate them in simulation against the CPU reference.
```

The rest of this page describes how the workflow works, how to follow up when
the result is not good enough, and its limitations.

## When to use

* Your model contains an operator the NPU does not support natively.
* An operator runs on the NPU, but too slowly, and you want a faster
  implementation.
* You want several ONNX-level operations fused into a single custom operator.

You provide a working Vitis AI environment in which compilation and simulation
succeed, the model and its `vitisai_config.json`, and a description of what
you want: the operators to implement, or the goal, such as lower inference time.
You get, in addition to the artifacts listed previously, a report of the accuracy and
performance measured.

## Prerequisites

Install the skills as described in the [Quick Start](../../README.md#quick-start) section of the
repository README, so that your assistant has the workflow files installed. Configure board access as described in
[Board access](index.md#board-access). It is recommended that you also install and register the
AI Analyzer MCP server (`aianalyzer-mcp`) as described in the
[Installation for MCP Server](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_analyzer/aianalyzer.html#installation-for-mcp-server)
section of the Vitis AI documentation, so that the assistant can analyze
profiling results through it. If the MCP server is not set up, the skills fall back on
the AI Analyzer SDK for the analysis.

> **Tip**
>
> With Claude Code, set the prompt cache time to live (TTL) to one hour to
> lower the cost of a session. See the [Set the prompt cache TTL to one hour](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_workflows/llm-setup.html#claude-prompt-cache-ttl)
> section of the Vitis AI documentation.

> **Note**
>
> Ideally keep a board available for the whole session. The workflow runs on
> hardware to validate the operator after it is integrated, and to drive its
> optimization loop. Without a board it falls back on simulation, which is not
> a one-to-one match for the hardware, so numeric mismatches are more likely,
> and the optimization relies only on static metrics from the compiler, so the
> operator may not reach its best performance. The workflow tells you this and
> asks for your agreement before it continues without a board. If the board
> becomes unavailable partway through, the session continues, but everything
> after that point is unvalidated on hardware.

### Verify

Launch your assistant, for example `claude` for Claude Code. Type
`/vai-custom-op` and confirm that the workflow appears as available.

## How it works

The workflow proceeds through these phases:

1. **Planning.** Analyzes the requested nodes and the target AIE overlay, and
   decides how many custom operators to build and which nodes belong to each.
   The goal is high arithmetic intensity and little data movement: nodes are
   fused into one operator where their intermediate data can stay in AIE
   memory, and split where a round trip through DDR is unavoidable. The plan is
   written to `PARTITION.md`, with a graph of the partitioned model.
2. **Subgraph extraction.** For each planned operator, extracts the target nodes
   into an isolated subgraph and generates CPU reference outputs for it.
3. **File creation.** Generates the kernel C++ code, the tiling Python script,
   the YAML configuration, and a PDLL pattern that lets the compiler match the
   subgraph and replace it with the custom operator, without modifying your
   ONNX model.
4. **Compilation.** Compiles the custom operator with Vitis AI.
5. **Simulation and board validation.** Runs the compiled operator on the x86
   simulator and compares the output against the CPU reference. A board run
   follows, to obtain correctness and performance figures on hardware.
6. **Optimization.** Tunes the kernel and the tiling. Every change is driven by
   measurements: static metrics from the compiler output, such as the loop
   initiation intervals, and, when a board is available, board profiling. Each
   change is re-validated against the CPU reference.
7. **Re-integration.** Adds the validated operators to the original model's
   build one at a time, recompiling the full model after each.
8. **End-to-end verification.** Compiles the integrated model, runs it on the
   board (or in simulation without a board), and compares the outputs with the
   CPU reference.
9. **Reporting.** Writes a structured report to `report.md`, covering every
   operator, every attempt, and the issues found and how they were resolved.

When the plan contains several operators, each is developed in parallel by its
own worker agent, in its own directory. An operator is integrated only after it
has passed both compilation and numeric validation.

### Your model is not modified

By default, the custom operator is matched in your unmodified model by a PDLL
pattern referenced from `vitisai_config.json`. The model keeps its standard
ONNX operators, so it stays runnable on the CPU and needs no custom operator
registration in ONNX Runtime. The workflow inserts a custom operator node into
the model only when the subgraph cannot be matched with a pattern, when the
operation has no ONNX equivalent, or when you ask for it.

### Quantized models

The workflow handles subgraphs of quantized models. It absorbs the quantization
nodes at the boundary of the subgraph into the custom operator and computes in
the quantized type:

* **VINT8**: `DequantizeLinear` → operator → `QuantizeLinear` chains,
  including common fused patterns such as Conv followed by its activation.
* **MX6**: block floating-point quantization marked by Quark BFP nodes. The
  operator computes in MX internally, and its inputs and outputs stay BF16 (or
  INT8).

## When the result is not good enough

The default flow already tiles the operator, distributes it across the AIE
cores, vectorizes the kernel, and optimizes it with board measurements. You do
not need to ask for these steps. Use follow-up prompts in the same session when
the result does not meet your needs, and say what is wrong:

```text
The custom op Softmax_2 still takes 1.2 ms on the board. Profile it,
find out whether it is compute-bound or I/O-bound, and optimize it further.
```

```text
Resize_5 is now the slowest operator in the model. Implement it as a custom
op too.
```

## Verifying accuracy and performance

The workflow checks the accuracy and measures the performance of every custom
operator as part of the flow, and keeps the results. You can ask the assistant
about the accuracy or performance of any operator at any time during the
session.

### Accuracy

Accuracy is checked while the operator is designed, not after the fact. For
each operator, the workflow extracts the ONNX nodes it replaces into a subgraph
(`subgraph.onnx`), runs that subgraph with ONNX Runtime on the CPU to produce
reference inputs and outputs (`reference_data/`), and compares the operator's
output with them, first in the x86 simulator and then on the board. After
integration, the workflow compiles the complete model and compares its outputs
with the CPU reference again. INT8 operators are typically bit-exact; BF16
operators show small numeric differences.

If an operator does not match the CPU reference, the workflow first tries to
fix it. If it cannot, it leaves the operator out of the model, and
`report.md` marks the operator as failed, with the measured difference. Ask
the assistant in a follow-up prompt to resolve the accuracy issue.

Because the reference data is kept for each operator, the inputs and outputs of
every custom operator stay available for inspection, even when a large part of
the graph runs as a single custom operator. To look inside an operator, the
assistant can add debug output to the kernel that runs only in the x86
simulator, without changing the board build.

```text
The integrated model's outputs differ from the CPU reference. Check each
custom op against its reference data, find the one that diverges, and trace
the cause in the x86 simulator.
```

### Performance

Custom operators are profiled like any other operator. In AI Analyzer (see the
[AI Analyzer](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_analyzer/aianalyzer.html)
section of the Vitis AI documentation), each custom operator appears as one
operator, with its own entries in the Timeline, Optimized Graph, and Memory
Map views and in the DDR profiling results. What AI Analyzer does not show is
how the operator's internal implementation corresponds to the ONNX operators it
replaced. The workflow keeps that correspondence: `PARTITION.md` and
`report.md` list the ONNX nodes behind each custom operator.

The workflow uses the profiling results to compare each custom operator with
the ONNX operators it replaced, on its own and inside the complete model. During
optimization, every kernel or tiling change is measured, and kept only if the
measurement shows that it helps. For a slow operator, the assistant can also
tell whether it is compute-bound or I/O-bound.

If an operator makes the model slower, `report.md` marks it as failed. Ask the
assistant in a follow-up prompt to resolve the performance issue.

The assistant also analyzes the profiling results of the complete model and
gives targeted suggestions, for example which other subgraphs are worth
implementing as custom operators. To act on a suggestion, ask for it in a
follow-up prompt.

```text
Profile the model on the board. Compare each custom op with the ONNX nodes it
replaced, tell me whether it is compute-bound or I/O-bound, and suggest
which other subgraphs are worth implementing as custom ops.
```

For a complex model or a demanding performance target, one prompt is often not
enough. Based on the assistant's analysis and suggestions, or on your own
profiling, add requirements or ask for more custom operators in follow-up
prompts, as described in [When the result is not good enough](#when-the-result-is-not-good-enough).

## Bundled examples

The workflow ships with working examples that it studies when it designs a new
operator. You can point it at one of them as a starting point, for example "use
the tiled TopK example as a reference".

| Example | What it shows |
| --- | --- |
| `negate` | Step by step from an untiled single-core operator to tiling, distribution over 16 cores, vectorization, and distribution over several stamps. |
| `mul` | Element-wise binary operator: tiling, distribution with input broadcast, multiple stamps, and the performant overlay. |
| `topk`, `topk_indices` | Operators that read ONNX attributes, and asynchronous outputs. |
| `reducemax` | How the reduction axis drives the tiling strategy. |
| `affinegrid2d`, `gridsample2d` | Complex 2D operators with several inputs, from scalar single-core to vectorized 4x4 distribution. |
| `conv1d` | 1D convolution distributed over the 4x4 overlay. Worked example for the tiling guide. |
| `conv2d` | 3x3 INT8 convolution, bit-exact with the native compiler implementation. |
| `gemm` | GEMM with bias in BF16, and its MX6 microscaling variant. |
| `addsub` | A custom operator with two outputs, matched from standard ONNX `Add` and `Sub`. |
| `addmul` | A two-phase operator, with the intermediate result kept in DDR or in L2 memory. |
| `concat` | A four-input operator. |
| `spacetodepth` | An INT8 operator that changes the DDR data layout. |

The examples ship with the `vai-custom-op-implementation` skill, in its
[`tutorial`](../../skills/vai-custom-op-implementation/tutorial/) directory. To
install the skills, see the [Quick Start](../../README.md#quick-start) section of the repository
README.

## Command-line arguments

You can name the model and its configuration in the prompt, as in the previous
examples, or pass them as arguments:

```text
/vai-custom-op --model <path> --vitisai-config <path> [--t <path>] <what you want>
```

`--t` is the Vitis AI environment activation script. Omit it inside the Vitis
AI Docker container.

## Session length

Sessions can be long, and the time is dominated by compilation, simulation, and
board iterations rather than by the assistant's reasoning. A single optimized
element-wise operator, such as a multiply or a divide, sits at the short end.
Fusing several ONNX-level operations into one custom operator takes considerably
longer, and can run for several hours.

To bound a session, use the limits your coding assistant provides. For example,
Claude Code can stop a non-interactive session (`claude -p`) once it reaches a
spending limit set with `--max-budget-usd`. State a maximum number of
iterations in your prompt as well.

## Limitations

### Accuracy bias

The workflow prefers a functionally correct operator to a faster one that
changes the behavior of the original model. If you can accept a looser
tolerance, say so:

```text
Accept inaccurate outputs with a relative tolerance of 5%.
```

### Complex operators

Aggressively fused operators, such as a fully fused multi-head attention, need
several sub-kernels or round trips through scratch buffers at different memory
levels. The planning phase proposes a decomposition, but for the most complex
operators it may still not converge. Review the plan in `PARTITION.md` first,
then ask for the implementation:

```text
Implement the GroupQueryAttention_1 op as custom ops. First look at the
mathematical expression of the GQA op, propose a decomposition, and show me
the plan. Then implement each part of the decomposition.
```

### Model-wide compiler options

Options in `vitisai_config.json` such as the overlay, `optimize_level`, and
the kernel stack and heap sizes apply to the whole model. The workflow designs
the operator for the options you give it and does not change them, because a
change that helps one operator can break other layers of the model. If you want
them changed, say so explicitly.

### Other

* MX6 can be used only as the compute type inside a custom operator, not as its
  storage type: the inputs and outputs of the operator stay BF16 or INT8.
* `dp_size` greater than 1 is not supported for custom operators that
  broadcast their weights.
* Without a board, numeric mismatches and reduced performance are considerably
  more likely, because the result is validated only in simulation.
