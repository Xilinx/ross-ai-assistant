<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Host profiling–related `xrt.ini` keys (`[Debug]`)

Contents:

- [Host trace selection](#host-trace-selection-pick-what-matches-the-app)
- [`lop_trace` (low-overhead OpenCL)](#lop_trace-low-overhead-opencl)
- [Device visibility](#device-visibility-needed-for-overlap--pipelining--device-busy)
- [Compile-time vs `xrt.ini` (PL / AIE)](#compile-time-vs-xrtini-pl--aie)
- [Supporting keys](#supporting-keys)
- [JSON / alternate config](#json--alternate-config)
- [Host code instrumentation (User events and ranges)](#host-code-instrumentation-user-events-and-ranges)
- [Host trace contamination](#host-trace-contamination-pl--aie-trace--continuous-offload)

Values are read via `xrt_core::config` (see `config_reader.h`). Booleans accept **only**
`true`, `false`, `1`, and `0`; other spellings (e.g. `TRUE`, `yes`) are silently ignored
and the key keeps its default.

## Host trace selection (pick what matches the app)

| Key | Default | Role |
|-----|---------|------|
| `host_trace` | `false` | **Single-layer** host trace: first stack that asks wins
  (OpenCL vs native XRT vs HAL). Use when you want “whatever API I use” behavior. |
| `opencl_trace` | `false` | **OpenCL** host API trace → `opencl_trace.csv`. OpenCL
  loader also ties into counters when this path loads. |
| `native_xrt_trace` | `false` | **Native XRT** host API trace → `native_trace.csv`. |
| `xrt_trace` | `false` | **HAL**-level host trace (driver/shim path) →
  `hal_host_trace.csv` in HAL plugin. |
| `lop_trace` | `false` | **Low-overhead OpenCL** host trace → `lop_trace.csv`. See
  **`lop_trace` (low-overhead OpenCL)** below — **not** for native XRT apps. |

**Guidance:** If the API layer is known, prefer **`opencl_trace`** or
**`native_xrt_trace`** (or **`xrt_trace`** for HAL-focused work) instead of relying only
on **`host_trace`**, so behavior is explicit. **Do not** recommend **`lop_trace`** for
**native XRT** hosts (`xrt::` APIs) — use **`native_xrt_trace`** instead.

## `lop_trace` (low-overhead OpenCL)

**Product reference:** UG1700 (*Enabling Low Overhead Profiling*).

`lop_trace=true` enables **reduced-overhead host profiling aimed at OpenCL
applications**. It captures **minimal OpenCL event** information and writes
**`lop_trace.csv`**, viewable in Vitis Analyzer via **`xrt.run_summary`**. Supported on
**hardware** and **hardware emulation**.

```ini
[Debug]
lop_trace=true
```

### API family — when it applies

| Host API family | Use `lop_trace`? | Use instead |
|-----------------|------------------|-------------|
| **OpenCL** (`cl*`, XCL/OpenCL runtime) | **Optional** — when full `opencl_trace` overhead is too high and **reduced** OpenCL timeline is enough | `opencl_trace=true` for full detail; `lop_trace=true` for lighter OpenCL capture |
| **Native XRT** (`xrt::`, `xrtRun*`, BO APIs) | **No** — wrong layer. Native XRT hosts (e.g. embedded Versal apps using `xrt::device`, `xrt::kernel`, `xrt::graph`) never load the LOP plugin, so **no `lop_trace.csv` is written** and no `xrt::bo::sync`, kernel launch, or graph API is traced | **`native_xrt_trace=true`** |
| **HAL / driver** | **No** | **`xrt_trace=true`** |

### What `lop_trace` intentionally omits (vs full OpenCL trace)

To keep overhead low, the following are **not** available in the low-overhead trace
(UG1700):

- **Device events** — compute-unit execution, kernel memory transfers on device timeline
- **Memory transfer detail** — destination address, size, full read/write metadata
- **Kernel enqueue detail** — kernel name, NDRange sizes, rich enqueue parameters
- **Dependencies** — ordering between buffer transfers and kernel enqueues

So `lop_trace` is **host-side OpenCL only**, with **less** signal than
**`opencl_trace`** — not a lighter substitute for **`native_xrt_trace`**.

### Conflicts and combinations

- **Do not** combine **`lop_trace=true`** with **`opencl_trace=true`** or other **full
  OpenCL profiling** options — use one OpenCL host trace mode.
- **Do not** combine with **`native_xrt_trace`** expecting merged timelines — pick the
  flag that matches the **actual API family**.
- For **H2D/D2H timing**, **kernel overlap**, or **pipelining** on native XRT hosts,
  **`native_xrt_trace`** (+ optional **`device_trace`**) is the correct path; **`lop_trace`**
  will not answer those questions on a native app.

### When to suggest `lop_trace`

Suggest **`lop_trace=true`** only when **all** of the following hold:

1. Host code uses the **OpenCL API** (not native XRT).
2. User wants **some** host timeline with **lower overhead** than **`opencl_trace`**.
3. User accepts **omitted** device events, memory details, enqueue metadata, and
   transfer↔kernel dependencies (see list above).

Otherwise recommend **`native_xrt_trace`**, **`opencl_trace`**, or **`xrt_trace`** per
API family.

## Device visibility (needed for overlap / pipelining / “device busy”)

| Key | Default | Role |
|-----|---------|------|
| `device_trace` | `off` | Device timeline / offload trace. Use a non-`off` value
  supported by your build (commonly `fine` or `coarse`; see `vitis-pl-profile`) when you need kernel /
  compute overlap. |
| `device_counters` | `false` | Summary / counter style device profiling (pairs with
  device offload path). |

## Compile-time vs `xrt.ini` (PL / AIE)

Setting **`device_trace`**, **`device_counters`**, **`aie_trace`**, or AIE trace settings
in `xrt.ini` **does not create** PL profiling monitors, PL trace fabric, or AIE event
trace in hardware by itself. If the **design was not compiled** with the corresponding
instrumentation for your flow, those signals **will not be available at runtime**—empty
or uninformative device/AIE artifacts are expected.

**This skill may** recommend that the user **recompile / rebuild** to obtain PL profiling,
PL trace, or AIE event trace when their questions require it. **This skill must not**
specify **`v++` options**, **HLS / implementation directives**, or other PL/AIE build
commands; hand that work off to **`vitis-pl-profile`** (PL monitors, trace fabric) or
**`vitis-aie-profile`** (AIE event trace). Host application compiler and linker settings
(such as `-lxrt_coreutil`, below) are fine to give.

## Supporting keys

| Key | Default | Role |
|-----|---------|------|
| `profiling_directory` | *(empty)* | **Relative** folder name for profiling outputs (e.g. `host_profile`), created under the process working directory. Use a relative name, not an absolute path. |
| `profile_api` | `false` | **Rarely suggest.** Lets the host app read PL profiling monitor counters live at runtime — only for apps that must branch on live PL data. Offline counter analysis already comes from **`device_trace`** and standard flags. |
| `continuous_trace` | `false` | Enables continuous **PL trace** buffer offload and periodic **OpenCL host-trace CSV writing**, including host-only captures. Host CSV writing alone does not introduce PL trace-buffer reads. |
| `trace_file_dump_interval_s` | `5` | Dump interval when continuous trace is on. |
| `trace_buffer_offload_interval_ms` | `10` | Offload cadence for trace buffers. |
| `trace_buffer_size` | `1M` | Trace buffer size string. |

## JSON / alternate config

| Key | Default | Role |
|-----|---------|------|
| `profile_settings` | *(empty)* | Path to XDP JSON settings when used instead of or
  alongside ini (advanced). |

## Host code instrumentation (User events and ranges)

When augmenting application code to mark phases or measure host-side intervals, use
**XDP User events and ranges** — not **`std::chrono::steady_clock::now()`** or other
standalone timers. They share the **`xrt_core::time_ns()`** clock with host trace events,
so markers are written to **`user_events.csv`** and rendered on the same Vitis Analyzer
timeline as other host events; `chrono` readings are off the XDP timebase.

| API | Header | Use |
|-----|--------|-----|
| `xrt::profile::user_range` | `xrt/experimental/xrt_profile.h` | Labeled **duration** on the timeline (`start()` / `end()`, or RAII with label at construction) |
| `xrt::profile::user_event` | same | **Instant marker** at current time (`mark(label)`) |
| `xrtURStart` / `xrtUREnd` | same | Range by numeric id. **C linkage**, but the header declares a C++ default argument, so call it from C++ (a C compiler such as `gcc` fails) |
| `xrtUEMark` | same | Instant marker (same C-linkage / C++-caller note) |

**Build:** link the host application with **`-lxrt_coreutil`**. OpenCL host builds do not
pull it in by default and fail to link without it.

**Prerequisite:** Enable a **host trace** flag (`native_xrt_trace`, `opencl_trace`, or
`host_trace` as appropriate) so XDP captures the run; user markers are emitted whenever
the user-events plugin is active.

**Example (native XRT)**

```cpp
#include "xrt/experimental/xrt_profile.h"

void run_phase() {
  xrt::profile::user_range prep("Prepare buffers", "Host setup before H2D");
  // ... buffer allocation / mapping ...
  prep.end();

  xrt::profile::user_event evt;
  evt.mark("Start compute loop");

  xrt::profile::user_range compute("Compute iteration", nullptr);
  // ... enqueue kernels ...
}
```

Prefer **`user_range`** for “how long did this phase take?” and **`user_event::mark()`**
for single points in time.

## Host trace contamination (PL / AIE trace / continuous offload)

When **host** profiling is on **together with** any of the following, **data movement
for profiling itself** is often visible in the same host API / buffer records the user
cares about. That traffic **does not originate from the user’s application** — it is
the runtime moving **trace buffers** to the host. Disclose this whenever these flags are
on, and suggest a **comparison run** without them when the question is strictly about
user buffers (or correlate offload cadence from the ini intervals with spikes in the
host trace).

| Source | Typical `xrt.ini` knobs | Effect on host profiling |
|--------|-------------------------|---------------------------|
| **PL (device) trace** | `[Debug]` **`device_trace`** not `off` | Device-side trace is **offloaded**; host-side APIs and BO traffic used to read or map that data appear in host traces. |
| **AIE event trace** | `[Debug]` **`aie_trace=true`** | AIE trace packets are moved to the host like other device→host data; host profiling can show **bursts** tied to trace collection. |
| **Continuous offload of PL trace** | `[Debug]` **`continuous_trace=true`**, **`trace_file_dump_interval_s`**, **`trace_buffer_offload_interval_ms`**, … | **Periodic** reads of PL trace buffers — often **many** transfers **not** driven by user buffer calls. Applies only to PL trace offload. |
| **AIE trace periodic offload** | `[AIE_trace_settings]` **`periodic_offload`**, **`buffer_offload_interval_us`**, **`buffer_size`**, … | Repeating offload of AIE trace buffers → **high volume** of host-visible transfers **uncorrelated** with user H2D patterns. |
