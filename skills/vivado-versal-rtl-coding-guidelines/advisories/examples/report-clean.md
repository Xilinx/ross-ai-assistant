<!-- Copyright (C) 2026 AMD; SPDX-License-Identifier: MIT -->
# Versal RTL Design Advisories Report

**Design:** n/a
**Part:** xcvc1902-vsva2197-2MP-e-S
**Generated:** 2026-10-09T21:31:16Z
**Inputs:** 3 source file(s); synthesized design: no; placed design: no

## Gate: PASS

0 HIGH, 0 MEDIUM, 0 LOW findings. The gate passes only with zero HIGH and zero MEDIUM findings.

| Status | Checks |
|---|---:|
| FINDING | 0 |
| PASS | 25 |
| SKIPPED | 8 |
| NOT_VERIFIED | 10 |

10 check(s) could not be verified with the inputs provided; they are listed under *Not verified* with what each one needs. NOT_VERIFIED is not a pass.

## Findings

No findings. Every applicable check either passed or is listed as not verified.

## Check status

| ID | Category | Severity | Status | Note |
|---|---|---|---|---|
| VRDA-D1 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D2 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D3 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D4 | DSP inference | MEDIUM | NOT_VERIFIED | needs designer intent; no evidence recorded |
| VRDA-D5 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D6 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D7 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D8 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D9 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D10 | DSP inference | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-C1 | DSPCPLX cascade | HIGH | SKIPPED | not applicable: no complex multiplies or DSPCPLX in the design |
| VRDA-C2 | DSPCPLX cascade | MEDIUM | SKIPPED | not applicable: no complex multiplies or DSPCPLX in the design |
| VRDA-C3 | DSPCPLX cascade | HIGH | SKIPPED | not applicable: no complex multiplies or DSPCPLX in the design |
| VRDA-C4 | DSPCPLX cascade | MEDIUM | SKIPPED | not applicable: no complex multiplies or DSPCPLX in the design |
| VRDA-C5 | DSPCPLX cascade | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-M1 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M2 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M3 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M4 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M5 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M6 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M7 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M8 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M9 | Memory inference | LOW | PASS | checked in RTL; no matching code |
| VRDA-A1 | Carry chain / arithmetic | HIGH | PASS | checked in RTL; no matching code |
| VRDA-A2 | Carry chain / arithmetic | MEDIUM | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-S1 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S2 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S3 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S4 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S5 | Coding style | MEDIUM | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-S6 | Coding style | LOW | PASS | checked in RTL; no matching code |
| VRDA-S7 | Coding style | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-S8 | Coding style | LOW | PASS | checked in RTL; no matching code |
| VRDA-T1 | Timing / constraints | HIGH | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-T2 | Timing / constraints | HIGH | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-T3 | Timing / constraints | MEDIUM | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-T4 | Timing / constraints | MEDIUM | NOT_VERIFIED | needs a placed design |
| VRDA-T5 | Timing / constraints | MEDIUM | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-T6 | Timing / constraints | MEDIUM | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-B1 | BRAM safety | HIGH | NOT_VERIFIED | needs a synthesized design (run synthesis and post_synth_checks.tcl) |
| VRDA-G1 | UltraScale+ to Versal migration | HIGH | SKIPPED | not applicable: the design is not an UltraScale+ migration |
| VRDA-G2 | UltraScale+ to Versal migration | HIGH | PASS | checked in RTL; no matching code |

## Not verified

- **VRDA-D4** Fabric-only arithmetic without a use_dsp control: needs designer intent; no evidence recorded.
- **VRDA-A2** Carry chains dominate the critical paths: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-S5** Control-set explosion in a replicated design: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-T1** Unpipelined path to a hard block across the device: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-T2** Debug cores or DONT_TOUCH on high-fanout nets during timing closure: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-T3** I/O delays that ignore an inserted clock buffer: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-T4** Wide buses causing routing congestion: needs a placed design.
- **VRDA-T5** High-fanout reset without DIRECT_RESET: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-T6** LOC-constrained registers clocked through an inserted buffer: needs a synthesized design (run synthesis and post_synth_checks.tcl).
- **VRDA-B1** Cascaded, initialized block RAM not validated before hardware: needs a synthesized design (run synthesis and post_synth_checks.tcl).

## Candidate review

0 automated candidate(s) reviewed: 0 confirmed, 0 rejected; 0 finding(s) added by manual review.

---
Generated by the vivado-versal-rtl-design-advisories skill. Advisory IDs (VRDA-xx) are stable; see each resolution guide for the full fix procedure.
