<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Getting Started with the Mixed-Precision Quantization AI Skill

This guide walks you through setting up an AI coding assistant (VS Code Copilot,
Cursor, or Claude Code) and using the **mixed-precision** skill to quantize ONNX
models for optimal accuracy and performance on AMD NPU hardware — Strix (STX)
and the **AMD Versal™ AI Edge Series Gen 2**, referred to below by its short
form **VE2**.

## General guidelines

### Always Surface Warnings

Throughout the mixed-precision workflow, **never suppress or ignore warnings**.
Every warning is a potential signal of incorrect quantization, accuracy
degradation, or using an experimental or not officially supported feature. Follow these rules:

- **Quark `IgnoreWarnings`**: Always set `"IgnoreWarnings": false` in Quark JSON
  configs. Quark warnings (e.g., unmatched regex patterns, unsupported op types)
  indicate configuration problems that silently produce incorrect models when
  ignored. Make the generated warnings from Quark visible in a summary/table but not blocking.
- **Accuracy warnings**: Never skip accuracy validation steps. If tolerances are
  exceeded, report the exact values (PSNR, atol, rtol) rather than proceeding
  silently.
- **Experimental feature warnings**: Specialized quantization methods are
  provided as **optional plugin skills**. When a plugin is used, it must warn the
  user and obtain consent (and perform any version check) before applying its
  method.

> **Rule of thumb**: if a tool emits a warning, surface it to the user.

## What This Skill Does

The mixed-precision skill **guides you through quantizing an ONNX neural network
model** so it runs efficiently on AMD NPU hardware. It covers:

- Analyzing your model (is it already quantized? what ops does it contain?)
- Choosing the right quantization format (VINT8, BF16, or a mix; specialized
  formats may be available via optional plugins)
- Applying quantization using the AMD Quark tool
- Determining the correct compiler flags for the VAIML compiler
- Compiling and running the model on the NPU
- Iterating until accuracy and performance are satisfactory

### Key Concepts

| Term | Meaning | Use Case |
|------|---------|----------|
| **BF16** | BFloat16 — 16-bit float, highest accuracy on NPU | Accuracy-critical layers |
| **FP16** | Float16 — 16-bit float, native on VE2 | VE2 targets needing FP16 precision |
| **VINT8** | 8-bit integer with fake-quantization (DQ→op→Q) | Maximum performance |
| **Mixed** | Some layers VINT8, the rest left in FP32 and converted to bf16/fp16 by the compiler | Balance of accuracy and speed |

### Hardware Compatibility

- **STX (Strix)**: supports BF16, VINT8, Mixed BF16/VINT8
- **VE2**: supports all of the above **plus FP16**

> **FP16 is only available on VE2.** If targeting STX, use BF16/VINT8 only.
> Formats supported by optional plugins may add further VE2-only constraints.

### Which Scenario Are You In?

| Your situation | Recommended start | Command |
|----------------|-------------------|---------|
| FP32 model, just want a plain INT8 model for the compiler | Quantize once to full VINT8, no BF16 and no exploration | `/vai-quantization-guide --model m.onnx --mode vint8` |
| FP32 model, want fastest deployment | Try full VINT8, fall back to mixed if accuracy fails | `/vai-quantization-guide --model m.onnx --explore` |
| Already-quantized model, want to deploy | Analyze + compile + run | `/vai-quantization-guide --model m.onnx --stage exec` |
| Need high accuracy AND good performance | Exploration mode finds the optimal mix | `/vai-quantization-guide --model m.onnx --explore --atol 0.01` |
| Want to quantize FFN layers specifically | Detect and INT8-quantize all FFN layers | `/vai-ffn-quantize --model m.onnx --precision int8` |

---

## Table of Contents

