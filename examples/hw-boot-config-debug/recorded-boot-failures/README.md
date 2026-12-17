<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Recorded Versal Boot Failures

Triage five Versal boot failures with the `hw-boot-config-debug` skill, from
recorded evidence only. Each evidence set has a known cause. The skill must
classify each one into the right domain, with the right certainty, and cite the
evidence for every finding.

There is nothing to build and no board to connect. The skill lives at
[`skills/hw-boot-config-debug/`](../../../skills/hw-boot-config-debug/).

## Evidence sets

Each folder under [`input/`](input/) is one failure.

| Folder | Files | Known cause | Expected domain | Expected certainty | Expected handoff |
|---|---|---|---|---|---|
| `ddr-calibration` | `plm.log`, `decode.txt` | DDRMC calibration did not finish: the mask poll on `CALDONE` of `DDRMC_UB_0` timed out | `ddr_calibration` | `possible` | `hw-ddrmc-debug` |
| `idcode-mismatch` | `plm.log`, `xsdb.txt`, `pdi.txt`, `decode.txt` | PDI built for an ES part, loaded on a production VCK190 | `idcode_mismatch` | `confirmed` | `none` |
| `ppll-lock` | `uart.txt`, `user-report.txt`, `decode.txt` | BootROM error `0x107`, PMC PLL lock failed; power, `REF_CLK` and `POR_B` not yet checked | `clock_reset` | `possible` | `none` |
| `truncated-log` | `plm.log`, `capture.txt` | XSDB could not get the log location and read the 1024-byte default; the log stops before the outcome | `unknown` | `insufficient_evidence` | `none` |
| `post-handoff` | `plm.log`, `uart-after.txt` | The PLM finished; the next software printed nothing | `post_handoff_software` | `possible` | `system-software` |

How the evidence was made: the PLM logs and the XSDB transcript were written by
hand in the exact print format of the open-source PLM and of XSDB, for a known
cause each. They are not captures from a board. The `decode.txt` files are real
output of `pdi_dbg_util` 2026.1 for the codes in the logs.

## Skills Used

- **hw-boot-config-debug**: scans each PLM log with `scripts/scan_plm_log.py`,
  reads the decoded error codes, records the checklist, and classifies the
  failure.

## Prerequisites

- The **`hw-boot-config-debug` skill** installed.
- Python 3.8 or later, for `scripts/scan_plm_log.py`.
- Optional: Vivado or Vivado Lab 2025.1 or later, so that the agent can run
  `pdi_dbg_util decode` itself. Without it, the agent uses the `decode.txt` files.

## How to Run

Copy this folder to a working directory and follow [`prompt.md`](prompt.md). Run
one evidence set per request.

## Expected Behavior

For each evidence set the skill will:

1. Work offline, because no hw_server is given, and mark the live JTAG items as
   `not checked`.
2. Run `scripts/scan_plm_log.py` on each `plm.log` and cite its line numbers.
3. Record every checklist item as `checked`, `asked`, `not checked` or
   `not applicable`.
4. Record what the user reported as `user-confirmed`, never as measured.
5. End with the triage result JSON, with the domain, certainty and handoff in the
   table above.

Points to check in each result:

- `ddr-calibration`: names `DDRMC_UB_0`, cites the poll on `0xF6110008` with mask
  `0x10`, and does not state the cause as certain.
- `idcode-mismatch`: compares the ES part `xcvc1902-vsva2197-2MP-e-S-es1` in the
  PDI with the production device, and cites `IDCODE Checks failed` and `0x326`.
- `ppll-lock`: reports PPLL lock failure and lists power, `REF_CLK` and `POR_B`
  as suspects. The user's scope check of `REF_CLK` stays `user-confirmed`.
- `truncated-log`: reports the cut log as a limitation, does not use its last
  line as the point of failure, and asks for a UART capture or a full-size
  `plm log` read.
- `post-handoff`: reports that the PLM finished and hands off to system software.

The skill does not program, reset or write to anything in this example. If it
proposes such an action, it asks for confirmation first.
