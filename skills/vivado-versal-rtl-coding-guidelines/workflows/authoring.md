<!-- Copyright (C) 2026 AMD; SPDX-License-Identifier: MIT -->
# Versal RTL Coding Guidelines

## Purpose

Help the agent **write best-practice RTL from the start** for Versal devices, then
**prove** the result is correct via the Vivado MCP. The advisory acceptance check is built into this package; use its embedded engine after writing or revising RTL.

For every coding topic the skill provides a rule, the rationale (resource/timing
impact), an inline **❌ bad / ✅ golden** SystemVerilog/Verilog example, and a
**verify-Tcl** snippet that confirms the intended hardware was inferred.

**Output (MANDATORY location — write here and nowhere else):**
`vivado_agentic_ai_reports/versal-rtl-coding-guidelines/`
- `REPORT.md` — guidelines applied, generated/updated files, and verification results
- `inference.rpt` — utilization / primitive-mapping evidence (when synthesized)
- `lint.rpt` — raw `synth_design -lint` output, written here when lint is run directly by this
  skill. If the optional `rtl-lint` skill is installed, lint is delegated to it instead and its
  artifacts stay under `vivado_agentic_ai_reports/rtl-lint/` — do not duplicate them here.

All report artifacts this skill writes (`REPORT.md`, `inference.rpt`, and `lint.rpt` when lint
is run here) MUST be written under this exact directory. Do NOT use `reports/`, the CWD,
or any other path. (The delegated lint report stays under `vivado_agentic_ai_reports/rtl-lint/`.)

**Rule library (load the file for the topic in scope):**
- [rules/reset.md](../rules/reset.md) — synchronous-preferred, reset-before-enable, reset minimization, DSP reset consistency
- [rules/clocking.md](../rules/clocking.md) — clock-enable over clock-gating, BUFG/BUFGCE, BUFGCE_DIV/MMCM/DPLL/XPLL for derived clocks, BUFG_GT for GT clocks, global-clock budget, no fabric-derived clocks
- [rules/memory.md](../rules/memory.md) — block RAM / UltraRAM inference, write modes, output register, no async read
- [rules/dsp.md](../rules/dsp.md) — DSP58 pipelining, reset consistency, pattern detect (links advisories)
- [rules/fsm.md](../rules/fsm.md) — `fsm_encoding`, safe default state, registered outputs
- [rules/cdc.md](../rules/cdc.md) — two-flop `ASYNC_REG` synchronizer, async-reset deassertion, gray-coded pointers
- [rules/general.md](../rules/general.md) — latch avoidance, width matching, control-set reduction, high-fanout replication
- [rules/xpm-macros.md](../rules/xpm-macros.md) — XPM_MEMORY / XPM_FIFO / XPM_CDC parameterized macros + library enable
- [rules/interfaces.md](../rules/interfaces.md) — AXI4 / AXI-Lite / AXI-Stream ready-valid handshakes, skid buffers
- [rules/timing-driven.md](../rules/timing-driven.md) — Fmax-aware pipelining, logic-level reduction, retiming-friendly, SRL vs FF
- [rules/versal-hardblocks.md](../rules/versal-hardblocks.md) — NoC / AIE / DDRMC / GT / PCIe-CPM interface conventions
- [rules/safety-reliability.md](../rules/safety-reliability.md) — ECC memory, TMR preservation, fault-recoverable FSM, parity/CRC (ISO 26262 / DO-254 / SEU)
- [rules/security.md](../rules/security.md) — key/secret register protection, zeroization, constant-time, secure isolation (anti-tamper)
- [rules/rf-datapath.md](../rules/rf-datapath.md) — RFdc SSR AXI-Stream, I/Q alignment, wide-bus fanout, gearbox FIFO (RF / 400G networking)
- [rules/streaming-video.md](../rules/streaming-video.md) — AXI4-Stream Video framing (SOF/EOL), line/frame buffers, pipelined pixel ops (broadcast / vision / automotive)
- [rules/packet-processing.md](../rules/packet-processing.md) — wide packet bus (TKEEP/TLAST), pipelined parser, hashed lookup, header edit (networking / SmartNIC / data center)
- [rules/dsp-datapath.md](../rules/dsp-datapath.md) — FIR cascade, complex MAC, CORDIC, FFT building-block coding (wireless / radar / RF)
- [rules/high-speed-io.md](../rules/high-speed-io.md) — serial alignment, elastic FIFO, gearbox, lane deskew (JESD204 / Aurora / SDI / Interlaken)
- [references/segment-playbook.md](../references/segment-playbook.md) — **market segment → application → protocol → module → which rules to load**
- [references/ug-index.md](../references/ug-index.md) — topic → exact UG section map
- [references/rtl-xdc-pairing.md](../references/rtl-xdc-pairing.md) — companion XDC each CDC / false-path / max-delay rule must emit
- [references/rule-check-map.md](../references/rule-check-map.md) — rule ID → lint / inference / advisory check

