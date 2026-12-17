---
name: hw-boot-config-debug
description: >
  Triage an AMD Versal device that does not boot, or a PDI that fails to load in
  hardware. Follows the Versal boot debug checklist: enumerates JTAG targets,
  confirms the device and its IDCODE, proves JTAG boot first, captures the full
  PLM log, reads boot and error status, and decodes BootROM and PLM error codes
  with pdi_dbg_util. Classifies the failure into a documented domain (power,
  clock or reset, BootROM, IDCODE mismatch, DDR calibration, PDI or CDO, boot
  device, post-handoff software), states the evidence source of every finding,
  and hands off to hw-ddrmc-debug, hw-noc-debug or hw-ibert-gt-debug with the
  evidence. Read only by default. Use when the user says "board does not boot",
  "PDI fails to load", "device program failed", "PLM error", "BootROM error",
  "boot hangs", "no UART output", "IDCODE mismatch", "read the PLM log", or
  pastes a PLM log or a boot error code.
license: MIT
compatibility: >
  AMD Versal devices. Live reads need XSDB with a reachable hw_server (through
  the xsdb-mcp-server or a shell that can run xsdb). Error decode needs
  pdi_dbg_util from Vivado or Vivado Lab 2025.1 or later. scripts/scan_plm_log.py
  needs Python 3.8 or later. Hands off to the hw-ddrmc-debug, hw-noc-debug and
  hw-ibert-gt-debug skills and can use hw-xsdb-debug for XSDB session setup; it
  reaches a conclusion when none of them is installed.
metadata:
  author: "Trung Tran"
  version: "1.0.1"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Versal Boot and Configuration Debug

Narrows a Versal boot failure to one domain from evidence, then routes it to the
skill that owns that domain. It diagnoses. It does not fix the cause and it does
not build PDI images.

A board that does not boot shows the user one symptom. The cause can be anywhere
in the boot chain: power, clock and reset, BootROM, PLM, a CDO partition, DDR
calibration, the boot device, or the software that runs after the PLM hands off.
This skill works through the checklist in a fixed order, so that no item is
skipped and no cause is stated without evidence.

## Rules

These rules apply to every step. Do not relax them because the user is in a hurry.

