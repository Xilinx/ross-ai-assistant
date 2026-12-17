---
name: vai-accperf-pareto
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+ and matplotlib (for the PNG/SVG plots; --no-plots
  runs without it); requires skills vai-quantization-guide, vai-partition-analysis
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
description: Pareto analysis of a mixed-precision exploration on accuracy-performance
  axes. Level 1 (prediction) plots each compiled candidate's CPU accuracy -- per accuracy
  metric (mAP, F1, PSNR, pass_rate, the accuracy_factor objective, or a task metric
  of an external eval) -- against its early compilation (right after flexml partitioning)
  performance objective perf_factor, normalized. Level 2 (validation) plots board
  accuracy against measured board latency, and reports how well perf_factor ranked
  the candidates the way the board did. Marks the Pareto frontier and writes PNG/SVG
  plots, a self-contained HTML page, a markdown summary and a JSON data file. Use
  when comparing accuracy and performance tradeoffs among mixed-precision candidates.
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Accuracy-Performance Pareto Skill

## Access command

This skill must always be accessed through the worker, never in a different way.
Allowed worker: `vai-mixed-precision-worker`.

## Description

A mixed-precision exploration produces many candidates — the BF16 and full-VINT8
baselines, every mixed variant, and the exploration candidates of each. The
`quant_score` figure of merit ranks them on one number; this skill instead puts
**accuracy and performance on separate axes** and marks the **Pareto frontier**:
the candidates that no other candidate beats on both axes at once. Every
candidate off the frontier is dominated — something else is at least as
accurate *and* at least as fast. The frontier is the menu of real trade-offs
to present to the user.

The skill does not compile, quantize, or run the board. It reads the
`metrics.json` files `mixed_precision_metrics.py` already wrote (see
`vai-partition-analysis` Phase 5) and plots them.

### The two objectives

`mixed_precision_metrics.py` splits its figure of merit into two objectives:

```
quant_score     = accuracy_factor * perf_factor
accuracy_factor = scaled_psnr * pass_rate          (accuracy objective)
perf_factor     = icc_ratio / num_npu_partitions   (partitioning stage performance objective)
```

`perf_factor` needs only a compile — no accuracy, no board — and is the
performance axis of the prediction level. It is a partitioning stage estimate
read off the partition MLIR and the compile statistics.

### Level 1 — prediction (optional)

- **Accuracy axis:** the candidate's **CPU accuracy**, one plot per metric:
  `map`, `f1`, `psnr` (clipped at 500 dB), `pass_rate`, `accuracy_factor`, or any
  task metric recorded with `--cpu-accuracy` (e.g. COCO `map` from an external
  eval pipeline, `top1`). The metric the `vai-quantization-guide` run gated on
  (`--accuracy-metric`) is plotted first.
- **Performance axis:** `perf_factor`, **normalized** so the reference
  candidate reads 1.0 (by default the fastest candidate, so the axis tops at
  1.0). It is a relative figure, not a latency.

### Level 2 — validation (optional)

- **Accuracy axis:** the candidate's **board accuracy** — the board outputs
  scored against the FP32 reference, per metric.
- **Performance axis:** the measured **board latency** in ms (lower is better;
  the axis is reversed so the frontier still bulges to the upper right).
- **Prediction agreement:** the Spearman rank correlation of `perf_factor`
  against board speed over the candidates that have both. +1 means the
  prediction ranks the candidates exactly as the board does.

Validation needs board results; with `--level all` it is skipped (and the
report says so) when no candidate has both a board accuracy and a board
latency.

## Parse Arguments

```
--workdir <exploration_root> [--level all|prediction|validation] [--metric <name>]... [--lower-is-better <name>]... [--perf-reference <candidate|variant>] [--selected-only] [--format png|svg|pdf]... [--no-plots] [-o <output_dir>]
```

- `--workdir <path>`: **(MANDATORY)** The exploration root holding one
  directory per variant — the same root passed to
  `mixed_precision_metrics.py aggregate`.
- `--level <all|prediction|validation>`: **(OPTIONAL, default: `all`)** `all`
  always plots the prediction and adds the validation when board results exist.
- `--metric <name>`: **(OPTIONAL, repeatable)** Plot only these accuracy
  metrics. Default: every metric recorded for at least one candidate. When the
  user names the metric they care about, pass it here.
- `--lower-is-better <name>`: **(OPTIONAL, repeatable)** An accuracy metric where
  lower is better, e.g. a recorded mAP drop or an error rate. All built-in
  metrics are higher-is-better.
- `--perf-reference <candidate|variant>`: **(OPTIONAL)** The candidate whose
  `perf_factor` reads 1.0, e.g. `vint8` to read every point as a fraction of
  the full-VINT8 performance. Default: the highest `perf_factor`.
- `--selected-only`: **(OPTIONAL)** Plot only each variant's selected candidate
  rather than every exploration candidate.
- `--format <png|svg|pdf>`: **(OPTIONAL, repeatable, default: png and svg)**
- `--no-plots`: **(OPTIONAL)** Write the JSON/HTML/markdown tables only. Without
  it the script needs `matplotlib` (shipped in the Vitis AI container) and
  exits with an error, not a silent tables-only run, when it is missing.