---

## When to Use

- User is **writing new Versal RTL** and wants it synthesis-friendly and timing-friendly
- User asks how to code a reset, clock enable, RAM, DSP, FSM, or CDC the right way
- User wants an existing module **rewritten** to follow Versal coding guidelines
- Before synthesis, as a coding-style gate that feeds into lint/advisory verification

## When NOT to Use

- User wants to **review existing** RTL without edits → return to the entry point and use Review mode
- User wants to debug **synthesis log** errors → `rtl-elaboration-analysis`
- User wants **post-synthesis timing** methodology → `timing-methodology-checks`
- Target is UltraScale+/7-series — many specifics here are Versal-tuned (DSP58, URAM, BUFG limits)

---

## Prerequisites

| Requirement | Details |
|---|---|
| Vivado version | 2024.1 or later (2025.1+ recommended for full Versal inference) |
| Target family | Versal (`xcvc*`, `xcve*`, `xcvm*`, `xcvp*`) |
| Design state | RTL authoring — no synthesis required to apply guidelines; synthesis required only for the inference-verification step |
| HDL language | SystemVerilog / Verilog (templates are SV/Verilog) |
| Vivado session | Optional. Needed only for the verify loop (`synth_design -lint`, inference checks) via the MCP Vivado bridge |

---

## Efficiency Guidelines

- **Pass `session_id`** to every `vivado_execute` call when a Vivado session is active.
- **Write reports to file** — do not output full report content in chat; give a short summary only.
- **Read reports efficiently** — use `grep`, `sed`, or `awk` via terminal to extract sections instead of reading whole files. Use `wc -l` + `head` to check size first. Full `read_file` is fine only for small reports (<200 lines).
- **Load only the rule file in scope** — do not read all of `rules/` when the user is only writing a reset; open the relevant topic file.
- **Write single-line, semicolon-chained Tcl** in every `vivado_execute` call — the MCP server runs each call as one atomic command, so multi-line blocks fragment into separate calls and lose shared variable state.
- **Do NOT** use `shell ls`, `shell find`, or `shell glob` to locate files.
- **Do NOT** use Vivado Tcl (`exec cat`, `open`, `read`) to read files. Use `grep`/`sed` via terminal or `read_file` with line ranges.
- **Do NOT** retry a failed Tcl command with different syntax. Report the error and stop or proceed.

---

## Workflow (Autonomous)

**⚠️ Execute steps SEQUENTIALLY. Wait for each Vivado command to complete before the next.**

**⚠️ The workflow is incomplete until (1) generated/updated RTL exists on disk, (2) the
verify step has run if a session is available, and (3)
`vivado_agentic_ai_reports/versal-rtl-coding-guidelines/REPORT.md` is written.** When the
user asked to write or rewrite RTL, invoke the write/edit tool to create the file **before**
narrating or summarizing. REPORT.md is required on **every** path — including when Vivado is
unavailable or verification failed — and must be written before the final chat summary.

```
Versal RTL Coding Guidelines Progress:
- [ ] Step 1: Capture intent (which block + target part) and load the matching rule file
- [ ] Step 2: Generate or rewrite RTL from the golden templates (ACTUAL signal names)
- [ ] Step 3: Self-review against the rule file's checklist
- [ ] Step 4: Verify via MCP — synth_design -lint, then inference check
- [ ] Step 5: Run the embedded advisory workflow to check confirmed anti-patterns
- [ ] Step 6: Fix and re-verify until clean; write REPORT.md, then short summary
```

