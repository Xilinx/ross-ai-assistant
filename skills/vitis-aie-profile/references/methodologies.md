<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Methodologies for AIE performance questions

## Contents

- Default order
- "What is the latency of my AIE kernel?"
- "Where and when are my data transfers stalling?"
- "Inefficiencies in how tiles transfer data between themselves?"
- "Hang / deadlock: which tile is stuck?"
- Combined profile + trace (single run)
- Iteration checklist

## Default order

Discover tiles → profile counters → event trace (if the build supports it) → Analyzer.

A hardware hang is not this path. Finding which tiles are stuck does not need event
trace; see **Hang / deadlock** below.

---

## "What is the latency of my AIE kernel?"

### Phase 1 — Profiling counters (no recompile)

Measure **end-to-end or path latency** between graph ports using interface counters:

```ini
[Debug]
aie_profile=true

[AIE_profile_settings]
interval_us=1000
interface_tile_latency=src_graph:input_port:dst_graph:output_port:100
```

- Pick **graph:port** names from compile summary / graph source. The first pair is the
  start (the input port), the second is the end (the output port).
- `tranx_num` (last field) selects **which transaction** is measured: the latency of that nth
  transaction from input to output (UG1076). XRT reports **one cycle count** for the port pair
  (it also prints "Total latency between <g1>:<p1> and <g2>:<p2> is N clock cycles"). It is not a
  sample count, and the result is not a min/avg/max statistic.
- Add core `execution` on kernels along the path to see compute vs wait:

```ini
graph_based_aie_metrics=src_graph:all:execution;dst_graph:all:execution
```

**Read results:** Vitis Analyzer profile view → **Interface Latency** (or latency
table in `aie_profile_*.csv` / consolidated summary): one latency value in clock cycles for the
configured port pair. To see how latency changes across transactions, rerun with a different
`tranx_num` or use event trace (Phase 2).

### Phase 2 — Event trace (if Phase 1 insufficient)

Needed when latency **varies over time** or you must tie delay to **specific stalls**.

**Prerequisite:** `event_trace` in `AIE_TRACE_METADATA` → else **`vitis-aie-profile`**.

```ini
[Debug]
aie_trace=true

[AIE_trace_settings]
graph_based_aie_tile_metrics=src_graph:all:functions
graph_based_interface_tile_metrics=src_graph:input_port:input_ports
buffer_size=8M
periodic_offload=true
```

Timeline: measure gap between **port activity** on source shim and **kernel start** on
destination tile.

### Confidence limits

- `interface_tile_latency` gives **one value** for the selected transaction, not a distribution;
  use event trace (Phase 2) for per-transaction variation.
- Single `interface_tile_latency` pair per run is easiest; multiple pairs use **`;`** but
  watch counter budget.

---

## "Where and when are my data transfers stalling?"

### Phase 1 — Locate **where** (profile)

Layered counters by stall **domain**:

```ini
[Debug]
aie_profile=true

[AIE_profile_settings]
interval_us=500
graph_based_aie_metrics=all:all:stalls
tile_based_aie_memory_metrics=all:conflicts
graph_based_interface_tile_metrics=all:all:input_stalls:0
```

| Layer | Metric | Reveals |
|-------|--------|---------|
| Core | `stalls` | Memory / stream / lock / cascade stall cycles per tile |
| Memory module | `conflicts`, `dma_locks` | DMA lock contention, bank conflicts |
| Interface | `input_stalls`, `output_stalls`, `s2mm_throughputs` | PLIO/GMIO back-pressure |

Narrow to hot graph after first run:

```ini
graph_based_aie_metrics=hot_graph:all:stalls
tile_based_aie_memory_metrics={12,1}:{12,1}:dma_locks
```

**Where** = tiles / ports with highest stall counts or conflict rates in Analyzer tables.

### Phase 2 — Pinpoint **when** (trace)

```ini
[Debug]
aie_trace=true

[AIE_trace_settings]
tile_based_aie_tile_metrics={10,0}:{14,5}:all_stalls
graph_based_memory_tile_metrics=all:all:s2mm_channels_stalls;all:all:mm2s_channels_stalls
buffer_size=16M
periodic_offload=true
buffer_offload_interval_us=100
```

Use **tile ranges** to focus on the stall region found in Phase 1.

Trace metrics:

- `all_stalls` — full stall taxonomy on core tiles
- `partial_stalls` — stream/lock/cascade without memory
- `s2mm_channels` / `mm2s_channels` — **when** DMA channels stall or starve
- `s2mm_channels_stalls` / `mm2s_channels_stalls` — memory-tile DMA channel stalls (AIE-ML and later only; no effect on AIE1 such as VCK190)

**When** = timestamps of stall events in Trace view (zoom per tile row).

### Multi-run note

Interface throughput/stall counters often allow **one channel per run** — profile channel
0, rerun with channel 4, consolidate reports in Analyzer (UG1076).

