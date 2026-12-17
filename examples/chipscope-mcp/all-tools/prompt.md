<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# ChipScoPy MCP All-Tools Validation — Quick Start Prompts

The example ships as source only (RTL + Tcl). Build the PDI first, then
validate all chipscope-mcp tools in one session.

## Step 1 — Build the design

Either run it yourself:

```bash
cd input
vivado -mode batch -source create_project.tcl
```

or ask the agent:

```
Build this example: source input/create_project.tcl in Vivado, then run
synthesis and implementation to write_device_image to produce the PDI and LTX.
```

Resulting artifacts:

```
input/all_tools_demo/all_tools_demo.runs/impl_1/all_tools_bd_wrapper.pdi
input/all_tools_demo/all_tools_demo.runs/impl_1/all_tools_bd_wrapper.ltx
```

## Step 2 — Program the board and discover cores

```
Connect to chipscope-mcp (hw_server: TCP:<host>:3121, cs_server: TCP:<host>:3042).
Program the VCK190 with the PDI and LTX from Step 1 in one call. Confirm with chipscope_scan status that the session
is debug-ready, then tell me how many ILA, VIO, DDR, NoC, and SysMon cores were found.
```

## Step 3 — Validate VIO + ILA (write round-trip)

```
Before the write, set the ILA to trigger on the AXI write address handshake (slot_0_aw_dout equal to binary 11)
and arm it without an immediate trigger.

Using chipscope_vio, set wr_addr=0x10 and wr_data=0xCAFEBABE, then pulse start_wr. After the transaction
completes, set rd_addr=0x10 and pulse start_rd. Read back the VIO input probes and confirm rd_data equals
0xCAFEBABE.

After the write, wait for the capture, upload it, and export it to CSV. Confirm AWADDR is 0x10 and WDATA is
0xCAFEBABE at the trigger sample.
```

## Step 4 — Validate DDR health and eye scan

```
Check DDR health and calibration status on ddr_1.
Run a DDR read eye scan on ddr_1 (nibble 0, 15 steps).
Report the eye width and voltage swing.
```

## Step 5 — Validate SysMon + NoC + Memory

```
Read all SysMon sensors (temperature and supply voltages).
Discover all NoC elements.
Read 4 words from DDR at address 0x50000000 (through the NoC).
Run sysdbg_noc analyze to check for NoC errors.
Show the current sysdbg_noc_timeout settings.
```

## Step 6 — Disconnect

```
Disconnect the chipscope session.
```
