<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# AIE `xrt.ini` keys

Values read via `xrt_core::config` (`config_reader.h`). Booleans accept `true`/`false`,
`1`/`0`.

## Contents

- [Main switches (`[Debug]`)](#main-switches-debug)
- [`[AIE_profile_settings]`](#aie_profile_settings)
  - [Sampling](#sampling)
  - [Graph-based metrics](#graph-based-metrics-preferred-when-user-knows-graph-names)
  - [Tile-based metrics](#tile-based-metrics-coordinates-from-compile-map)
  - [Latency](#latency-kernel--graph-path-latency)
- [`[AIE_trace_settings]`](#aie_trace_settings)
  - [Graph-based trace](#graph-based-trace)
  - [Tile-based trace](#tile-based-trace-bounding-box-friendly)
  - [Trace control / offload](#trace-control--offload)
  - [`enable_system_timeline`](#enable_system_timeline-runtime-alignment)
- [Syntax reminders](#syntax-reminders)
  - [Last match wins](#last-match-wins-overlapping-tile-specs)
- [Compile vs runtime](#compile-vs-runtime)

## Main switches (`[Debug]`)

| Key | Default | Role |
|-----|---------|------|
| `aie_profile` | `false` | Enable **AIE profiling counters** — no compile-time trace required. |
| `aie_trace` | `false` | Enable **AIE event trace** — requires `--event-trace` at graph compile. |
| `aie_status` | `false` | Hardware hang: print a runtime error message and write `aie_status_<device>_<timestamp>.json` with the tile information. No event-trace compile. See `methodologies.md` (Hang / deadlock) for `xrt-smi` and XSDB alternatives on an already-hung run. |
| `profiling_directory` | *(empty)* | Relative folder name for profile/trace output; absolute paths are ignored. |

Do **not** enable `aie_trace` without verifying `AIE_TRACE_METADATA` / compile summary
shows event trace (see `tile_discovery.md`).

**Run targets:** **`sw_emu` (`-t sw_emu`) is no longer supported** — new designs cannot
be built targeting software emulation. AIE profile/trace ini guidance assumes
**hardware**. Event trace is hardware only; `hw_emu` covers counters only.

---

## `[AIE_profile_settings]`

### Sampling

| Key | Default | Role |
|-----|---------|------|
| `interval_us` | `1000` | Counter sample period (microseconds). Lower → finer resolution, more overhead. |
| `start_type` | `time` | When profiling starts (`time`, `iteration`, … per UG1076). |
| `start_iteration` | `1` | Graph iteration to start when `start_type=iteration`. |
| `config_one_partition` | `false` | Limit to one partition when applicable. |

### Graph-based metrics (preferred when user knows graph names)

| Key | Syntax | Module |
|-----|--------|--------|
| `graph_based_aie_metrics` | `<graph\|all>:<kernel\|all>:<metric>` | AI Engine **core** tiles |
| `graph_based_aie_memory_metrics` | `<graph\|all>:<kernel\|all>:<metric>` | AIE **memory** module |
| `graph_based_memory_tile_metrics` | `<graph\|all>:<buffer\|all>:<metric>[:ch0][:ch1]` | **Memory tile** (AIE-ML+ only; no effect on AIE1 such as VCK190) |
| `graph_based_interface_tile_metrics` | `<graph\|all>:<port\|all>:<metric>[:ch0][:ch1]` | **Interface / shim** tile |

**Core tile sets** (`graph_based_aie_metrics`): `heat_map`, `stalls`, `execution`,
`floating_point`, `write_throughputs`, `read_throughputs`, `stream_put_get`, `off`.

**Memory module sets** (`graph_based_aie_memory_metrics`, `tile_based_aie_memory_metrics`):
`conflicts`, `dma_locks`, `dma_stalls_s2mm`, `dma_stalls_mm2s`, `s2mm_throughputs`,
`mm2s_throughputs`, `off`.

**Interface metrics:** `s2mm_throughputs`, `mm2s_throughputs`, `packets`,
`input_throughputs`, `output_throughputs`, `input_stalls`, `output_stalls`,
… (profile sets have no `*_ports*` names; those are trace-only).

### Tile-based metrics (coordinates from compile map)

| Key | Syntax |
|-----|--------|
| `tile_based_aie_metrics` | `<{c,r}\|all>:<metric>` or `{c1,r1}:{c2,r2}:<metric>` |
| `tile_based_aie_memory_metrics` | Same pattern |
| `tile_based_memory_tile_metrics` | Same + optional channels |
| `tile_based_interface_tile_metrics` | `<col\|all>:<metric>[:channel]` or range forms |

**Default metric sets.** Don't leave these selectors unset; the docs don't define what an unset
selector does. For UG1076's default metric sets, set them explicitly:

```ini
tile_based_aie_metrics=all:heat_map
tile_based_aie_memory_metrics=all:conflicts
tile_based_interface_tile_metrics=all:s2mm_throughputs:0
```

### Latency (kernel / graph path latency)

| Key | Syntax |
|-----|--------|
| `interface_tile_latency` | `<graph1>:<port1>:<graph2>:<port2>:<tranx_num>` |

Multiple specs separated by **`;`**. `tranx_num` selects which transaction is measured — the
latency of the nth transaction from input to output (UG1076); it defaults to 0 when omitted. The
result is one cycle count per port pair, not a sampled statistic.
Configures **interface tiles** on both ends of a graph port pair.

**Example**

```ini
interface_tile_latency=tx_graph:datain:rx_graph:dataout:100
```

---

## `[AIE_trace_settings]`

### Graph-based trace

| Key | Syntax |
|-----|--------|
| `graph_based_aie_tile_metrics` | `<graph\|all>:<kernel\|all>:<trace_metric>` |
| `graph_based_memory_tile_metrics` | `<graph\|all>:<buffer\|all>:<trace_metric>[:ch0][:ch1]` |
| `graph_based_interface_tile_metrics` | `<graph\|all>:<port\|all>:<trace_metric>[:ch0][:ch1]` |

### Tile-based trace (bounding-box friendly)

| Key | Syntax |
|-----|--------|
| `tile_based_aie_tile_metrics` | `all:<metric>` or `{c,r}:<metric>` or `{c1,r1}:{c2,r2}:<metric>` |
| `tile_based_memory_tile_metrics` | Same patterns |
| `tile_based_interface_tile_metrics` | Column / range forms per UG1076 |

**Trace metrics (common):** `functions`, `partial_stalls`, `all_stalls`, `all_dma`,
`all_stalls_dma`, `s2mm_channels`, `mm2s_channels`, `all_stalls_s2mm`,
`all_stalls_mm2s`, `off`. (Memory-tile DMA channel stalls, `s2mm_channels_stalls` and
`mm2s_channels_stalls`, go in `graph_based_memory_tile_metrics`, not on AIE tiles.)

**Platform rule: memory-tile trace is AIE-ML and later only.** `graph_based_memory_tile_metrics`,
`tile_based_memory_tile_metrics`, and the memory-tile DMA metrics (`s2mm_channels_stalls`,
`mm2s_channels_stalls`) have **no effect on AIE1 platforms such as VCK190**. Don't set them
there. Use AIE-tile or interface-tile trace instead, and check the target device before setting
any memory-tile key.

List each key **once per section** (`[AIE_profile_settings]` or `[AIE_trace_settings]`).
Multiple specifications go on that one line, separated by **`;`**. A second line with the
same key in the same section is invalid and fails at runtime. The same key may appear in
both sections, for example `start_type` in `[AIE_profile_settings]` and in
`[AIE_trace_settings]`.

**Bounding-box example**

```ini
tile_based_aie_tile_metrics={4,1}:{6,2}:all_stalls;{4,1}:functions
```

### Trace control / offload

| Key | Default | Role |
|-----|---------|------|
| `buffer_size` | `8M` | Device buffer for trace packets. |
| `periodic_offload` | `true` | Offload trace during run (required for long captures). |
| `buffer_offload_interval_us` | `100` | Offload cadence. |
| `reuse_buffer` | `false` | Circular buffer. Needs `periodic_offload=true`; PLIO builds only. |
| `file_dump_interval_s` | `5` | Host file dump interval. |
| `start_type` | `time` | Delay trace start (`time`, `iteration`, …). |
| `start_time` | `0` | Cycles or time per `start_type`. |
| `start_iteration` | `1` | Iteration-based start. |
| `start_layer` | max uint | Layer filter when applicable. |
| `end_type` | `disable_event` | Trace end condition. |
| `counter_scheme` | `es2` | Counter scheme for timer samples. |
| `poll_timers_interval_us` | `50` | Timer poll interval. |
| `max_timer_samples` | `2000000` | Cap timer samples. |
| `trace_start_broadcast` | `true` | Broadcast core trace start. |
| `enable_system_timeline` | `true` | Needs `aie_trace=true`. Polls AIE timestamps during the run (small overhead; tune `poll_timers_interval_us`, `max_timer_samples`) and emits alignment data for the post-processed unified timeline in Vitis Analyzer. The unified timeline needs AIE event trace built in, and host and PL trace captured in the same hardware run. |
| `config_one_partition` | `false` | Single-partition trace config. |

### `enable_system_timeline` (runtime alignment)

**`enable_system_timeline`** is an `[AIE_trace_settings]` key (default `true`). The unified
timeline needs the trace build for each domain in the same hardware run:

| Domain on unified view | Normal prerequisite (compile + runtime) |
|------------------------|----------------------------------------|
| AIE events | AIE graph built with `--event-trace`; `[Debug] aie_trace=true` |
| Host API | Host trace ini (`native_xrt_trace`, `opencl_trace`, …) |
| PL kernels | PL monitors/trace in xclbin; `[Debug] device_trace` not `off` |

When **`enable_system_timeline=true`**, XRT starts **polling
AIE timers** during the run and writes timestamp samples (e.g. **`aie_event_timestamps.bin`**
) used in **post-processing** to align AIE trace with host and PL in Vitis Analyzer.
Overhead is **small** but non-zero — controlled by **`poll_timers_interval_us`** and
**`max_timer_samples`**. Set **`enable_system_timeline=false`** if you only need AIE-only
trace with no cross-domain alignment.

```ini
[AIE_trace_settings]
enable_system_timeline=true
poll_timers_interval_us=50
max_timer_samples=2000000
```

---

## Syntax reminders

- Each key appears **once per section**. **`;`** separates multiple metric
  specifications on that key. Repeating the key within the same section is invalid and
  fails at runtime. A key may appear in both `[AIE_profile_settings]` and
  `[AIE_trace_settings]`.
- **`:`** separates graph / kernel / metric fields.
- **`{col,row}`** — single tile; **`{c1,r1}:{c2,r2}`** — inclusive range (bounding box).
- Graph/kernel names must match compile metadata or XRT warns and skips.

### Last match wins (overlapping tile specs)

When multiple metric specifications on the **same ini key** match the **same tile**,
**only the last matching spec takes effect** for that tile. Earlier specs are
overwritten — they do **not** combine or accumulate.

**Profile example — all tiles get only the last metric:**

```ini
graph_based_interface_tile_metrics=mygraph:all:input_stalls:0;mygraph:all:output_stalls:0
```

Both specs match all interface tiles in `mygraph`. Result: every tile is configured for
**`output_stalls`**. Profile input and output stalls in separate runs; no profile set
combines them.

**Profile example — non-overlapping tiles keep distinct metrics:**

```ini
tile_based_interface_tile_metrics=0:input_stalls:0;2:input_stalls:0;1:output_stalls:0
```

Interface tiles in **columns 0 and 2** → **`input_stalls`**; column 1 → **`output_stalls`**.

**Trace example - one combined metric instead of two specs:** for event trace, the
interface-tile trace set `input_output_ports_stalls` covers input and output port stalls in a
single spec (UG1076 2026.1 *Event Trace Build Flow*, Interface Tiles table), so two overlapping
specs aren't needed:

```ini
[AIE_trace_settings]
graph_based_interface_tile_metrics=mygraph:all:input_output_ports_stalls
```

This rule applies to **all** graph-based and tile-based `*_metrics` keys in
`[AIE_profile_settings]` and `[AIE_trace_settings]` whenever a single tile is matched by
more than one `;`-separated specification. Prefer **separate runs** over
semicolon-chained specs that target the same tiles.

## Compile vs runtime

| Capability | Recompile needed? |
|------------|-------------------|
| Which tiles are stuck on a hardware hang (`aie_status`, `xrt-smi`, XSDB) | **No** |
| Change profile metric / tile | **No** |
| Change trace metric / tile (if `event-trace=runtime` build) | **No** |
| Enable trace on graph never built with `--event-trace` | **Yes** → `vitis-aie-profile` |
