<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Recovering from AIE trace compile / link failures

When `--event-trace` causes **aiecompiler** or **v++ link** to fail, apply the restrictions
below in the escalation order (keyed on the error), from lowest user impact to highest.
Always tell the user **what trace coverage they lose**.

`xrt.ini` is read at run time, so it cannot fix a build failure. This file has no runtime steps.

## Contents

- Symptom → fix matrix
- Escalation order
- 1. Allow partial trace routing
- 2. Reduce trace streams
- 3. Switch to GMIO port
- 4. Bounding box placement
- 5. System link failures (after graph compiles)
- References

## Symptom → fix matrix

| Error / symptom | Likely cause | Restriction | Impact on user |
|-----------------|--------------|-------------|----------------|
| `CRITICAL WARNING [aiecompiler 35-4476] Trace Net ... failed to route` then **ERROR** | Trace routing exhaustion | Add `--aie.Xrouter=skipunroutabletracenets`; if the build still fails, add bounding box placement (§4) | Build completes; **tiles on failed nets produce no trace** — hang/debug on those tiles may be blind |
| `ERROR [CFGEN 83-2251] Exhausted NMU count` / trace insertion | Too many trace streams | Reduce `--aie.num-trace-streams` (try 8, 4); PLIO **&lt; 12** on AIE-ML; if it persists, GMIO (§3) | **Less trace bandwidth** — more packet drops or black bars in Analyzer unless streams or width are tuned |
| PL timing / congestion with `event-trace-port=plio` | PL trace path | Switch to `--aie.event-trace-port=gmio` | **Frees PL** but **no circular buffer** — trace history limited to DDR `buffer_size` |
| Routing failures on large arrays | Horizontal stream allocation | Add a **bounding box** per graph in source (§4); prefer **vertical** tile placement | **Constrains mapper** — may reduce kernel performance vs free placement; trace routing more likely to succeed |
| Link OK but trace packets dropped (black bars) | Too few or too narrow trace streams | Increase `num-trace-streams`; `trace-plio-width=128`; fewer tiles per stream | Black bars are **dropped packets**, not a full buffer. `buffer_size` does not fix them |

## Escalation order

Key the order on the error, and re-run the compile after each step:

- **Routing errors (`aiecompiler 35-4476`):** §1 `skipunroutabletracenets`, then §4 bounding box and vertical placement. When you recommend §1, always also offer §4 as the next build step if the build still fails.
- **NMU / stream exhaustion (`83-2251`):** §2 fewer streams, then §3 GMIO if it still fails.
- **Link failure after graph compiles:** §5.

Stop when the build passes. §3 and §4 have costs (no circular buffer; placement congestion), so state the impact each time.

## 1. Allow partial trace routing

Add to `[aie]` section or command line:

```ini
[aie]
Xrouter=skipunroutabletracenets
```

```bash
v++ -c --mode aie ... --aie.Xrouter=skipunroutabletracenets ...
```

**Impact:** Compiler **warns per unrouted trace net** instead of failing. User must read
critical warnings to know **which memory tiles / columns lack trace**. Performance
analysis on omitted tiles is incomplete.

## 2. Reduce trace streams

Use this when the link fails. The target is the **minimum** stream count that still
offloads all desired trace without overruns. If overruns return after a reduction, the
count is too low for this design: raise it, or move to GMIO (§3) only if PLIO cannot fit.

```ini
[aie]
# num-trace-streams applies to GMIO or PLIO
num-trace-streams=8
# The example uses plio; trace-plio-width is PLIO only
event-trace-port=plio
trace-plio-width=128
```

Start at 8; decrease to 4 if the link still fails. On AIE-ML with PLIO, avoid 16 streams
(AMD AR 000036444). **Do not** leave extra streams above what overrun-free offload
requires — surplus streams consume NMU/PL resources with no trace benefit.

**Impact:** Fewer parallel trace egress paths → higher chance of **overruns** (black
bars in trace view). Fix black bars with placement (§4) or `trace-plio-width=128`, not `buffer_size`.

## 3. Switch to GMIO port

```ini
[aie]
event-trace-port=gmio
```

`num-trace-streams` applies to GMIO as well as PLIO, so keep it when you switch ports. Only
`trace-plio-width` is PLIO-specific; drop it unless the platform still requires it.

**Impact:** Uses NoC/DDR path; **frees PL** compared to PLIO. Use when PLIO streams
cannot fit or PL is exhausted — but accept that **GMIO does not support the circular
DDR trace buffer**; trace history is limited to `buffer_size`. Not compatible with some
HSDP-only flows that explicitly require PLIO — check platform guide.

## 4. Bounding box placement

In the graph class constructor (UG1079):

```cpp
// inside the graph class constructor
location<graph>(*this) = bounding_box(column_min, row_min, column_max, row_max);
```

Apply to hot or debug-focused subgraphs first — not necessarily the whole design.

**Impact:**

- **Placement** restricted to the box — may increase routing congestion for **data**
  paths or hurt fmax if the box is tight.
- **Does not** change which tiles emit trace at run time. Bounding the placement helps
  **routing succeed** for the tiles that remain.

### Constraints file alternative

```bash
v++ -c --mode aie ... --aie.constraints=constraints.json ...
```

Use when bounding boxes are easier to maintain in JSON than in graph constructors.

## 5. System link failures (after graph compiles)

On Versal, a successful `v++ -l` writes **`binary_container.xsa`**, not an xclbin.
A missing `.xclbin` after link is the skipped **`v++ -p`** step (see SKILL.md
Workflow §4 Step C), not a reason to change the link `-o` suffix. The expected
package steps are: pass the fixed `.xsa` as `--platform` and include `libadf.a`,
then dump `AIE_TRACE_METADATA` from the packaged xclbin.

If `v++ -l` fails when integrating `libadf.a`:

- Reduce trace streams before link (graph recompile): §2.
- If NMU exhaustion persists after fewer streams, switch to GMIO (§3).
- Confirm `--profile.data` is only added once; PL trace memory per
  `vitis-pl-profile`.

After any change, re-dump `AIE_TRACE_METADATA` or check `AIECompiler.log` for
`aiecompiler 35-4476` (routed trace warnings).

## References

- UG1076 — Event Trace Routing, Troubleshooting Event Trace in Hardware
- UG1079 — Mapping Constraints (`bounding_box`)
- AMD AR 000036444 — PLIO `num-trace-streams=16` on AIE-ML
