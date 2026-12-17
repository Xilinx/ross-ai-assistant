<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# v++ `--profile` options for PL

Contents:

- Build targets
- Option summary
- Config file format (`[profile]` section)
- `profile.data` vs `profile.exec`
- Syntax and examples
- `--profile.data`
- `--profile.exec`
- `--profile.stall`
- `--profile.trace_memory`
- `--profile.aie` (discouraged)
- `--profile.memory` (isolated tests only)
- Deadlock-related options
- Area and timing guidance

## Build targets

**`sw_emu` is not supported.** Target `hw` for production profiling; `hw_emu` only for an existing emulation flow.

Authoritative product reference: AMD **UG1702** (*Vitis Reference Guide*), section
**--profile Options**, and **UG1700** (*Data Center Acceleration using Vitis*), *Enabling
Profile and Debug when Linking*. Full guide links: `references/user_guides.md`.

`v++` profile switches instrument the linked design with monitor IP that XRT later drives
via `debug_ip_layout`.

## Option summary

| Option | Phase | Adds (typical) | Answers |
|--------|-------|----------------|---------|
| `--profile.data` | **Link** | `AXI_MM_MONITOR`, `AXI_STREAM_MONITOR` on kernel ports; **data trace (`:all`) also includes execution trace (AM)** | Bytes / beats on memory and stream interfaces; CU exec when trace enabled |
| `--profile.exec` | **Link** | `ACCEL_MONITOR` on CUs | CU execution time, occupancy, kernel overlap — use **only** when execution trace is needed **without** `--profile.data … :all` |
| `--profile.stall` | **Compile + link** | Stall ports on AM | Pipe / dataflow / memory stall events in trace. Compile side: classic `-k` flow, or HLS `syn.rtl.kernel_profile=1` |
| `--profile.trace_memory` | **Link** (`-t hw` only) | Trace buffer backing resource | **Platform-specific** memory name — link fails if not on platform; see § `--profile.trace_memory` |
| `--profile.aie` | **Link** | Monitors on **AIE PLIO** connections in PL | **Discourage** — see § `--profile.aie`; prefer AIE profiling / event trace |
| `--profile.memory` | **Link** | Counters on memory-subsystem ports (not on Versal base or HBM) | **Rare** — isolated tests only; see § `--profile.memory` |

**Important:** Using `--profile` in `v++` requires corresponding runtime options in `xrt.ini`
(`device_trace`, `device_counters`, etc.) — see `references/parameter_outline.md`.

## Config file format (`[profile]` section)

Profile options may be specified on the **`v++` command line** or in a **config file**
(`.cfg`) passed with `--config` (e.g. `link.cfg`, `binary_container-link.cfg`).

**Each command-line option follows the same pattern:**

| Command line | Config file |
|--------------|-------------|
| `--profile.<option> <value>` | `[profile]` → `<option>=<value>` |

Drop the **`profile.`** prefix; put the remainder under a **`[profile]`** section header.

Example link and compile configs: SKILL.md Workflow §3 and `references/vpp_workflow.md`.

Multiple `[profile]` keys can appear in one file; values merge per UG1702. Use the same
`<option>=<value>` syntax whether the option applies at **compile** or **link** — the build
phase is determined by which `v++ -c` / `v++ -l` invocation consumes the config. `v++ -c --mode hls`
rejects any `[profile]` key; use `[hls] syn.rtl.kernel_profile=1` for the HLS flow.

## `profile.data` vs `profile.exec`

**Rule:** Adding **data trace** to PL kernels (`--profile.data … :all`, or omit `:counters`)
**automatically includes execution trace**. The **`v++` command line does not need both
`--profile.exec` and `--profile.data … :all`**.

| User need | Recommend |
|-----------|-----------|
| Data trace + CU execution timeline | `--profile.data … :all` **only** — omit `--profile.exec` |
| Data counters only (`:counters`) | `--profile.data … :counters` (includes AM counters on those CUs); add `--profile.exec` only for CUs with no profiled port |
| **Execution trace only** (no data port monitors) | `--profile.exec … :all` **without** `--profile.data` trace |

## Syntax and examples

```
--profile.data   <kernel>:<cu>:<interface>[:counters|all]
--profile.exec   <kernel>:<cu>[:counters|all]
--profile.stall  <kernel>:<cu>[:counters|all]
```

