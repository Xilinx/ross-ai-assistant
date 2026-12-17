<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Boot Debug Checklist

This is the checklist that the skill records in its report. It follows the order
of the AMD Versal device programming and booting debug checklist. Every item gets
exactly one status: `checked`, `asked`, `not checked` or `not applicable`. No item
is left out of the report.

## How to record an item

| Status | Required content |
|---|---|
| `checked` | The value read, the command or file it came from, and the source (`jtag`, `uart` or `offline`) |
| `asked` | The question, the user's answer, and the source `user-confirmed` |
| `not checked` | Why it could not be checked, and the matching entry in `next_steps` |
| `not applicable` | Why the item does not apply, for example "the log shows the PLM finished boot" |

A scope measurement that the user reports is still `asked` with source
`user-confirmed`. The skill did not take the measurement.

## 1. Connections

| Item | How to check | Kind |
|---|---|---|
| hw_server reachable | Connect; record the URL | `checked` |
| Device in the JTAG chain | `jtag targets`; record the device name and IDCODE as printed | `checked` |
| JTAG cable and board power | Ask, only if no device is in the chain | `asked` |
| Board name and revision | Ask | `asked` |

If no Versal device is in the JTAG chain, the later items are `not checked`. The
domain is `power` with certainty `unconfirmed`, unless the user confirms a power
problem, and the next steps are the cable, the board power and the JTAG chain.

## 2. Device status

| Item | How to check | Kind |
|---|---|---|
| `IDCODE` | `mrd -force 0xF11A0000 1` | `checked` |
| `EXTENDED_IDCODE` | `mrd -force 0xF1250018 1`, report the EID field | `checked` |
| DNA | `mrd -force 0xF1250020 4` | `checked` |
| `JTAG_STATUS` | `device status -hex jtag_status` | `checked` |
| `ERROR_STATUS` | `device status -hex error_status` | `checked` |
| BootROM error | `PMC_BOOT_ERR`, decoded with `pdi_dbg_util decode -c rom` | `checked` |
| PLM error | `PMC_FW_ERR` masked with `0x3FFFFFFF`, decoded with `pdi_dbg_util decode -c plm` | `checked` |

In offline mode, take these values from the files the user supplied and record
the source as `offline`. A value that is in no file is `not checked`.

## 3. Board-level items

The skill cannot measure any of these. Ask for each one that applies.

| Item | Question to ask |
|---|---|
| Mode pins | Which boot mode do the mode pins select? |
| Power rails | Are all rails present, in range, and in the documented power-on sequence? |
| `REF_CLK` | Is `REF_CLK` present, at the expected frequency, and stable before `POR_B` is released? |
| `POR_B` | Is the `POR_B` pulse width within the data sheet value? |
| MIO wiring | Is the boot device and the UART wired to the MIO pins that the design uses? |
| `DONE` and `ERROR_OUT` | What state are the `DONE` and `ERROR_OUT` pins in? |
| JTAG boot option | Can the board be set to JTAG boot mode? |

Ask the power, `REF_CLK` and `POR_B` items first when a BootROM error points at
the PMC PLL, the RCU hardware, a power supply or a voltage glitch.

## 4. PDI creation

| Item | How to check | Kind |
|---|---|---|
| Part in the PDI | Ask for the Vivado project part, or read it from the bootgen output | `asked` or `offline` |
| Part matches the device | Compare with the device name from `jtag targets`; flag ES versus production | `checked` |
| Tool version | Ask | `asked` |
| Boot mode in the design | Ask; compare with the mode pins | `asked` |

## 5. Basic PDI in JTAG boot mode

| Item | How to check | Kind |
|---|---|---|
| JTAG boot result | Use a JTAG boot result the user already has, or program the PDI over JTAG after confirmation | `checked` or `asked` |
| Target boot mode result | The boot that fails | `checked` or `asked` |

Programming the PDI changes the device state. Ask for confirmation first, naming
the device, the hw_server and the PDI path. If the user declines, record the item
as `not checked` and keep it in `next_steps`.

JTAG boot is the first step because it needs no flash image and avoids the long
timeouts of other boot modes. Do not debug QSPI, OSPI, SD, eMMC or SelectMAP boot
until JTAG boot is known to work or known to fail.

## 6. PLM log

| Item | How to check | Kind |
|---|---|---|
| UART log | Ask for a UART capture of the PMC console from power-on | `uart` |
| PMC RAM log | `plm log` saved to a file; full size when the PLM does not answer | `jtag` |
| Log complete | `scripts/scan_plm_log.py` limitations section | `checked` |
| Last image and partition | `scripts/scan_plm_log.py` | `checked` |
| Failed mask poll | `scripts/scan_plm_log.py` | `checked` |
| PLM error codes in the log | `scripts/scan_plm_log.py`, then `pdi_dbg_util decode -c plm` | `checked` |

## 7. Error classification

| Item | How to check | Kind |
|---|---|---|
| Domain | Match the evidence against [error-domains.md](error-domains.md) | `checked` |
| Certainty | The certainty rules in [error-domains.md](error-domains.md) | `checked` |
| Handoff | The handoff table in [error-domains.md](error-domains.md) | `checked` |
