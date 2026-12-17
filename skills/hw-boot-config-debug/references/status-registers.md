<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Identity and Status Registers

All reads in this file are read only. Use `mrd -force` so that XSDB reads the
address through the debug access port even when no processor is running.

The addresses are for Versal AI Core, Prime and Premium devices (from the Versal
register reference, AM012). For other Versal series, confirm each address in the
register reference for that device before you read it. Do not reuse an address
from a different series.

## Device identity

| Register | Address | Read | Fields |
|---|---|---|---|
| `PMC_TAP` `IDCODE` | `0xF11A0000` | `mrd -force 0xF11A0000 1` | [31:28] silicon revision, [27:0] device and manufacturer code |
| `PMC_TAP` `VERSION` | `0xF11A0004` | `mrd -force 0xF11A0004 1` | Platform and PMC version; report as read |
| `EFUSE_CACHE` `IP_DISABLE_0` | `0xF1250018` | `mrd -force 0xF1250018 1` | `EXTENDED_IDCODE` in [26:14] |
| `EFUSE_CACHE` `DNA_0` to `DNA_3` | `0xF1250020` | `mrd -force 0xF1250020 4` | 128-bit device DNA |

### `EXTENDED_IDCODE`

Take bits [26:14] of `IP_DISABLE_0` (mask `0x07FFC000`, shift right by 14).
Inside that 13-bit field:

| Field bits | Register bits | Meaning |
|---|---|---|
| [5:0] | [19:14] | Extended ID #1 |
| [11:6] | [25:20] | Extended ID #2 |
| [12] | [26] | Select: 0 uses extended ID #1, 1 uses extended ID #2 |

Report the raw register value, the 13-bit field and the selected extended ID.

### ES versus production

The IDCODE seen in `jtag targets` and read from `PMC_TAP` is the silicon on the
board. The PDI carries the part it was built for. Compare the two part names:

- An engineering sample part name ends with an ES suffix such as `-es1`.
- A production part name has no ES suffix.

If one is ES and the other is production, report an ES versus production
mismatch. Do not map the IDCODE revision field to ES or production from memory;
the mapping depends on the device. The PLM IDCODE check result (`IDCODE Checks
failed`, error major code `0x326`) is the measured evidence.

## Boot and error status

### `device status`

`device status` with no argument lists the status registers that XSDB can read on
the selected target. Read each one with the `-hex` option to get the raw value as
well as the fields:

```tcl
device status
device status -hex jtag_status
device status -hex error_status
```

Options: `-hex` prints raw values, `-slr <n>` selects an SLR on a multi-SLR
device, and `-jtag-target <id>` selects a JTAG target other than the current one.

Report every field with the name and the value that XSDB prints. Do not add a
meaning for a field from memory. If a field name is not clear, report it as
printed and say that it is not interpreted.

### BootROM and PLM error registers

| Register | Address | Content | Decode |
|---|---|---|---|
| `PMC_GLOBAL` `PMC_BOOT_ERR` | `0xF1130100` | BootROM errors in [29:0] | `pdi_dbg_util decode -c rom -a <arch> <raw value>` |
| `PMC_GLOBAL` `PMC_FW_ERR` | `0xF1120100` | PLM error in [29:0]; [30] is the CR flag, [31] is the NCR flag | Mask with `0x3FFFFFFF`, then `pdi_dbg_util decode -c plm -a <arch> <value>` |

Pass the `PMC_BOOT_ERR` value as read. `pdi_dbg_util` splits an 8-digit value into
the first error ([23:12]) and the last error ([11:0]). A short value such as
`0x107` is decoded as one code. Do not split it by hand.

A `PMC_FW_ERR` value of zero after a failed boot means the PLM did not record an
error. It does not mean the boot passed.

## PLM log in PMC RAM

```tcl
set fp [open plm.log w]
plm log -handle $fp
close $fp
```

| Option | Purpose |
|---|---|
| `-log-mem-addr <addr>` | Start address of the log buffer. Default `0xf2019000` |
| `-log-size <bytes>` | Number of bytes to read |
| `-slr <n>` | SLR to read on a multi-SLR device |
| `-handle <channel>` | Write to an open Tcl file channel instead of the console |

With no size options, `plm log` gets the address, size and write offset of the log
buffer from the PLM: from the PLM runtime configuration area when it is present,
or else by an IPI request to the PLM. When neither works, XSDB prints this warning
(the spelling is XSDB's) and reads 1024 bytes from the default address:

```text
WARNING: cannot retrive log buffer information. Using default address 0xf2019000
         and size 1024. Use -log-mem-addr or -log-size to change default values
```

That read can cut the log. `plm log -handle` adds one newline, so the saved file
is 1025 bytes. Read the full buffer instead:

```tcl
set fp [open plm.log w]
plm log -log-mem-addr 0xf2019000 -log-size 0x4000 -handle $fp
close $fp
```

`0x4000` (16 KB) is the default PLM log buffer size on Versal. A PLM built with a
different buffer size needs that size. With explicit options XSDB reads the
buffer in memory order. A buffer that is not full ends in NUL bytes, which
`scripts/scan_plm_log.py` ignores. If the result does not start with the PLM
banner, the buffer has wrapped and the lines are out of order; report it as a
limitation.

Open the file for writing (`w`). Opening it for reading makes the command fail.