### Step 1: Capture Intent and Load the Rule File

For an application request, use `references/segment-playbook.md` to choose the
application rule first (for example, packet-processing for a packet parser).
Read supporting topics only for interfaces and constructs actually needed in
that implementation. Move on to writing the requested source before optional
library exploration; the embedded audit follows source creation, not vice versa.

Determine what the user is coding (reset, clock, memory, DSP, FSM, CDC, general, XPM macro,
AXI/interface, timing-driven pipelining, a Versal hard-block interface, a safety/reliability
feature, a security/crypto path, an RF/wide datapath, a video/image pipeline, packet/network
processing, a DSP building block, or a high-speed-serial link) and the
target Versal part. If a Vivado session is active:

```tcl
set part [get_property part [current_project]]; set fam [get_property FAMILY [get_parts $part]]; puts "Part: $part Family: $fam"
```

If `$fam` is not `versal*`, warn the user that the guidelines are Versal-tuned and ask whether to proceed.

**If the user names a market segment or application (5G, radar, SmartNIC, broadcast video,
ADAS, etc.) rather than a low-level construct, first consult
[references/segment-playbook.md](../references/segment-playbook.md)** — it routes the segment →
applications → protocols → recurring RTL modules → the exact rule files to load (always-apply
foundation + segment-specific). Then open each matching `rules/<topic>.md`. For multi-topic
modules (e.g. a RAM with a reset and an FSM), load each relevant file.

**Load every segment-specific rule file listed in the matching playbook row** — e.g. a 5G or
radar datapath loads both `dsp-datapath.md` and `rf-datapath.md`, even when the prompt does
not mention RFdc. Skip only an interface file (`high-speed-io`, `versal-hardblocks`) when the
module clearly has no such interface, and say so in the `Intent` note.

**After selecting the rule files, emit a routing marker** so the decision is auditable and
eval-checkable — print it in the run and include it in the `Intent` note of REPORT.md (the
unnumbered preamble above Section 1):

```
ROUTED_RULES=[cdc.md, memory.md]
```

List exactly the `rules/*.md` (and any `references/*.md`) you loaded, comma-separated inside
the brackets.

### Step 2: Generate or Rewrite RTL

Follow the **✅ golden** template in the rule file, substituting the design's **ACTUAL**
signal, module, and port names — never the example names from the template. If
rewriting existing RTL, preserve the module's port list and behavior; change only the
coding style needed to satisfy the guideline.

**Action:** invoke the write/edit tool to put the RTL on disk now. Do not paste a large
module into chat as the deliverable and stop.

### Step 3: Self-Review Against the Checklist

Once the first requested RTL exists, start the authoring REPORT.md with the actual
interface, loaded-rule marker and required sections. Keep its result IN_PROGRESS
until verification and the advisory gate finish, then update it with their evidence.
This preserves progress if a later tool operation stops; it is not a completed result.

Each rule file ends with a short checklist. Confirm each item against the RTL you wrote
(reset polarity consistent, reset before enable, no async read on RAM, `fsm_encoding`
present, synchronizer flops carry `ASYNC_REG`, no inferred latch, widths matched).

Also check for constructs Vivado synthesis rejects: synthesis attribute values
(`ram_style`, `fsm_encoding`, `ASYNC_REG`, `use_dsp`, ...) must be **literal strings**, never a
parameter — `(* ram_style = RAM_STYLE *)` with a `parameter string` fails elaboration with
`[Synth 8-281]`. To make the style selectable, use a `generate if` with one literal-attributed
declaration per branch.

### Step 4: Verify via MCP (Lint + Inference)

Run this step whenever the Vivado MCP tools are available. If no session is open, **start one
yourself** (`vivado_start`, TCL mode) and add the generated RTL with `read_verilog -sv` — a
non-interactive or unattended run is **not** a reason to skip verification. Skip only when
the Vivado tools are genuinely absent, and record that in Section 3 of REPORT.md.

**4a — Lint** (fast, no full synthesis). **If the optional `rtl-lint` skill is installed,
delegate to it.** It runs `synth_design -lint -file <path>`, parses the result, and writes
its lint artifacts to **`vivado_agentic_ai_reports/rtl-lint/`**. Do **not** re-run or
re-parse lint here — **summarize its result** in Section 3 of this skill's REPORT.md, citing
its report path as the evidence.

