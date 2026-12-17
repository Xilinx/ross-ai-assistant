---
name: vitis-pl-profile
description: >-
  Guides PL profiling and trace from compile time through runtime on Vitis / XRT designs. Covers
  v++ --profile.data, --profile.exec, --profile.stall, and --profile.trace_memory to instrument
  xclbin debug_ip_layout, xrt.ini device_trace and stall_trace flags, and interpretation of
  device_trace CSVs and summary.csv. Answers questions such as "Can the pipelining between my PL
  kernels work better?", "Are my PL kernels receiving and sending the right amount of data?", or
  "My system is hanging, which PL kernel could be the problem?" Inspects xclbin via xclbinutil
  before recommending runtime ini. For AIE or host-only profiling, use vitis-aie-profile or
  vitis-host-profile instead. Load it before answering even if the answer seems familiar: it holds
  version-checked option names, hw vs hw_emu rules, and documented stall resolutions that general
  knowledge gets wrong. Not for general Vitis development without a profiling or trace question
  (e.g. writing HLS or ADF code, packaging, creating platforms).
license: MIT
compatibility: >-
  Vitis / XRT with hardware or hw_emu xclbin (sw_emu not supported). PL profiling requires
  debug_ip_layout from v++ --profile.* at link; trace_memory name is platform-specific.
metadata:
  stage: beta
  author: AMD AIG
  version: "1.0.1"
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis PL profiling and trace

Help users **profile PL kernels** end to end: add **compile-time** profiling IP during
Vitis link, verify **`DEBUG_IP_LAYOUT`**, configure **runtime** `xrt.ini`, and
**interpret** PL profiling artifacts (CSVs, summary, live status).

**Companion skills**

| Skill | Scope |
|-------|-------|
| **`vitis-host-profile`** | Host-side trace and host↔device pipelining; correlates with PL `device_trace_*.csv`. |
| **`vitis-aie-profile`** | AIE compile/runtime profiling and event trace — preferred over `--profile.aie`. |

## When to apply this skill

- User asks about **PL kernel pipelining**, **overlap**, or **stalls** between kernels.
- User asks whether PL kernels are **receiving / sending the right amount of data**.
- User reports a **hang** or **deadlock** and wants to know **which PL kernel** is stuck.
- User's xclbin **lacks** `DEBUG_IP_LAYOUT` entries (or has counters-only monitors when
  trace is needed).
- User asks to **add profiling during Vitis build** before profiling a design.
- User wants to **enable PL device trace** or **PL counters** at runtime.
- User asks about **card power usage** during a run on **Alveo** (not edge).
- User shares an **xclbin**, **Makefile**, **link config**, or **`v++` command**.
- User shares **PL profiling CSVs** from a run with `Debug.device_trace` enabled.

**Run targets:** **`sw_emu` is not supported.** Target **`hw`** for production profiling;
**`hw_emu`** only for an existing emulation flow.

## Core concepts

### Compile time (Vitis + xclbin)

1. **Link phase inserts IP** — `--profile.data`, `--profile.exec`, and trace fabric are
   applied during **`v++ --link`**. Monitors appear in **`DEBUG_IP_LAYOUT`**.

2. **Stall needs a compile-side and a link-side setting** — `--profile.stall` goes on the
   link. On the compile side, the classic `v++ -c -k` flow takes `--profile.stall`; the HLS
   component flow (`v++ -c --mode hls`) takes `syn.rtl.kernel_profile=1` under `[hls]` and
   rejects `--profile.stall` and any `[profile]` key (UG1702). Without the compile side, the
   stall trace is empty.

3. **Counters vs trace** — Profile options accept `:counters` or `:all` (default **`all`**).
   **`counters`** = summary counters only; **`all`** = trace + counters (`m_properties & 0x1`).

4. **`profile.data` trace includes execution trace** — Do **not** combine
   **`--profile.exec`** with **`--profile.data … :all`** — redundant. Use **`profile.exec`**
   only for execution trace **without** data port monitors.

5. **`profile.trace_memory`** — **hw** only; platform-specific memory name (link fails if wrong).

