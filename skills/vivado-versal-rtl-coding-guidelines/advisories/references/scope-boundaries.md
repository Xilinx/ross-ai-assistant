<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Scope boundaries

This skill owns the 43 Versal design advisories in `advisories.yaml`: patterns specific to the
Versal architecture (DSP58, DSPCPLX, URAM288E5, RAMB36E5, LOOKAHEAD8, Versal hard blocks) or to
UltraScale+ to Versal migration, where AMD has seen the pattern cause inference, timing or
hardware failures. It does not reimplement general-purpose checks that sibling skills already
own. When a request is outside this list, hand it off.

## Hand-offs

| Topic | Owner | Why it is not here |
|---|---|---|
| Generic RTL lint: undriven or unused signals, width mismatches, inferred latches, combinational loops, naming | `vivado-rtl-lint` | Device-independent; the Vivado linter already reports it |
| `report_methodology` and TIMING-* / SYNTH-* methodology checks, constraint quality, clock definitions | `vivado-timing-methodology-checks` | UG906 checks on any device |
| Elaboration errors, hierarchy, black boxes, missing modules | `vivado-rtl-elaboration-analysis` | Precondition for this skill, not an advisory |
| Writing new or revised Versal RTL | `vivado-versal-rtl-coding-guidelines` | That skill authors code; this skill is its acceptance gate |
| Per-module control-set fragmentation and CONTROL_SET_REMAP fixes | `vivado-analyze-control-sets` | Detailed post-opt analysis and constraint generation |
| Placement and routing congestion analysis | `vivado-congestion-analysis` | Needs a placed or routed design and its reports |
| Timing closure on an implemented design | `vivado-versal-timing-closure` | Implementation-stage optimization |

## Overlaps and how they are resolved

Some advisories touch topics a sibling also covers. In each case this skill reports only the
Versal-specific angle and points to the sibling for the general analysis.

| Advisory | Sibling | This skill reports | Sibling reports |
|---|---|---|---|
| VRDA-S3 (control register without INIT or reset) | `vivado-rtl-lint` | Only state, valid, busy, count and flag registers, with the Versal power-up consequence | All uninitialized registers and lint rules |
| VRDA-S6 (single-process FSM) | `vivado-rtl-lint` | FSM structure that affects Versal FSM extraction and encoding | General coding-style lint |
| VRDA-S5 (more than 10,000 control sets) | `vivado-analyze-control-sets` | A single design-level threshold flag with a coding fix | Per-module fragmentation and remap constraints |
| VRDA-T2 (debug cores, DONT_TOUCH on high-fanout nets) | `vivado-timing-methodology-checks` | Closure blockers specific to replication and global-buffer insertion | Methodology violations in general |
| VRDA-T4 (wide-bus congestion) | `vivado-congestion-analysis` | NOT_VERIFIED unless the user provides congestion evidence | The congestion analysis itself |

## Duplicates inside this skill

Three pairs of advisories describe the same problem from two angles. The registry links them
with `dedupe_with`, and the renderer reports one finding per location, keeping the
higher-severity ID:

| Pair | Kept when both match |
|---|---|
| VRDA-M3 / VRDA-M5 (UltraRAM write mode) | the HIGH one; ties go to registry order (M3) |
| VRDA-A1 / VRDA-G2 (legacy carry primitives) | A1 (registry order; both HIGH) |
| VRDA-A2 / VRDA-G1 (carry-dominated critical paths) | G1 (HIGH) in migrated designs |

## Inputs this skill accepts

- Verilog, SystemVerilog and VHDL sources (all advisories that have an RTL rule).
- HLS C++ only for VRDA-D10, VRDA-C5, VRDA-M4 and VRDA-S7. Other HLS questions go to the HLS
  skills.
- A synthesized design (open in Vivado or a `.dcp`) for the synthesis checks.
- Target parts: Versal only. Other parts are flagged and the skill stops.
