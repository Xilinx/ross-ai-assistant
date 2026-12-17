# Compiler options workflow

Entry point: `/vai-compiler-options`

The former name, `/vai-flag-configuration`, is deprecated. It still works and
starts this workflow with the same arguments.

Iteratively improves the compilation configuration for an ONNX model. The
workflow analyzes your model, proposes a set of compiler options, compiles with
them, measures how much of the model is placed on the NPU rather than the CPU,
measures inference time when a board is available, and repeats until your stop
condition is met. It never overwrites the original model. With your explicit
consent, a value-range rewrite writes a new model beside it; see
[Value-range narrowing](#value-range-narrowing).

The points in [Board access](index.md#board-access) apply to this workflow. For the
manual procedure this workflow automates, see the
[Vitis AI EP Options](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-options.html) section of the
Vitis AI documentation.

## Start with a generic prompt

Specify the path to the model, the target device, and what you want improved.
You do not need to know the compiler options. The assistant searches for a
better configuration:

```text
Improve the compilation of <path-to>/model.onnx for <device-id>, starting from
<path-to>/vitisai_config.json. Maximize NPU offload, then minimize NPU
inference time on the board at <board-ip>. Run autonomously, and stop after 2
iterations without improvement. Report what remains on the CPU and why. Compile with the
docker image <vitis-ai-docker-image>.
```

The assistant analyzes the model, shows you the options it proposes and why,
then compiles, measures, and iterates until a stop condition is met.

> **Note**
>
> If the assistant does not use the expected workflow, force it by starting the
> prompt with `/<skill name>`; for this workflow, `/vai-compiler-options`.

### What to put in the prompt

* **The model**, and your `vitisai_config.json` if you want to start from it.
* **The target device**, for example `ve2-xc2ve3858`.
* **The goal**, in priority order: compile successfully, more of the model on
  the NPU, or lower inference time, either NPU or end-to-end. Inference time
  needs a board. See [Objectives](#objectives).
* **How much autonomy**: "run autonomously", or "show me each proposal and wait
  for my approval".
* **When to stop**, for example "after 2 iterations without improvement" or
  "after 10 iterations".

The workflow asks about anything you leave out.

### More prompts

A model that does not compile:

```text
<path-to>/model.onnx does not compile for <device-id>. Find compiler options
that make it compile, without changing the model. Report the reason for any
part that stays on the CPU.
```

As much of the model as possible on the NPU, without a board:

```text
Maximize the share of <path-to>/model.onnx that runs on the NPU for
<device-id>, with a target of 100%. Compile only, no board. Stop after 2
iterations without improvement or 10 iterations in total.
```

Start from your configuration:

```text
My <path-to>/vitisai_config.json compiles <path-to>/model.onnx but leaves
several partitions on the CPU. Keep my options and maximize NPU offload. Run
autonomously.
```

Review each iteration:

```text
Maximize NPU offload for <path-to>/model.onnx on <device-id>, then minimize
NPU inference time on the board at <board-ip>. Show me each proposed set of
options and wait for my approval before compiling.
```

End-to-end inference time, including host processing:

```text
Minimize the end-to-end inference time of <path-to>/model.onnx on
<device-id>, including host processing, on the board at <board-ip>. Run
autonomously, and stop after 10 iterations.
```

Ask about the result:

```text
Why was tp_size never tried? Which operators are still on the CPU, and what
does the compiler say about each?
```

The rest of this page describes how the workflow works, what it explores, and
its outputs.

## When to use

* You want more of the model's operators offloaded to the NPU, rather than
  falling back to the CPU.
* You want better inference time from compilation changes alone.
* A model fails to compile and you want it to compile successfully. This counts
  as success even if part of the model stays on the CPU; compiling and reaching
  full offload are separate goals.

You provide an ONNX model, the target device, and your goals. You get a
`vitisai_config.json`, along with the measured offload and, where a board was
used, the board inference time for every configuration tried, and a report of
what is still left on the CPU.

## Prerequisites

Install the skills as described in the [Quick Start](../../README.md#quick-start) section of the
repository README, so that your assistant has the workflow files installed.

> **Tip**
>
> With Claude Code, set the prompt cache time to live (TTL) to one hour to
> lower the cost of a session. See the [Set the prompt cache TTL to one hour](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_workflows/llm-setup.html#claude-prompt-cache-ttl)
> section of the Vitis AI documentation.

Run the workflow with the Python environment provided with Vitis AI.

Board access is needed only if inference time is one of your goals. Configure it
as described in [Board access](index.md#board-access). Without a board, the workflow scores
compile success and offload from host compiles, and does not offer to make the
model faster, because it has no measured inference time to work from.

## How it works

### Startup interview

Before any analysis, the workflow settles the run settings. It resolves what it
can from your request, echoes back what it understood, and asks only about what
is genuinely missing.

* **Target device.** The full device ID, for example `ve2-xc2ve3858`. If you
  do not give it and your `vitisai_config.json` does not set it, the workflow
  asks. It never assumes a device.
* **Objectives.** One or more of: compile successfully, improve NPU offload,
  improve NPU inference time, improve end-to-end inference time. You give them
  in priority order. Inference time is offered only when a board is available.
  See [Objectives](#objectives).
* **Mode.** Autonomous or human-in-the-loop. See [Operating modes](#operating-modes).
* **Stop conditions.** See [Stop conditions](#stop-conditions).
* **Compile depth.** See [Compile depth](#compile-depth).

If you ask this workflow to quantize the model or to create a custom operator,
it tells you which workflow to run for that, and continues tuning the model as
given.

If inference time is one of your objectives, the workflow first compiles the
model one time and runs it on the board, to verify that a board run works and
yields usable timing before it begins iterating. This check does not count as
an iteration. It uses the bundled board runner, which can connect to a board
that is reachable over SSH, or a board command or script you supply in your
prompt; it never writes its own. A command of your own must leave the AI
Analyzer timing files (`record_timer_*.json`) of each run, which the
workflow reads after every complete compile. The workflow runs your command
in each iteration's directory, and replaces `{model}`, `{config}`,
`{cache_dir}`, and `{iteration_dir}` in it with that iteration's paths.
It keeps the runner options you or your calling system give, and does not
infer them from the target device.

If the runner is missing or the board check fails, the workflow writes a
blocked report with what it tried and the exact error, and offers to switch to
a compile or offload objective instead. In human-in-the-loop mode, it asks for
the board command or script you use and the details it needs. In autonomous
mode, it stops before the first iteration.

### Objectives

* **Compile.** The model compiles successfully.
* **NPU offload.** As much of the model as possible runs on the NPU. Offload
  is the share of computation (GOPs) offloaded, not the share of operators:
  a complete compile uses the "GOPs offloaded by VAIML" percentage in the
  compilation summary, and a fast compile estimates the same share.
* **NPU inference time.** The NPU time for the full input batch, across all
  NPU dispatches, without host time. When the board trace shows only one
  dispatch, it is estimated from that dispatch and the dispatch count. If it
  cannot be determined, the workflow does not substitute the time of a single
  dispatch, and an iteration without it cannot be the best one.
* **End-to-end inference time.** The total time of one inference on the board,
  host plus NPU. The host part varies from one board run to the next.

With a board, the default is NPU offload first, then NPU inference time.
Without a board, it is NPU offload only. A request for speed alone, such as
"minimize inference time" or "make it faster", selects NPU inference time.
Only wording such as "end-to-end", "wall-clock", or "including host
processing" selects end-to-end inference time.

Offload values within 0.05 percentage points, and inference times within 2%,
count as equal, so the next objective decides between them.

### Pre-compilation analysis

The workflow then analyzes your model and presents a report before compiling
anything. The report covers:

* The operator-type census, that is, how many Conv, Gemm, MatMul, Softmax, and
  other operators the model contains.
* Input and output shapes, and the largest layers by tensor size.
* Any custom operators the model uses.
* The compiler options it requires (for example, those a mixed-precision model
  needs), and those it proposes for the first iteration, each with a source
  reference and the reason it was chosen.

This report is a gate. Nothing compiles until it has been shown to you, except
the one-time board check described in [Startup interview](#startup-interview). The first compile,
iteration 0, is always the baseline: your starting configuration, unchanged. In
human-in-the-loop mode, the workflow also asks whether to leave out any cluster
of options (the options grouped by the model operator they target), then waits
for your approval before it starts. In autonomous mode, it prints the report
and proceeds.

### The iteration loop

Each iteration runs three phases:

* **Propose.** Selects options not already tried, grounded in evidence from your
  model or the previous compile. When operators remain on the CPU, it first
  proposes the options that address those specific operators. Proposals are
  limited to three added or changed options relative to the current best
  configuration, which keeps the search interpretable. This limit applies in
  both modes and cannot be raised. An iteration that changes `tp_size`,
  `optimize_level`, or `preferred_data_storage` changes no other option
  relative to the configuration it builds on, so that a change in inference
  time is due to that option only. Values chosen in earlier iterations still
  carry forward. For example, the workflow can go from level 2 with
  `tp_size` 1 to level 3 with `tp_size` 1, and then to level 3 with
  `tp_size` 4, but never directly from the first to the last.
* **Compile.** Compiles with the proposed configuration, at the chosen depth.
* **Validate.** Measures offload and, where a board is available, inference
  time. Records the result and checks the stop conditions.

Every proposal cites a source you can open, normally the option's entry in the
public compiler option reference, and states why that option was chosen for your
model. If you ask why a particular option was never tried, the workflow answers
from its own records rather than saying it was not considered; each iteration's
report also lists the options not considered and why.

During a run, you can tell the workflow to stop trying certain options, for
example "stop trying the ConvTranspose options". It excludes them from later
proposals and lists them in the final report.

If you start the workflow again in a working directory that holds an unfinished
run, it tells you how many iterations that run has and asks whether to continue
it or start fresh.

### Operating modes

**Autonomous** proceeds without asking which options to keep, and runs until a
stop condition is met. Ask for this with a phrase such as "run autonomously" or
"compile the model fully automatically".

**Human-in-the-loop** presents each proposed set as a table, showing each
option, its source, the default it deviates from, the chosen value, and the
rationale, then waits for your approval before compiling. Ask for this with a
phrase such as "run with human-in-the-loop". You can approve a proposal, run
it without some of its changes, or stop.

In either mode, a declined change counts as tried and is never offered again.
A configuration that failed to compile is not retried, and its changes are not
proposed again. If you decline every change of a proposal, the iteration
compiles nothing and still counts toward the stop conditions.

Options that trade accuracy, or that depend on a guarantee only you can give
about your data (for example `use-accurate-mode` and `indices-are-positive`),
are never applied in autonomous mode. In human-in-the-loop mode they are offered
with the trade-off stated.

### Compile depth

Each iteration compiles at one of two depths.

**Fast** probes the front end and partitioning only. It answers whether offload
improves with a given set of options, and reports unsupported operators and the
partition split. It produces no NPU binary, no board-runnable artifacts, and no
memory analysis. Offload figures from a fast compile are estimates of the
share of computation offloaded.

**Complete** runs the full compile. It is significantly slower, and it is
required before any board timing, before the memory analysis, and for a final
offload figure you can rely on.

Fast is the default when inference time is not an objective. The workflow
explores at fast depth, and confirms the best configuration with one complete
compile at the end. Without an inference time objective, you can choose
complete depth instead, in the interview or in your prompt. With an inference
time objective, every iteration compiles completely, because each one is timed
on the board, and fast depth cannot be selected.

A model with a dynamic input, for example a dynamic batch dimension, also
compiles completely from iteration 0, and fast depth cannot be selected: the
fast probe rejects every operator of such a model and would greatly
underestimate the offload. A complete compile resolves a dynamic batch
dimension to 1. This does not guarantee that every dynamic shape compiles; if
one cannot be resolved, the run ends at iteration 0 with no configuration
compiled.

A complete compile always ranks above a fast one. In the iteration table, an
offload figure marked `*` is a fast-compile estimate. If the confirming
complete compile fails, the run status is `confirm-failed` and `best/`
holds no configuration. If the baseline already meets your offload target, no
confirming compile runs. If a fast estimate reached the target but the
confirming compile misses it, the run can continue at complete depth. If you
stop the run yourself before a stop condition fires, no confirming compile
runs.

### Stop conditions

The workflow stops when any of the following is true:

* Offload reaches the target percentage you set.
* A number of consecutive iterations bring no improvement. The default is two.
* A maximum number of iterations you set is reached. By default there is no
  limit.
* No untried compiler options remain.
* With an inference time objective, a board run fails, times out, or leaves no
  usable timing. The run stops at the first such board run, without a retry.
  For NPU inference time, a run that yields only the time of a single dispatch
  also stops the run.
* You tell it to stop.

A compile failure does not stop the run by itself; only the conditions above
do. An iteration counts as an improvement only when it becomes the new best in
your objective order, by more than the tie band in [Objectives](#objectives). A gain on a
lower-priority objective does not make up for a loss on a higher-priority one.

Unless the model analysis supports trying `threshold_gops_percent` 0 (see
[Scope](#scope)), an offload run ends once the options for the operators still on the
CPU have been tried.

When it stops, it states which condition fired and the numbers behind it. If
nothing compiled, it says so before the condition that fired; see
[No viable configuration](#no-viable-configuration).

## Scope

Only the compiler options published in the Vitis AI documentation are explored.
These configuration fields are tuned:

| Field | Default | Explored |
| --- | --- | --- |
| `device` | none | Never. Set one time at startup and held fixed. |
| `keep_outputs` | false | Never. Set to `true`, because the offload and memory analysis depend on the artifacts it retains. |
| `optimize_level` | 2 | Yes, level 3 only, and only for an inference time goal. Level 1 is never proposed, because it is slower than levels 2 and 3. A level you set is kept until your options are opened (see [Existing configuration](#existing-configuration)), after which it can return to 2. Never changed together with another option in the same iteration. |
| `threshold_gops_percent` | 2 | Not swept. The workflow proposes 0 only when the model analysis shows one of two cases: many small partitions that are dropped to the CPU because each falls below the threshold, or one low-GOPs partition that dominates the CPU time. A GOPs share does not predict inference time. A value you set is kept until your options are opened (see [Existing configuration](#existing-configuration)), after which it can return to 2. |
| `tp_size` | 0 (automatic) | Yes, for an inference time goal. On `ve2-xc2ve3858`, where 0 means 6, in the order 5, 7, 4, 8, 3, 9, 2, 1; on other devices, 6 down to 1. Never changed together with another option in the same iteration. |
| `dp_size` | 1 | Only when there is specific evidence for it. Not swept automatically. A value you set is kept until your options are opened (see [Existing configuration](#existing-configuration)), after which it can return to 1. |
| `preferred_data_storage` | auto | Yes: `vectorized`, then `unvectorized`, for an inference time goal. Also proposed when convolution or pooling operators dominate the model. Never changed together with another option in the same iteration. |

For the meaning and permitted values of each, see the
[Vitis AI EP Configuration File](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-config-file.html) section of
the Vitis AI documentation.

Alongside these, the workflow explores the public front-end compiler options
(`fe_args`). It selects from them based on your model and the compile
evidence. For each option it proposes, it states the option, the default it
deviates from, the value chosen, and why that option applies to your model. One
case is worth knowing:

* **Moving small operators back to the CPU.** For an end-to-end inference time
  goal, an operator whose transfer cost at the partition boundary exceeds what
  it gains on the NPU can be moved back to the CPU. The workflow proposes this
  only with evidence for that operator, keeps it only if measured inference
  time improves, and never when NPU offload or NPU inference time is one of
  your objectives.

Other options are handled as follows:

* `enable_f32_to_bf16_conversion` is set as the model analysis requires, for
  example for a mixed-precision model.
* `max_num_partitions` is never proposed. If the partition cap still drops
  work at a `threshold_gops_percent` of 0, the workflow tells you to raise it
  in your own configuration.
* Custom operators need a `custom_ops` block in your configuration. See
  [Existing configuration](#existing-configuration).

## Output

Everything is written under the working directory, or under its `run-NNN`
subdirectory for a later run:

| Path | Contents |
| --- | --- |
| `best/vitisai_config.json` | The best configuration found. Absent if nothing compiled, if the confirming complete compile failed (`confirm-failed`), or if NPU inference time is an objective and no iteration has its whole-batch timing. |
| `final_report.md` | The final report, written when the run ends. See below. |
| `optimization_summary.json` | Machine-readable summary of the run, written even when no configuration compiled, so a failed run still yields structured output of every attempt. It also records what became of each option you set. |
| `optimization_ledger.json` | The full record of every configuration tried, which also prevents repeats. |
| `gap_report.json` | What the best configuration leaves undone: each operator type still on the CPU with the compiler's explanation, and the layers that spill to DDR. |
| `run_settings.json` | The settings agreed in the startup interview. |
| `run_notes.md` | The workflow's notes: its rules, then a log of the settings, proposals, failures, exclusions, and decisions of the run. |
| `iteration_<n>/` | One directory per iteration, holding the proposal (`proposal.json`), the configuration that was compiled, the compile result and log (`compile_probe.json`, `compile_probe.log`), the printed report with the options not considered (`report.txt`), and a self-describing `result.json` covering the proposal, the measurements, and the stop metrics the decision rested on. With an inference time objective, it also holds the board log (`board.log`) and the board timing (`sdk_timing.json`). |

The final report, also saved as `final_report.md`, gives a per-objective
verdict of achieved, partially achieved, or not achieved, each with the
measured figure behind it, along with the reason the loop stopped and a table
of every iteration with its gain. It also lists:

* The best configuration and, separately, the NPU-best configuration: the
  complete compile ranked on offload first, then whole-batch NPU inference
  time. NPU inference time is shown as unavailable where it could not be
  determined.
* What became of each option you set. See [Existing configuration](#existing-configuration).
* The excluded options, each with who excluded it: the run settings, you
  during the run, or the workflow itself.

## When operators remain on the CPU

When compiler options alone cannot reach your goal, the final report lists each
operator left on the CPU, with the compiler's explanation, from
`gap_report.json`. It names the workflows that can help, which you can start
yourself:

* The [Model quantization workflow](vai-quantization-guide.md), when the cause lies in the
  quantization of the model.
* The [Custom operator workflow](vai-custom-op.md), when an operator is not supported on the NPU.
  This is a multi-phase workflow that can take substantial time.

After either of them, run the compiler options workflow again on the resulting
model.

### Value-range narrowing

The workflow includes the `vai-value-range-narrowing` skill. When tuning
stops and operators remain on the CPU because of their integer data type, for
example int64 index or count chains, the workflow offers to analyze their value
ranges. It needs your consent twice:

* **To run the analysis.** In human-in-the-loop mode, the workflow asks first.
  In autonomous mode, it runs the analysis only if you allowed it in advance,
  for example with "allow value-range narrowing" in your prompt, and skips it
  otherwise. The analysis does not modify the model.
* **To rewrite the model.** If the analysis proves a rewrite, for example from
  int64 to int32, applying it needs separate, explicit permission; approving
  the analysis is not enough. In human-in-the-loop mode, the workflow asks. In
  autonomous mode, it rewrites only when your prompt explicitly allows
  rewriting the model.

A rewrite writes a new ONNX model beside the original, with the same inputs and
outputs; the original stays unchanged. Instead of a rewrite, the workflow can
also try passing the data type to the compiler through the
`use-hsi-json-file` option, which leaves the model unchanged and does not
need permission to rewrite. The final report states the outcome and which
result was kept.

## Command-line arguments

For scripted or repeatable runs, start with the workflow keyword and give the
main settings as arguments:

```text
/vai-compiler-options --model <path> [--t <path>] [--device <device-id>] \
  [--vitisai-config <path>] [--board] [--work-dir <path>] \
  [--spill-workdir <path>] <goal and limits>
```

Only the model path is required, and you can give it, like the other settings,
in the prompt instead of as an argument. Without `--device`, the workflow
takes the device from `--vitisai-config` or asks for the full device ID; it
never picks a default device.

`--board` declares that a board run is available, which enables the NPU and
end-to-end inference time goals. The board command and its timing check are
separate; see [Startup interview](#startup-interview). Results go to `--work-dir`, by default
`./flag_opt_work`. Goals, autonomy, and stop conditions are always given in
the prompt.

`--t` is the path to the activation script of the Vitis AI virtual
environment. Omit it in the Vitis AI Docker image or in another environment
that already provides the Vitis AI packages. Without it, the workflow uses the
current environment and does not search for an activation script.

`--spill-workdir` names the output directory of an earlier complete compile
that contains a `DetailedSpillingAnalysis.csv`. The workflow reads the memory
spills from it only when its own compiles leave no spill report, as fast
compiles never produce one.

### Existing configuration

When you supply `--vitisai-config`, the workflow starts from that file. Your
original file is never modified: each iteration writes its own copy to
`iteration_<n>/vitisai_config.json` under the working directory.

The file must be complete. Besides `passes`, it needs the top-level entries
`target` and `targets`, which tell the compiler which passes to run. A file
that contains only `passes` fails to compile. For the format, see the
[Vitis AI EP Configuration File](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-config-file.html) section of
the Vitis AI documentation.

A minimal complete file looks like this:

```json
{
  "passes": [
    { "name": "init", "plugin": "vaip-pass_init" },
    { "name": "vaiml_partition", "plugin": "vaip-pass_vaiml_partition",
      "vaiml_config": { "device": "ve2-xc2ve3858" } }
  ],
  "target": "VAIML",
  "targets": [
    { "name": "VAIML", "pass": ["init", "vaiml_partition"] }
  ]
}
```

Your options are kept, with three exceptions. Every option set in your file is
carried into every iteration, and the workflow adds or adjusts only other
options. These values replace yours from the first compile on, because the
workflow needs them to analyze the result:

* `keep_outputs` is always `true`, so that the compile keeps the files the
  offload and memory analysis read.
* `enable_cache_file_io_in_mem` is always `"0"`, so that a complete compile
  writes its memory (spill) report.
* An option that the model analysis requires, such as
  `enable_f32_to_bf16_conversion` for a model that needs mixed precision, is
  set to the required value.

The final report lists each replaced value, what it was replaced by, and why.

**If the search stalls, your options can be opened once.** When the workflow
would otherwise stop because results stopped improving or no untried options
remain, it first opens your options for change, once, only when at least one
user-set option has an untried alternative. From then on it may try other values
for them, but only values from the published option catalog or the Vitis AI
documentation. An option with no such alternative stays as you set it. The
workflow tells you when this happens. If results stall again, the run ends.
Reaching your offload target, reaching the iteration limit, or a failed board
run ends the run right away, without opening your options.

**The report says what became of each of your options.** For every option in
your file except `device`, the final report says whether it was replaced at
the start (and why), changed by the best configuration (from what, to what, and
in which iteration), or kept (and why).

**Excluding an option does not remove your value.** If you tell the workflow to
stop trying an option that your file already sets, it stops proposing new
values for it, but your value stays in every compile and in the final
configuration.

**Custom operators.** If the model contains custom operators, the configuration
must contain a `custom_ops` block in `vaiml_config`, with an `op_config`
YAML file for each custom operator. You supply these YAML files for general
custom operators; the quantization workflow supplies its own. The workflow does
not write them.

A relative `op_config` or `custom_ops_patterns` path resolves against the
directory of the configuration file that names it. If a referenced custom-op
file does not exist, the run stops before iteration 0 and names the file. Give
every other file path in the configuration, such as the value of a front-end
option that takes a file, as an absolute path: it is not rebased, and each
compile runs from its own iteration directory.

## Session length

Session length is driven by how many iterations run and how deep each one
compiles. Ordered from cheapest to most expensive:

* Proposing a set of options is near-instant.
* A fast compile is the quick path, but still the dominant cost of an
  iteration.
* A complete compile is considerably slower, and a board run adds to it.

A compile, and a board run, that runs longer than 8 hours is stopped and
recorded as failed, so one iteration takes at most 8 hours, or 16 hours with a
board.

A large model explored at complete depth can therefore run for a long time.
Keep it bounded with an explicit stop condition in your prompt:

```text
Stop after 2 iterations without improvement, or after 10 iterations.
```

## Limitations

* No functional or numeric correctness checking. Options that trade accuracy are
  used only with your consent, and never in autonomous mode.
* Only the compiler options published in the Vitis AI documentation are
  explored.
* 100% offload cannot be guaranteed. Whether an operator can run on the NPU
  depends on compiler support for it.
* Inference time figures come from a real board run, never from a host-only
  compile.
* The workflow proposes against evidence from your model or your compile. An
  option with no supporting evidence is not proposed, however promising it
  sounds.
* The workflow does not quantize the model or create custom operators, and does
  not start those workflows for you.

### No viable configuration

If the baseline configuration and every relevant combination fail to compile,
the workflow stops and reports that compilation fails under all relevant
combinations. It does not churn through irrelevant combinations, and it never
reduces your ONNX model or rewrites it to force a compile. Where an unsupported
operator is the cause, it reports the operator and the compiler's reason. If a
compile partly succeeded, it also reports what that compile still offloaded.
