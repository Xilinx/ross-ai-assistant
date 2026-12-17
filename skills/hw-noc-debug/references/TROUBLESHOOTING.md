<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Troubleshooting Guide

## chipscope-mcp Connection Issues

### `hw_server` Connection Refused
1. Check that `hw_server` is running on the board host.
2. Verify that the board is powered.
3. Test network connectivity to the board host.
4. Retry:
   ```
   chipscope_session(action="connect", hw_server_url="TCP:<host>:3121", cs_server_url="TCP:<host>:3042")
   ```

### `cs_server` Missing Or Unreachable
This workflow requires `cs_server` for scan and NoC visibility.

1. Reconnect without `cs_server_url`:
   ```
   chipscope_session(action="connect", hw_server_url="TCP:<host>:3121", cs_server_auto_start=true)
   ```
   chipscope-mcp reuses a `cs_server` that answers on port 3042 of the `hw_server` host. If none answers, it starts one on the machine that runs chipscope-mcp (Linux and Windows only). With `cs_server_auto_start=true` it returns an error instead of a warning when it cannot start one. It never stops a `cs_server` it did not start.
2. If that fails, start `cs_server` yourself and reconnect with an explicit `cs_server_url`.
3. If the session is still `hw_server`-only → STOP. This workflow cannot proceed without `cs_server`.

### Device Not Found
- Ensure the Versal board is powered and connected through JTAG.
- Check that the JTAG chain is visible through `hw_server`.
- Try `chipscope_device(action="select", device_selector="0")` after reconnecting.

### IDCODE Returns 0xFFFFFFFF or 0x00000000
- Board not powered or JTAG disconnected.
- Wrong device selected.
- cs_server connection issue — reconnect with both endpoints.

### `chipscope_memory` Read Fails Transiently
Hardware may be temporarily busy after power-up or PDI programming.
1. Wait 5 seconds.
2. Retry the read once.
3. If it fails again, STOP — hardware access is not functional.

### `DEVICE_NOT_PROGRAMMED` On A Board That Runs The Design
A tool returns `DEVICE_NOT_PROGRAMMED`, or `chipscope_device(action="list")` shows `is_programmed: false`, while the user says the design is running.
1. `chipscope_session(action="disconnect")`, then connect and select the device again.
2. Run `chipscope_device(action="list")` once more.
3. Still false → STOP and tell the user. In Attach mode never program to clear this error, even though its resolution text says to program. A reset and reprogram (Program mode) erases the latched NoC errors.

---

## Vivado MCP Issues

### Vivado MCP Not Available
Required for this skill. Cannot proceed without it.
1. Ensure Vivado MCP server is configured in IDE's `mcp.json`.
2. Verify `--vivado-path` points to Vivado 2026.1+.
3. Reload the IDE after config changes.

### Vivado Project Won't Open
- Verify the `.xpr` path is correct and accessible.
- Check the Vivado version compatibility.
- Confirm the project is not corrupted.

### Multiple Implementation Runs
- Enumerate all runs: `vivado_execute("get_runs impl_*")`
- Ask the user which run to use.
- Never assume `impl_1`.

### `write_noc_solution` Not Found
- Ensure NoC IP is present in the design.
- Confirm a routed design is open (not synthesis).
- Open the routed run: `vivado_execute("open_run <impl_run>")`

### `report_noc` Fails
- `report_noc` is a built-in Vivado 2026.1+ command — no script sourcing needed.
- Verify routed design is open.
- Create output directory first: `vivado_execute("file mkdir <output_dir>")`

### XSA Generation Failed
1. Check implementation status — must be complete.
2. Verify routed design is open.
3. Check that the open design is the routed one: `vivado_execute("puts [current_design]; puts [get_property PART [current_design]]")`. The part must match the board. After a failed `open_checkpoint`, Vivado writes an empty XSA for a wrong part and reports success. Re-open the routed design, then export again.

