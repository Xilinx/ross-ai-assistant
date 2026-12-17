<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Verifying PL profiling in the xclbin

After the link (on Versal, the `.xclbin` that `v++ -p` produces from the link `.xsa`), confirm
that compile-time instrumentation matches the user's goal **before** recommending a profiled
application run.

## Dump `DEBUG_IP_LAYOUT`

```bash
xclbinutil --input <design.xclbin> \
  --dump-section DEBUG_IP_LAYOUT:JSON:debug_ip_layout.json
```

Tool location: `xclbinutil` is in `$XILINX_VITIS/bin` (on PATH after sourcing Vitis) and in an
XRT install (`$XILINX_XRT/bin`; `%XILINX_XRT%\bin\xclbinutil.exe` on Windows).

## Expected entries by build flags

| Build flags used | Expect in `m_debug_ip_data` |
|------------------|----------------------------|
| `--profile.exec …` **or** `--profile.data … :all` | `ACCEL_MONITOR` (data trace includes execution trace) |
| `--profile.data …` on memory ports | `AXI_MM_MONITOR` with `m_name` containing `m_axi_*` |
| `--profile.data …` on streams | `AXI_STREAM_MONITOR` |
| `--profile.data … :all` (not `:counters`) | AIM/ASM **and AM** with **`m_properties` bit 0** set (`& 1`) |
| `--profile.stall` (compile + link) | AM entries with **`m_properties` bit 2** set (`& 4`); `-t hw` only, never set in `hw_emu` |
| Trace mode (`:all`) | `TRACE_S2MM` (trace_memory bank) **or** `AXI_MONITOR_FIFO_LITE` / `AXI_MONITOR_FIFO_FULL` (FIFO offload, always in `hw_emu`); often with `AXI_TRACE_FUNNEL` |
| Platform / link deadlock overlay | `ACCEL_DEADLOCK_DETECTOR` (optional; not all builds add it) |

## Failure diagnosis

| Observation | Likely cause | Fix |
|-------------|--------------|-----|
| `ERROR: Section 'DEBUG_IP_LAYOUT' does not exist` (exit 100) | No profile options on link | Add `--profile.data` and/or `--profile.exec` (exec-only); re-link |
| `m_count` is 0 | Empty layout | Re-link with profile flags |
| AM present, no AIM | No `--profile.data` | Add `--profile.data` for relevant ports |
| No `m_properties` bit 0 on any AM/AIM/ASM | Counters-only build | Relink with `:all` if trace is needed |
| Neither `TRACE_S2MM` nor `AXI_MONITOR_FIFO_*` present | Counters-only build or trace infra omitted | Use `:all`; check platform supports trace offload |
| Stall trace empty at runtime | AM lacks bit 2 (`& 4`); never set in `hw_emu` | Add `--profile.stall` on the compile side (classic `-k`, or HLS `syn.rtl.kernel_profile=1`) and on the link |
| Link fails for lack of resources with `:all` | Trace fabric does not fit | Relink with `--profile.data … :counters`; narrow scope |
| Link fails on `trace_memory` | Name not on platform | Use valid bank from `platforminfo` / platform docs — names vary (`DDR`, `LPDDR1`, …) |
| XRT warns `System Deadlock Detector not found` | No `ACCEL_DEADLOCK_DETECTOR` in layout | Rely on stall/exec trace |

## Optional: build metadata

Profile options may also be recorded in build metadata:

```bash
xclbinutil --input <design.xclbin> \
  --dump-section BUILD_METADATA:JSON:build_metadata.json
```

Useful for confirming which `v++` profile switches were in effect when the user did
not save the link command.

## Optional: compare before / after

Keep the uninstrumented xclbin (or dump) and diff monitor counts after adding profile
flags — helps confirm a rebuild actually changed the layout.

## Next step

When verification passes, continue to **runtime `xrt.ini` configuration** (Workflow §5) for:

- `xrt.ini` `[Debug]` recommendations
- Run artifact analysis
- Live `xrt-smi examine --report debug-ip-status` during hangs (hardware only; not for `hw_emu`)
