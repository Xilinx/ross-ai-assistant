<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Error Domains, Certainty and Handoff

The skill assigns one domain per failure. A domain is assigned with `confirmed`
or `possible` certainty only when a signature in this file matches. Each
signature names the documented source it comes from:

- **Checklist**: the AMD Versal device programming and booting debug checklist.
- **Decode**: the name and description that `pdi_dbg_util decode` prints for the code.
- **PLM**: the print statements in the open-source PLM (`lib/sw_services/xilplmi`
  and `xilloader` in the AMD embeddedsw repository).
- **Register reference**: the Versal register reference (AM012) and the device
  register map.

## Certainty rules

| Certainty | When to use it |
|---|---|
| `confirmed` | A signature below matches, and the decoded code or the register value names the cause directly |
| `possible` | A signature below matches, but the source calls it one possible reason, or the decode uses "might" or "may" |
| `unconfirmed` | The evidence points at a block or a domain, but no signature below matches |
| `insufficient_evidence` | The evidence cannot support a domain. Set the domain to `unknown` and list what to collect |

Do not raise the certainty because the user expects a cause. Do not lower it
because a board-level item was not checked; list that item in `next_steps`.

## Domains

### `power`

| Signature | Source | Certainty |
|---|---|---|
| A decoded BootROM error whose description names a power supply, a voltage or a glitch | Decode | `possible` |
| The user confirms a rail is missing, out of range or out of sequence | Checklist | `possible` |
| No Versal device in the JTAG chain, and no rail information | Checklist | `unconfirmed` |

Next steps: rails, sequence, `POR_B`, the JTAG cable and the chain.

### `clock_reset`

| Signature | Source | Certainty |
|---|---|---|
| BootROM error `0x107`, decoded as "PMC PLL (PPLL) lock failed", resolution "System might not be operating with the REF_CLK" | Decode | `possible` |
| A decoded BootROM error that names the RCU hardware | Decode | `possible` |
| The user confirms `REF_CLK` is missing or unstable, or `POR_B` is released before `REF_CLK` is stable | Checklist | `possible` |

PPLL and RCU hardware errors make power, `REF_CLK` and `POR_B` the suspects.
Ask for all three. A user statement that `REF_CLK` "looks fine" on a scope is
`user-confirmed` and does not remove the suspect: frequency, stability before
`POR_B` and the `POR_B` pulse width are separate items.

### `bootrom`

| Signature | Source | Certainty |
|---|---|---|
| Any other decoded BootROM error, with no PLM banner on the UART | Decode | `possible` |
| No PLM banner, no BootROM error read, and the device is in the JTAG chain | Checklist | `unconfirmed` |

Decode the raw `PMC_BOOT_ERR` value. Do not split it into first and last error by
hand; `pdi_dbg_util decode -c rom` does that.

### `idcode_mismatch`

| Signature | Source | Certainty |
|---|---|---|
| PLM log line `IDCODE Checks failed`, followed by PLM error major code `0x326` (`XLOADER_ERR_GEN_IDCODE`) | PLM, Decode | `confirmed` |
| The part in the PDI and the device in the JTAG chain differ, or one is ES and the other is production | Checklist | `confirmed` when the PLM check also failed, otherwise `possible` |

The PLM runs the IDCODE check during PDI initialization on silicon. The log prints
`IDCODE Checks failed`, then the PDI initialization time, then the error status.
Fix: rebuild the PDI for the part on the board. A production board needs a
production part in the Vivado project.

### `ddr_calibration`

| Signature | Source | Certainty |
|---|---|---|
| A failed mask poll on `CALDONE` (bit 4, mask `0x10`) of a DDRMC `PCSR_STATUS` register, for example `0xF6110008` in `DDRMC_UB_0`, with PLM error major code `0x32B` (`XLOADER_ERR_DEFERRED_CDO_PROCESS`) | Checklist, Register reference, Decode | `possible` |

The checklist lists DDR calibration as one possible reason for this poll to fail,
so the certainty is `possible`, never `confirmed`. `CALERROR` (bit 5) in the same
register, if it was read, is supporting evidence. Name the DDRMC instance in the
finding. Hand off to `hw-ddrmc-debug`.

### `pdi_cdo`

| Signature | Source | Certainty |
|---|---|---|
| Any other decoded PLM error in a CDO partition, where the decode names the failing command or check | Decode, PLM | `possible` |
| A failed mask poll on an NPI address (`0xF6000000` to `0xF7FFFFFF`) with no signature in this file | PLM | `unconfirmed` |

For an NPI poll, name the block from the register reference before choosing a
handoff. A NoC block goes to `hw-noc-debug` and a GT block goes to
`hw-ibert-gt-debug`, both as `unconfirmed`.

### `boot_device`

| Signature | Source | Certainty |
|---|---|---|
| The same PDI boots in JTAG boot mode and fails in the target boot mode | Checklist | `possible` |
| A decoded PLM error that names the boot device driver (QSPI, OSPI, SD, eMMC, USB, SelectMAP) | Decode | `possible` |

Next steps follow the boot-mode checklist for that device: flash part, image
offset, MIO wiring and the boot mode setting in the design.

### `post_handoff_software`

| Signature | Source | Certainty |
|---|---|---|
| The PLM log shows `Boot PDI Load: Done` and `Total PLM Boot Time`, with no PLM error status, and the next software prints nothing | PLM, Checklist | `possible` |

The PLM finished. The failure is in the software that runs next (Arm Trusted
Firmware, U-Boot, the OS, or a bare-metal application). Hand off to the owner of
that software with `handoff` set to `system-software`.

### `unknown`

Use `unknown` with certainty `insufficient_evidence` when:

- The PLM log is cut (it does not start with the banner, or it ends without a
  success line or an error status) and no other evidence names a domain.
- There is no log, no register value and no decoded code.

The last line of a cut log is not the point of failure. Ask for a UART capture
from power-on, or for `plm log -log-mem-addr 0xf2019000 -log-size 0x4000`.

## Handoff targets

| Domain or evidence | `handoff` value |
|---|---|
| `ddr_calibration` | `hw-ddrmc-debug` |
| Failed poll on a NoC block | `hw-noc-debug` |
| Failed poll on a GT block | `hw-ibert-gt-debug` |
| `post_handoff_software` | `system-software` |
| Every other case | `none` |

## Handoff packet

Give the receiving skill everything already collected, so that it does not repeat
the boot triage. Use this structure:

```json
{
  "from_skill": "hw-boot-config-debug",
  "to": "hw-ddrmc-debug",
  "device": {"part": "xcvc1902", "idcode": "0x14CA8093", "hw_server": "TCP:host:3121", "jtag_target": "Versal xcvc1902"},
  "boot_mode": "JTAG",
  "pdi": "path to the PDI",
  "domain": "ddr_calibration",
  "certainty": "possible",
  "block": "DDRMC_UB_0",
  "evidence": [
    {"source": "offline", "observation": "plm.log line 24: MaskPoll Addr 0xF6110008 Mask 0x10 ExpVal 0x10 RegVal 0x0 ...ERROR"},
    {"source": "offline", "observation": "PLM Error Status 0x032B0000, decoded as XLOADER_ERR_DEFERRED_CDO_PROCESS"}
  ],
  "files": ["plm.log"],
  "checklist_done": ["connections", "device status", "PLM log", "error classification"],
  "open_items": ["power rails not checked", "REF_CLK not checked"]
}
```

`open_items` lists the checklist items that are still `not checked`, so that the
receiving skill can decide whether it needs them.
