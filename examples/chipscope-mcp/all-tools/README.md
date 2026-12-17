<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# ChipScoPy MCP All-Tools Validation

A single VCK190 design that exercises **13 of the chipscope-mcp server's 23 tools** with meaningful end-to-end
results: session management, device programming, debug-core discovery, VIO read/write, ILA trigger/capture/export,
SysMon temperature and supply voltages, NoC discovery, DDR health + eye scan, and sysdbg NoC analysis.

## Goal

Validate these 13 tools in one session:

| # | Tool | Action demonstrated |
|---|------|---------------------|
| 1 | `chipscope_session` | connect, disconnect |
| 2 | `chipscope_device` | list, program (PDI and LTX together) |
| 3 | `chipscope_scan` | status (confirm debug_ready) |
| 4 | `chipscope_vio` | write 0xCAFEBABE to 0x10, read it back |
| 5 | `chipscope_ila_core` | set_trigger on the write handshake, arm |
| 6 | `chipscope_ila_capture` | wait, upload, get_data, export CSV |
| 7 | `chipscope_sysmon` | read_all (temperature and supply voltages) |
| 8 | `chipscope_noc` | discover NMU/NSU/DDRMC elements |
| 9 | `chipscope_memory` | read 4 words of DDR at 0x50000000 through the NoC |
| 10 | `chipscope_ddr` | health, calibration |
| 11 | `chipscope_ddr_eye_scan` | read eye scan with margin data |
| 12 | `sysdbg_noc` | analyze subsystem errors |
| 13 | `sysdbg_noc_timeout` | show timeout registers |

## Skills Used

- **hw-ila-debug** — ILA trigger, capture, export via chipscope-mcp
- **hw-vio-debug** — VIO probe read/write via chipscope-mcp
- **hw-ddrmc-debug** — DDR health and eye scan via chipscope-mcp
- **hw-noc-debug** — NoC discovery and error checks via chipscope-mcp

> **Note:** The chipscope-mcp server provides all tool operations directly.
> Skills are optional workflow wrappers that sequence multiple tool calls.

## Prerequisites

- **Vivado MCP server** — builds the design and provides HW Manager for
  programming.
- **ChipScoPy MCP server** — provides all `chipscope_*` and `sysdbg_*` tools.
  Tested 2026-12 with chipscope-mcp 2026.12.1 build 2 (ChipScoPy 2026.2.0.57), Vivado 2026.1, and hw_server and
  cs_server 2026.1.
- **`hw_server`** running on the board host (e.g. `TCP:<hostname>:3121`).
- **`cs_server`** running on the board host (e.g. `TCP:<hostname>:3042`).
- Vivado 2026.1+ installed.
- VCK190 board (`xcvc1902-vsva2197-2MP-e-S`).

## Starting Point

Input files in `input/`:

- `src/axi_lite_master.v` — VIO-controlled AXI4-Lite master. On `start_wr`
  pulse writes one word; on `start_rd` reads one word. VIO observes rd_data,
  busy, done.
- `create_project.tcl` — builds the block design:
  - **CIPS** → NoC → LPDDR4 (board-automated, 2 channels)
  - **axi_lite_master** → BRAM controller (AXI4-Lite direct)
  - **proc_sys_reset** synchronizes the PL reset to the PL clock
  - **SysMon supply sensors** (VCCINT, VCCAUX, and six more) added to the CIPS measurement schedule
  - **VIO** on lite_master control signals
  - **System ILA** monitoring the AXI-Lite bus

## How to Run

**Follow the prompts in [`prompt.md`](prompt.md).** Three steps:

1. **Build** — source the TCL script to create the project and run through
   `write_device_image`, producing the PDI + LTX.
2. **Program & Discover** — program the board and discover all debug cores.
3. **Validate all tools** — exercise each tool in sequence.

## Expected Behavior

After programming with the PDI and LTX:
- **VIO:** write 0xCAFEBABE to address 0x10, read back 0xCAFEBABE
- **ILA:** a trigger on the write address handshake shows AWADDR=0x10 and WDATA=0xCAFEBABE at the trigger sample
- **DDR:** health=GOOD, calibration=PASS on ddr_1
- **DDR Eye Scan:** eye margin about 200 pS or more, swing about 20%
- **SysMon:** temperature about 25 to 45 °C; 8 supply voltages near their nominal values
- **NoC:** 9 elements (NMU128, NSU512, DDRMC)
- **Memory:** 4 words read from DDR at 0x50000000
- **sysdbg_noc:** clean scan, 0 errors (250 modules)
- **sysdbg_noc_timeout:** timeout registers readable

Example board (VCK190, 2026-12): temperature 34 °C; VCCINT 0.806 V, VCCAUX 1.498 V, VCCAUX_PMC 1.494 V, VCC_PMC
0.798 V, VCC_PSFP 0.797 V, VCC_PSLP 0.799 V, VCC_SOC 0.804 V, VCC_RAM 0.795 V; DDR read eye margin 232 pS, swing
20.51%.

## Key Lesson Learned

**Program with the PDI and the LTX together.** `chipscope_device(action='program', pdi_path=..., ltx_path=...)`
programs the device, clears the old scan state, and discovers the debug cores in one call. If you program without the
LTX, run `chipscope_scan(action='scan', ltx_path=...)` afterward.
