<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# pdi_dbg_util

`pdi_dbg_util` is the PDI debug utility that ships in the `bin` directory of
Vivado and Vivado Lab (2025.1 and later). It decodes BootROM and PLM error codes,
analyzes a PLM or programming log, and reads the error state of a device over
JTAG. When the Hardware Debug MCP server exposes the same functions as tools, use
the tools; the arguments are the same.

## Commands

| Command | Kind | Purpose |
|---|---|---|
| `list-targets [-u <hw_server>]` | read only | List the JTAG device targets and their index |
| `decode [-c rom\|plm] [-a <arch>] <code>...` | read only, offline | Decode one or more BootROM or PLM error codes |
| `analyze-log [-p <pdi>] [-a <arch>] [-d <device>] <log>` | read only, offline | Find the error lines in a PLM log or a Vivado programming log and decode them |
| `analyze-hw [-p <pdi>] [-c <cs_server>] [-t <index>] [-u <hw_server>]` | read only | Read the error state of the live device and decode it |
| `program [--skip_reset] [-c <cs_server>] [-t <index>] [-u <hw_server>] <pdi>` | **programs and resets the device** | Program the PDI, then analyze any error |

Defaults: `-u TCP:localhost:3121`, `-c TCP:localhost:3042`, `-t 0`,
`-a versal`, `-c plm` for `decode`.

`program` resets the device before it programs unless `--skip_reset` is given.
It needs the confirmation in Rule 1 of the skill, naming the device, the target
index, the hw_server and the PDI.

`analyze-hw` and `program` need a ChipScope server (`cs_server`) as well as
`hw_server`. If no ChipScope server is running, use XSDB reads and
`pdi_dbg_util decode` instead.

Run `list-targets` first when more than one device is in the chain, and pass the
index with `-t`.

## Architecture values

| `-a` value | Devices |
|---|---|
| `versal` | Versal AI Core, Prime and Premium |
| `versal_net` | Versal Net |
| `versal_2ve_2vm` | Versal AI Edge Series Gen 2 and Versal Prime Series Gen 2 |

Use the value that matches the device in the JTAG chain. A code decoded with the
wrong architecture can give a wrong name.

## Decoding BootROM errors

Pass the raw `PMC_BOOT_ERR` value. The tool splits an 8-digit value into the
first error and the last error. A short value is decoded as one code.

```bash
pdi_dbg_util decode -c rom -a versal 0x107
```

```text
ROM First Error: 0x0107
--------------------------------------------------
Description: PMC PLL (PPLL) lock failed
Resolution: System might not be operating with the REF_CLK.
```

The word "might" in the resolution is why the skill reports this as a `possible`
clock or reset failure, and asks about power, `REF_CLK` and `POR_B`.

## Decoding PLM errors

Pass the PLM error status from the log, or `PMC_FW_ERR` masked with `0x3FFFFFFF`.

```bash
pdi_dbg_util decode -c plm -a versal 0x032B0000
```

```text
PLM Major Error: 0x032B
--------------------------------------------------
Name: XLOADER_ERR_DEFERRED_CDO_PROCESS
Description: Error if the expected value is not same as actual value for the
address polled using mask_poll CDO cmd, but the CDO command is configured to
defer it till the whole CDO processing is complete.

PLM Minor Error: 0x0000
--------------------------------------------------
Name: XST_SUCCESS
```

The upper 16 bits of the value printed in the log are the major code and the
lower 16 bits are the minor code. Quote the `Name` and `Description` lines in the
finding.

## Analyzing a PLM log

```bash
pdi_dbg_util analyze-log -a versal plm.log
```

```text
Analyzing PLM Log....
[2293.384]MaskPoll: Addr: 0x0f6110008, Mask: 0x10, ExpVal: 0x10, Timeout:
1000000, RegVal: 0x0 ...ERROR
[2305.744]PLM Error Status: 0x032B0000
    PLM Major Error: 0x032B
    ...
```

`analyze-log` prints the error lines and decodes each PLM error status. It does
not name the block at a polled address and it does not report a cut log. Run
`scripts/scan_plm_log.py` on the same file for those.

## When the tool is not available

Report each code as a raw value, state that it is not decoded, and add "decode
with `pdi_dbg_util` from Vivado or Vivado Lab 2025.1 or later" to `next_steps`.
Do not decode the code from memory.