6. **Config mapping** — `--profile.<option> <value>` → `[profile]` section `<option>=<value>`.
   **CU scoping** — the `<cu>` field is the CU's instance name (`connectivity.nk` names, or the
   defaults `<kernel>_1`, `<kernel>_2`, …). If the user names a CU (e.g. "cu2 of kernel k1"), use
   it as written: `--profile.stall k1:cu2` (UG1702's example). Don't swap in a guessed default.

7. **Discouraged** — **`--profile.aie`** → use **`vitis-aie-profile`**; **`--profile.memory`**
   only for isolated aggregate DDR tests (memory-subsystem platforms only, not Versal base).

Details: `references/profile_options.md`, `references/vpp_workflow.md`.

### Runtime (xrt.ini)

1. **Build vs runtime** — `xrt.ini` controls what XRT **records**. Missing debug IP cannot
   be created at runtime — inspect xclbin first (workflow §2).

2. **Key debug IP types** — AM, AIM, ASM, TRACE_S2MM, funnel/FIFO, ACCEL_DEADLOCK_DETECTOR.
   See `references/debug_ip_layout.md`.

3. **Primary `[Debug]` keys** — `device_trace` (`off`|`fine`|`coarse`|`accel` — **never `all`**),
   `device_counters` (only when `device_trace=off`), `stall_trace`, `pl_deadlock_detection`,
   `profiling_directory` (relative folder name), `power_profile` (Alveo only).

4. **`device_trace` vs `device_counters`** — When `device_trace` is `fine`/`coarse`/`accel`,
   **omit** `device_counters=true` — counters flow into **`summary.csv`** automatically.

5. **Host correlation** — PL `device_trace_*.csv` timestamps align with **host** trace
   CSVs (`native_trace.csv`, `opencl_trace.csv`, …). A **unified host + PL** timeline
   needs both this skill (`device_trace` + profile-enabled xclbin) and
   **`vitis-host-profile`** (host trace ini such as `native_xrt_trace` or
   `opencl_trace`) in the same run. For **host + PL + AIE**, add **`vitis-aie-profile`**
   (`aie_trace` + `enable_system_timeline`). Warn about trace-offload traffic in host
   CSVs when continuous offload is enabled.

Details: `references/parameter_outline.md`.

## Workflow

### 1. Understand the design and goal

- List **PL kernels**, **CUs**, connectivity (memory ports, streams).
- Identify **build flow**: Makefile `v++`, config-driven link, or Vitis IDE System Project.

**Ask before recommending, when the request is ambiguous.** Do **not** silently pick one
interpretation and hand back a specific recipe when any of the following is unclear:

- **Domain** — is this **AIE**, **PL**, or **host-side** profiling (or a combined view)?
  "Enable profiling" / "profile my kernel" / "profile all kernels and compute units" alone
  do not say which — **"kernel" and "compute unit" are not PL-exclusive terms** (AIE kernels
  and graphs use the same words), so mentioning them does **not** by itself resolve the
  domain question. Confirm PL explicitly rather than inferring it from generic wording.
- **Scope** — "profiling my **Vitis HLS** kernel" is ambiguous between **HLS-level**
  C-simulation/synthesis profiling (a separate HLS toolchain workflow, **not** covered by
  this skill) and **system-level** `v++`/XRT profiling of a kernel that happens to be
  written in HLS (which this skill **does** cover). Ask which one is meant before
  answering as if only one exists.
- **Existing build state** — is there already an instrumented xclbin to inspect, or is
  this starting from scratch?

**How to ask** (when any item above is unclear):

- Ask even if the user says "just give me the config" or "just pick something": acknowledge in one clause, then ask only the question(s) blocking a correct answer.
- A ready-to-run recipe that only notes the ambiguity in a caveat is not asking. You may sketch the likely default (e.g. `--profile.data all:all:all`), but end on the question, not on a runnable command block.
- Write each question as an interrogative ending in `?` ("Is this AIE, PL, or host-side profiling?"), not "Tell me…" / "Let me know…".
- When several are unclear, ask the domain question (AIE vs PL vs host) first; once domain, scope and build state are clear (from the request or the answer), continue below.

- Map the user's question:

| Question theme | Build need | Runtime focus |
|----------------|------------|---------------|
| **Pipelining between PL kernels** | AM + trace fabric | `device_trace=fine`, `stall_trace=all` |
| **Right amount of data in/out** | AIM/ASM: `--profile.data all:all:all`; `:counters` only if the link fails for lack of resources | `device_trace=fine` or counters-only |
| **Hang / which kernel** | AM + stall; optional ADD | `device_trace=fine` (also works in `hw_emu`, but not as a hang diagnostic there). **`hw` only:** `stall_trace=all`, `pl_deadlock_detection`. **`hw_emu`:** emulation deadlock detection is on by default (UG1702); rebuild with the compile-side flag, then read `DEADLOCK DETECTED` in the simulation output; no `xrt-smi` reports |
| **"High X stalls — what does it mean / how do I fix it?"** (Intra-Kernel Dataflow, External Memory, Inter-Kernel Pipe) | — (interpretation) | Explain the category and cite **UG1315 Kernel Stall**'s documented resolution — see §6 |
| **Gaps between kernel executions** on the timeline | — (interpretation) | See `references/artifact_map.md` § Gaps between kernel executions |

### 2. Inspect xclbin `debug_ip_layout`

```bash
xclbinutil --input <path/to/design.xclbin> \
  --dump-section DEBUG_IP_LAYOUT:JSON:debug_ip_layout.json
```

| Finding | Meaning | Next step |
|---------|---------|-----------|
| Section absent (`ERROR: Section 'DEBUG_IP_LAYOUT' does not exist`, exit 100) / `m_count` = 0 | No profiling IP | Continue to **§3** (compile-time instrumentation) |
| Monitors present, no `m_properties` bit 0 | Counters-only build | `device_counters=true` works; `device_trace` timelines need a **§3** rebuild with `:all` |
| Layout matches goal | Ready for runtime | Continue to **§5** |

Interpretation: `references/debug_ip_layout.md`.

### 3. Add compile-time instrumentation (when required)

| Question theme | Link (`v++ -l`) | Compile |
|----------------|-----------------|---------|
| **Pipelining** | `--profile.data all:all:all` + `--profile.stall all:all` | Classic `v++ -c -k`: `--profile.stall all:all`. HLS component: `[hls] syn.rtl.kernel_profile=1` |
| **Data volumes** | `--profile.data all:all:all`. If the link fails for lack of resources, relink with `--profile.data all:all:all:counters` | — |
| **Hang** | `--profile.data all:all:all` + `--profile.stall all:all` | Same as pipelining |
| **Execution trace only** | `--profile.exec all:all` | — |

**Default is trace (`:all`).** Fall back to `:counters` only when the link fails for lack of
resources, and say in the answer that `device_trace` timelines need the `:all` build.

**Recommended full PL visibility:**

```bash
v++ -l -t hw --platform <platform> \
  --profile.data all:all:all \
  --profile.stall all:all \
  --profile.trace_memory DDR[0] \
  -o binary_container.xclbin <kernel.xo ...>
```

Replace **`DDR[0]`** with a **platform-valid** memory name. Do **not** add `--profile.exec`
when using `--profile.data … :all`.

**Versal:** the link writes an `.xsa` (`-o <name>.xsa`), and `v++ -p` packages the `.xclbin` from
it. Keep the `--profile.*` options on the `v++ -l` link. Exact `v++ -p` flags are not covered here.

```bash
v++ -l -t hw --platform <platform.xpfm> \
  --profile.data all:all:all \
  --profile.stall all:all \
  --profile.trace_memory <platform-memory> \
  -o binary_container.xsa <kernel.xo ...>
```

**Config-file equivalent** (`link.cfg`):

```ini
[profile]
data=all:all:all
stall=all:all
trace_memory=DDR[0]
```

**Kernel compile with stall** — choose the flow:

Classic kernel flow (`v++ -c -k`):

```bash
v++ -c -t hw --platform <platform.xpfm> --profile.stall all:all \
  -k <kernel_name> -o <kernel>.xo <kernel_source>.cpp
```

HLS component flow (`v++ -c --mode hls`, with the usual `syn.file`, `syn.top`, `flow_target` and `package.output.format` settings):

```ini
[hls]
syn.rtl.kernel_profile=1
```

Do not pass `--profile.stall` or any `[profile]` key to `v++ -c --mode hls`; it rejects them.

### 4. Verify the xclbin

After the link (on Versal, the `.xclbin` that `v++ -p` produces), confirm instrumentation
before recommending a profiled run:

```bash
xclbinutil --input binary_container.xclbin \
  --dump-section DEBUG_IP_LAYOUT:JSON:debug_ip_layout.json
```

Checklist (`references/verification.md`):

- [ ] `m_count` > 0
- [ ] `ACCEL_MONITOR` when exec or data trace requested
- [ ] `AXI_MM_MONITOR` / `AXI_STREAM_MONITOR` when `--profile.data` used
- [ ] Trace offload present when `:all` requested: `TRACE_S2MM`, or `AXI_MONITOR_FIFO_LITE` / `AXI_MONITOR_FIFO_FULL` (FIFO offload)
- [ ] `m_properties` bit 0 (trace) set on AM/AIM/ASM, and bit 2 (stall) set on AM when stall was requested (test the bits, not the values)

If verification fails, adjust profile options and **re-link** (and **re-compile** for stall).

### 5. Configure minimal runtime `xrt.ini`

| Question theme | Recommended `[Debug]` flags |
|----------------|------------------------------|
| **Pipelining** | `device_trace=fine`, `stall_trace=all` |
| **Data volumes** | `device_trace=fine` (or `device_counters=true`, `device_trace=off`) |
| **Hang** | `device_trace=fine` (also works in `hw_emu`, but not as a hang diagnostic there). **`hw` only:** `stall_trace=all`, `pl_deadlock_detection=true` (if ADD present). **`hw_emu`:** see below |

**Full PL visibility example (hardware only):**

```ini
[Debug]
device_trace=fine
stall_trace=all
pl_deadlock_detection=true
```

Run from a dedicated directory so the artifacts are easy to find.

**`hw_emu` hang/deadlock:** `stall_trace` and `pl_deadlock_detection` are runtime keys for
hardware only. In `hw_emu` they do nothing, so putting them in `xrt.ini` won't report a stuck
kernel (`--profile.trace_memory` is also hardware only). Emulation deadlock detection is on by
default (UG1702). To report the stuck port, first rebuild with the compile-side setting for your
flow (not `xrt.ini`; both require a rebuild). Then run the `hw_emu` test and read the output:
- **Classic `v++ -c -t hw_emu -k` compile:** `--advanced.param compiler.deadlockDetection=true`.
  This option is documented in UG1702.
- **HLS component flow:** `syn.rtl.deadlock_diagnosis=1`.

After the rebuild, when the deadlock is detected, the simulation output prints a line like
`DEADLOCK DETECTED` that names the stuck stream/port (check `simulate.log`). Report that
printed line. Don't infer a stuck port from other output or present a guessed message as the
tool's output.

For an `hw_emu` hang, don't answer with hardware-only commands (`xrt-smi examine`
`dynamic-regions` / `debug-ip-status`), and don't present `device_trace` as a hang diagnostic for `hw_emu`. Device trace itself does work in `hw_emu`; it just doesn't report the deadlock.