### HSI API Fails to Find Master
- Verify XSA path is absolute.
- Check the port name: it is only the `S<nn>_AXI` part of the NMU path (`S04_AXI_rpu` gives `S04_AXI`).
- Check the NoC instance name: it is `<noc>` in `<bd_name>_i/<noc>/inst/...`, not always `axi_noc_0`.
- Try listing all cells: `vivado_execute("hsi::get_cells -hierarchical")`

---

## `sysdbg_noc` Runtime Issues

### `sysdbg_noc` Tool Is Missing
The MCP runtime cannot load `sys-dbg-util`. The chipscope-mcp release bundles it; customers do not install it separately.
1. Run `chipscope-mcp version` with the same chipscope-mcp binary your MCP config starts. Check the `sys-dbg-util` line.
2. If it says `(not found)`, reinstall the chipscope-mcp release. On a source install, install the `sys-dbg-util` version that chipscope-mcp pins.
3. Restart the MCP server.

### `sysdbg_noc` Reports `sys-dbg-util not installed`
The tool wrapper is present but the dependency is unavailable. Follow `sysdbg_noc` Tool Is Missing, then re-run analysis.

### `sysdbg_noc` Fails With `regdb` Error
The `amd-xrdb` register data that `sys-dbg-util` needs is missing or the wrong version. The chipscope-mcp release bundles `amd-xrdb`; do not install or pin it on its own.
1. Run `chipscope-mcp version`. Check the `amd-xrdb` line, and check that the `XRDB contract` block has no `FAILED` line.
2. If either is wrong, reinstall the chipscope-mcp release. On a source install, reinstall the `sys-dbg-util` version that chipscope-mcp pins; it brings the matching `amd-xrdb`.
3. Restart the MCP server and re-run analysis.

### `sysdbg_noc` Fails With Schema Error
Older `sys-dbg-util` build.
1. Update to a version emitting the current unified `SubsystemResult` schema (`result.schema_version: "subsystem.1.0.0"`). The legacy `noc.1.0.0` format (`findings_count`, `findings[]`) was replaced in chipscope-mcp 1.5.0.
2. Re-run analysis.

### No NoC Findings Despite Expected Errors
`issue_count == 0` does **not** mean the NoC is clean: `result.issues[]` only holds rule-matched or decoded-unmatched findings. Latched errors in other states appear only in `result.modules[]`.
1. Check `result.modules[]` for any module whose `REG_ISR` property has `status == "fail"` (active bits are the keys of its `details`). If one exists, treat it as a finding even when `issues[]` is empty.
2. Confirm the correct PDI was programmed.
3. Check `program_log` for EAM errors — if present, error may have been captured and cleared.
4. Wait 5 seconds and re-run `sysdbg_noc(action="analyze", output_format="json")`.
5. For a hang or a missing response: NoC timeouts are off at boot, so nothing latches. Enable them as in SKILL.md Step 3a ("Timeouts are off at boot"), with no reset or reprogram, rerun the traffic, then re-scan.
6. If `modules[]` still has no failing `REG_ISR`, the design may not have triggered the error condition — ask user to confirm the error scenario.

### `program_log` Does Not Show Runtime NoC Error
Expected. `chipscope_device(action="program_log")` captures boot/program-time context only.
Use `sysdbg_noc` for runtime analysis — it reads registers directly.

---

## Design Artifact Issues

### No NoC Cells Found
- Verify the design contains NoC IP.
- Check that a completed implementation run exists.
- Use `report_noc` (built-in Vivado 2026.1+) or `get_cells -hierarchical -filter {REF_NAME =~ NOC_NMU*}` for discovery.

### NCR Is Empty Or Too Small
1. Verify NoC configuration in the design.
2. Ensure the routed design (not synthesis) is open.
3. Re-extract: `vivado_execute("write_noc_solution -force design.ncr")`

### PDI Not Found
This skill never builds a design. If the board already runs the design, use Attach mode (SKILL.md Step 1); it needs no PDI. Otherwise ask the user for the PDI.
