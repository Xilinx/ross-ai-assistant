<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Inspecting `debug_ip_layout` with xclbinutil

The `DEBUG_IP_LAYOUT` section of an xclbin lists every debug / profiling IP instance
in the loaded design. XRT uses it at runtime to locate AM, AIM, ASM, trace offload,
and deadlock-detector registers.

**Product reference:** Monitors are inserted at link with **`v++ --profile.*`** —
**UG1702** [--profile Options](https://docs.amd.com/r/en-US/ug1702-vitis-accelerated-reference/profile-Options),
**UG1700** [Enabling Profile and Debug when Linking](https://docs.amd.com/r/en-US/ug1700-vitis-accelerated-data-center/Enabling-Profile-and-Debug-when-Linking).
If the layout is empty, rebuild per SKILL.md Workflow §3. Live counter reads on a loaded
design: **UG1700** [Using the xrt-smi Utility](https://docs.amd.com/r/en-US/ug1700-vitis-accelerated-data-center/Using-the-xrt-smi-Utility)
(`debug-ip-status`). See [user_guides.md](user_guides.md).

Contents:

- Extract the section
- Outcomes
- JSON shape
- `m_type` values
- `m_properties` bit masks
- Quick inspection checklist
- Alternative: loaded device sysfs

## Extract the section

`xclbinutil` is in `$XILINX_VITIS/bin` (on PATH after sourcing Vitis) and in an XRT install
(`$XILINX_XRT/bin`; `%XILINX_XRT%\bin\xclbinutil.exe` on Windows).

```bash
xclbinutil --input <design.xclbin> \
  --dump-section DEBUG_IP_LAYOUT:JSON:debug_ip_layout.json
```

Equivalent short input flag: `-i <design.xclbin>`.

**Outcomes**

| Result | Interpretation |
|--------|----------------|
| Command succeeds, JSON has `debug_ip_layout.m_count` > 0 | Profiling IP is present — parse entries below |
| `m_count` is 0 or array empty | Section exists but **no monitors** — rebuild per SKILL.md Workflow §3 |
| `ERROR: Section 'DEBUG_IP_LAYOUT' does not exist` (exit 100; 2026.2 prints "does not exists") | **No profiling IP** in this xclbin — rebuild per SKILL.md Workflow §3 |

Optional: `xclbinutil -i <xclbin> --info` lists sections at a high level; use the
dump command above for structured analysis.

## JSON shape

```json
{
  "debug_ip_layout": {
    "m_count": "N",
    "m_debug_ip_data": [
      {
        "m_type": "ACCEL_MONITOR",
        "m_index": "0",
        "m_properties": "7",
        "m_major": "1",
        "m_minor": "1",
        "m_base_address": "0x...",
        "m_name": "vadd_1"
      }
    ]
  }
}
```

`m_name` is the primary key for mapping a monitor to a **compute unit**, **memory port**,
or **stream connection**. AM names are the CU instance name (for example `vadd_1`). AIM names
are `<cu>/<port>-<memory>` (for example `my_kernel_1/m_axi_gmem0-DDR[0]`), so an exact match on
`<cu>/<port>` alone fails.

## `m_type` values (profiling-relevant)

| `m_type` | Role | Needed for |
|----------|------|------------|
| `ACCEL_MONITOR` | CU execution / occupancy / stalls | Kernel overlap, pipelining, hang (CU idle vs active) |
| `AXI_MM_MONITOR` | Memory interface counters + trace | HBM/DDR/PLRAM bytes per port |
| `AXI_STREAM_MONITOR` | Stream counters + trace | AXI-Stream data volume between kernels |
| `AXI_TRACE_FUNNEL` | Multiplexes trace streams | Device timeline trace |
| `AXI_MONITOR_FIFO_LITE` / `AXI_MONITOR_FIFO_FULL` | Trace offload through a FIFO (`FIFO:<size>`; always in `hw_emu`) | Device timeline trace |
| `TRACE_S2MM` | Trace data mover into the `--profile.trace_memory` bank | PL `device_trace` offload |
| `ACCEL_DEADLOCK_DETECTOR` | Detects CU AXI deadlocks | `pl_deadlock_detection=true` |
| `AXI_NOC` | Platform NOC visibility | System-level bandwidth (not CU-local) |
| `LAPC` / `AXI_STREAM_PROTOCOL_CHECKER` | Protocol checking | Debug, not primary perf |

`TRACE_S2MM_FULL` is added only for AIE trace, after its `TRACE_S2MM`. It does not
indicate PL trace.

Types like `ILA`, `AXI_DMA`, `HSDP_TRACE` are specialized debug — mention only if
present and relevant to the user's question.

## `m_properties` bit masks (AM / AIM / ASM)

XDP interprets compile-time properties when loading the xclbin:

| Mask | Value | Applies to | Meaning |
|------|-------|------------|---------|
| Trace enabled | `0x1` | AM, AIM, ASM | Monitor supports **trace** (not counters-only). Required for meaningful `device_trace` timelines on that monitor. |
| AM stall | `0x4` | AM only | **Stall trace** compiled in — runtime `stall_trace` can emit stall events. `-t hw` only. |
| Always set | `0x2` | AM, AIM | Set by v++ on every AM and AIM. Ignore it when reading the other bits. |

**Examples**

- AM and AIM always have `0x2` set: `"2"` = counters only, `"3"` = trace, `"7"` = trace + AM stall.
  Add `+8` for 64-bit counters: always on AIM, on AM except on Versal, so `"10"`, `"11"` and
  `"15"` on non-Versal AMs.
- Counters-only kernel-port AIM reads `"10"` (always 64-bit).
- ASM: trace bit only (`"1"` = trace).
- Test the bits, not the value: `& 1` for trace, `& 4` for AM stall.

## Quick inspection checklist

When reviewing `debug_ip_layout.json`, report:

1. **Count** of each type: AM, AIM, ASM, TRACE_S2MM, funnel/FIFO, ADD.
2. **Trace readiness**: any AM/AIM/ASM with `m_properties & 1`?
3. **Stall readiness**: any AM with `m_properties & 4`?
4. **Offload path**: `TRACE_S2MM` (trace_memory bank), or `AXI_MONITOR_FIFO_LITE` /
   `AXI_MONITOR_FIFO_FULL` (FIFO offload, always in `hw_emu`), present for timeline capture?
5. **Coverage**: do AIM/ASM `m_name` entries cover the user's kernel ports / streams?

If (1) is zero for AM/AIM/ASM → rebuild per SKILL.md Workflow §3 before runtime ini
will help.

If neither offload in (4) is present but timelines are needed → rebuild per SKILL.md
Workflow §3.

## Alternative: loaded device sysfs

On a running system with the xclbin loaded, `debug_ip_layout` is also exposed under
the device sysfs tree (see XRT `sysfs.rst`). Prefer **xclbinutil** when the user
has only the xclbin file or has not yet deployed to hardware.