**Counters-only example:**

```ini
[Debug]
device_trace=off
device_counters=true
```

Tune `trace_buffer_size`, `continuous_trace`, etc. when runs are long — see
`references/parameter_outline.md`. Both apply to memory-bank offload only; FIFO offload ignores them.

**Live hang diagnosis (hardware only):** with a hardware device loaded, `xrt-smi examine --device <bdf> --report
dynamic-regions` and `--report debug-ip-status`. These don't apply to `hw_emu`, so don't suggest them for an emulation hang.

### 6. After the run — artifacts and answers

Use `references/artifact_map.md`. Open `xrt.run_summary` in Vitis Analyzer.

| Question | Where to look |
|----------|---------------|
| **Pipelining** | `device_trace_*.csv`, `summary.csv` — overlapping AM intervals, stall events |
| **Data volumes** | `summary.csv`; on hardware also `debug-ip-status` — AIM bytes, ASM packet counts |
| **Hang** | Hardware: `dynamic-regions`, `debug-ip-status`, trace timeline, ADD. `hw_emu`: the `DEADLOCK DETECTED` line in the simulation output (`simulate.log`) after the compile-side rebuild (no `xrt-smi` reports) |
| **Stall percentages** (Profile Summary) | Category meaning and UG1315 documented resolution: `references/artifact_map.md` § Kernel stall categories |

