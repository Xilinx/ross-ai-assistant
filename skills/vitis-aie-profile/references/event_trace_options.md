<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# AIE event trace — compile options

## Contents

- Build targets
- Compile-time (`v++ -c --mode aie`)
- Port and stream options (GMIO vs PLIO; `num-trace-streams`)
- System link and package (Versal)
- System timeline (pointer)
- Verify compile
- Runtime settings (pointer)

## Build targets

**`sw_emu` (`-t sw_emu`) is no longer supported** — new designs **cannot** be built
targeting software emulation. Event trace is a hardware feature: use **`-t hw`**.
`hw_emu` covers counters only (see `counters_vs_trace.md`).

## Compile-time (`v++ -c --mode aie`)

Options belong under `[aie]` in a config file or `--aie.<option>` on the command line.

### Recommended production starting point

**Compile with `event-trace=runtime` only** — do not use removed fixed compile-time values.

```ini
[aie]
event-trace=runtime
event-trace-port=gmio
broadcast-enable-core=true
xlopt=0
```

```bash
v++ -c --mode aie --platform <platform> \
  --config aie_trace.cfg \
  --aie.workdir ./Work \
  --include ./src --include ./src/kernels \
  -o libadf.a ./src/graph.cpp
```

### `event-trace` (compile-time)

**Only `runtime` is supported.** Fixed compile-time values such as `functions`,
`functions_partial_stalls`, and `functions_all_stalls` have been **removed** and are
**no longer valid** in `[aie]` or `--aie.event-trace=…`.

| Compile value | Status |
|---------------|--------|
| `runtime` | **Required** — trace infrastructure only; pick metrics in `xrt.ini` at run time |
| `functions`, `functions_partial_stalls`, `functions_all_stalls`, … | **Invalid** — do not use |

Trace metric depth is selected at **run time** in `[AIE_trace_settings]` — see
`parameter_outline.md`.

### Port and stream options

#### GMIO vs PLIO — how to choose `event-trace-port`

The choice between **GMIO** and **PLIO** for event trace offload depends on the
**design and its current configuration**. The **first determining factor** is whether
there are **enough resources for trace after the user application has taken its
resources** (PL logic, NoC/NMU streams, DDR buffer budget).

| Port | Resource cost | Offload / buffer behavior |
|------|---------------|---------------------------|
| **`gmio`** | Uses NoC path; **preserves PL** | DDR event trace buffer only — **no circular buffer**. Trace history is **limited to `buffer_size`**. |
| **`plio`** | **Consumes PL resources** (streams, width) | DDR buffer can act as a **circular buffer** only with `reuse_buffer=true` and `periodic_offload=true` (run-time `[AIE_trace_settings]`). |

**Decision flow**

1. **Resources first** — If the application already uses most PL, prefer **GMIO** so
   trace can still be added. If PL headroom remains and link/route succeeds, **PLIO**
   is an option.
2. **Trace volume** — If the user needs extended trace history beyond a single DDR
   buffer fill, recommend **PLIO** with `reuse_buffer=true` and `periodic_offload=true`
   (set at run time). If trace fits one buffer, **GMIO** is often sufficient and saves PL.
3. **Recovery** — If PLIO link fails (NMU exhaustion, timing), try fewer
   `num-trace-streams` first; switch to **GMIO** only when PLIO cannot fit — accepting
   the GMIO buffer-size limit.

#### Trace stream count (`num-trace-streams`)

The number of **output trace streams** should be **enough to offload all the desired
trace without hitting overruns**. Streams provide parallel **egress bandwidth** for the
compile-time trace infrastructure and the **run-time trace scope** (which tiles/graphs
and metrics are enabled in `xrt.ini`). The option applies to **GMIO and PLIO** trace.

**Sizing principle:** Use the **minimum stream count that avoids overruns** in a
representative run. Extra streams beyond that point only consume resources (NMU, PL
routing, link pressure) without benefit — do not recommend max streams “just in case.”

**Example:** a one-column design starts at `num-trace-streams=1`. The compiler can spread
one column over two streams, so raise the count if trace drops.

