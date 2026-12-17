<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Profiling artifacts (CSV-focused)

Outputs are typically written under the process **current working directory**, or
under the **relative folder** named by `Debug.profiling_directory` when set. Exact
filenames come from XDP writers; common host-side CSVs:

| Approximate file | Typical source | VP / purpose (when registered) |
|------------------|----------------|----------------------------------|
| `native_trace.csv` | Native XRT host trace plugin | `VP_TRACE` |
| `opencl_trace.csv` | OpenCL host trace plugin | `VP_TRACE` |
| `hal_host_trace.csv` | HAL host trace writer | `VP_TRACE` |
| `lop_trace.csv` | **`lop_trace=true`** — low-overhead **OpenCL** host trace only (UG1700) | `VP_TRACE` — minimal OpenCL events; not written for native XRT (`xrt::`) apps (use **`native_trace.csv`**). Do **not** combine with **`opencl_trace`**. See `parameter_outline.md` § `lop_trace` for what it omits. |
| `summary.csv` | Database summary writer | summary |
| `device_trace_<id>.csv` | Device offload / PL device trace | device timeline |
| `user_events.csv` | User events plugin | Custom **User** markers and ranges — **same host timebase** as `native_trace.csv` / `opencl_trace.csv`; overlay in Vitis Analyzer for application-phase context |

Other plugins (power, NOC, AIE, VART, etc.) emit additional CSVs; include them only when
those `Debug.*` flags are enabled.

## Trace offload vs user data (read this before H2D analysis)

If PL device trace, AIE event trace, or continuous trace offload was enabled, **host**
CSVs include buffer and API activity caused by moving trace data, not only the user’s
kernels and buffers. Qualify H2D results or use a baseline run without those features.
See SKILL.md §5 and `parameter_outline.md` § Host trace contamination.

## Timestamps and build prerequisite

Host and PL device trace timestamps are aligned; AIE event trace is not (see SKILL.md
§6 for the unified-timeline requirements).

If **`device_trace`** / **`aie_trace`** are on but expected PL or AIE columns/streams never
show up, the gap is often **compile-time** (xclbin not built with that trace). Recommend
a rebuild conceptually and hand off to **`vitis-pl-profile`** (PL) or
**`vitis-aie-profile`** (AIE) for the build flags; do not specify them here.

## How to use this map when answering questions

1. **Confirm which flags were on** for the run (from xrt.ini or user notes).
2. **Open the corresponding CSV(s)** — host questions usually start with
   `native_trace.csv` (native XRT), `opencl_trace.csv` (OpenCL), or **`lop_trace.csv`**
   (OpenCL low-overhead only — **not** native XRT); overlap / kernel questions add
   `device_trace_*.csv` or summary/counter outputs.

For what to compare in the CSVs per question theme, use the table in SKILL.md
Workflow §4.

## Tooling note

Vitis Analyzer and other AMD tools can ingest VP trace / summary data. Prefer official
tooling when the user already has a workflow; raw CSV analysis is a fallback.