- **`<kernel>|all`**, **`<cu>|all`**, **`<interface>|all`** — scope of instrumentation.
- **`<cu>` is the compute unit's instance name** in the linked design: the names given in
  `connectivity.nk` (e.g. `nk=k1:2:cu1,cu2`), or by default `<kernel>_1`, `<kernel>_2`, …
  (UG1700). When the user names a CU ("cu2 of kernel k1"), use that name as written —
  `--profile.stall k1:cu2`, exactly UG1702's own example — and at most add a note that CUs left
  at default names would be `k1_1`, `k1_2`. Do not replace a given name with a guessed default.
- **`:counters`** — monitor IP with **counter** access only (smaller area).
- **`:all`** (default when omitted) — counters **and** **trace** (`m_properties & 0x1`
  in `debug_ip_layout`).

### Examples

```bash
# All kernels, all CUs, all interfaces, trace + counters (includes execution trace)
--profile.data all:all:all

# Counters only (area-friendly; fallback when the link fails for lack of resources)
--profile.data all:all:all:counters

# Single kernel memory port (CU left at its default name my_vadd_1)
--profile.data my_vadd:my_vadd_1:m_axi_gmem0:all

# Stalls for one named CU only (UG1702 example; also needs the compile-side stall setting)
--profile.stall k1:cu2

# CU execution monitors only — no data trace
--profile.exec all:all

# Stall monitors on link (compile side: see --profile.stall)
--profile.stall all:all
```

## `--profile.data`

Enables **AIM** on memory interfaces and **ASM** on stream interfaces.

- Use **`all:all:all`** (trace, the default) for **data volume** and **pipelining** questions.
  Trace is what `device_trace` timelines need.
- Use **`:counters`** only as the fallback when the link fails for lack of resources. It is
  smaller and gives `summary.csv` totals without trace.

## `--profile.exec`

Enables **ACCEL_MONITOR (AM)** on compute units — kernel start/stop, execution count,
occupancy. Essential for **pipelining** and **which CU is running** when **data trace
is not** being added.

Minimum port data collection is included even with `:counters`.

## `--profile.stall`

Adds **stall monitoring** to the xclbin. **Set it on both the compile side and the link.**

### Compile side

- **Classic kernel flow** (`v++ -c -k`): `--profile.stall all:all` on the compile command.
- **HLS component flow** (`v++ -c --mode hls`): `[hls] syn.rtl.kernel_profile=1` in
  `hls_config.cfg`. This flow rejects `--profile.stall` and any `[profile]` key (UG1702
  *HW Link System Configuration*).

```ini
[hls]
syn.rtl.kernel_profile=1
```

Without kernel-side stall ports, `--profile.stall` at link alone is insufficient.

### Runtime pairing

When AM stall property is set (`m_properties & 0x4`), enable in `xrt.ini`:

```ini
stall_trace=all
```

(Requires `device_trace` not `off` — see `references/parameter_outline.md`.) The AM stall
bit is set only for `-t hw`; it is never set in `hw_emu`.

## `--profile.trace_memory`

**Hardware target (`-t hw`) only.** Do not use for `hw_emu`.

Specifies the **platform-specific** memory resource for the **trace buffer** (pairs with
`trace_buffer_size` in `xrt.ini`).

### Platform-specific name (required)

The argument must name a memory resource **that exists on the target platform**. Link
**will not compile** if the string does not match a platform memory bank. Names vary by
platform — examples include `DDR`, `LPDDR1`, `HBM[0]`, `PLRAM[0]`, not a single universal
string.

**This skill does not enumerate platform memory names.** Selecting the correct value
requires **platform details outside this skill** — e.g. the platform `.xpfm`,
`platforminfo`, or Vitis platform documentation. Ask the user for their platform memory
list or point them to those tools; **do not assume `DDR` or `DDR[0]` works**.

**Example syntax only** (valid only if `DDR[0]` exists on the platform):

```bash
--profile.trace_memory DDR[0]
```

UG1702 also documents other forms when supported on the platform, such as `FIFO:<size>`,
per-bank indices, and optional `:SLR` assignment — still subject to the same **name must
exist on platform** rule.

### Other notes

- **FIFO** — `FIFO:<size>` with size **1K, 2K, 4K, 8K, 16K, 32K, 64K or 128K** (UG1702: 64K is
  the maximum recommended). It is an on-chip trace buffer, not a platform memory name. Other
  sizes are rejected by `v++` (for example `FIFO:48K`).
