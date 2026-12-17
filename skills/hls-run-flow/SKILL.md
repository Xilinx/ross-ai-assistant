---
name: hls-run-flow
description:  Run HLS Flow including C Simulation (csim), C Synthesis (csynth), C/RTL Co-Simulation (cosim), Implementation (impl).
license: MIT
compatibility: Requires Vitis 2026.1+
argument-hint: < hls config path $CONFIG >
metadata:
  stage: beta
  author: "Huina Li, Alex Li"
  version: "1.0.3"
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Skill: hls-run-flow

## Description

This skill runs one of the four HLS flows based on the keyword provided by the user:

| User keyword | Flow triggered |
|---|---|
| `run csim` | C Simulation |
| `run csynth` | C Synthesis |
| `run cosim` | C/RTL Co-Simulation |
| `run impl` | Implementation |

**Resolving `$CONFIG` and `$WORK_DIR` before execution:**

1. **Locate the HLS config file (`$CONFIG`):**
   - If the user provides a config path explicitly, use it.
   - Otherwise, search the workspace for a `.cfg` file containing an `[hls]` section (e.g., `hls_config.cfg`). If more than one is found, list them and ask the user which one to use.
   - `$CONFIG` and `$WORK_DIR` are paths relative to the workspace root; run the commands from the workspace root.

2. **Resolve `$WORK_DIR`:**
   - If the user provides `$WORK_DIR` explicitly, use it directly.
   - Otherwise, read the config file and extract the value of `syn.top` (e.g., `syn.top=top_module_name`), then use that as `$WORK_DIR`.
   - This matches the directory HLS creates for its outputs (e.g., `top_module_name/hls/`).
   - Do **not** use `.` or `hls` or the workspace root as `$WORK_DIR`.

**Prerequisite checks (enforced before execution):**

- Before running **cosim**, verify that csynth has already been executed by checking whether the csynth output directory (`$WORK_DIR/hls/syn/`) exists. If it does not exist, stop and inform the user:
  > "C Synthesis (csynth) must be completed before running Co-Simulation. Please run csynth first."
- Before running **cosim**, always perform a `cosim.argv` preflight check in `$CONFIG`:
  1. Parse `cosim.argv` from `$CONFIG`.
  2. If `cosim.argv` exists and its value is non-empty, continue.
  3. If `cosim.argv` is missing or empty, try fallback from `csim.argv`.
  4. If `csim.argv` exists and its value is non-empty, write the same value to `cosim.argv` in `$CONFIG`, save the file, and continue.
  5. If both are missing or empty, continue. (some HLS versions do not require `cosim.argv` to be set, so we allow it to be empty).

- Before running **impl**, verify that csynth has already been executed by checking whether the csynth output directory (`$WORK_DIR/hls/syn/`) exists. If it does not exist, stop and inform the user:
  > "C Synthesis (csynth) must be completed before running Implementation. Please run csynth first."

If the user's input does not match any of the four keywords above, ask the user to clarify which flow they want to run.

**Execution method selection:**

- Detect whether the skill is running inside the **Vitis Unified IDE** by checking if the `runHlsActiveComponentByType` function is available in the current environment.
- **If inside Vitis Unified IDE** (function is available): prefer calling `runHlsActiveComponentByType` directly.
- **If outside Vitis Unified IDE** (e.g., plain terminal): fall back to the corresponding `bash` command.

**Running a bash command (log file and waiting):**

csynth, cosim and impl can run for many minutes. Do not stream the tool output into the conversation, and do not block
in one tool call for more than about 4 minutes: after 5 minutes idle the model's prompt cache expires and the next
step re-sends the whole conversation at full price. Run each flow like this (`$FLOW` is csim, csynth, cosim or impl):

```bash
LOG=${WORK_DIR}_$FLOW.log
( <flow command> ; echo "rc=$?" ) > $LOG 2>&1 &
```

Then wait in steps of at most 4 minutes (if your shell tool has a timeout, set it above 4 minutes), repeating until
the `rc=` line appears:

```bash
timeout 240 sh -c "until grep -q '^rc=' $LOG; do sleep 10; done"; tail -1 $LOG
```

When it is done, read only what you need from the log instead of the whole file:

```bash
grep -E 'ERROR|CRITICAL WARNING|Test (Passed|Failed)|\b(PASS|FAIL)\b' $LOG | head -20; tail -1 $LOG
```

For numbers (II, latency, resources, timing), use the report skills (`hls-synth-report`, `hls-cosim-report`,
`hls-impl-report`) rather than reading the log or the full `.rpt` files.

## How to run

### Run C Simulation (csim)

**If inside Vitis Unified IDE** (preferred): call `runHlsActiveComponentByType` with type `"0"`.

**If outside Vitis Unified IDE** (fallback):

```bash
vitis-run --mode hls --config $CONFIG --work_dir $WORK_DIR --csim
```


### Run C Synthesis (csynth)

**If inside Vitis Unified IDE** (preferred): call `runHlsActiveComponentByType` with type `"1"`.

**If outside Vitis Unified IDE** (fallback):

```bash
v++ --compile --mode hls --config $CONFIG --work_dir $WORK_DIR
```


### Run C/RTL Co-Simulation (cosim)

Preflight (mandatory): complete the **cosim.argv preflight check** in the prerequisite section before launching cosim.

**If inside Vitis Unified IDE** (preferred): call `runHlsActiveComponentByType` with type `"2"`.

**If outside Vitis Unified IDE** (fallback):

```bash
vitis-run --mode hls --config $CONFIG --work_dir $WORK_DIR --cosim
```


### Run Implementation (impl)

**If inside Vitis Unified IDE** (preferred): call `runHlsActiveComponentByType` with type `"3"`.

**If outside Vitis Unified IDE** (fallback):

```bash
vitis-run --mode hls --config $CONFIG --work_dir $WORK_DIR --impl
```