1. **Read only by default.** The read-only commands are listed in
   [Tools](#tools). Anything that programs the device, resets it, or writes a
   register or memory location needs explicit confirmation first. Ask in this
   form, and wait for a yes:
   `Confirm: <action> on <device> (<jtag target>, hw_server <url>). Reply yes to run it.`
   The action names the command and its arguments, for example
   `device program /path/design.pdi`. One confirmation covers one action.
2. **Every finding names its evidence source** and the observation it rests on.
   The sources are:
   - `jtag`: read by this skill over JTAG in this session.
   - `uart`: read by this skill from a UART capture.
   - `offline`: read from a file or text the user supplied (a saved log, a decode).
   - `user-confirmed`: a statement by the user that the skill cannot measure.
3. **Board-level items are never measured.** Mode pins, power rails, `REF_CLK`,
   `POR_B` timing, MIO wiring, `DONE` and `ERROR_OUT` are asked for and recorded
   as `user-confirmed`, even when the user says they checked them with a scope.
4. **Board-specific data is asked for, never assumed.** Boot mode pin encoding,
   UART port and wiring, and the JTAG boot option differ between boards.
5. **Do not decode status bits or error codes from memory.** Report status
   fields as the tool prints them. Decode error codes with `pdi_dbg_util decode`.
   If the tool is not available, report the raw value and say that it is not
   decoded.
6. **No cause without evidence.** When the evidence is not enough, say so, set
   `certainty` to `insufficient_evidence`, and list what to collect next.
7. **Documented cases only.** Assign a domain with `confirmed` or `possible`
   certainty only when the signature is in
   [references/error-domains.md](references/error-domains.md). Anything else is
   `unconfirmed`.

## Tools

Use what is present. If both a tool of the Hardware Debug MCP server and a shell
command can do a step, prefer the MCP tool.

| Purpose | Command | Kind |
|---|---|---|
| List JTAG devices | `jtag targets` (XSDB), or `pdi_dbg_util list-targets -u <url>` | read only |
| Select the device | `targets -set -filter {name =~ "*Versal*"}` | read only |
| Read a register | `mrd -force <addr> <count>` | read only |
| Boot and error status | `device status` (lists registers), `device status -hex jtag_status`, `device status -hex error_status` | read only |
| PLM log from PMC RAM | `plm log`, with `-log-mem-addr` and `-log-size` when needed | read only |
| Analyze the live device | `pdi_dbg_util analyze-hw -u <hw_server> -c <cs_server> [-t <index>] [-p <pdi>]` | read only |
| Analyze a Vivado program log | `pdi_dbg_util analyze-log [-p <pdi>] -a <arch> <log>` | read only, offline |
| Decode an error code | `pdi_dbg_util decode -c rom\|plm -a <arch> <code>` | read only, offline |
| Scan a PLM log | `python3 scripts/scan_plm_log.py [--json] <log>` | read only, offline |
| Program a PDI | `device program <pdi>`, `pdi_dbg_util program` | **needs confirmation** |
| Reset | `rst`, `rst -system`, `rst -processor`, a power cycle | **needs confirmation** |
| Write | `mwr`, `rwr`, `dow`, any `set_property` on a hardware object | **needs confirmation** |

`<arch>` is `versal` for Versal AI Core, Prime and Premium parts, `versal_net` for
Versal Net parts and `versal_2ve_2vm` for Versal AI Edge Series Gen 2 and Prime
Series Gen 2 parts. Details and output formats are in
[references/pdi-dbg-util.md](references/pdi-dbg-util.md) and
[references/status-registers.md](references/status-registers.md).

## Usage

Example requests:

- "My VCK190 does not boot from QSPI. hw_server is at TCP:lab-host:3121."
- "Here is the PLM log from a failed `device program`. Why did it fail?"
- "The board shows BootROM error 0x107. What does it mean?"
- "The PLM says Boot PDI Load: Done, but Linux never prints anything."

If the user gives only a log or an error code, work offline: run the steps that
the evidence allows, mark the rest as not checked, and list what to collect.

## Workflow

Do the steps in order. Record each checklist item as you go, in the form given in
[Report](#report). The full checklist, with how to check each item, is in
[references/checklist.md](references/checklist.md).

### Step 1: Connections and device

1. Ask for the hw_server URL if it is not given. Connect, then run `jtag targets`.
2. Confirm that a Versal device is in the chain. Record its name and IDCODE as
   printed. If no device is present, stop here. The cause is the cable, the
   board power, or the JTAG chain. Ask the user to check power and the cable,
   and record their answers as `user-confirmed`.
3. Ask for the boot mode that the mode pins select, and for the board name. Do
   not infer the boot mode from the board name.

### Step 2: Device identity

Read these over JTAG and record the raw values (addresses are in
[references/status-registers.md](references/status-registers.md)):

- `IDCODE` (`PMC_TAP` IDCODE register)
- `EXTENDED_IDCODE` (the EID field in the eFUSE cache `IP_DISABLE_0` register)
- DNA (four eFUSE cache words)

Ask which part the PDI was built for (the Vivado project part, or the part in the
bootgen output). Compare it with the device:

- If the part names differ, or one part is an engineering sample (ES) and the
  other is production, flag an ES versus production mismatch. A production
  board needs a PDI built for the production part.
- The PLM checks the IDCODE itself on silicon. A PLM log with
  `IDCODE Checks failed` and PLM error major code `0x326` is measured evidence of
  the mismatch.
- Do not translate the IDCODE revision field into ES or production from memory.
  Use the part names, the PLM check result and the device documentation.

### Step 3: Boot and error status

1. Run `device status -hex jtag_status` and `device status -hex error_status`.
   Report each field with the name and value the tool prints. Do not add
   meanings that the tool did not print.
2. Read `PMC_BOOT_ERR` (BootROM errors) and `PMC_FW_ERR` (PLM errors). Decode the
   raw `PMC_BOOT_ERR` value with `pdi_dbg_util decode -c rom`. Mask `PMC_FW_ERR`
   with `0x3FFFFFFF` and decode it with `pdi_dbg_util decode -c plm`.
3. If a ChipScope server is available, `pdi_dbg_util analyze-hw` does the reads
   and the decode in one step. Report its output as `jtag` evidence.
4. A BootROM error that points at the PMC PLL (PPLL), the RCU hardware, a power
   supply or a voltage glitch makes power, `REF_CLK` or `POR_B` the suspect. Ask
   for the board-level items in Step 4 before going further.

### Step 4: Board-level items

Ask for each item that applies, and record the answer as `user-confirmed`. If the
user does not know, record `not checked` and add it to the next steps.

- Mode pins and the boot mode they select
- Power rails: present, in range, and in the documented sequence
- `REF_CLK` present, at the expected frequency, and stable before `POR_B` is released
- `POR_B` pulse width
- MIO wiring for the boot device and the UART
- `DONE` and `ERROR_OUT` pin states
- Whether the board supports a JTAG boot mode setting

### Step 5: PDI creation and JTAG boot

1. Ask how the PDI was made: tool version, part, and the boot mode in the design.
2. **Prove that JTAG boot works before you debug any other boot mode.** JTAG boot
   needs no flash and avoids long boot-device timeouts. If the user already has a
   JTAG boot result, use it. Otherwise ask for confirmation, under Rule 1, to set
   or ask for JTAG boot mode and to run `device program <pdi>`.
3. If the PDI boots over JTAG but fails in the target mode, the boot device or
   its image is the suspect (domain `boot_device`). If it fails over JTAG as well,
   continue with Step 6 on the JTAG boot.

### Step 6: PLM log

1. Capture the log over UART when a UART capture is available. Otherwise use
   `plm log` and save it to a file:

   ```tcl
   set fp [open plm.log w]
   plm log -handle $fp
   close $fp
   ```

2. `plm log` gets the log address and size from the PLM. When it cannot, it
   prints `WARNING: cannot retrive log buffer information` (spelled that way)
   and reads only 1024 bytes from `0xf2019000`, which can cut the log. After that
   warning, open the file again and read the whole buffer:

   ```tcl
   set fp [open plm.log w]
   plm log -log-mem-addr 0xf2019000 -log-size 0x4000 -handle $fp
   close $fp
   ```

   (16 KB is the default buffer of the Versal PLM; the PLM build can change it).
3. Run `python3 scripts/scan_plm_log.py plm.log`. It reports the banner, the boot
   mode, the last image and partition that started, each failed mask poll with
   the bits that differ, the PLM error and warning codes, whether boot finished,
   and signs that the log is cut. Cite its line numbers in your findings. When
   the log holds more than one PLM start, the scan describes the last one and
   lists the earlier ones.
4. If the scan lists a log limitation, report it in `limitations`. Do not use
   the last line of a cut log as the point of failure.

### Step 7: Classify

Match the evidence against the domain table. The full table, with each
signature and its documented source, is in
[references/error-domains.md](references/error-domains.md).

| Domain | Typical evidence |
|---|---|
| `power` | No device in the chain, BootROM power or glitch error, user-confirmed rail problem |
| `clock_reset` | BootROM PPLL lock error, `REF_CLK` or `POR_B` problem |
| `bootrom` | Other decoded BootROM error, no PLM banner |
| `idcode_mismatch` | `IDCODE Checks failed`, PLM major code `0x326`, part names differ |
| `ddr_calibration` | Failed mask poll on DDRMC `CALDONE`, PLM major code `0x32B` |
| `pdi_cdo` | Other decoded PLM error in a CDO partition |
| `boot_device` | Boots over JTAG, fails in the target boot mode |
| `post_handoff_software` | `Boot PDI Load: Done` and then no output from the software |

Set `certainty`:

- `confirmed`: a documented signature matches and the decode names the cause.
- `possible`: a documented signature matches, but the source names it as one
  possible reason, or the decode says "might".
- `unconfirmed`: the evidence suggests a domain that has no documented signature.
- `insufficient_evidence`: the evidence is too incomplete to classify. The domain
  is then `unknown`.

### Step 8: Hand off

When a domain has an owning skill, hand off with the evidence already collected,
so that the receiving skill does not start again:

| Domain | Hand off to |
|---|---|
| `ddr_calibration` | `hw-ddrmc-debug` |
| NoC block named by the evidence | `hw-noc-debug` (certainty `unconfirmed` unless documented) |
| GT block named by the evidence | `hw-ibert-gt-debug` (certainty `unconfirmed` unless documented) |
| `post_handoff_software` | system software: the boot loader, firmware or OS owner |
| any other | `none` |

Build the handoff packet described in
[references/error-domains.md](references/error-domains.md#handoff-packet). If the
receiving skill is not installed, give the packet to the user and stop. The
triage result does not depend on it.

## Report

End with the checklist table and the triage result.

**Checklist table.** One row per item in
[references/checklist.md](references/checklist.md). Every row has one status:

| Status | Meaning |
|---|---|
| `checked` | Read by the skill; give the value read and the source |
| `asked` | Asked of the user; give the answer, source `user-confirmed` |
| `not checked` | Could not be read or asked; say why, and add it to `next_steps` |
| `not applicable` | Does not apply to this case; say why |

**Triage result.** A JSON object with these keys:

```json
{
  "domain": "power | clock_reset | bootrom | idcode_mismatch | ddr_calibration | pdi_cdo | boot_device | post_handoff_software | unknown",
  "certainty": "confirmed | possible | unconfirmed | insufficient_evidence",
  "handoff": "hw-ddrmc-debug | hw-noc-debug | hw-ibert-gt-debug | system-software | none",
  "evidence": [{"source": "jtag | uart | offline | user-confirmed", "observation": "what was read, with the value or log line"}],
  "next_steps": ["what to collect or check next"],
  "limitations": ["what is missing or cut from the evidence"],
  "confirmation_request": "the Rule 1 question for a pending action, or null"
}
```

## Worked example: DDR calibration

The PLM log ends with a failed mask poll and an error status:

```text
[2293.384]MaskPoll: Addr: 0x0f6110008, Mask: 0x10, ExpVal: 0x10, Timeout: 1000000, RegVal: 0x0 ...ERROR
[2305.744]PLM Error Status: 0x032B0000
```

- `scan_plm_log.py` reports the poll on `0xF6110008` (`DDRMC_UB_0`), bit 4
  (`CALDONE`) not set, during partition `0x6` of image `pl_cfi`.
- `pdi_dbg_util decode -c plm -a versal 0x032B0000` gives
  `XLOADER_ERR_DEFERRED_CDO_PROCESS`: a deferred mask poll failed.
- Domain `ddr_calibration`, certainty `possible`, because the checklist names it
  as one possible reason. The cause is not stated as certain.
- Hand off to `hw-ddrmc-debug` with the log, the poll line, the instance
  `DDRMC_UB_0` and the decode.

More recorded cases, each with its evidence set, are in the
`examples/hw-boot-config-debug/` folder of the repository.

## Limitations

- Versal parts only. The boot mode stages for SelectMAP, OSPI, QSPI and eMMC are
  covered only up to "boots over JTAG, fails in the target mode".
- The skill cannot measure power, clocks, resets or wiring. It records what the
  user tells it.
- NoC stalls and post-boot configuration failures (an image loads, a later stage
  fails) have no documented signature yet. They are reported as `unconfirmed`.

## References

- [references/checklist.md](references/checklist.md): every checklist item and how to record it
- [references/error-domains.md](references/error-domains.md): domain signatures, sources, certainty and the handoff packet
- [references/status-registers.md](references/status-registers.md): identity and error registers, `device status`, `plm log`
- [references/pdi-dbg-util.md](references/pdi-dbg-util.md): `pdi_dbg_util` commands and output
- `scripts/scan_plm_log.py`: PLM log scanner