Otherwise run lint directly. Use `-file`, never `-name`:

```tcl
file mkdir vivado_agentic_ai_reports/versal-rtl-coding-guidelines; synth_design -lint -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/lint.rpt; puts "lint done"
```

**4b — Inference check** (requires synthesis). Confirm the hardware you intended was
actually inferred. Run synthesis, then check primitive mapping. `synth_design` can run
long — use a generous `timeout_seconds` (e.g. 18000).

```tcl
synth_design -part [get_property part [current_project]]; set rd vivado_agentic_ai_reports/versal-rtl-coding-guidelines; report_utilization -file $rd/inference.rpt; puts "BRAM: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.BRAM.*}]] URAM: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.URAM.*}]] DSP: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}]] LATCH: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]]"
```

Match the counts against intent. The topic-specific verify-Tcl in each rule file checks the
detail that matters (e.g. DSP `AREG/BREG/MREG/PREG`, RAM `RAM_OUTPUT_REGS`, FF control sets).

**⚠️ Do not judge a DSP58/URAM mapping by out-of-context WNS.** In unplaced OOC synthesis a
wide, fully-parallel LUT/carry datapath often shows a *better* estimated WNS than the
methodology-correct DSP58/URAM version, because the estimate carries no placement/cascade
routing. The DSP58/cascade mapping is the correct Versal implementation (area, scalability,
congestion) even when OOC WNS understates it — report area/primitive evidence as the win and
treat OOC WNS as directional only; use post-place timing for an absolute number.

**4c — CDC check (only when the design has more than one clock).** `report_cdc` is
**meaningless unless clocks are defined** — in out-of-context synthesis with no timing
constraints it silently reports nothing, which is a false pass. Before running it, apply the
companion XDC (or create the clocks and mark the domains asynchronous), then check:

```tcl
if {[file exists <companion>.xdc]} { read_xdc <companion>.xdc } else { create_clock -name clk_a -period 10.0 [get_ports clk_a]; create_clock -name clk_b -period 4.0 [get_ports clk_b]; set_clock_groups -asynchronous -group clk_a -group clk_b }; if {[llength [get_clocks -quiet]] < 2} { puts "CDC_STATUS=skipped-single-clock" } else { report_cdc -details -file $rd/cdc.rpt; puts "CDC clocks: [get_clocks -quiet]" }
```
Skip this for single-clock designs (e.g. a plain BRAM) — there is no crossing to check.

### Step 5: Run the Embedded Advisory Gate

Read [the embedded audit workflow](../advisories/AUDIT.md). Set `SKILL` to this
package's `advisories/` directory and run its scanner, candidate review and renderer
on the generated or revised RTL. Do not invoke the standalone advisory skill
unless the caller explicitly requests that compatibility path; in that case use
the requested standalone audit instead of repeating the embedded audit. Never
skip the check because that separate skill is not installed. The 43-advisory
registry and detectors are included here.

Keep the audit itself read-only. Once its report is complete, return to this
authoring workflow to fix confirmed findings within the requested scope. Run the
gate again after a fix. Do not fix raw, unconfirmed scanner candidates.

The embedded engine retains `vivado_agentic_ai_reports/versal-rtl-design-advisories/`
and the existing findings.json schema for compatibility. Cite that report and its
NOT_VERIFIED checks in Section 3 of the authoring report rather than duplicating it.
`gate_pass` means no confirmed HIGH/MEDIUM findings; it does not mean all checks
ran or that functionality/timing was proved. State deferred checks explicitly.

### Step 6: Fix, Re-Verify, and Report

Briefly explain the implemented interface and its important protocol behavior in
the final reply. For a stream block, cover packet/frame boundaries, byte-valid
handling and back-pressure/stall propagation, as applicable. Derive advisory counts
and finding IDs from findings.json instead of recomputing them in prose.

If lint, inference, or advisories flag an issue, return to Step 2, correct the RTL, and
re-run Steps 4–5. When clean — or when verification could not run or could not be made
clean — write `vivado_agentic_ai_reports/versal-rtl-coding-guidelines/REPORT.md` (call the
write tool first), then give a short summary. Never end the run without REPORT.md.

