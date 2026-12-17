<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Troubleshooting JTAG loading

Explain each problem to the user in plain words: what happened, the likely cause and the
fix. Diagnose before retrying, and never loop resets or power cycles.

| What you see | Likely cause | What to do |
|---|---|---|
| Cannot connect to hw_server (connection refused or timeout) | No hw_server is running at that address, or a firewall blocks port 3121 | For a board on this machine, start `<vitis>/bin/hw_server -d`. For a remote server, check host, port and that it is running there. |
| No cable or no device in `targets` | Board is off, USB cable is unplugged or in the wrong port, or the cable driver is missing | Check power and the USB cable to the board's USB JTAG connector. On Linux, the cable driver installer is `<install>/data/xicom/cable_drivers/lin64/install_script/install_drivers/install_drivers` and needs root; ask the user to run it, then replug the cable. |
| `Expected one device, found N` (Versal) | The filter matches several boards, or none | List boards by product and serial from the cable name, ask which one, and refine the filter. |
| `Ambiguous <pattern> target on <cable>; found N` (Zynq/ZynqMP) | More than one target matches on the selected cable | List `targets -target-properties` and confirm the exact `jtag_cable_ctx` and expected target name. Resolve the duplicate match before retrying. |
| `Timed out selecting <pattern> on <cable> after 30 polls` (Zynq/ZynqMP) | The expected target never became selectable on the specified cable | Check that the board is powered and the JTAG cable is connected. Compare the supplied cable context with the exact `jtag_cable_ctx` from `targets -target-properties`. If the ZynqMP MicroBlaze PMU target is missing, check the log for PMU debug setup errors. |
| `Board is not in JTAG boot mode` | The board is set to boot from flash or SD | Ask the user to set the boot switches to JTAG and power-cycle, then rerun. |
| Versal part shows as `XVJTAG40` or its part name is missing | The device is commonly held in reset. PMC power or the system clock may also be unstable | Check the reset line, power supplies and system clock first. If those checks pass, the device may be locked down after booting in another mode. Set the physical boot-mode pins to JTAG and reboot. |
| `device program` fails (Versal) | The device is unready for programming, or the image is incomplete or mismatched to the board or silicon revision | Before programming, confirm the PMC is powered, the system clock is stable and the device is out of reset. Use a complete boot image for this board and silicon revision. |
| `device program` reports a PLM slave boot error (Versal) | The XSDB message summarizes a PLM failure | Attach the UART serial console before retrying and capture the detailed PLM error there. |
| `device program` times out on a large PDI (Versal) | The image may need longer than the default configuration timeout | After connecting to hw_server, run `configparam default-config-timeout <ms>` in XSDB, or launch hw_server with `-e "set default-config-timeout <ms>"`. Replace `<ms>` with the timeout in milliseconds. |
| FSBL or download step fails (Zynq/ZynqMP) | ELF files from different builds, or not for this board | Use FSBL and U-Boot from the same build for this board. For ZynqMP, also use the matching PMU firmware and TF-A. |
| Load succeeds but nothing appears on the console | UART cable disconnected, wrong serial port or baud rate, or the image does not start on this board | Check that the board's USB-UART port is connected. Use a separate USB-UART cable on ZCU102 (J83 for UART, J2 for JTAG) and ZC702 (J17 for UART). Then try the board's other serial ports (`/dev/ttyUSB*` on Linux, COM ports on Windows) at 115200 baud; then check the image matches the board. |
| Debug access denied | Device security blocks JTAG | Report the restriction; do not try to bypass it. |
