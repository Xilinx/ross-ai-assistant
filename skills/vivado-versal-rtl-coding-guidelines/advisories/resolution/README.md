<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Versal RTL Design Advisories: Resolution Guides

One guide per advisory in `../references/advisories.yaml` (the registry). The report links each
finding to its guide. Every guide has the same sections:

| Section | Content |
|---------|---------|
| `## Root Cause` | Why the pattern fails or costs QoR on Versal |
| `## Detection` | What the scanner or the post-synthesis check looks for |
| `## Before` / `## After` | Minimal failing code and the fixed code (`verilog`, `systemverilog`, `vhdl` or `cpp` blocks) |
| `## Validation` | One `tcl` block to run on the synthesized design, plus what to look for |
| `## References` | Public AMD documents only (UG, AM, PG numbers with section names) |

Guides are customer-facing: no CR, TSR or Jira identifiers, no internal parameters.

## DSP58 inference

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-D1 | HIGH | Pattern detect coded as if/else instead of an equality expression | [dsp-pattern-detect](dsp-pattern-detect.md) |
| VRDA-D2 | HIGH | Complex multiply split into separately registered real products | [dsp-complex-mult-split](dsp-complex-mult-split.md) |
| VRDA-D3 | MEDIUM | Conditional product negation expected to use the DSP58 NEGATE port | [dsp-negate-port](dsp-negate-port.md) |
| VRDA-D4 | MEDIUM | Fabric-only arithmetic without a use_dsp control | [dsp-use-dsp-control](dsp-use-dsp-control.md) |
| VRDA-D5 | HIGH | Inferred and instantiated DSPs mixed in one cascade | [dsp-mixed-cascade](dsp-mixed-cascade.md) |
| VRDA-D6 | HIGH | DSP58 P output fed back to C with PREG disabled | [dsp-preg-feedback](dsp-preg-feedback.md) |
| VRDA-D7 | MEDIUM | Counter wider than 48 bits forced into a single DSP | [dsp-wide-counter](dsp-wide-counter.md) |
| VRDA-D8 | MEDIUM | Adder or accumulator forced into a DSP without a functional check | [dsp-adder-mapping](dsp-adder-mapping.md) |
| VRDA-D9 | MEDIUM | Constant DSP INT8 operands without keep | [dsp-int8-constants](dsp-int8-constants.md) |
| VRDA-D10 | MEDIUM | HLS DSP58 intrinsic operand wider than the DSP port | [hls-dsp-width](hls-dsp-width.md) |

## DSPCPLX (complex multiply)

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-C1 | HIGH | Complex multiply output not registered | [dspcplx-output-register](dspcplx-output-register.md) |
| VRDA-C2 | MEDIUM | Narrow DSPCPLX removed by optimization | [dspcplx-dont-touch](dspcplx-dont-touch.md) |
| VRDA-C3 | HIGH | keep_hierarchy on a DSPCPLX module | [dspcplx-keep-hierarchy](dspcplx-keep-hierarchy.md) |
| VRDA-C4 | MEDIUM | DSPCPLX cascade with an undriven or logic-driven C port | [dspcplx-cascade-c-port](dspcplx-cascade-c-port.md) |
| VRDA-C5 | MEDIUM | HLS complex DSP chain without the cascade class | [hls-dspcplx-cascade](hls-dspcplx-cascade.md) |

## Memory: UltraRAM, block RAM and LUTRAM

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-M1 | HIGH | Cascaded UltraRAM with too little read latency | [uram-cascade-latency](uram-cascade-latency.md) |
| VRDA-M2 | MEDIUM | Asymmetric RAM whose size exceeds 32-bit arithmetic | [asym-ram-depth](asym-ram-depth.md) |
| VRDA-M3 | HIGH | UltraRAM with byte-write enables coded as read-first or write-first | [uram-write-mode](uram-write-mode.md) |
| VRDA-M4 | HIGH | Same-address read and write on a true dual-port UltraRAM | [uram-simultaneous-rw](uram-simultaneous-rw.md) |
| VRDA-M5 | HIGH | True dual-port UltraRAM not coded as NO_CHANGE | [uram-tdp-no-change](uram-tdp-no-change.md) |
| VRDA-M6 | MEDIUM | Multi-URAM memory with no RAM_DECOMP attribute | [uram-decomp-area](uram-decomp-area.md) |
| VRDA-M7 | MEDIUM | UltraRAM read and write paths with different enable or reset | [uram-write-first-mismatch](uram-write-first-mismatch.md) |
| VRDA-M8 | MEDIUM | Memory write data computed from the same memory read | [ram-feedback](ram-feedback.md) |
| VRDA-M9 | LOW | Shallow memory forced into block RAM | [shallow-ram-style](shallow-ram-style.md) |

## Carry chains and arithmetic

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-A1 | HIGH | Legacy CARRY4 or CARRY8 instantiated | [carry-chain-legacy](carry-chain-legacy.md) |
| VRDA-A2 | MEDIUM | Carry chains dominate the critical paths | [carry-lookahead-depth](carry-lookahead-depth.md) |