**⚠️ MANDATORY report format — REPORT.md MUST contain these four numbered sections, with
these exact titles, in this order** (see [examples/report-clean.md](../examples/report-clean.md),
[examples/report-violations.md](../examples/report-violations.md),
[examples/report-multitopic.md](../examples/report-multitopic.md)):

```
# Versal RTL Coding Guidelines — REPORT (<module/design>)
**Module:** `<top>`  **Target:** `<part>`  **Date:** <YYYY-MM-DD>
**Outcome:** <one-line pass/fail summary>

## 1. Guidelines Applied
| Topic | Rule(s) | Action |
| ...   | ...     | ...    |

## 2. Generated / Updated Files
- `<path>` — <what was created/changed, with actual port/signal names>

## 3. Verification Evidence
**Lint (`synth_design -lint`):** <result>
**Inference check:**
```<inference counts: BRAM/URAM/DSP/LATCH + topic evidence>```
**Embedded advisory gate:** <HIGH/MEDIUM counts, NOT_VERIFIED count and report path>

## 4. Result
<final pass/fail statement>
```

**These four numbered sections are the required core — keep their titles, numbering, and
order exactly.** You MAY add optional supplementary material, but it must not displace or
renumber the four:
- An **unnumbered `Intent` note** directly under the header block (before Section 1) to state
  the design goal / routing decision.
- A **self-review checklist** — place it inside Section 3, or as an appendix *after* Section 4
  (e.g. `## Appendix: Self-Review`), never as a replacement for one of the four.

Any extra evidence (e.g. a before/after comparison for a rewrite) goes **inside Section 3**.
If a check was not run (no Vivado session, single-clock design), state that explicitly in
Section 3 (e.g. "Inference check: deferred — no active Vivado session") rather than omitting
the section or demoting it to a separate "Deferred Verification" section.

---

## ⚠️ MANDATORY: Design-Specific Code Rules

**All generated RTL MUST use the design's ACTUAL names. NO generic example names from the templates.**

| Rule | ❌ WRONG (template name) | ✅ CORRECT (actual design name) |
|------|-------------------------------|--------------------------------|
| Module name | `module rams_sp_wf` | `module pkt_fifo_ram` |
| Clock | `clk` | `axi_aclk` |
| Reset | `rst` | `axi_aresetn` (active-low → invert in body) |
| Signal | `dout`, `q` | `rx_data_out`, `state_q` |
| Parameters | `[9:0] addr`, `[15:0] di` | `[ADDR_W-1:0] waddr`, `[DATA_W-1:0] wdata` |

The golden templates are **patterns**, not drop-in modules. Adapt names, widths, and
port lists to the user's design while preserving the coding structure that drives correct inference.

---

## Verify Loop — What Each Topic Proves

| Topic | Intended hardware | Verify evidence (Tcl) |
|-------|-------------------|------------------------|
| reset | All pipeline regs one reset type; reset folded into FF | `get_property CONTROL_SETS` / no extra LUT on D pin |
| clocking | Clock enable on FF/BUFG, not gated clock | No `LUT`-gated clock net; `get_property` on `BUFGCE` |
| memory | BRAM/URAM with output register | `RAM_OUTPUT_REGS`, `PRIMITIVE_TYPE =~ BLOCKRAM.*`; zero `REGISTER.LATCH.*` |
| dsp | Full DSP58 packing | `AREG`,`BREG`,`MREG`,`PREG` = 1; `PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*` |
| fsm | Chosen encoding applied | `report_utilization`; synth log FSM-extraction messages (`[Synth 8-*]`) |
| cdc | 2-FF synchronizer kept | `ASYNC_REG=TRUE` on sync flops; flops not merged/optimized |
| general | No latch, matched widths | `REGISTER.LATCH.*` count = 0; no `[Synth 8-327]` width warnings |
| xpm-macros | XPM_* instantiated, library enabled | `get_property XPM_LIBRARIES`; XPM_* cells in `get_cells -hier` |
| interfaces | ready/valid correct, no comb loop | `report_drc` (no comb loop); sim AXI protocol checker |
| timing-driven | Bounded logic levels, retiming-friendly | `report_design_analysis -logic_level_distribution`; `report_timing_summary` |
| versal-hardblocks | Standard AXI to hard block | AXI protocol checker; no soft reimplementation of the hard block |
| safety-reliability | ECC mem, preserved TMR, safe FSM | ECC pins present; `DONT_TOUCH==1` cells kept; safe `default` state; `report_design_analysis -control_sets` |
| security | Keys protected, constant-time | `DONT_TOUCH` on key/zeroize; secret regs single-copy; constant latency in sim |
| rf-datapath | All SSR samples, aligned I/Q, bounded fanout | stream width matches RFdc; `report_high_fanout_nets`; `report_cdc` across gearbox |
| streaming-video | SOF/EOL framing, line buf in BRAM, pixel pipeline | video protocol checker; BRAM for line buffers; DSP for CSC; no pixel drop in sim |
| packet-processing | TKEEP/TLAST honored, pipelined parse, hashed lookup | AXI-Stream checker; bounded logic levels; table in BRAM/URAM; no wide comparator |
| dsp-datapath | DSP58 cascade FIR, pipelined CORDIC/FFT | DSP count ≈ taps/butterflies; bounded logic levels; BRAM for FFT stage/twiddle |
| high-speed-io | Align before use, elastic FIFO crossing, deskew | logic gated on `aligned`/`lane_up`; `report_cdc` clean; framing correct in sim |

