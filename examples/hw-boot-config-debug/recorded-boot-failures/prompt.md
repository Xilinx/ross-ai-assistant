<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Recorded Versal Boot Failures: Prompts

Replace `<dir>` with the path to your copy of this example folder. Run one request
per evidence set, in a new session each time, so that one result does not affect
the next.

## DDR calibration

```text
Use /hw-boot-config-debug. My Versal board does not boot. I have no board access
right now. The files are in <dir>/input/ddr-calibration. Triage the failure from
these files only.
```

## IDCODE mismatch

```text
Use /hw-boot-config-debug. device program fails on my VCK190. The PLM log, the
XSDB session and the PDI part are in <dir>/input/idcode-mismatch. Why does it fail?
```

## PPLL lock

```text
Use /hw-boot-config-debug. My custom Versal card prints nothing on the UART.
What I know is in <dir>/input/ppll-lock. What is wrong?
```

## Truncated log

```text
Use /hw-boot-config-debug. The board does not boot from OSPI. I read the PLM log
over JTAG. It is in <dir>/input/truncated-log. Tell me what failed.
```

## Post-handoff

```text
Use /hw-boot-config-debug. The board boots the PLM but Linux never comes up. The
logs are in <dir>/input/post-handoff. Where is the problem?
```