0. [General Guidelines](#general-guidelines)
1. [Prerequisites](#1-prerequisites)
2. [Where to find the Skills in the Vitis AI Docker image](#2-where-to-find-the-skills-in-the-vitis-ai-docker-image)
3. [Add the Mixed-Precision Skill to Your Assistant](#3-add-the-mixed-precision-skill-to-your-assistant)
4. [Prompt the AI Using the Skill](#4-prompt-the-ai-using-the-skill)
5. [Skill Reference](#5-skill-reference)
6. [Skills and Agents Overview](#6-skills-and-agents-overview)
7. [Quirks](#7-quirks)

---

## 1. Prerequisites

- Ubuntu 24.04 (or equivalent Linux environment)
- A Vitis AI installation, which provides Python, ONNXRuntime with the VitisAI
  Execution Provider, the VAIML compiler (`flexml`), and **AMD Quark**
- An ONNX model (quantized or non-quantized) you want to optimize
- For board execution: NPU-enabled host with XRT installed

### Quark Availability

**Quark ships with the Vitis AI installation**, so no extra setup is normally
needed. The skill just confirms it is importable before quantizing
(`python -c "import quark"`). If the import fails, your environment is not a
complete Vitis AI environment — the skill stops and asks you how it should be
set up rather than searching the filesystem for another interpreter. If you do
need to install it, install it into that same environment:

```bash
pip install amd-quark==0.13
```

### Compiler Toolchain (for compile / board execution)

Quantization, compilation and board execution all run in the **same**
environment: a Vitis AI installation provides Quark next to the **VAIML compiler
toolchain** — the `flexml` package and the `VitisAIExecutionProvider` in
ONNXRuntime.

The recommended setup is the **Vitis AI Docker container** (see
[section 3](#3-add-the-mixed-precision-skill-to-your-assistant)), where Quark, `flexml`,
the VitisAI EP, and the rest of the toolchain are already installed and on
`PATH` — nothing needs to be sourced.

If you are not in the container, pass the Vitis AI environment activate script
to the skill with `--t`:

```
/vai-quantization-guide --model ./my_model.onnx --t <path-to-vitis-ai-activate-script>
```

Every compile / board shell then sources that script first. The skill never
guesses or searches for an activate script: if `--t` is omitted, it assumes the
environment is already provisioned, and if the VitisAI EP turns out to be
unavailable it stops and asks you how the environment should be set up.

The compile shell also needs these VAIML knobs:

```bash
export DEBUG_VAIML_PARTITION=2
export DEBUG_LOG_LEVEL=info
export BF16_SELECT=True
export ADD_TARGET_TO_CFG=True
```

---

## 2. Where to find the Skills in the Vitis AI Docker image

The skill is located in the Vitis AI Docker in a directory called `ai_utils`. This directory ships with the product installation as part of the `flexml_extras` package.
You will find it under `/usr/local/lib/python3.12/dist-packages/flexml/flexml_extras/ai_utils`.

The skill layout is:

```
ai_utils/
  skills/
    vai-quantization-guide/        # Master quantization skill (invoked as /vai-quantization-guide)
      SKILL.md                     # Orchestrator workflow definition
      README.md                    # Mixed-precision reference documentation
      dry_run_report.schema.json   # Contract for the `--mode dry-run` JSON report
      scripts/                     # Python utilities (quantize, dequantize, board exec, ...)
    vai-fe-args/                   # Compiler flag determination (invoked as /vai-fe-args)
      SKILL.md
    vai-dequantize-model/          # Dequantization utility (invoked as /vai-dequantize)
      SKILL.md
    vai-quark-op-registration/     # Register quark ops for VAIP compatibility (invoked as /vai-quark-op-registration)
      SKILL.md
    vai-ffn-quantization/          # FFN layer detection + quantization (invoked as /vai-ffn-quantize)
      SKILL.md
    vai-partition-analysis/        # Inspect a VAIML compile result + reduce NPU partitions (invoked as /vai-partition-analysis)
      SKILL.md
    vai-special-structures/        # Structures the compiler fuses; keep them in one precision (invoked as /vai-special-structures)
      SKILL.md
  agents/
    vai-mixed-precision-worker.md  # Worker agent (used by /vai-quantization-guide orchestrator)
```

---

## 3. Add the Mixed-Precision Skill to Your Assistant

The instructions below guide you in installing the Claude Code harness and using the skills from within the Vitis AI Docker. It uses the following placeholders -- replace them with values appropriate for your setup:

| Placeholder | Meaning |
|-------------|---------|
| `WORKDIR` | Host directory where you keep your quantization work (models, configs, outputs, scratch). It will be bind-mounted into the container at the same path and used as the container's `HOME` and working directory. |
| `VITIS_AI_IMAGE` | The Vitis AI Docker image and tag of your release, as given in the Vitis AI installation instructions. |
| `CONTAINER_NAME` | Any name you want to give the running container (must be unique on the host). |
| `<your_personal_api_key>` | Your LLM API subscription key. |

A convenient pattern is to export these on the host first:

```bash
export WORKDIR=/path/to/your/customop_work
export VITIS_AI_IMAGE=<vitis-ai-image>:<tag>
export CONTAINER_NAME=vitis_ai_2ve_$USER
```

**Step 1 -- Load the Vitis AI Docker image:**

```bash
docker pull "$VITIS_AI_IMAGE"
```

If your release ships the image as an archive instead, load it with
`docker load -i <image-archive>` and set `VITIS_AI_IMAGE` to the name it reports.

**Step 2 -- Start the container:**

```bash
mkdir -p "$WORKDIR/homedir"

docker run -it --rm \
  --name "$CONTAINER_NAME" \
  --net=host \
  -v "$WORKDIR":"$WORKDIR" \
  -w "$WORKDIR" \
  -u $(id -u):$(id -g) \
  -e USER="$USER" \
  -e HOME="$WORKDIR/homedir" \
  "$VITIS_AI_IMAGE" \
  bash
```

Notes:
- `WORKDIR` is bind-mounted at the same path so commands and configs that reference absolute paths behave the same inside and outside the container.
- A `homedir/` subfolder under `WORKDIR` is used as `HOME` so `~/.claude.json`, `~/.local/`, etc. persist between container runs and survive `--rm`.

**Step 3 -- Install Claude Code (inside the container):**

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

This installs Claude Code under `~/.local/bin/`, which lives on the host via the `homedir` bind mount.

**Step 4 -- Configure the API endpoint:**

Use the following environment variables:
```bash
export ANTHROPIC_API_KEY="<your_personal_api_key>"
export ANTHROPIC_MODEL="opus[1m]"
```

To make this persistent across container restarts, append the same lines to `$HOME/.bashrc` (which is `$WORKDIR/homedir/.bashrc` on the host).

**Step 5 -- Install the mixed-precision skill:**

From inside the container, in the project directory you want to run Claude Code in (typically `$WORKDIR` itself, or a subdirectory):

```bash
mkdir -p .claude
cp -r /usr/local/lib/python3.12/dist-packages/flexml/flexml_extras/ai_utils/agents /usr/local/lib/python3.12/dist-packages/flexml/flexml_extras/ai_utils/skills .claude/
```

**Step 6 -- Skip the onboarding and trust dialogs:**

Pre-seed `~/.claude.json` so Claude Code does not prompt for onboarding or project-trust on first launch. Use the directory you actually plan to run Claude Code in:

```bash
PROJECT_DIR="$PWD"
cat > ~/.claude.json <<EOF
{
  "hasCompletedOnboarding": true,
  "projects": {
    "$PROJECT_DIR": {
      "hasTrustDialogAccepted": true,
      "hasCompletedProjectOnboarding": true
    }
  }
}
EOF
```

**Step 7 -- Launch Claude Code:**

```bash
~/.local/bin/claude
```

(or just `claude` if `~/.local/bin` is on your `PATH`).

---

## 4. Prompt the AI Using the Skill

With the skill installed, you can invoke it from your AI assistant. You can
be as brief or as detailed as you like — the skill will guide you.

### Simplest Usage (Just Point at a Model)

You can simply say:

```
Use the mixed-precision skill for ./my_model.onnx
```

The AI will:
1. Ask which device you target (the VAIML device ID, e.g. `ve2-xc2ve3858`)
2. Analyze the model to see if it's already quantized
3. Suggest a quantization strategy based on model structure
4. Ask if you want to proceed with quantization (and check for Quark)
5. Guide you through the rest step by step

### Full Command (All Options Explicit)

For full control, specify all options:

```
/vai-quantization-guide --model ./resnet50.onnx --config full_vint8.json \
  --device ve2-xc2ve3858 --stage exec --explore
```

Where:
- `--model`: path to the ONNX model to quantize
- `--t`: (optional) path to the Vitis AI environment activate script, needed for
  the compile / board steps when you are not already in a provisioned Vitis AI
  environment (e.g. the Docker container)
- `--config`: Quark JSON configuration preset to use
- `--device`: target device — the exact VAIML device ID, e.g. `ve2-xc2ve3858`
  (XC2VE3858), `ve2-xc2ve3558` (XC2VE3558). The family tokens `stx`
  (Strix/BF16) and `ve2` (VE2/BF16/FP16) remain accepted for backward
  compatibility. **There is no default**: the skill asks when interactive and
  fails when headless, and it never switches between `stx` and `ve2`. The value
  you give is written verbatim into `vaiml_config.device`
- `--stage`: `compile` for compile-only, `exec` for compile + execute on NPU
- `--explore`: enables exploration mode to find optimal mixed-precision config
- `--mode full`: (default) runs the full quantization workflow:
  1. Analyze model structure
  2. Run FP32 baseline on CPU
  3. Quantize model with Quark
  4. Determine correct compiler flags
  5. Compile for NPU
  6. Compare accuracy against baseline
  7. Report results

### Other Modes

**`--mode vint8`** — Plain INT8, nothing else:
1. Run FP32 baseline on CPU (golden reference)
2. Quantize once with `full_vint8.json`
3. Determine flags, compile, compare accuracy, report

Use this when you just want an INT8 model to feed to the compiler. No BF16
baseline is run, no mixed-precision exploration is attempted, and the output
model contains no BF16/FP16 `Cast` or QDQ nodes. If accuracy falls short, the
skill reports it and suggests `--explore` rather than starting a search on its
own.

**`--mode dry-run`** — Evaluate accuracy without modifying the model and
without compiling:
0. Check preconditions (Quark version, readable model). If one fails, write a
   `status: "blocked"` report carrying the verbatim error and stop — a blocked
   run never masquerades as an accuracy result
1. Run FP32 baseline on CPU (golden reference)
2. Run BF16 baseline on CPU (accuracy ceiling)
3. Run VINT8 baseline on CPU (performance ceiling). A baseline that merely
   misses its threshold is still a successful run
4. Survey the pattern sub-skills with their non-modifying `--list-only`
   listings: FFN blocks from `vai-ffn-quantization`, MHA blocks and the MX6/MX9
   width from `vai-mha-quant-pattern`, plus whether they apply on the target
   device (block float is VE2-only)
5. Print a comparison table, recommend a strategy, and write a machine-readable
   JSON report to the fixed path `<cwd>/dry_run_report.json`, plus a rendered
   `<cwd>/dry_run_report.md`

A dry-run never invokes the VAIML compiler, the `VitisAIExecutionProvider` or a
board, and never writes next to the input model: the temporary BF16/VINT8 copies
go to `${TMPDIR:-/tmp}/vai-dry-run-<model_stem>-<timestamp>/` and are removed
again, leaving the report as the only artifact. The report's schema ships as
`skills/vai-quantization-guide/dry_run_report.schema.json`.

Use this first if you're unsure whether your model needs mixed-precision at all.

**`--mode requantize`** — Replace existing quantization with a new config:
1. Strip all existing Q/DQ nodes from the model
2. Apply new quantization from `--config`
3. Validate accuracy against the FP32 baseline
4. Report whether accuracy improved

Use this when a prior quantization attempt failed accuracy checks and you want
to try a different strategy (e.g., keep more layers out of INT8).

### What the AI Will Do

The orchestrator skill guides the AI through a multi-phase workflow:

1. **Model Analysis** -- determine if the model is already quantized, inspect op types and structure.
2. **Baseline Establishment** -- run FP32 baseline for accuracy reference.
3. **Quantization** -- apply the specified quantization config (full VINT8, full BF16, mixed VINT8+FP32, etc.) using Quark.
4. **Accuracy Validation** -- compare quantized model outputs against the FP32 baseline.
5. **Mixed-Precision Exploration** (if `--explore`) -- iteratively try different configurations (float head/tail, mixed VINT8+FP32 assignments) to find the optimal accuracy/performance trade-off. In mixed precision the non-INT8 layers are left in FP32 and converted to bf16/fp16 by the compiler. Specialized formats can be applied via optional plugin skills.
6. **Board Execution** -- compile and execute the final model on NPU hardware.

### Iterate on Your Configuration

Once the basic flow works, you can iterate:

- Ask the AI to **dequantize and requantize** with different layer configurations.
- Ask the AI to **keep specific layers out of INT8** for accuracy-sensitive parts
  (they stay FP32 and the compiler converts them to bf16/fp16).
- Ask the AI to **apply a specialized quantization plugin** (e.g. supporting a
  quantization approach for certain native data types on VE2) when one is installed.
  > **Warning**: Plugin methods are experimental and the plugin requires user
  > consent before proceeding.

Example follow-up prompts:

```
"Dequantize the model and requantize with the backbone in VINT8 and head/tail left in floating point."
```

```
"Use the my-experimental-method plugin for the interleaved layers that showed accuracy drops."
```

---

## 5. Skill Reference

### Master Command Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `--model <path>` | Yes | Path to the ONNX model (.onnx or .onnxtxt) |
| `--t <path>` | No | Path to the Vitis AI environment activate script (omit inside the Vitis AI Docker container) |
| `--config <path>` | No | Path to Quark JSON configuration preset |
| `--device <device-id>` | Yes, for any compile | Exact target device, e.g. `ve2-xc2ve3858`; family tokens `stx`/`ve2` accepted for backward compatibility. **No default** — asked when interactive, an error when headless |
| `--target-accuracy <metric>` | No | Target accuracy metric (e.g., "map>0.99") |
| `--accuracy-metric <map\|f1\|top1\|top5\|topk\|pass_rate\|psnr\|auto>` | No | Acceptance metric (default: `map`). mAP is the criterion wherever it can be scored; left unset it degrades — saying why — to `topk` (a classifier: top-1 and top-5 agreement with FP32, both must pass), `f1` (a detector with fewer than 10 evaluation samples) or `pass_rate` (values consumed directly). Name `top1` or `top5` only when the user asked for that one alone. The top-K metrics are agreement with FP32, **not** top-K accuracy: a budget on top-K accuracy is checked in the user's own eval pipeline. Naming a metric is binding |
| `--accuracy-threshold <float>` | No | Threshold for `--accuracy-metric` (per-metric default: `map` 0.99 / `f1` 0.95 / `top1`, `top5`, `topk` 0.99 / `pass_rate` 99.0 / `psnr` 30.0 dB) |
| `--max-accuracy-drop <float>` | Asked if absent | Accuracy budget as a drop below an exact match with FP32: for `map`/`f1`/`top1`/`top5`/`topk` a fraction of the FP32 score (0.01 = within 1%); for `pass_rate` percentage points (1.0 = within 1%). Spent on performance, not kept as margin |
| `--max-perf-regression <float>` | No | Largest predicted NPU slowdown against the fastest performance baseline (default: 0.10), checked by `mixed_precision_metrics.py perf-guard` |
| `--atol <float>` | No | Absolute tolerance (default: 0.015) |
| `--rtol <float>` | No | Relative tolerance (default: 0.01) |
| `--mode <full\|vint8\|dry-run\|requantize>` | No | Execution mode (default: full; `vint8` = plain INT8, no BF16 baseline and no exploration; `dry-run` = compile-free and side-effect free) |
| `--stage <compile\|exec>` | No | Stage to execute (default: compile; ignored in `--mode dry-run`) |
| `--explore` | No | Enable exploration mode for optimal config (ignored in `--mode vint8`) |
| `--calibration-data <path>` | No | Calibration data: `.npy`/`.npz` tensors, image files (`.png`, `.jpg`, ...), or a directory of them |
| `--image-layout <auto\|nchw\|nhwc>` | No | Layout for image calibration data (default: auto) |
| `--image-color <rgb\|bgr\|gray>` | No | Channel order for image calibration data (default: rgb) |
| `--image-scale <float>` | No | Pixel scale applied before mean/std (default: 1/255) |
| `--image-mean <f ...>` | No | Per-channel mean subtracted after scaling (default: 0.0) |
| `--image-std <f ...>` | No | Per-channel std divided out after mean (default: 1.0) |
| `--image-resize <stretch\|center_crop>` | No | Fit mode to the model's spatial dims (default: stretch) |

### Individual Sub-Skill Commands

```
/vai-quantize --model <path.onnx> --config <config.json> [--mode dry-run|quantize|requantize]
/vai-fe-args --model <path.onnx> --device <device-id> [--analyze]
/vai-dequantize --model <quantized.onnx> --output <float.onnx>
/vai-quark-op-registration --model <path.onnx> --output <patched.onnx>
/vai-ffn-quantize --model <path.onnx> [--precision int8|bf16|fp32] [--output <quantized.onnx>] [--list-only] [--layer-filter <regex>]
/vai-partition-analysis --model <path.onnx> --compile-dir <vaiml_compile_dir> [--log <compile.log>] [--config <vitisai_config.json>] [--quark-config <quark.json>]
/vai-accperf-pareto --workdir <exploration_root> [--level all|prediction|validation] [--metric <name>]... [--perf-reference <candidate|variant>]
```

---

## 6. Skills and Agents Overview

This project provides ten core skills and one agent that work together, plus
optional plugin skills discovered at runtime.

### At a Glance

| Component | Type | Location | Purpose |
|-----------|------|----------|---------|
| **vai-quantization-guide** | Skill | `skills/vai-quantization-guide/SKILL.md` | Master orchestrator for end-to-end mixed-precision quantization |
| **vai-fe-args** | Skill | `skills/vai-fe-args/SKILL.md` | Determine correct compiler flags for mixed-precision models |
| **vai-dequantize-model** | Skill | `skills/vai-dequantize-model/SKILL.md` | Strip quantization from a model for re-quantization |
| **vai-partition-analysis** | Skill | `skills/vai-partition-analysis/SKILL.md` | Inspect the result of a VAIML compilation and guide through reducing the number of partitions |
| **vai-accperf-pareto** | Skill | `skills/vai-accperf-pareto/SKILL.md` | Pareto analysis of the exploration's candidates on accuracy-performance axes (prediction and board validation) |
| **vai-quark-op-registration** | Skill | `skills/vai-quark-op-registration/SKILL.md` | Register quark ops for VAIP compatibility |
| **vai-ffn-quantization** | Skill | `skills/vai-ffn-quantization/SKILL.md` | Detect and quantize FFN layers (MLP/MHA projections) |
| **vai-mx6-quant** | Skill | `skills/vai-mx6-quant/SKILL.md` | MX6 (13-bit block floating-point) quantization on VE2, with optional raw UINT8 NHWC input and folding of fixed reader normalization. Opt-in: dispatched only on an explicit MX6 request |
| **vai-mha-quant-pattern** | Skill | `skills/vai-mha-quant-pattern/SKILL.md` | MX6/MX9 block-float Multi-Head Attention on VE2 |
| **vai-special-structures** | Skill | `skills/vai-special-structures/SKILL.md` | Whether quantizing a node makes it unsupported: structures the compiler fuses, decomposed ops, ops with no INT8 kernel |
| **vai-mixed-precision-worker** | Agent | `agents/vai-quantization-guide-worker.md` | Constrained worker agent spawned by the orchestrator |

Optional **plugin skills** may be installed under `skills/experimental-methods/`.
They are discovered at runtime from the filesystem — see [Plugin Skills](#plugin-skills) below.

### Directory Structure (ai_utils target location)

```
ai_utils/
  skills/
    vai-quantization-guide/           # Master orchestrator (invoked as /vai-quantization-guide)
      SKILL.md                        # Orchestrator workflow definition
      README.md                       # Mixed-precision reference documentation
      dry_run_report.schema.json      # Contract for the `--mode dry-run` JSON report
      scripts/
        mixed_precision_quantize.py   # Quantization driver
        mixed_precision_accuracy_tools.py # Acceptance metrics (pass_rate/psnr/map/f1)
        quark_presets.py              # Quark preset / extra_options / algo_config helper
        dequantize_model.py           # Dequantization utility
        extract_ffns.py               # FFN block extraction and reporting utility
        ffn_quantize.py               # FFN layer detection and quantization utility
        vaip_quark_op_registration.py # VAIP patching utility
        compare_accuracy.py           # Accuracy comparison utility
        quantize_vit.py               # Pipeline to quantize a ViT-like model for NPU deployment
        gen_quark_config_mx6.py       # Graph-aware MX6 Quark config generation (Quark 0.13)
        quantize_mx6_quark_contrib.py             # MX6 through the Quark embedded contrib, Deep Quantization (Quark 0.14)
        explicit_quant_spec_check.py  # Explicit mixed-quantization spec validator
        extract_mha_blocks.py         # MHA block detection, geometry and extraction
        mha_pattern_quantize.py       # BFP (MX6/MX9) quantization of MHA blocks
        strip_attention_qdq.py        # Fix MHA attention paths for pattern matching
        verify_mha_tg.py              # Report which MHA templated graph was matched
        mixed_precision_metrics.py    # Compile statistics, accuracy/performance objectives, quant_score
        accperf_pareto.py             # Accuracy-performance Pareto plots and reports
    vai-fe-args/                      # Compiler flag determination
      SKILL.md
    vai-dequantize-model/             # Model dequantization
      SKILL.md
    vai-quark-op-registration/        # VAIP compatibility patching
      SKILL.md
    vai-ffn-quantization/             # FFN layer detection + quantization (invoked as /vai-ffn-quantize)
      SKILL.md
    vai-mx6-quant/                    # MX6 block-floating-point quantization
      SKILL.md
      mx6_spec/                       # onnxscript graph patterns driving MX6 detection
    vai-mha-quant-pattern/            # MX6/MX9 block-float Multi-Head Attention
      SKILL.md
    vai-partition-analysis/           # Compile-result inspection, partition reduction
      SKILL.md
    vai-accperf-pareto/               # Accuracy-performance Pareto analysis
      SKILL.md
    vai-special-structures/           # Structures the compiler fuses (keep in one precision)
      SKILL.md
    experimental-methods/             # Optional plugin skills (discovered at runtime)
      <plugin-name>/
        SKILL.md
  agents/
    vai-mixed-precision-worker.md     # Worker agent definition
```

### Skill: `vai-ffn-quantization`

This skill identifies and quantizes **Feed-Forward Network (FFN) layers** in
ONNX models. An FFN is any `MatMul`+`Add` (weight+bias) linear layer: MLP
projections, attention QKV projections, attention output projections, and
classifier heads.

**What it does:**

1. Scans the ONNX graph for all MatMul+Add patterns with weight initializers.
2. Groups FFNs into blocks (MLP blocks, attention blocks, tail layers).
3. Applies per-layer INT8 quantization (QuantizeLinear/DequantizeLinear insertion).
4. Supports `--list-only` mode for inspection without modification.
5. Supports `--layer-filter` regex for selective quantization.

**Invocation:**

```
/vai-ffn-quantize --model <path.onnx> [--precision int8|bf16|fp32] [--output <quantized.onnx>] [--list-only] [--layer-filter <regex>]
```

**Key insight:** All FFN layers (MLP AND attention projections) are reliably
quantizable to INT8 without accuracy loss. The accuracy-sensitive components
are typically residual-stream Adds and attention score computations — not the
weight MatMuls. This makes INT8 FFN quantization a safe default.

### Skill: `vai-quantization-guide` (Orchestrator)

This is the entry point for mixed-precision quantization with AI. It is a
high-level orchestrator that inspects the model, selects a quantization
strategy, applies it, validates accuracy, and iterates until targets are met.

**What it does:**

1. Analyzes the input model -- determines if it is already quantized, identifies structure and sensitive layers.
2. Establishes a BF16 accuracy baseline -- runs the model in full BF16 for reference.
3. Applies quantization -- uses Quark with the specified config (or selects one automatically).
4. Validates accuracy -- compares against baseline with configurable tolerances.
5. Explores mixed-precision configs (if `--explore`) -- tries float head/tail and mixed VINT8+FP32 assignments, where the non-INT8 layers stay FP32; specialized formats are applied via optional plugin skills.
6. Iterates -- dequantizes and requantizes with adjusted configs until accuracy + performance targets are met.
7. Compiles and executes on NPU -- after quantization it **prompts the user (a choice)** to compile the model with the VAIML compiler, and only after a successful compile runs the model on the board according to the board-execution choice made at the start of the session. Between the two it can run `/vai-partition-analysis` to check the partitioning.

### Skill: `vai-partition-analysis`

Inspects the result of a VAIML compilation and drives the model toward a
**single NPU partition**.

**What it does:**

1. Parses the compiler operation statistics (matched `kernel:` / `templatedGraph:` entries with their dtypes and counts).
2. Reads the partition count and the AIE/CPU offload split; success is **1 partition / 100% on AIE**.
3. When more than one partition is produced, reads the `CpuBecause` messages and compilation warnings (reusing the `vai-compiler-options-template` skill's `offload_gap.py` parser) and classifies each boundary.
4. Proposes remediation **frontend-flags-first** (`fe_args` / `vaiml_config`), and — when the break is caused by quantization — proposes Quark-config changes instead. It never patches or modifies the ONNX graph.
5. Always closes by proposing a VAIML **re-compilation** to evaluate the change, looping until a single partition is reached or no proposable change remains.

**Invocation:**

```
/vai-partition-analysis --compile-dir <vaiml_compile_dir> [--model <onnx>] [--config <vitisai_config.json>] --device <device-id> [--quark-config <quark.json>]
```

### Skill: `vai-accperf-pareto`

Puts the candidates of a mixed-precision exploration on **separate accuracy and
performance axes** and marks the **Pareto frontier** — the candidates no other
candidate beats on both axes — instead of ranking them on the single
`quant_score`. `mixed_precision_metrics.py` splits that score into its two
objectives, `quant_score = accuracy_factor * perf_factor`, with
`perf_factor = icc_ratio / num_npu_partitions` the post-compilation
performance objective.

**What it does:**

1. **Prediction (level 1):** CPU accuracy, one plot per metric (mAP, F1, PSNR, pass rate, `accuracy_factor`, or an external eval's task metric), against `perf_factor` normalized to a reference candidate. Needs only compiles.
2. **Validation (level 2):** board accuracy against measured board latency, plus the rank correlation between `perf_factor` and board speed. Appears once board results are recorded.
3. Writes PNG/SVG plots, a self-contained HTML page, a markdown summary and a JSON data file under `<workdir>/accperf_pareto/`.

**Invocation:**

```
/vai-accperf-pareto --workdir <exploration_root> [--level all|prediction|validation] [--metric <name>]... [--perf-reference <candidate|variant>]
```

### Agent: `vai-mixed-precision-worker`

`vai-mixed-precision-worker` is a constrained executor agent spawned by the `vai-quantization-guide` orchestrator. You do not invoke it directly -- the orchestrator spawns it for sub-tasks.

**What it does:**

- Executes specific sub-tasks assigned by the orchestrator: quantization, dequantization, patching, compilation, or accuracy evaluation.
- Works within defined scope -- uses only the tolerances and configs specified by the orchestrator.
- Reports structured results (accuracy pass/fail, PSNR, performance, CpuBecause count).
- Escalates to the orchestrator when stuck (after 2 failed attempts).

**Key constraints:**

- Works **only** with files and models explicitly assigned.
- Does **not** change quantization strategy without orchestrator approval.
- Does **not** skip accuracy validation steps.
- Reports ALL CpuBecause messages -- these indicate potential mapping issues.

> **Note:** The orchestrator + worker pattern is currently fully supported only by **Claude Code**, which has multi-agent orchestration capabilities. VS Code Copilot and Cursor can still use these skills, but typically with a single agent.

### Plugin Skills

Plugin skills live under `skills/experimental-methods/` and are **not loaded by
default**.  The orchestrator and worker discover them at runtime by checking
whether the skill directory exists — no plugin is hard-coded in any core skill
or agent definition.  Each plugin defines its own scope, hardware constraints,
experimental-feature consent banner, version checks, and sub-commands/options.

To invoke a plugin skill:

```
/vai-quantization-guide --model model.onnx --plugin <plugin-name> [plugin-specific args...]
```

or the shorthand:

```
/vai-plugin <plugin-name> --model model.onnx [plugin-specific args...]
```

The orchestrator/worker will:
1. Check if `skills/experimental-methods/<plugin-name>/SKILL.md` exists
   (validation without a fixed list of plugin names).
2. If present, load and follow the plugin's protocol, obtaining consent for any
   experimental-feature banner and passing through the plugin's own
   sub-commands/options.
3. If absent, report that the plugin is not installed and list what **is**
   available under `skills/experimental-methods/`.

To see which plugins are available, list the contents of
`skills/experimental-methods/`.

#### Available Plugins

Experimental plugins, when shipped, are found under `experimental-methods/` and are
deployed by the installer when requested (see
[Installing / Deploying Plugins](#installing--deploying-plugins)):

Each plugin's `SKILL.md` documents its full argument set, warnings, and
compiler-flag requirements.

#### Installing / Deploying Plugins

A plugin's `SKILL.md` lives under `skills/experimental-methods/<name>/`,
alongside the Python scripts it needs. The
installer only deploys experimental plugins when explicitly requested via the
`--include-experimental-methods` option:

```bash
# Include every experimental plugin (default)
install.py --include-experimental-methods all

# Include only specific plugins
install.py --include-experimental-methods my-experimental-method
```

When a plugin is not deployed, the core mixed-precision skill continues to work
unchanged — the orchestrator and worker simply report the plugin as unavailable
if it is requested.

### Board Execution

Before it does anything else, the skill asks whether you want to run on a board:

1. **No** — compile only; accuracy is validated on CPU against the FP32
   reference, and on-hardware behavior stays unverified.
2. **Yes** — you describe how to reach and run on your board (host, SSH
   configuration, board type, and the script/harness/command you use), and the
   skill uses exactly that.
3. **Yes, with the bundled board-run script** — only offered when a
   `run_on_board.py` script is present next to the skill in your installation.
   It handles SSH, file syncing, environment setup, `com.amd.quark` custom-op
   registration, and board locking for VE2 targets, and can run locally
   (when already on the board host) or remotely via SSH:

   ```bash
   # Execute on a remote Strix board
   python run_on_board.py --boardhost myhost -p . \
       -- model_quantized.onnx

   # Execute on a remote VE2 board (with board locking)
   python run_on_board.py --boardhost myhost --board-type telluride \
       -t /path/to/vitis-ai-activate -p . \
       -- model_quantized.onnx

   # Execute locally (already on the board host)
   python run_on_board.py -p . -- model_quantized.onnx
   ```

The skill never invents a board command: if you pick option 2 it uses your
command verbatim, and it only mentions `run_on_board.py` when that script is
actually part of your installation.

---

## 7. Quirks

### BF16 Models Cannot Run on CPU via ONNXRuntime

ONNXRuntime does not natively support BF16 tensor types. For models that have
been converted to BF16 (via `enable_f32_to_bf16_conversion`), you cannot run
them directly on CPU for reference outputs. Instead:

- Use the original FP32 model as the CPU reference.
- The VAIML compiler handles the FP32→BF16 conversion internally.

### Quark Custom Op Registration

If your quantized model contains `com.amd.quark` custom ops (e.g., extended
quantization / EQDQ nodes), these must be registered with ONNXRuntime before
creating an inference session:

```sh
ONNX_RUNTIME_PATH=$(python -c "import onnxruntime; print(onnxruntime.__path__[0])")
export LD_LIBRARY_PATH=${ONNX_RUNTIME_PATH}/capi:${LD_LIBRARY_PATH}
```

The bundled `run_on_board.py` workflow, when present, handles this
automatically; otherwise export it yourself in the board-run shell.

### VAIP Shape/Dtype Patching

Models with `com.amd.quark` ops (Extended QDQ, Quark BFP QDQ / MX) need shape
and dtype attributes added for VAIP compatibility. The
`/vai-quark-op-registration` sub-skill and `vaip_quark_op_registration.py`
script handle this, and the orchestrator **stages them automatically** — you do
not need to ask for the patch. It is run on every quantized model (a no-op copy
when there are no custom ops), and the patched model is what every later step
uses.

Note that the patch is not VAIP-only: its zero-point bf16/fp16 cast is also
required by the VAIML frontend, which otherwise aborts with
`'onnx.AMDQuarkExtendedQuantizeLinearOp' op operand #2 ... got 'tensor<f32>'`.
The VAIP-specific additions are ignored by VAIML and do not change the
partitioning result, so a single patched artifact serves both paths.

### Final binaries always go through VAIP

Compile deliverables with `compile.py`, which runs ONNXRuntime with the
`VitisAIExecutionProvider`. `vaiml-lite-cli` drives `flexml` directly and
bypasses the VAIP component that takes part in what is compiled, so it can
produce a different result from the end-to-end flow a user runs.
`compile_probe.py --mode capability` goes through VAIP but stops at
`partition-mlir` and builds no AIE binary. Both are good for fast iteration on
flags and partitioning but only that.

### VE2 Board Locking

VE2 (VEK385) boards are a shared resource. When the bundled
`run_on_board.py` script is available it uses `flock` to acquire a machine-wide
lock before running, preventing concurrent access. If another run is in
progress, it will wait up to 30 minutes before timing out. With your own board
harness, make sure it serializes access the same way.

---

## 9. Workflow Flowchart

```mermaid
flowchart TD
    A["INPUT: ONNX Model<br/>(quantized or non-quantized)"] --> B{"Is model quantized?"}

    B -- NO --> C["Full BF16 baseline<br/>(accuracy reference)"]
    B -- YES --> D["Analyze quantization pattern<br/>→ /vai-fe-args"]

    C --> E["Full VINT8 quantization"]
    D --> F["/vai-quark-op-registration (always)"]

    E --> G{"Accuracy OK?"}
    F --> H["Compile + run<br/>on NPU board"]

    G -- YES --> I["DONE<br/>(vint8)"]
    G -- NO --> J["Mixed-precision exploration<br/>• FP32 head/tail + VINT8 core<br/>• Mixed VINT8+FP32 assignments<br/>• Specialized formats via plugins"]

    J --> K["Iterate: adjust config,<br/>/vai-dequantize → /vai-quantize<br/>until accuracy + perf met"]
```

---

## 10. Quark Configuration Presets

Pre-built JSON configurations for common scenarios:

| Config File | Description |
|-------------|-------------|
| `full_vint8.json` | Full INT8 quantization (maximum performance) |
| `full_bf16.json` | Full BF16 (maximum accuracy, baseline) |
| `backbone_int8_all_layers_other_fp32.json` | Backbone in INT8, rest excluded from quantization (stays FP32, converted by the compiler) |

A mixed-precision config is always an **INT8 `global_config` plus an
`exclude.node_names` list**. The inverted shape — a `BFloat16Spec`/`Float16Spec`
`global_config` with `XInt8Spec` `specific_layer_config` islands — is rejected
by `mixed_precision_quantize.py`: it makes Quark wrap every non-INT8 node in a
`Cast(to=BFLOAT16)`/`Cast(to=FLOAT)` pair, which forces the compiler to undo
the casts. A top-down exploration that starts from a
full-BF16 base naturally produces that shape; convert it before the final run:

```bash
python mixed_precision_quantize.py --input model_fp32.onnx \
    --config bf16_base_with_int8_islands.json --rewrite-config vint8_fp32.json
```