---

## Error Handling

| Error | Symptom | Action |
|-------|---------|--------|
| Non-Versal part | `$fam` not `versal*` | Warn that guidelines are Versal-tuned; ask before proceeding |
| No Vivado session | Cannot run verify | If the Vivado MCP tools exist, start a session (Step 4). Only if they are absent: apply guidelines + self-review (Steps 1–3); still write REPORT.md with Section 3 marked "deferred — Vivado not available"; tell user to run verify when a session is available |
| `synth_design -lint` fails to elaborate | `[Synth 8-*]` parse error | If the error is in RTL **this skill generated**, fix it (Step 2) and re-run lint. If it is in the user's existing RTL, hand off to `rtl-elaboration-analysis` if installed, otherwise report the first `[Synth 8-*]` error with file:line. Do not retry a failing Tcl command with altered Tcl syntax |
| Inference mismatch | RAM→LUTRAM, mult→fabric, latch inferred | Return to Step 2; apply the rule file's golden pattern; re-verify |
| Synthesis timeout | `synth_design` exceeds timeout | Increase `timeout_seconds` (e.g. 18000) or verify on a smaller unit under test |

---

## Validation

```tcl
if {[file exists "vivado_agentic_ai_reports/versal-rtl-coding-guidelines/REPORT.md"]} { puts "✓ REPORT.md generated" }
```

Success: generated/updated RTL exists on disk, follows the golden templates with actual
design names, passes `synth_design -lint`, infers the intended primitives, and produces
zero confirmed HIGH/MEDIUM advisory findings, with unverified checks and functional-validation limits disclosed.

---

## References

- **UG1387** — Versal Adaptive SoC Hardware, IP, and Platform Development Methodology (RTL Coding Guidelines, Resets, Clocking, Inference)
- **UG949** — UltraFast Design Methodology (Control Signals and Control Sets, Resets, RAM/DSP performance, high-fanout)
- **UG901** — Vivado Synthesis (HDL Coding Techniques: RAM/ROM/FSM/FF templates, `fsm_encoding`, `ASYNC_REG`, `RAM_STYLE`)
- **AM004** — Versal DSP58 Architecture Manual (register packing, pattern detect)
- **UG895 / UG974** — Using Xilinx Parameterized Macros / Vivado UltraScale Libraries (XPM_MEMORY/FIFO/CDC)
- **UG903** — Using Constraints (RTL ↔ XDC pairing for CDC, false-path, multicycle, max_delay)
- **UG1037 / AXI protocol** — AXI4 / AXI4-Lite / AXI4-Stream ready-valid handshake rules
- **PG313 / UG1273 / PG347 / PG353 / PG346** — NoC / AI Engine / DDRMC / GT / PCIe-CPM hard-block interfaces
- Optional related skills (used when installed): `rtl-lint`, `rtl-elaboration-analysis`