- `-o <path>`: **(OPTIONAL, default: `<workdir>/accperf_pareto/`)**

The script is a shared helper of this workflow; address it through
`VAI_MIXED_PRECISION_SCRIPTS`, the `scripts` folder of the
`vai-quantization-guide` skill.

## Phase 1 — Make sure every candidate carries its measurements

A candidate is plotted only when both axes of a plot are recorded in its
`metrics.json`. `vai-partition-analysis` Phase 5 writes the compile half after
every compile. The accuracy and board halves are recorded with the same
`variant` command — values are merged into what is already there, so each can
be added when it becomes available:

```bash
# CPU accuracy, from the --accuracy-json of the quantization run that produced
# the variant (Phase 3 of vai-quantization-guide). If it was not written, score
# the existing model with `mixed_precision_quantize.py --evaluate-only
# --input <fp32.onnx> --output <variant model> --accuracy-json ...`; a plain
# --evaluate run would re-quantize the model first.
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" variant \
    --dir <variant_dir> --accuracy-metric <selected metric> \
    --cpu-accuracy-result <variant_dir>/accuracy_cpu.json

# CPU accuracy from an external eval pipeline (any metric name):
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" variant \
    --dir <variant_dir> --cpu-accuracy map=0.512 --cpu-accuracy map50=0.684

# Board results, after a board run of that variant:
python3 "$VAI_MIXED_PRECISION_SCRIPTS/mixed_precision_metrics.py" variant \
    --dir <variant_dir> \
    --board-accuracy-table <board_outputs_vs_fp32.json> \
    --board-accuracy map=0.509 \
    --board-latency-ms 16.79 --board-latency-source "run.py median of 100 runs"
```

- `psnr` and `pass_rate` (worst graph output) and `accuracy_factor` come for
  free from the per-output accuracy table every variant already records.
- A candidate evaluated **only** by an external pipeline (no per-output table,
  just `--cpu-accuracy`) is still plotted for the metrics it carries. It has no
  `psnr`, `pass_rate`, `accuracy_factor` or `quant_score`, so it appears under
  "Not plotted" on those plots and is never the best-`quant_score` star.
- `--board-accuracy-table` takes a per-output `psnr_db`/`pass_rate` table of
  the board outputs against the FP32 reference and records the worst output.
- Record the **same** latency measure for every candidate (e.g. always the
  `run.py` median, or always the AI Analyzer on-chip NPU time) and name it in
  `--board-latency-source`; mixing measures makes the validation axis
  meaningless.
- Never invent a value. A candidate without a measurement is listed under
  "Not plotted" with the reason — that is the correct outcome.
- **Measurements follow their build.** The board accuracy and latency are bound
  to the `compile.log` they ran, the named CPU values to the model file
  (`--model`). Recording a different compile drops the board half; a
  different model drops the named CPU values. Both drops are logged as
  warnings: re-run the board or the evaluation and record them again.
  The validation plot never pairs one build's latency with another's compile.

## Phase 2 — Run the analysis

```bash
python3 "$VAI_MIXED_PRECISION_SCRIPTS/accperf_pareto.py" --workdir <exploration_root> \
    [--metric <the user's metric>] [--perf-reference vint8]
```

Writes, under `<exploration_root>/accperf_pareto/`:

| File | Content |
|------|---------|
| `prediction_<metric>.png` / `.svg` | Level 1 plot per accuracy metric |
| `validation_<metric>.png` / `.svg` | Level 2 plot per board accuracy metric |
| `accperf_pareto.html` | Self-contained page (plots embedded) with the per-plot tables — open in a browser |
| `accperf_pareto.md` | The same as markdown, linking the images — renders in an IDE or code review |
| `accperf_pareto.json` | Every point, the frontier and the skipped candidates per plot, the objectives and the perf reference |

It also prints the markdown summary. Exit status 1 means no candidate had both
axes of any plot recorded, or `matplotlib` is missing without `--no-plots`.

## Phase 3 — Read the frontier

- **Frontier candidates** are the only defensible choices; present them to the
  user as the trade-off menu, from the most accurate to the fastest.
- A **dominated** candidate should not be delivered unless the user has a
  constraint the axes do not show.
- The **best `quant_score`** candidate (star) is the one the combined figure of
  merit prefers. It is guaranteed to be on the frontier only of the
  `accuracy_factor` plot, since `quant_score = accuracy_factor * perf_factor`;
  on a `map`, `f1` or other metric plot it can be dominated. Say so when it is.
  It is not the only answer either: a user with a hard latency or accuracy
  target picks along the frontier of the metric they care about.
- **Prediction vs validation:** when both levels exist, compare the two
  frontiers and report the Spearman agreement. A low or negative value means
  `perf_factor` mis-ranks this model's candidates; say so, and let the board
  numbers decide.

## Output

Report:
- the paths of the HTML page, the markdown summary, and the plots;
- per plot, the frontier candidates with their accuracy and performance values;
- the candidates that were not plotted and why;
- the perf reference used for normalization;
- for validation, the prediction agreement and whether the board confirmed the
  predicted frontier.
