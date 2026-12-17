<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# PL profiling–related `xrt.ini` keys (`[Debug]`)

**Product reference:** AMD **UG1702** (*Vitis Reference Guide*) —
[xrt.ini File](https://docs.amd.com/r/en-US/ug1702-vitis-accelerated-reference/xrt.ini-File)
(documented keys and valid values). End-to-end profiling context: **UG1700**
*Enabling Profiling in Your Application*. See [user_guides.md](user_guides.md) for
when to point users at other guides.

**Prerequisite:** AM/AIM/ASM (and trace offload IP when timelines are needed) must
appear in the xclbin `DEBUG_IP_LAYOUT` section. Verify with xclbinutil before
recommending flags. If missing, rebuild per SKILL.md Workflow §3.

## Contents

- [Primary PL keys](#primary-pl-keys)
- [Trace buffer / offload tuning](#trace-buffer--offload-tuning)
- [Related keys](#related-use-when-question-scope-includes-them)
- [Power profiling (Alveo only)](#power-profiling-alveo-only)
- [`device_trace` allowed values](#device_trace-allowed-values)
- [`device_trace` vs `device_counters`](#device_trace-vs-device_counters)
- [Recommendation patterns](#recommendation-patterns)
- [Out of scope for this file](#out-of-scope-for-this-file)

## Primary PL keys

| Key | Default | Role |
|-----|---------|------|
| `device_trace` | `off` | Collect PL monitor **trace** and add counter totals to **`summary.csv`** and timeline outputs. **Valid values only:** `off`, `fine`, `coarse`, `accel`. **`all` is invalid** — never recommend or emit it. See table below. |
| `device_counters` | `false` | Sample PL monitor **counters** into **`summary.csv`** when **`device_trace=off`**. **Redundant when `device_trace` is enabled** — the offload plugin reads counters for the summary automatically. |
| `stall_trace` | `off` (forced `off` when `device_trace=off`) | Emit CU **stall** events in device trace: `pipe`, `dataflow`, `memory`, or `all`. Requires AM with stall property (`m_properties & 0x4`). **`hw` only.** |
| `pl_deadlock_detection` | `false` | Enable runtime polling of **`ACCEL_DEADLOCK_DETECTOR`** IP when compiled into the xclbin. **`hw` only** — not used in `hw_emu` (`XCL_EMULATION_MODE`). |
| `profiling_directory` | *(empty)* | Relative folder name for profiling artifacts. An absolute path is ignored; outputs go to the working directory. |

## Trace buffer / offload tuning

| Key | Default | Role |
|-----|---------|------|
| `continuous_trace` | `false` | Periodic trace buffer flush to host during long runs. Memory-bank offload only; not supported with FIFO offload. |
| `trace_buffer_size` | `1M` | PL trace buffer size (string, e.g. `8M`). Memory-bank offload only; increase if XRT warns about trace loss. |
| `trace_buffer_offload_interval_ms` | `10` | How often trace is offloaded from device (ms). |
| `trace_file_dump_interval_s` | `5` | Host-side trace file dump interval when continuous trace is on. |

## Related (use when question scope includes them)

| Key | Default | Role |
|-----|---------|------|
| `profile_api` | `false` | Expose APIs for **application code** to read PL counters at runtime. Rarely needed for offline analysis — prefer `device_counters` / `device_trace`. |
| `host_trace` / `opencl_trace` / `native_xrt_trace` | `false` | Host API trace — use with **`vitis-host-profile`** when correlating host submits with PL `device_trace_*.csv`. |

## Power profiling (Alveo only)

| Key | Default | Role |
|-----|---------|------|
| `power_profile` | `false` | Poll **power rails** on the card during the application run and record a **running summary** of power usage. **Supported on Alveo (data center) cards only** — **not supported on edge boards** (XRT edge plugin loader does not load the power profiling plugin). No compile-time profile IP needed. |
| `power_profile_interval_ms` | `20` | Poll interval (milliseconds) when `power_profile=true`. |

**Example (Alveo hw run)**

```ini
[Debug]
power_profile=true
power_profile_interval_ms=20
device_trace=fine
```

## `device_trace` allowed values

| Value | Meaning |
|-------|---------|
| `off` | No PL device trace offload; use with `device_counters=true` for counters-only runs. |
| `fine` | Default full-granularity PL device trace and timeline (`device_trace_*.csv`). **Use this** when recommending trace unless the user needs lower AIM volume. |
| `coarse` | Device trace with reduced AIM granularity (when the platform supports it) — lower trace volume; use when `fine` causes loss warnings or disk pressure. |
| `accel` | CU start/stop trace, plus stalls when `stall_trace` is set; no AIM/ASM data-transfer trace. Writes `device_trace_<id>.csv`; counters still go to `summary.csv`. Rare; only when the user's workflow explicitly calls for it. |

**Invalid:** `all` and any other string. Do not confuse with **`stall_trace=all`**, which is a separate key.

## `device_trace` vs `device_counters`

| `device_trace` | `device_counters` | Result |
|----------------|-------------------|--------|
| `fine` / `coarse` / `accel` | `false` (default) | `summary.csv` counters + `device_trace_*.csv` timeline (when trace fabric present) |
| `fine` / `coarse` / `accel` | `true` | **Redundant** — same counter data; omit `device_counters` |
| `off` | `true` | `summary.csv` counters only (lowest PL profiling overhead) |
| `off` | `false` | No PL counter or trace data |

## Recommendation patterns

| Goal | Suggested ini |
|------|---------------|
| Long run, trace loss warnings | Memory-bank offload: increase `trace_buffer_size`, enable `continuous_trace`. FIFO offload: relink with a larger `FIFO:<size>` or a memory bank. Either: `device_trace=coarse` or turn off `stall_trace`. |
| Power usage during run (Alveo) | `power_profile=true`, optional `power_profile_interval_ms` — **not on edge** |

## Out of scope for this file

- **`v++` / Vitis compile flags** → `references/profile_options.md` (Workflow §3)
- **AIE** `[AIE_trace_settings]` / `[AIE_profile_settings]` → AIE-focused skills
- **Host-only** tuning → **`vitis-host-profile`**
