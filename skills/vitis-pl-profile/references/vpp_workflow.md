<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Vitis build flows for PL profiling

Contents:

- Two-phase `v++` flow (command line)
- Vitis IDE System Project
- OpenCL `.cl` kernels
- Emulation vs hardware
- Packaging and `vitis-run`
- Not covered

## Two-phase `v++` flow (command line)

Typical accelerated application:

1. **Compile** each kernel → `.xo`
2. **Link** kernels + platform → `.xclbin` (data center, Zynq UltraScale+) or `.xsa`
   (Versal; `v++ -p` then packages the `.xclbin`). The `--profile.*` link options go on
   `v++ -l` in both cases.

```bash
# Phase 1 — compile, classic flow (add --profile.stall when stall trace is needed)
v++ -c -t hw --platform <platform.xpfm> \
  --profile.stall all:all \
  -k <kernel_name> \
  -o <kernel>.xo <kernel_source>.cpp

# Phase 2 — link (profile.data, profile.stall, trace_memory; omit profile.exec when data trace is on)
v++ -l -t hw --platform <platform.xpfm> \
  --profile.data all:all:all \
  --profile.stall all:all \
  --profile.trace_memory DDR[0] \
  -o binary_container.xclbin <kernels>.xo
```

HLS component compile: see SKILL.md Workflow §3 (`[hls] syn.rtl.kernel_profile=1`; no
`--profile.stall`).

Versal link (the link writes an `.xsa`):

```bash
# Phase 2, Versal — v++ -p packages the .xclbin from this .xsa
v++ -l -t hw --platform <platform.xpfm> \
  --profile.data all:all:all \
  --profile.stall all:all \
  --profile.trace_memory <platform-memory> \
  -o binary_container.xsa <kernels>.xo
```

Exact `v++ -p` flags are not covered here; use your Versal packaging flow.

Use a trace memory name **valid for the platform** — `DDR[0]` is example syntax only.

Pass **`--config`** files to merge options:

```bash
v++ -l -t hw --platform <platform> --config link.cfg -o design.xclbin *.xo
```

### Example `link.cfg` (data center, Zynq UltraScale+)

```ini
[profile]
data=all:all:all
stall=all:all
trace_memory=DDR[0]
```

Set `trace_memory` to a bank name that exists on the target platform (see
`profile_options.md`). See **`profile_options.md`** § Config file format for the
command-line ↔ `[profile]` mapping rule.

### Example `hls_config.cfg` (HLS stall)

```ini
[hls]
syn.rtl.kernel_profile=1
```

Used with `v++ -c --mode hls --platform <platform.xpfm> --config hls_config.cfg --work_dir <dir>`
plus your usual `syn.file`, `syn.top`, `flow_target` and `package.output.format` settings.
This flow rejects `--profile.stall` and any `[profile]` key.

## Vitis IDE System Project

1. Open the System Project → **hw_link** / `binary_container-link.cfg`.
2. **Kernel Data** (per PL kernel): enable **Data Transfer** (includes execution trace when trace is on), **Stall Profiling** — enable **Execute Profiling** only when execution trace is needed **without** data trace. These emit the same `profile.*` commands.
3. **Trace Memory** in link settings → `--profile.trace_memory` with a **platform-valid**
   memory name (resolve outside this skill via `platforminfo` / platform docs).
4. HLS component → `syn.rtl.kernel_profile=1` for stall support.

Re-export or rebuild after changing profile settings; profile IP is fixed at link time.

## OpenCL `.cl` kernels

v++ no longer compiles OpenCL `.cl` kernels (ERROR 82-11035). Port the kernel to C/C++ and
use the flow above. OpenCL host code is not affected.

## Emulation vs hardware

| Target | Profile IP in xclbin | `trace_memory` | Notes |
|--------|----------------------|----------------|-------|
| `hw_emu` | Yes | Do not use | Emulation deadlock detection is on by default (UG1702); `stall_trace` and `pl_deadlock_detection` do nothing here. Reporting the stuck port needs a rebuild: `--advanced.param compiler.deadlockDetection=true` (classic compile) or `syn.rtl.deadlock_diagnosis=1` (HLS) |
| `hw` | Yes | **Use** | Production profiling; longest link time |

Tell the user to profile on **`hw`** (or their deployment target) when numbers must
match silicon. Use **`hw_emu`** to validate behavior before hw runs when an hw_emu flow is
still in use.

## Packaging / `vitis-run`

If the flow uses **`v++ -p`** packaging or **`vitis-run`**, profile options still
belong on the **link** step that produces the xclbin consumed by XRT (on Versal, the link
`.xsa`). The file passed to `xrt::device::load_xclbin()` must be the profiled xclbin.

## Not covered

**Not covered:** Chipscope / ILA (`--debug` options).
