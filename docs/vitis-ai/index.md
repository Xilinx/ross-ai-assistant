# AI-Assisted Workflows Reference

Vitis AI ships with three AI-assisted workflows: custom operators, model
quantization, and compiler options. Together they help you get more of your
model running on the NPU, reduce inference time, preserve accuracy through
quantization, and get a model compiling when it otherwise does not. Each
workflow is a repeatable procedure that your AI coding assistant runs against
your model, steering itself with measurements taken on the compiler output and,
when available, on hardware.

Each workflow is an independent feature that can also be performed manually. The
following table pairs every workflow with its manual procedure.

Describe the outcome you want, such as more of the model offloaded, lower
inference time, a model that compiles, or accuracy preserved, and the assistant
selects and runs the workflows that get you there. You do not need to name the
workflow.

To set up your coding assistant to use these workflows, see the
[Quick Start](../../README.md#quick-start) section of the repository README.

## Available workflows

| If you want to | Workflow | Keyword | Manual procedure |
| --- | --- | --- | --- |
| Implement a custom operator to extend what the NPU can run, or to improve how it runs | [Custom operator workflow](vai-custom-op.md) | `/vai-custom-op` | The [Custom operators](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/additional_information/custom_ops/custom_ops_introduction.html) section of the Vitis AI documentation |
| Quantize a model, including per-layer mixed precision and MX6. For MX6, the workflow offers to install AMD Quark 0.14, with your approval, if it is not already installed. | [Model quantization workflow](vai-quantization-guide.md) | `/vai-quantization-guide` | The [Model Quantization](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_quantization/model_quantization.html) and [Mixed Precision Compilation](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/mixed_precision_compilation.html) sections of the Vitis AI documentation |
| Increase NPU offload, reduce inference time, or get a model to compile | [Compiler options workflow](vai-compiler-options.md) | `/vai-compiler-options` | The [Vitis AI EP Options](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/model_compilation/ep-options.html) section of the Vitis AI documentation |

## Board access

The workflows guide themselves using measurements taken on hardware. Without a
board they fall back to simulation and host-side compile results, which do not
match hardware one to one. They still run, but expect numeric mismatches,
untuned performance, and weaker convergence. Each workflow states what it can
still do without a board; the custom operator workflow also asks for your
agreement before continuing without one.

Boot the board and confirm that it is reachable over SSH before starting a
session. For board preparation and boot-up, see the
[OSPI and SD Card Boot Flow](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/setup_and_installation/board_setup_ospi_sd_eou.html)
section of the Vitis AI documentation.

The workflows connect over SSH using either a password or a key. Set the
following before launching your assistant:

```shell
export BOARDHOST=<board-ip-address>
export BOARD_USER=amd-edf

# Authenticate with a password
export BOARD_PASSWORD=<password>

# Or with an SSH key, instead of a password
# export BOARD_KEY=<path-to-private-key>
```

> **Caution**
>
> `BOARD_PASSWORD` is a credential. Keep it out of scripts and version
> control, and prefer a permission-restricted file or an SSH key over a plain
> shell export. See the guidance in the [Configure model access](https://vitisai.docs.amd.com/projects/gen2/en/latest/docs/ai_workflows/llm-setup.html#configure-llm-access)
> section of the Vitis AI documentation.

To persist these settings across sessions, append them to `$HOME/.bashrc`.

Alternatively, give the board details in the prompt. Prefer an SSH key over a
password typed into a prompt:

```text
Run the model ./model.onnx on my board using configuration ./vitisai_config.json.
The board's IP address is <board-ip-address>, the user is amd-edf,
and the SSH key is <path-to-private-key>.
```

If you run inference on your board with your own script or harness, say so and
give the command. The workflows use the bundled board runner or a command you
supply. If neither works, they ask you how you run inference rather than
guessing a command.

## Running a workflow

You do not need to identify the operators, name the workflow, or know its
command-line syntax. Describe the problem, give the path to your ONNX model and,
for compilation, the target device, and state how you want the result verified.
The assistant analyzes the model, decides what to target, and reports back with
measurements.

Before the first compile, the workflows echo back the settings they understood
from your request and ask only about what is missing, such as the target device,
your accuracy budget, or whether to run on a board.

### What to put in a prompt

* **The model**, and its `vitisai_config.json` if you have one.
* **The target device**, for example `ve2-xc2ve3858`, when the model is to be
  compiled.
* **The goal**: operators that run on the CPU, lower inference time, a model
  that compiles, or a quantized model that keeps its accuracy.
* **How to verify**: compare with the CPU reference, run on the board, or both.
* **The accuracy you accept**, in the metric your application uses.
* **Limits**, for example "show me the plan first" or "at most 10 iterations".

### Example prompts

Operators that do not run on the NPU:

```text
Some operators in ./model.onnx do not run on the NPU when compiled with
./vitisai_config.json. Find them, implement them on the NPU, and verify that
the model is offloaded to the NPU and matches the CPU output.
```

Operators that do not run on the NPU, with verification on the board:

```text
Some operators in ./model.onnx do not run on the NPU when compiled with
./vitisai_config.json. Find them, implement them on the NPU, and verify that
the model is offloaded to the NPU and that the inference results on the board
match the CPU output. The board is configured through BOARDHOST and BOARD_KEY.
```

A model that is slow on the NPU:

```text
./model.onnx is slow on the NPU (configuration ./vitisai_config.json).
Profile it on the board, find the bottleneck, optimize it, and compare the
inference time before and after.
```

A model that needs quantizing before deployment:

```text
Quantize ./model_fp32.onnx for ve2-xc2ve3858 with the calibration data in
./calib. Accept at most a 1% drop in mAP. Compile it, aim for full NPU offload,
and report the accuracy and the partition result.
```

A model that does not compile:

```text
./model.onnx does not compile for ve2-xc2ve3858. Find compiler options that
make it compile, without changing the model, and report what stays on the CPU.
```

More of the model on the NPU:

```text
Too much of ./model.onnx runs on the CPU when compiled for ve2-xc2ve3858.
Find out why, and get as much of it as possible onto the NPU. Run
autonomously and stop after 2 iterations without improvement.
```

Each workflow page has more example prompts: [Custom operator workflow](vai-custom-op.md),
[Model quantization workflow](vai-quantization-guide.md), and [Compiler options workflow](vai-compiler-options.md).

### Forcing a workflow

Prompts do not need a workflow keyword: the assistant loads the matching
workflow from your request.

> **Note**
>
> If the assistant does not use the expected workflow, force it by starting the
> prompt with `/<skill name>`, for example `/vai-custom-op`,
> `/vai-quantization-guide`, or `/vai-compiler-options`. The keyword is
> also needed when you pass command-line arguments.

When the assistant works without a workflow, for example when it writes a custom
operator directly from the bundled tutorials, only the steps you ask for are
guaranteed. State the verification you expect, for example "compare the output
with the CPU reference" or "measure inference time on the board before and
after".

### Session length

Session time is dominated by compilation, simulation, quantization, and board
iterations, not by the assistant's reasoning. Depending on the model and the
request, a session can run for several hours. Bound it with an explicit stop
condition in your prompt, such as a maximum number of iterations, and start with
a small request to calibrate what your setup costs.

## Workflow reference

- [Custom operator workflow](vai-custom-op.md)
- [Model quantization workflow](vai-quantization-guide.md)
- [Compiler options workflow](vai-compiler-options.md)