When the user wants **official documentation**, **Analyzer UI steps**, or **platform-level**
detail beyond a minimal ini recipe, cite **`references/user_guides.md`** (typically
**UG1702** for `xrt.ini` and `--profile` options, **UG1700** for profiling flow and
summary, **UG1701** on edge, **XRT Debug FAQ** for hang patterns). Add one or two
relevant links — do not paste the full guide list in every answer.

## Guardrails

- **Ask before recommending** when domain (AIE vs PL vs host), scope (HLS-level vs system-level profiling), or existing build state is unclear (Workflow §1).
- **Always** mention **area, timing, and compile time** impact of `:all` vs `:counters`.
- **Stall needs a compile-side and a link-side setting** (§3). Without the compile side, the stall trace is empty. `v++ -c --mode hls` rejects `--profile.stall`.
- **`--profile.trace_memory`** — **hw** only; platform-specific name; never guess.
- **`hw_emu` hang/deadlock** — `stall_trace`, `pl_deadlock_detection` and `--profile.trace_memory` are hardware only and do nothing in `hw_emu`. Emulation deadlock detection is on by default (UG1702). To report the stuck port, use a compile-side rebuild: `--advanced.param compiler.deadlockDetection=true` on a classic `v++ -c -t hw_emu -k` compile, or `syn.rtl.deadlock_diagnosis=1` in the HLS component flow (see §5). Do not suggest `xrt-smi examine` reports (`dynamic-regions`, `debug-ip-status`) for `hw_emu`; they are hardware only.
- **Do not** set runtime ini as substitute for missing compile-time IP.
- **Pipelining / overlap questions always include stall profiling** ("does CU B start while
  CU A is still streaming?", "are my kernels overlapping?"): `--profile.stall all:all` on the
  kernel compile **and** the link (HLS: `syn.rtl.kernel_profile=1`) plus `stall_trace=all` at
  runtime, alongside `--profile.data … :all` and `device_trace=fine`. Keep it in the recipe even
  when the main fix is something else (e.g. a counters-only xclbin or an invalid ini value).
- **Lead with the diagnosis the user's numbers support** (e.g. a small average transfer size
  against a low bandwidth efficiency, or a stall category percentage) — do not replace the
  answer with a demand for more data; suggest follow-up measurements as confirmation only.
- **Stall fixes come from UG1315** (Kernel Stall rule) for the diagnosed category — do not
  invent other fixes and present them as documented; label extra advice as general HLS
  guidance. Do not call real Analyzer terms (Kernel Internals, Intra-Kernel Dataflow
  Stalls) unknown or nonexistent.
- **`device_trace`** — only `off`, `fine`, `coarse`, or `accel`; **never `all`**.
- **Do not** set `device_counters=true` when `device_trace` is enabled.
- **Do not** combine `--profile.exec` with `--profile.data … :all`.
- **Do not recommend `--profile.aie`** — use **`vitis-aie-profile`**.
- **`power_profile`** — Alveo only; not on edge boards.
- Prefer **smallest** profile scope that answers the question.

## References

### In-skill references

- [v++ --profile options](references/profile_options.md)
- [Build flows and config files](references/vpp_workflow.md)
- [Post-build verification](references/verification.md)
- [Inspecting debug_ip_layout](references/debug_ip_layout.md)
- [PL runtime ini keys](references/parameter_outline.md)
- [PL artifacts and analysis](references/artifact_map.md)
- [AMD user guides — when to cite](references/user_guides.md)