### Confirming a real bottleneck vs. noise

UG1076's **Memory Stall Analysis** gives a heuristic: repeated stalls, especially inside a
loop, are a real bottleneck; a one-time stall at the start of kernel execution or a very small
count can usually be ignored. **Scope:** it is written for the `aiesimulator` + Vitis
IDE/Analyzer trace-view workflow, not this skill's hardware-runtime `aie_profile` /
`aie_trace` workflow.

**Hardware-runtime equivalent (general practice, not a named procedure):** compare the tile's
stall count or percentage in `heat_map` / `stalls` against the rest of the array (one outlier
is a stronger signal than one number alone), and check whether it recurs across runs.

### Documented resolutions by stall type

Once profiling has named the mechanism, cite the AMD guidance for it instead of inventing a
fix. These are the documented resolutions (summarized; link the source):

| Stall / symptom | Documented resolution | Source |
|-----------------|----------------------|--------|
| **Memory stall** (bank conflicts) | Examine access patterns in trace; place buffers (system memory, RTP, window buffers, DMA FIFO) on different banks; use the aiecompiler `BufferOptLevel` mapper option; guide scheduling with virtual resource annotations (`__aie_dm_resource_a`). | [UG1315](https://docs.amd.com/r/en-US/ug1315-vitis-guidance/) — AIE_MEMORY_STALLS; UG1076 — Memory Stall Analysis (scenario/solution table) |
| **Stream stall** | Examine stream access patterns in trace; increase/balance FIFO depth on the stream; adjust stream read/write instructions in the loop; for multiple streams insert a DMA FIFO or set per-net FIFO depth; for PLIO maximize AIE-PL interface bandwidth (wider interface, higher PL frequency). | [UG1315](https://docs.amd.com/r/en-US/ug1315-vitis-guidance/) — AIE_STALL |
| **Cascade stall** | Adjust loop instructions so cascade input/output rates match; maximize PL bandwidth to the AI Engine. | [UG1315](https://docs.amd.com/r/en-US/ug1315-vitis-guidance/) — AIE_STALL |
| **Lock stall** | Examine buffer access patterns in trace; acquire and release buffers on time; keep ping-pong buffers (default); balance throughput between kernels; use local buffers as needed; when PL is the source/destination, match the PL interface throughput to the AI Engine. | [UG1315](https://docs.amd.com/r/en-US/ug1315-vitis-guidance/) — AIE_STALL |
| **Kernel compute is slow** (cycles not explained by stalls) | Kernel-code optimization: vectorization, software pipelining of loops, `chess_prepare_for_pipelining` / `chess_loop_range`, `__restrict`. | **UG1079** (AIE) / **UG1603** (AIE-ML) kernel and graph programming guides |
| **Transfers serialized against compute** | Overlap data movement with compute (split data into chunks so compute starts earlier); then apply the stall rows above to the side that is starving. | UG1700 — Best Practices for Host Programming |

Anything more specific than the cited guidance (exact FIFO depths, particular pragmas or API
calls the guide does not give) is general engineering advice — say so.

---

## "Inefficiencies in how tiles transfer data between themselves?"

Look for **imbalance**: sender high `write_throughputs` / `stream_put_get` but receiver
low `read_throughputs`; memory tiles with `conflicts` (AIE-ML and later only); cascade/stream mismatch.

### Phase 1 — Throughput balance (profile)

```ini
[Debug]
aie_profile=true

[AIE_profile_settings]
interval_us=1000
graph_based_aie_metrics=producer_graph:all:write_throughputs;consumer_graph:all:read_throughputs
graph_based_aie_memory_metrics=all:all:s2mm_throughputs
tile_based_interface_tile_metrics=all:s2mm_throughputs:0
```

For **active vs stall time** on the same tiles, run `heat_map` in a separate run: a tile
takes only one of these specs per key (last match wins), so the throughput recipe above
does not also produce `heat_map` data.

For **stream/cascade** between AIE tiles:

```ini
graph_based_aie_metrics=all:all:stream_put_get
```

**Inefficiency signals (counters)**

- Producer `write_throughputs` high but consumer `read_throughputs` low → synchronization / back-pressure.
- High `conflicts` on memory tile between producer and consumer → memory arbitration issue (AIE-ML and later only; on AIE1 use the memory-module `conflicts` on AIE tiles).
- Interface `packets` / throughputs **asymmetric** across ports → wiring or rate mismatch.

### Phase 2 — Temporal pattern (trace)

```ini
[Debug]
aie_trace=true

[AIE_trace_settings]
graph_based_aie_tile_metrics=producer_graph:all:all_dma;consumer_graph:all:all_dma
tile_based_aie_tile_metrics={8,2}:{10,4}:all_stalls_dma
enable_system_timeline=true
```

Requires a trace-enabled build. To put host and PL on the same timeline, capture their trace
in the same hardware run (see `parameter_outline.md`, `enable_system_timeline`).

**Inefficiency signals (trace)**

- Bursty DMA with long idle gaps between tiles
- Persistent `s2mm_channels_stalls` / `mm2s_channels_stalls` on a bridge memory tile while neighbors run (AIE-ML and later only)
- Stream starvation events on consumer without matching producer puts

---

## "Hang / deadlock: which tile is stuck?"

Finding the stuck tiles on a **hardware** hang does **not** require a recompile with
`--event-trace`. Any one of these three documented methods is enough. Do not add event
trace just to name the stuck tiles.

### 1. `xrt.ini` — `[Debug] aie_status=true`

Set this for the run:

```ini
[Debug]
aie_status=true
```

XRT prints an error message at runtime and writes a status file,
`aie_status_<device>_<timestamp>.json`, with the tile information.

### 2. `xrt-smi` while the design is hung

In a **separate terminal**, while the application is still hung:

```bash
xrt-smi examine -r aie -d 0 -f json -o aie_status.json
```

`-d` is the device index (`0` in this example). The command writes the same kind of
status JSON as method 1, including for a run that was not started with `aie_status=true`.

### 3. XSDB when the application hangs

```
aiestatus examine
```

Run this in XSDB against the hung application. Like method 2, it inspects the live hang
and does not need a new build.

### If you already have an event trace (or are asked how to read one)

Answer from the trace: in the Trace view, find the **last-active tile**, the
one whose activity stops first and stays stalled while other tiles wait on it,
then follow the producer/consumer dependency (its lock, stream  and DMA state)
to the actual stuck point.  Mention `aie_status` as the direct way to name the
stuck tiles, but don't ask for a rebuild with event trace just for this.
Add `aie_profile=true` only if you also want stall counts.

### What XRT reports during a deadlock

With `aie_status=true`, XRT reports a deadlock as **warnings**, not as an error, so a run can
continue to report warnings after the hang. Look for these messages (XRT
`aie_status_plugin.cpp`):

- `Potential deadlock/hang found in AI Engines. Graph : <graph>`: the graph as a whole is stuck.
- `Potential stuck cores found in AI Engines. Graph : <graph> Tile : (<col>,<row>) Status 0x<status> : <status text>`: names the stuck tile and its core status.

### Where to read the result in Vitis Analyzer

- **Tile Status table:** gives the stalled port and program counter (PC) for each tile.
- **Graph view:** highlights the stalled path. This also works on hardware runs.

### Trace view steps (only if event trace is already in the build)

Do not rebuild for trace to answer which tiles are stuck. If the graph was already
compiled with `event-trace=runtime`, the Analyzer views can show the stall sequence
after the status report names the tiles. Add `aie_profile=true` only if you also want
stall percentages.

1. **Find the tile with the dominant stall and the last activity.** In the Analyzer
   Performance Metrics view, look for the tile with the highest stall percentage (for example,
   one at ~99% lock or stream stall). In the Trace view, note the last events for each tile.
2. **Follow the stall to its source.** Select that stall in the Trace view and switch to the
   Graph view (see *Where to read the result* above). The waiting tile is shown in red; the kernel holding the lock or not sending data
   is shown in white. Clicking the program counter goes to the source line.
3. **Check the source tile's state.** Look at its lock, stream, and DMA stall events. A common
   cause is a producer/consumer dependency, such as a FIFO that is too small.
4. **Cite:** UG1701 (2026.1) Stage 4, *AI Engine Event Trace and Analysis*; UG1076 *AI Engine
   Stall Analysis* and *Lock Stall Analysis*; Vitis-Tutorials
   `13-aie-performance-analysis/aie_hang_analysis.md`.

*Scope:* steps 1–3 above use the Analyzer Trace view, so they apply only when event trace is
already in the build. The Tile Status table and Graph-view highlight above do not need trace. The UG1076 stall-analysis heuristic earlier in this
file is written for the simulator flow.

---

## Combined profile + trace (single run)

Enable both only when necessary (resource / overhead):

```ini
[Debug]
aie_profile=true
aie_trace=true

[AIE_profile_settings]
interval_us=1000
graph_based_aie_metrics=mygraph:all:heat_map

[AIE_trace_settings]
graph_based_aie_tile_metrics=mygraph:all:partial_stalls
buffer_size=8M
periodic_offload=true
```

Prefer **separate runs** when counter/trace contention causes empty data.

---

## Iteration checklist

```
- [ ] Tiles/graphs discovered from compile summary or AIE_TRACE_METADATA
- [ ] Trace build verified (if using aie_trace)
- [ ] Narrowest graph/tile scope that answers the question
- [ ] Profile run analyzed before enabling trace
- [ ] Analyzer compile directory set for kernel names
- [ ] Multi-run plan if multiple interface channels needed
```