- **Multi-SLR** — per-SLR memory assignment can ease timing when the platform supports
  it; coordinate with `--connectivity.slr`.
- **Trace loss:** FIFO offload: relink with a larger `FIFO:<size>` or a memory bank.
  Memory-bank offload: increase runtime `trace_buffer_size` and enable `continuous_trace`.
  Either: `device_trace=coarse` or turn off `stall_trace`. XRT warns when the FIFO fills or
  the trace buffer is too small.

## `--profile.aie` (discouraged)

Adds profiling monitors to the **PLIO connections of the AI Engine in PL** for
profiling and trace (link phase).

```bash
--profile.aie all
--profile.aie <ADF_graph_argument|pin_name>
```

Config file:

```ini
[profile]
aie=all
aie=DataIn1
```

**Default guidance: do not recommend `--profile.aie`.** It adds **complexity to the PL**
routing and monitor fabric but does **not** provide data beyond what **AIE profiling**
(`aie_profile`, **`vitis-aie-profile`**) and **AIE event trace** (compile-time
`event-trace=runtime`, runtime **`vitis-aie-profile`**) already capture on **shim /
interface** connections. Reserve for **extremely niche** cases only — e.g. a legacy flow
that cannot use AIE-side instrumentation and explicitly requires PLIO-side monitors.

When the user asks about AIE bandwidth, stalls, or timelines, hand off to
**`vitis-aie-profile`** instead of `--profile.aie`.

## `--profile.memory` (isolated tests only)

Adds counters on the **memory-subsystem ports** of the memory banks that kernels use
(`sdx_memory_subsystem`). Versal base platforms have none, and HBM is not supported: on those
the option only warns.

```bash
--profile.memory all
--profile.memory <sptag>
```

Config file:

```ini
[profile]
memory=all
memory=DDR[0]
```

Counters report **aggregate, coarse-grained** traffic on a DDR connection — **total**
read/write volume — but **do not distinguish which kernel, AIE shim, or host agent**
produced the transfers.

**Use only in isolated test cases** where the user **knows all sources** of memory
traffic on that DDR (e.g. a single kernel and a single bank with no competing masters).
Not suitable for typical multi-kernel / Versal AIE+PL designs where DDR is shared.

For per-kernel or per-port byte counts, prefer **`--profile.data`** on kernel interfaces.
For NoC and DDRMC views on Versal, see UG1701 *Enabling NoC-DDRMC Profiling*.

## Deadlock-related options

| Mechanism | Build hook | Runtime hook | Notes |
|-----------|------------|--------------|-------|
| **Stall + trace** | `--profile.stall` (compile + link) + `--profile.data … :all` (includes exec); `--profile.exec` only for CUs with no stall or data monitor | `device_trace`, `stall_trace` | Primary hardware hang diagnosis path |
| **hw_emu deadlock** | On by default (UG1702). To report the stuck port, rebuild: classic `v++ -c -t hw_emu -k` → `--advanced.param compiler.deadlockDetection=true`; HLS component flow → `syn.rtl.deadlock_diagnosis=1` | None: `stall_trace` and `pl_deadlock_detection` are hw only and do nothing in `hw_emu` | `compiler.deadlockDetection` is documented in UG1702; both options require a rebuild, then the simulation output prints `DEADLOCK DETECTED` naming the stuck stream/port |
| **ACCEL_DEADLOCK_DETECTOR IP** | Platform / link overlay (when supported) | `pl_deadlock_detection=true` | Appears as `ACCEL_DEADLOCK_DETECTOR` in `debug_ip_layout`; verify after link |

There is no single `v++` flag literally named `ACCEL_DEADLOCK_DETECTOR`. After link,
**always verify** with `xclbinutil` whether ADD IP is present before recommending
`pl_deadlock_detection`.

Question → build: SKILL.md Workflow §3.

## Area and timing guidance

- `:all` adds trace fabric, so it costs more area and link time than `:counters`.
- Start with **narrow scope** (`kernel:cu:port`) on congested designs.
- Start with trace (`all:all:all`), per SKILL.md §3. If the link fails for lack of resources,
  relink with `:counters` on the ports that matter least.
- If link fails timing after full `all:all:all` profiling, try per-SLR `trace_memory`,
  `FIFO` trace memory, or counters-only on non-critical ports.