## Coding style

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-S1 | MEDIUM | Counter increment placed after the wrap check instead of in else | [vhdl-counter-else](vhdl-counter-else.md) |
| VRDA-S2 | MEDIUM | Very large FSM left on automatic encoding | [fsm-large-encoding](fsm-large-encoding.md) |
| VRDA-S3 | MEDIUM | Control register with no initial value and no reset | [reg-init-reset](reg-init-reset.md) |
| VRDA-S4 | MEDIUM | Same module name defined in more than one source | [duplicate-module-names](duplicate-module-names.md) |
| VRDA-S5 | MEDIUM | Control-set explosion in a replicated design | [control-set-threshold](control-set-threshold.md) |
| VRDA-S6 | LOW | FSM coded as a single clocked process | [fsm-process-style](fsm-process-style.md) |
| VRDA-S7 | MEDIUM | HLS function with conditional outputs and no INLINE or PIPELINE | [hls-inline-latch](hls-inline-latch.md) |
| VRDA-S8 | LOW | VHDL address width that collapses to a null range for depth 1 | [vhdl-depth1-addr](vhdl-depth1-addr.md) |

## Timing closure

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-T1 | HIGH | Unpipelined path to a hard block across the device | [pipeline-long-paths](pipeline-long-paths.md) |
| VRDA-T2 | HIGH | Debug cores or DONT_TOUCH on high-fanout nets during timing closure | [debug-cores-closure](debug-cores-closure.md) |
| VRDA-T3 | MEDIUM | I/O delays that ignore an inserted clock buffer | [io-delay-bufgce](io-delay-bufgce.md) |
| VRDA-T4 | MEDIUM | Wide buses causing routing congestion | [wide-bus-congestion](wide-bus-congestion.md) |
| VRDA-T5 | MEDIUM | High-fanout reset without DIRECT_RESET | [reset-fanout-direct-reset](reset-fanout-direct-reset.md) |
| VRDA-T6 | MEDIUM | LOC-constrained registers clocked through an inserted buffer | [loc-bufg-insertion](loc-bufg-insertion.md) |

## Block RAM hardware safety

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-B1 | HIGH | Cascaded, initialized block RAM not validated before hardware | [bram-hardware-safety](bram-hardware-safety.md) |

## UltraScale+ to Versal migration

| ID | Severity | Advisory | Guide |
|----|----------|----------|-------|
| VRDA-G1 | HIGH | Migrated design limited by carry chains on critical paths | [migration-lookahead-paths](migration-lookahead-paths.md) |
| VRDA-G2 | HIGH | UltraScale+ primitives instantiated in Versal RTL | [migration-usplus-primitives](migration-usplus-primitives.md) |

## Validation block conventions

The Validation block must run without errors on any synthesized design, including one where
the flagged code is absent or already fixed, so the same block works for the baseline and for
the fixed design:

- When the check is about one register, memory or instance, the block starts with
  `set target {<example name>}   ;# ... from the finding`. The agent replaces the example
  name with the name from the finding; the rest of the block uses `${target}`.
- Every `get_cells`, `get_nets`, `get_pins`, `get_ports` and `get_files` call uses `-quiet`.
- Narrow a cell list with `filter $cells {...}`, and guard each `report_*` command that takes
  objects with `if {[llength $cells]} { ... }`. Store the query in a variable first; never pass
  an inline `[get_cells ...]` to `-cells`, `-from`, `-to` or `-through`.
- Do not synthesize a module by name or depend on names that only exist in the guide's
  example.

## Adding an advisory

1. **Registry.** Add an entry to `../references/advisories.yaml` in its category block with
   the next free ID (`VRDA-<letter><n>`), `severity`, `applies_when`, `detect_mode`,
   `detect_rule`, `look_for`, `explanation`, a one-line `fix`, `public_refs` (AMD documents
   only). Add `dedupe_with` when another advisory can flag the
   same location.
2. **Detection.** For `rtl` or `hls` checks, add the rule named by `detect_rule` to
   `../scripts/scan_rtl.py` (`RULES` table), with a positive and a near-miss negative. For
   `synth` checks, add a `vrda::<detect_rule>` proc to `../scripts/post_synth_checks.tcl` and
   call it from the entry point. `context` and `impl` checks need no detector; the agent
   records them as context checks.
3. **Guide.** Copy the closest existing guide to `<descriptive-name>.md`, keep the six
   sections, and set the registry `guide` field to it. Follow the validation conventions above.
4. **Traceability.** Internal source identifiers are kept in the standalone
   advisory skill, not in this package.
5. **Tests.** Add the positive and negative lines to the matching fixture under
   `tests/vivado-versal-rtl-design-advisories/rtl-advisory-fixtures/inputs/` and update that
   case's answer key and golden counts.
6. **Check.** Run `python3 ../scripts/validate_registry.py`. It fails on schema errors, a
   missing rule or Tcl proc, a guide without the six sections or a `tcl` Validation block,
   a guide whose Before code does not trigger the rule (or whose After code still does),
   internal identifiers in a guide, and registry/traceability disagreement.

Make these changes in the skill's source checkout, never in an installed copy. To try a
proposal first, copy the skill to a scratch directory with `cp -rL` (installed skills are
often symlinks, and a plain `cp -r` of a symlink copies the link, not the files), apply the
changes there, and run that copy's `scripts/validate_registry.py`.
