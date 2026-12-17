<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Local FIR Hub run

Date: 2026-10-07. The model was built from `input/create_fir_dut.m` in `/tmp/vmc-fir-dut-run`, then the Hub recipe was applied in the same session. `fir_dut.slx` was closed and was not added to the tree.

## Session

| Item | Value |
| --- | --- |
| MATLAB | R2026a Update 2 (`26.1.0.3251617`) |
| VMC | 2026.2, `vmchub_set_param` from `/absolute/path/to/Model_Composer/simulink` |
| SATK | `satk_initialize` on the path at `~/.matlab/agentic-toolkits/simulink/satk_initialize.p` |
| Broker session | `vmc-74d94c0a` (already open, VMC ready) |

VMC 2026.1 did not run this recipe. Its `xmcStart` rejected MATLAB R2026a and named R2025a and R2025b. A separate R2025b `-batch` against that 2026.1 tree never reached the script and was stopped. The readback below is from the 2026.2 session that was already loaded.

## Readback

```text
created fir_dut period=1/100e6 hub=fir_dut/Vitis Model Composer Hub
SelectHardware readback=xcvu9p-flga2104-2-i
FPGAClockPeriod=10
SimulinkSystemPeriod=1/100e6
ExportType=IP Catalog
gateway_period=1/100e6
saved fir_dut
```

Order used: `open_system`, mask `SubsystemName` / `BlockHierPath` / `SubsystemType`, `SelectHardware` then `vmchub_get_param`, `SelectSubsystem`, `Refresh` at model scope, then `FPGAClockPeriod`, `SimulinkSystemPeriod`, and `ExportType` on `fir_dut/DUT`.