| Situation | Action |
|-----------|--------|
| Overruns / black bars / packet drops at runtime | **Increase** `num-trace-streams` and/or `trace-plio-width=128`; fewer tiles per stream. `buffer_size` does not fix dropped packets |
| Link fails (`CFGEN 83-2251`, NMU exhaustion) | **Decrease** streams until link succeeds (see `compile_failure_recovery.md`) |
| Test run clean at lower count | **Decrease** to free resources for the application |
| Single-column design | Start at **`num-trace-streams=1`**; increase if trace drops |
| AIE-ML + PLIO, 16 streams fails link | Stay **&lt; 12** per AR 000036444; find lowest count that still avoids overruns |

| Option | Values | Notes |
|--------|--------|-------|
| `event-trace-port` | `gmio` (default), `plio` | See table above — not a universal default. **GMIO:** NoC offload, no circular buffer. **PLIO:** PL cost, circular buffer with `reuse_buffer=true` and `periodic_offload=true`. |
| `num-trace-streams` | 1–16 | Output trace streams for **GMIO or PLIO**. v++ default is 4; raise it if trace drops, reduce if link fails. **PLIO + AIE-ML:** avoid 16 if link fails (AR 000036444). |
| `trace-plio-width` | 32, 64, 128 | Increase to 128 if trace packets drop (PLIO). |
| `broadcast-enable-core` | true/false | **true** for aligned kernel start (default in recent tools). |
| `xlopt` | 0, 1, 2 | **0** for visible kernel names in trace. |
| `graph-iterator-event` | true/false | Delay trace start by graph iteration when needed. |

## System link and package (Versal)

On **Versal**, `v++ --link` writes a **fixed `.xsa`**. `-o *.xclbin` on the link
command is valid only for **Zynq-7000 and Zynq UltraScale+ MPSoC** (UG1701
*Linking with the Vitis Integrated Flow*). The xclbin that XRT loads is produced by
a following **`v++ --package`** step. `libadf.a` is an input to **both** commands.
`AIE_TRACE_METADATA` is inserted at package time; it is not in the `.xsa`.

When the design includes PL kernels and the user wants **PL** on a unified timeline,
put PL profile options on the **link** command per **`vitis-pl-profile`** (e.g.
`--profile.data`). They are implemented into the XSA and carried into the xclbin by
package.

```bash
v++ -l -t hw --platform <platform> \
  --profile.data all:all:all \
  libadf.a <kernel.xo> ... \
  -o binary_container.xsa

v++ -p -t hw \
  --platform binary_container.xsa \
  --package.defer_aie_run \
  libadf.a \
  -o binary_container.xclbin
```

`--platform` on package is the **linked fixed XSA**, not the original platform.
`--package.defer_aie_run` keeps the graph from starting at boot, so `xrt.ini`
capture is not racing an auto-started graph. SD-card / boot-image package options
are deployment, not trace enablement.

## System timeline

The unified host + PL + AIE timeline needs AIE event trace built in (Step A), PL data
trace on the link (above), and host trace, all captured in the same hardware run.
`enable_system_timeline` is set in `[AIE_trace_settings]`; see `parameter_outline.md`
(`enable_system_timeline`) for the key and its prerequisites.

## Verify compile

Dump the **packaged** xclbin (`v++ -p` output). The linked `.xsa` does not contain
this section.

```bash
xclbinutil --input design.xclbin \
  --dump-section AIE_TRACE_METADATA:JSON:aie_trace_metadata.json
```

Check `aie_trace_metadata.aiecompiler_options.event_trace` and count the `TraceGMIOs`
entries for the trace streams. The expected steps that produce this section are: compile
the graph with `event-trace=runtime` (writing `libadf.a`), link to a fixed `.xsa`, then
package that `.xsa` together with `libadf.a`. Do not re-link with `-o *.xclbin`.

## Runtime settings (pointer)

Run-time keys (`[Debug] aie_trace`, `[AIE_trace_settings]` metrics, buffer and offload
tuning, `enable_system_timeline`) are in `parameter_outline.md`. Recipes are in
`SKILL.md` §6.

## References

- UG1076 — Event Trace Build Flow, XRT Flow, Event Trace Routing, Troubleshooting
- UG1702 — Using System Trace (`v++ --aie.*`, link `--profile.data`)
- UG1701 — Linking with the Vitis Integrated Flow (Versal link output is `.xsa`; Zynq link output is `.xclbin`) and Packaging with Vitis and EDF (`v++ -p` writes the xclbin)
- UG1079 — bounding box placement (see `compile_failure_recovery.md` §4)
