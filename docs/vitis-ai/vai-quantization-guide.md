# Model quantization workflow

Entry point: `/vai-quantization-guide`

Quantizes a model, deciding per layer which layers run in INT8 where mixed
precision is warranted. Choosing that assignment by hand is error-prone and
topology-dependent, and tuning it takes many experiment cycles. The workflow
automates the cycle: it analyzes the model, selects a strategy, quantizes with
AMD Quark, evaluates accuracy against the FP32 model, determines the compiler
options, compiles, and iterates until your targets are met.

For MX6 quantization, which requires AMD Quark 0.14 rather than the 0.13
version in the Vitis AI Docker image, this workflow (the
`/vai-quantization-guide` skill) checks whether Quark 0.14 is installed and,
if it is not, offers to install it. The skill installs it only with your
approval. See [Prerequisites](#prerequisites).

The points in [Board access](index.md#board-access) apply to this workflow. For the manual
procedure this workflow automates, see the
[Model Quantization](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_quantization/model_quantization.html) and
[Mixed Precision Compilation](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/mixed_precision_compilation.html)
sections of the Vitis AI documentation.

## Start with a generic prompt

Specify the path to the model, the target device, the path to your calibration
data, and the accuracy you need. You do not need to choose a quantization
strategy. The assistant chooses the precision of each layer:

```text
Quantize <path-to>/model.onnx for <device-id> and get it running on the NPU as fast as possible. The calibration data is in
<path-to>/calib. Accuracy must not drop more than 1% from the FP32 model.
Compile the model, aim for full NPU offload, and analyze the partitioning.
Run it on the board at <board-ip> and report the inference time. Multiple
iterations are fine. Compile with the docker image <vitis-ai-docker-image>.
```

The assistant checks whether the model is already quantized, measures the FP32,
BF16 (or FP16), and INT8 baselines, proposes a strategy, quantizes, compiles,
and iterates until the accuracy and performance goals are met, asking you for
anything it still needs.

> **Note**
>
> If the assistant does not use the expected workflow, force it by starting the
> prompt with `/<skill name>`; for this workflow,
> `/vai-quantization-guide`.

### What to put in the prompt

* **The model**, and whether it is already quantized.
* **The target device**, for example `ve2-xc2ve3858`, if the model is to be
  compiled.
* **Calibration data**: tensors or images that represent your real inputs.
  Detection models need real samples, not random data.
* **The accuracy you accept**, in the metric your application uses, for example
  "at most a 1% mAP drop" or "top-1 must match the FP32 model". Otherwise the
  workflow uses the [defaults](#defaults).
* **What to do after quantizing**: compile only, analyze the partitioning, or
  run on the board.
* **Limits**, for example "do not compile yet" or "at most 10 iterations".

### More prompts

Gauge the options before committing:

```text
Before quantizing <path-to>/model.onnx, compare full BF16 and full INT8 with
the FP32 model on the CPU, using the calibration data in <path-to>/calib, and
recommend a strategy. Do not compile anything yet.
```

Plain INT8, nothing else:

```text
Quantize <path-to>/model.onnx to plain INT8 for <device-id> with the
calibration data in <path-to>/calib, compile it, and report its accuracy
against the FP32 model.
```

INT8 loses too much accuracy:

```text
The full INT8 version of <path-to>/model.onnx loses too much mAP. Find the
smallest set of layers that must stay in floating point to keep the mAP drop
under 1%, using the calibration images in <path-to>/calib. The target is
<device-id>.
```

A classifier:

```text
Quantize the classifier <path-to>/resnet50.onnx for <device-id>. The top-1
prediction must match the FP32 model on at least 99% of the images in
<path-to>/images.
```

A quantized model that does not run as one partition:

```text
<path-to>/model_quantized.onnx compiles into 3 partitions for <device-id>.
Find out why, fix the quantization or the compiler options, and get it into
a single NPU partition without losing more than 1% accuracy.
```

Quantize, compile, and verify on the board:

```text
Quantize <path-to>/vit_model_fp32.onnx for <device-id>. Accept at most a 1%
drop in top-1 agreement with the FP32 model. After quantization, compile the
model and aim for full NPU offload. Perform partition analysis and report in
detail what was achieved. If the model is fully offloaded, run it on the
board at <board-ip> and report the inference time.
```

Block floating-point (MX6 is an Early Access feature):

```text
Quantize <path-to>/detector_fp32.onnx for <device-id> with the convolutions
in MX6 and the rest in VINT8, using the calibration images in <path-to>/calib.
Accept at most a 1% mAP drop.
```

The rest of this page describes how the workflow works, its defaults, and its
limitations.

## When to use

* You have an FP32 model and want the fastest model that still meets your
  accuracy target.
* Uniform INT8 quantization has cost you more accuracy than you can accept.
* You want to find the smallest set of layers that must stay out of INT8.
* You want to know whether mixed precision is worth pursuing at all, before
  committing to it.
* You have a quantized model that does not compile into a single NPU partition.

You provide the model, the target device, and calibration data, and optionally
your accuracy and performance goals. Unless you state your own, the workflow
works toward the [default goals](#defaults). You get a quantized or
requantized model, the Quark configuration that produced it, the compiler
options it needs, and the measured accuracy.

## Prerequisites

Install the skills as described in the [Quick Start](../../README.md#quick-start) section of the
repository README, so that your assistant has the workflow files installed.

> **Tip**
>
> With Claude Code, set the prompt cache time to live (TTL) to one hour to
> lower the cost of a session. See the [Set the prompt cache TTL to one hour](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_workflows/llm-setup.html#claude-prompt-cache-ttl)
> section of the Vitis AI documentation.

The workflow supports AMD Quark 0.13, which ships with Vitis AI 6.4 in the same
environment as the compiler. It checks for it before quantizing. Earlier Quark
versions are not supported. AMD recommends Quark 0.13 for all quantization other
than MX6. The optional AdaRound pass also requires PyTorch.

> **Note**
>
> MX6 quantization requires AMD Quark 0.14, which is not included in the Vitis
> AI Docker image. The image ships Quark 0.13; with 0.13, MX6 quantization
> falls back to a path that lacks some of its features. When you prompt the
> workflow to quantize a model to MX6, it checks whether Quark 0.14 is
> installed. If it is not, the workflow asks for your approval and, once you
> approve, installs it in the environment where the skill is running.
>
> * **Skill running on the host machine:** Quark 0.14 is installed on the host.
> * **Skill running inside a Vitis AI Docker session:** Quark 0.14 is installed
>   in that Docker session, on top of the existing Quark 0.13, provided the
>   session was not started read-only. If it was, the install cannot proceed.
>
> If you started the Docker session with `--rm`, the Quark 0.14 install is
> lost when you exit the session. The next session uses Quark 0.13 again, and
> the workflow asks for approval to install Quark 0.14 again. To keep the
> install, run the skill on the host, or start the Docker session without
> `--rm` and reuse it.
>
> Because Quark 0.14 is installed in the Docker session itself, it remains
> there when you restart or reuse that session. For INT8 and other non-MX6
> quantization, for which AMD recommends Quark 0.13, start a new Docker session
> from the Vitis AI Docker image, which includes 0.13 only. If you ran the skill
> on the host, the Docker image is unchanged and still has 0.13.
>
> After quantization, compile the quantized model in a Vitis AI Docker session
> as usual.

Configure board access as described in [Board access](index.md#board-access).

> **Note**
>
> Ideally keep a board available for the whole session. Without a board,
> accuracy is validated against the FP32 model on the CPU only, and what a
> precision assignment costs on hardware is not measured.

## Before the workflow starts

The workflow settles these points with you before it quantizes anything. State
them in your prompt to skip the questions.

* **Target device.** The full device ID, for example `ve2-xc2ve3858`. It is
  required for any compile, and there is no default. The workflow uses it
  exactly as given and never changes it.
* **Accuracy and performance goals.** The workflow balances accuracy against
  performance. By default it accepts at most a 1% accuracy degradation relative
  to the FP32 model, and at most a 10% slowdown relative to the full VINT8
  model. State other thresholds in your prompt, or set the accuracy goal with
  `--max-accuracy-drop` or `--accuracy-threshold`. The workflow does not
  declare success on a goal agreed after the result.
* **Disk space.** Quark writes large intermediate files. If `XDG_CACHE_HOME`
  and `TMPDIR` are not set, the workflow asks where to put them, and warns if
  less than 50 GB is free there.
* **Board execution.** Whether to run the quantized model on a board, and how.

## Defaults

| Setting | Default | Change it in the prompt, for example |
| --- | --- | --- |
| Target device | None. The workflow asks for it before compiling. | "for ve2-xc2ve3858" |
| Accuracy goal | At most 1% degradation relative to the FP32 model | "accept at most a 2% mAP drop" |
| Performance goal | At most 10% slower than the full VINT8 model | "accept up to 20% slower than full INT8" |
| Accuracy metric | mAP; otherwise chosen from the model's domain | "measure top-5 agreement" |
| What runs | Analysis, quantization, and compilation | "do not compile yet", "plain INT8 only" |
| Board run | None | "run it on the board at &lt;board-ip&gt;" |
| Mixed-precision search | Off | "find the smallest set of layers to keep in floating point" |
| MX6 | Off. The workflow quantizes to VINT8 and FP32 only. See [Supported data types](#supported-data-types). | "quantize the convolutions in MX6" |
| AdaRound | Off. Offered one time if the final configuration misses the accuracy goal. | "try AdaRound on the final configuration" |
| Model input and output conversions | On the NPU. See [Model input and output conversions](#model-input-and-output-conversions). | "run the input and output conversions on the host" |

## How it works

The workflow proceeds through these phases:

1. **Model analysis.** Determines whether the model is already quantized,
   inspects operator types and structure, and classifies the task (detection,
   classification, or regression), which selects the accuracy metric.
2. **Baseline.** Runs the FP32 model on the CPU, as the accuracy reference.
3. **Strategy selection.** Chooses between full VINT8, full BF16 or FP16, mixed
   VINT8 + FP32, and, when you ask for them, block floating-point formats for
   suitable patterns.
4. **Quantization.** Quantizes with Quark and evaluates the result against the
   FP32 baseline. It keeps structures that the compiler fuses into one operator,
   such as a decomposed LayerNorm, GELU, or SiLU, in a single precision so that
   the compiler can still match them. It also checks that the intended
   operators were actually quantized, and catches quantization boundaries that
   would prevent the model from running on the NPU, before paying for a
   compile.
5. **Model preparation.** Adds the attributes that the Vitis AI Execution
   Provider needs to the quantized model. From this point on, this prepared
   model is used for compilation, analysis, and board runs.
6. **Compiler options.** Determines the compiler options that the quantized
   model needs, such as the float-to-BF16 or float-to-FP16 conversion for the
   float layers.
7. **Compilation and execution.** Compiles the model, analyzes how it is
   partitioned between NPU and CPU, and, if you agreed, runs it on the board.
8. **Iteration.** If accuracy or performance targets are not met, adjusts the
   precision assignment and loops back.

Throughout, the workflow uses seed-based calibration data so that results are
reproducible.

### Mixed precision

In this workflow, mixed precision means VINT8 + FP32: the workflow selects which
layers are quantized to INT8, and leaves the others unquantized in FP32. The
compiler then converts the FP32 layers to BF16 or FP16. The quantized model
therefore contains no BF16 `Cast` nodes, and stays runnable on the CPU for
accuracy evaluation.

A float region can be as small as a single operator, even between two INT8
regions. Conv, Mul, MatMul, Add, Sub, LayerNormalization, and ConvTranspose
operators whose weights, bias, or both are left unquantized are treated as float
operators.

Every transition between INT8 and float regions costs performance. The workflow
balances accuracy against performance, and prefers few, larger float regions
over many small ones.

## Accuracy metrics

The accuracy metric depends on the model's domain. Every metric compares the
quantized model with the FP32 model's own outputs on your inputs.

| Domain | Metric | Meaning |
| --- | --- | --- |
| Detection | mAP (default) | Share of the FP32 model's mAP@0.5:0.95 that the quantized model retains |
| Detection, ranking-free | F1 | F1 over the decoded boxes |
| Classification | Top-1, top-5, top-k | Agreement of the top predictions with the FP32 model |
| Any | `auto` | The workflow chooses the metric from the model's domain |
| Regression | PSNR, pass rate | Used only when you name them; never selected by default |

mAP needs at least 10 representative samples; with fewer, the workflow falls
back to F1 and tells you so. A metric you name explicitly is never replaced by
another. Element-wise metrics are refused for detection models, because a
detector that has stopped detecting can still pass them. Use real input samples,
not random data, for detection models.

## When the result is not good enough

The default flow already keeps the accuracy-sensitive layers in FP32 until your
accuracy target is met, and offers a final AdaRound pass when the best
configuration still misses it. You do not need to ask for these steps. Use
follow-up prompts in the same session when you want a specific outcome, and say
what you want:

```text
Dequantize the model and requantize it with the backbone in VINT8 and the
head and tail kept in FP32.
```

```text
The model is accurate enough but splits into 3 partitions on the NPU. Find
which float regions cause the splits and merge or remove them, keeping the
accuracy drop under 1%.
```

## Supported data types

| Data type | Notes |
| --- | --- |
| VINT8 |  |
| BF16 | Full BF16 models have no CPU reference in ONNX Runtime. |
| FP16 |  |
| Mixed VINT8 + FP32 | The compiler converts the FP32 layers to BF16 or FP16. |
| MX6 | Early Access. 13-bit block floating-point for convolution-heavy models, alone or with VINT8, BF16, or FP16 for the other layers. |
| MX6 multi-head attention | Block floating-point attention for transformer models such as ViT encoders. |

* MX6 is never applied by default. The workflow quantizes to VINT8, keeping
  the accuracy-sensitive layers in FP32, unless you explicitly ask for MX6 in
  your prompt, for example "quantize the convolutions in MX6". A dry run
  (`--mode dry-run`) can recommend MX6 for a convolution-heavy model, but the
  workflow does not apply it until you ask.
* INT16 activations (A16W8, A16W16) are not supported, and the workflow does not
  propose them.
* Further data types are available only through optional experimental methods.
  When one is installed, the workflow offers it where relevant and asks for your
  consent before applying it.

## AdaRound

AdaRound replaces round-to-nearest weight quantization with a short, data-driven
fine-tuning pass, and can recover accuracy that plain quantization loses. It is
considerably slower, typically about four times the quantization time, so the
workflow never uses it for baselines or during exploration. It is offered one time,
on the final configuration, when that configuration still misses your accuracy
target, or applied when you pass `--adaround`. It requires PyTorch.

## Model input and output conversions

By default, the quantization of the model inputs and the dequantization of the
model outputs run on the NPU, for every model. To run both on the host in the
runtime instead, ask the workflow to set the compiler option
`edge-dtype-conversion=cpu`.

## Partition analysis

Partition analysis aims for full offload: a single partition carrying all the
compute on the NPU. Where a single partition is not reached, the workflow reads
the compiler's explanations (`CpuBecause` messages), adjusts compiler options
first, and changes the quantization only if that is not enough. Every change is
followed by a recompilation. After each compilation it records the precision
mix, offload, and partition metrics of the variant, and compares the variants
with a single figure of merit.

### Accuracy and performance trade-off (preview)

After an exploration, the workflow can plot the accuracy of every compiled
candidate against its predicted performance, computed right after compilation,
and mark the Pareto front. When the candidates were also run on the board, it
plots board accuracy against measured latency, and reports how well the
prediction ranked the candidates. The plots are written as images, an HTML page,
and a summary.

```text
Plot the accuracy and performance trade-off of all the candidates of this
exploration.
```

## Command-line arguments

For scripted or repeatable runs, start with the workflow keyword and give the
main settings as arguments:

```text
/vai-quantization-guide --model <path> --device <device-id> \
  --calibration-data <path> [--mode full|vint8|dry-run|requantize] [--explore] \
  [--max-accuracy-drop <float>] [--stage compile|exec]
```

`--mode` selects one of the [modes](#modes), `--explore` enables the
mixed-precision search, and `--stage exec` adds a board run. Everything else
can be said in the prompt.

### Modes

**`--mode full`**

The default. Runs the complete workflow, from analysis through compilation
and, with `--stage exec`, board execution.

**`--mode vint8`**

Quantizes the whole model to INT8 one time, reports its accuracy against the
FP32 reference, and compiles it. No BF16 baseline, no mixed precision, and no
exploration. If the accuracy misses your target, the workflow reports the
shortfall and recommends `--explore` or `--mode dry-run` as the next
step, rather than starting a search. The workflow selects this mode when you
ask for "just INT8" without an accuracy target.

**`--mode dry-run`**

Runs the model on the CPU at FP32, full BF16, and full VINT8, reports the
accuracy of each, and lists the regions that the specialized quantization
patterns would target and whether they apply to your device. It never
compiles, never runs on a board, and never modifies your model. It writes
`dry_run_report.json` and `dry_run_report.md` and recommends a strategy.

Run this first. It tells you whether mixed precision is worth pursuing at
all.

**`--mode requantize`**

Removes the existing quantization from a quantized model, applies the new
configuration given by `--config`, validates accuracy against the FP32
baseline, and reports whether accuracy improved. Use this when an earlier
attempt failed its accuracy checks and you want to try a different strategy,
such as keeping some layers out of INT8.

**`--explore`**

Searches automatically for the smallest set of layers that must stay out of
INT8. Starting from full VINT8, it ranks layers by sensitivity, then keeps
the most sensitive layers in FP32 one at a time, measuring accuracy after
every change. Each iteration is a full quantize and evaluate, so the cost
grows with the number of changes. The search produces a reusable Quark
configuration, the ranked sensitivity report, and a log of every decision.

The search keeps itself bounded. It skips a change that does not improve
accuracy, and rolls back one that makes accuracy worse. When candidates rank
alike, it extends an existing float region rather than creating a new one.
It stops when any of the following is true:

* Your accuracy budget is met.
* PSNR improves by less than 0.5 dB across three consecutive changes.
* Float layers reach 30% of compute layers.
* The number of iterations reaches the number of compute layers, or 50.

The workflow does not explore when it is not needed: a classification model
whose top-1 result already matches FP32, or a detection model that already
passes its mAP target, is reported as done with full VINT8. It also fixes
structural problems, such as operator types that were left unquantized,
before exploring.

> **Note**
>
> Sensitivity ranking is a proxy. It correlates with INT8 error, but does not
> capture layer interactions, accumulation effects, or post-processing
> sensitivity. A layer that ranks low can still be the one costing you
> accuracy.

## Session length

Session length is dominated by compile and board iterations, not by the
assistant's reasoning, so it depends on your host machine, your board setup, and
the size of the model. The following list is relative rather than absolute,
ordered from fastest to slowest:

* A dry run, or a narrowly specified quantization request, is the quickest
  path. It does not compile, so it is bounded by evaluation alone.
* Compilation with the Vitis AI compiler dominates any run that reaches it.
* Board time splits into setup and inference, both highly dependent on context
  and data.
* Exploration calls Quark in a loop, and is substantially slower than a guided
  quantization or a dry run. Its cost grows with the number of layers moved out
  of INT8.
* AdaRound multiplies the time of the quantization it is applied to.

The workflow does not estimate the cost of a session in advance. To bound a
session, use the limits your coding assistant provides, such as a cost cap or a
time limit, and state a maximum number of iterations in your prompt.

## Configuration ownership

Do not hand-write Quark configurations. The workflow derives them from model
analysis, with target node names for the layers it keeps in float, exclude
lists for shape and indexing operations that do not need quantizing, and the
options that matter for each data type.

Do not hand-write the compiler options in `vitisai_config.json` either. The
workflow determines the options your quantized model needs, and writes the
target device exactly as you gave it. To tune compiler options further, run the
[Compiler options workflow](vai-compiler-options.md) on the quantized model afterward.

By policy, the workflow does not change your model's architecture or shapes. It
produces a new quantized or requantized model from a new Quark configuration.

## Limitations

* The workflow has only a partial view of the kernels and graph patterns the
  compiler provides, and less of their constraints. `CpuBecause` can therefore
  appear even with a valid quantization. The workflow recognizes the most common
  cases, but not all of them.
* The workflow does not tune `dp_size`, `tp_size`, or the overlay. Follow up
  with the [Compiler options workflow](vai-compiler-options.md) if you need those set.
* Many small float regions in an INT8 model reduce the speedup over BF16
  considerably. If mixed precision is slower than expected, ask the workflow to
  merge float regions.
* MX6 on the final fully connected layer of a classifier destroys
  classification accuracy, so the workflow keeps classifier heads out of MX6 by
  default.
* The exploration algorithm is deliberately simple, designed for fast loop
  iterations rather than thorough search.
* Warnings are not suppressed, by design.
* The orchestrator and worker split is fully supported only in Claude Code.
