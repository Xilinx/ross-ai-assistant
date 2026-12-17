---
name: hw-sysmon
description: >
  Read device health (temperature, supply voltages, alarms) from a live FPGA/SoC via Vivado
  Hardware Manager hw_sysmon Tcl commands. Produces a structured health report (report_data.json),
  markdown summary (REPORT.md), and interactive HTML dashboard (dashboard.html). Supports all
  device families: Versal (AM006), UltraScale/UltraScale+ (UG580/SYSMONE1/SYSMONE4),
  7 Series / Zynq (UG480/XADC), and Zynq UltraScale+ MPSoC (UG1085). Use when user asks to
  "check device health", "read temperature", "check supply voltages", "sysmon status",
  "device health check", "thermal check", "power rail check", "alarm status", "OT status",
  "is the device overheating", "what is die temperature", "VCCINT voltage", or
  "monitor device health".
license: MIT
compatibility: Requires Vivado 2025.1+ with vivado-mcp, plus a live hw_server connection and a programmed device. On Versal, chipscope-mcp (chipscope_sysmon) is used first when it is installed.
metadata:
  version: "1.3.5"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# SysMon / Device Health Check

> **Beta** — this skill may change before general availability.

Reads live device health from connected hardware. Produces `report_data.json`, `REPORT.md`, and `dashboard.html`. Requires a live hw_server connection with a programmed device.

See [REFERENCE.md](REFERENCE.md) for register maps, property lists, voltage tables, JSON schema, and report templates.

**Routing:** Versal devices use chipscope-mcp (`chipscope_sysmon`) first when it is installed; every other family uses Vivado MCP (`vivado_execute` + `hw_sysmon` Tcl, below). If the part is not already known (from the user or an open Vivado session), connect with chipscope-mcp and run `chipscope_device(action="list")`: it reports each device's `family`. Use Vivado MCP on Versal only when chipscope-mcp is not installed or cannot connect, and never with `get_hw_sysmon_reg` there (see Step 2). See [Chipscope-mcp Path](#chipscope-mcp-path) below.

## Tools Used

**Vivado MCP** (plus the agent's own file tools):

| Tool | Purpose |
|------|---------|
| `vivado_execute` | Run all Tcl commands (`get_hw_sysmons`, `refresh_hw_sysmon`, `get_property`, `get_hw_sysmon_reg` (not on Versal), etc.). Every Tcl block in this skill MUST be run via `vivado_execute(session_id=..., command=<tcl>)`. |
| `vivado_doc_search` | Look up unfamiliar properties, register addresses, or device-family behavior. No `session_id` needed. |
| `vivado_status` | Check if a Vivado session is healthy before starting. No `session_id` needed for listing. |
| `vivado_list_sessions` | Find an active session to use (get its `session_id`). |
| Agent file tools | Write output files (report_data.json, REPORT.md, dashboard.html). |

**chipscope-mcp** (Versal): `chipscope_session`, `chipscope_device`, `chipscope_sysmon` (`action='read_all'`). See [Chipscope-mcp Path](#chipscope-mcp-path).

**No terminal commands, no Python.** Everything goes through Vivado MCP or, on Versal, chipscope-mcp, and the output files through the agent's file tools. The one exception is in Step 5: a terminal command may create the report folder, only when the file tool cannot.

---

## Efficiency Guidelines

- **Pass `session_id`** to every `vivado_execute` call — get it from `vivado_list_sessions` if unknown.
- **Batch Tcl** — send one `vivado_execute` with all reads, not one call per property.
- **Write reports to file** — do not dump full content in chat. Give a short summary only.
- **Use `vivado_doc_search`** when encountering unfamiliar hw_sysmon properties, register addresses, or device-family-specific behavior (e.g., Versal PMC SysMon vs. UltraScale SYSMONE4).
- **Do NOT** use `shell ls`, `shell find`, or `shell glob` to locate files.
- **Do NOT** use Vivado Tcl (`exec cat`, `open`, `read`) to read files. Use your agent file reader tool.
- **Do NOT** retry a failed Tcl command with different syntax. Use `vivado_doc_search` first, then report the error.

---

## Mandatory Workflow

**⚠️ Execute steps SEQUENTIALLY.** A full health check is incomplete until ALL THREE output files exist (REPORT.md, report_data.json, dashboard.html): write them before giving any summary. Two kinds of run write no files:
- **A run that stops before it has sensor data** (no hw_server, no hw_target, no hw_sysmon, `DEVICE_NOT_PROGRAMMED` on a Versal device, or no cs_server and no Vivado MCP to use instead): tell the user the reason and the next action in chat, then stop. Give no score and no status colour: no sensor was read, so the health of the device is not known. Do not call the device healthy or its alarms clear.
- **A targeted query** (the user asks about one reading or one group of readings, such as "what is the die temperature", "are the supply rails OK" or "is any alarm active", and not for a health check of the device): answer in chat.

### Step 1: Verify Connection & Discover SysMon

Run via `vivado_execute(session_id=<id>, command=<tcl below>)`:

```tcl
if {[llength [get_hw_servers]] == 0} { puts "ERROR: No hw_server. Run: connect_hw_server -url <host>:<port>"; return }
if {[llength [get_hw_targets]] == 0} { puts "ERROR: No hw_target. Run: open_hw_target"; return }
refresh_hw_device [current_hw_device]
set sysmons [get_hw_sysmons -quiet]
if {[llength $sysmons] == 0} { puts "ERROR: No hw_sysmon. Run: refresh_hw_device [current_hw_device]"; return }
puts "SYSMON_COUNT:[llength $sysmons]"
foreach s $sysmons { puts "SYSMON:$s DESC:[get_property DESCRIPTION $s]" }
set dev [current_hw_device]
puts "DEVICE:[get_property NAME $dev] PART:[get_property PART $dev]"
```

**Device family detection:**
- DESCRIPTION == `"XADC"` → 7 Series / Zynq (UG480)
- Versal (AM006): the hw_sysmon object has `DEVICE_TEMP` and no `TEMPERATURE`. UltraScale/US+ (UG580): `TEMPERATURE`. `DESCRIPTION` reads `SysMon` on the Versal and Zynq UltraScale+ objects checked, so it cannot tell them apart; `PART` names the device.
- Multiple sysmon objects on Zynq US+ → PS + PL SysMon (UG1085)

**Step 1 prints `ERROR:`** (no hw_server, no hw_target or no hw_sysmon) → STOP. Write no files and give no score. Tell the user what is missing and the command that the `ERROR:` line names (no hw_sysmon: `refresh_hw_device [current_hw_device]`).

---

### Step 2: Read All Sensor Data

**Auto-discover first** via `vivado_execute(session_id=<id>, command=<tcl below>)`, then read known properties:

```tcl
set s [lindex [get_hw_sysmons] 0]
refresh_hw_sysmon $s
puts "=== ALL PROPERTIES ==="
report_property -all $s
```

Parse the `report_property` output to discover device-specific properties (especially Versal extended supplies). Then read structured values:

**Property names differ by family.** Temperature is `DEVICE_TEMP`, `DEVICE_TEMP_MAX`, `DEVICE_TEMP_MIN` on Versal and `TEMPERATURE`, `MAX_TEMPERATURE`, `MIN_TEMPERATURE` on UltraScale+. Supply min/max are `<rail>_MAX` / `<rail>_MIN` on Versal and `MAX_<rail>` / `MIN_<rail>` on UltraScale+. Which rails exist depends on the design's SysMon setup. The block reads only names that `list_property` reports, and prints each rail as `<rail>:<value>` followed by `MAX=` / `MIN=` when the device records them (the `max_recorded` / `min_recorded` fields of `report_data.json`). On Versal the object has no `FLAG.*`, `CONFIG_REG.*` or calibration properties, so those sections print nothing: report the alarm status as not readable, not as clear.

```tcl
puts "=== TEMPERATURE ==="
set props [list_property $s]
foreach {label names} {TEMP {TEMPERATURE DEVICE_TEMP} TEMP_MAX {MAX_TEMPERATURE DEVICE_TEMP_MAX} TEMP_MIN {MIN_TEMPERATURE DEVICE_TEMP_MIN} TEMP_SCALE {TEMPERATURE_SCALE DEVICE_TEMP_SCALE}} {
  foreach n $names { if {$n in $props} { puts "${label}:[get_property $n $s]" } }
}
puts "=== SUPPLIES ==="
foreach p [lsort $props] {
  # rail values only: skip each rail's own _MAX/_MIN/_TH_*/_SCALE properties
  if {![regexp {^(VCC[A-Z0-9_]*|PS_MGT[A-Z0-9_]*|VUSER[0-3]|VP_VN)$} $p] || [regexp {_(MAX|MIN|TH_UPPER|TH_LOWER|SCALE)$} $p]} { continue }
  set line "${p}:[get_property $p $s]"
  # min/max: <rail>_MAX / <rail>_MIN on Versal, MAX_<rail> / MIN_<rail> on UltraScale+
  foreach {tag n} [list MAX ${p}_MAX MAX MAX_$p MIN ${p}_MIN MIN MIN_$p] { if {$n in $props} { append line " $tag=[get_property $n $s]" } }
  puts $line
}
puts "=== ALARMS ==="
foreach prop [lsort -dictionary [lsearch -all -inline -glob $props FLAG.*]] {
  puts "${prop}:[get_property $prop $s]"
}
foreach prop {CONFIG_REG.OT CONFIG_REG.ALM0 CONFIG_REG.ALM1 CONFIG_REG.ALM2 CONFIG_REG.ALM3 CONFIG_REG.SEQ CONFIG_REG.AVG CONFIG_REG.CH} {
  catch { puts "${prop}:[get_property $prop $s]" }
}
puts "=== CALIBRATION ==="
foreach prop [lsearch -all -inline -regexp $props {^(ADC_.*(OFFSET|GAIN)|SUPPLY_OFFSET)$}] {
  puts "${prop}:[get_property $prop $s]"
}
```

For alarm thresholds (raw registers on UltraScale/US+/7 Series, including VUSER on US+; threshold properties on Versal):
```tcl
puts "=== THRESHOLDS ==="
set props [list_property $s]
if {"DEVICE_TEMP" in $props} {
  foreach p [lsort $props] {
    if {[regexp {_TH_(UPPER|LOWER)$} $p]} { catch { puts "THR_${p}:[get_property $p $s]" } }
  }
} else {
  foreach {name addr} {TEMP_UPPER 50 VCCINT_UPPER 51 VCCAUX_UPPER 52 OT_UPPER 53 TEMP_LOWER 54 VCCINT_LOWER 55 VCCAUX_LOWER 56 OT_LOWER 57 VCCBRAM_UPPER 58 VCCBRAM_LOWER 5C VUSER0_UPPER 60 VUSER1_UPPER 61 VUSER2_UPPER 62 VUSER3_UPPER 63} {
    catch { puts "THR_${name}:[get_hw_sysmon_reg $s $addr]" }
  }
}
```

For auxiliary analog inputs (7 Series / XADC — 16 channels; skipped on Versal):
```tcl
puts "=== AUX CHANNELS ==="
if {"DEVICE_TEMP" ni [list_property $s]} {
  for {set i 0} {$i < 16} {incr i} {
    catch { puts "VAUX${i}:[get_hw_sysmon_reg $s [format %02x [expr {0x10 + $i}]]]" }
  }
}
```

**Versal: never call `get_hw_sysmon_reg`.** It addresses the UltraScale / 7 Series register map (UG580, UG480). A Versal hw_sysmon object has `DEVICE_TEMP`. On a VCK190 (Vivado 2026.1), the first call returned `0000` and the second call in the same Vivado session never returned; `catch` cannot help, and the session had to be restarted. Read Versal thresholds from the `*_TH_UPPER` / `*_TH_LOWER` properties, as the block above does.

**Multi-SysMon / multi-SLR:** Iterate all sysmon objects. On Zynq US+ there are PS + PL objects. On multi-SLR devices (e.g. VU9P) there may be one SysMon per SLR.
```tcl
foreach s [get_hw_sysmons] {
  puts "=== SYSMON: $s ==="
  refresh_hw_sysmon $s
  # ... repeat reads above for each $s ...
}
```

---

### Step 3: Assess Health

**Voltage:** Compare each supply to the nominal for the device's family (see [REFERENCE.md](REFERENCE.md) for tables). Flag ±3% YELLOW, ±5% ORANGE, ±10% RED.
- Several nominals listed: they depend on the grade, which no SysMon or hw_device property reports. Use the grade's nominal if it is known from the full part number or from the user (some grades, such as UltraScale+ -1LI/-2LE, allow two voltages, so ask). Otherwise use the listed nominal closest to the reading (the higher one if two are equally close), and state the nominal used and that the grade was assumed: a reading that matches a lower grade can hide a sagging rail on a higher-grade part.
- A rail that reads `0.000` V with a recorded minimum above its maximum (for example `MIN=2.997 MAX=0.000`) was never sampled by that SysMon: report N/A, not a colour; this check comes before the others. On a Zynq UltraScale+ the PS SysMon object shows this for rails it does not sample, such as `VCC_PSINTFP`, which the PL object reads.
- No row for the rail and family (for example `VCCO_*`, `VUSER*`, or a Versal Gen 2 rail): report the reading as INFO, with no colour.

**Temperature:** < 70°C GREEN, 70–85°C YELLOW, 85–100°C ORANGE, ≥100°C RED. Calculate `margin_to_ot = OT_threshold - current_temp` (not on the chipscope-mcp path, where OT threshold is not read).

**Alarms:** Any FLAG.ALMx == 1 (a non-OT alarm) → ORANGE. FLAG.OT == 1 → CRITICAL. Every FLAG.ALMx and FLAG.OT == 0 → CLEAR. Alarm flags not read (Versal, chipscope-mcp) → NOT_READ, never CLEAR. CONFIG_REG.OT == 1 (OT shutdown disabled) is a configuration finding, not an alarm: it does not change `alarm_status` or the score. Report it as `ot_enabled: false` with the HIGH recommendation from [REFERENCE.md](REFERENCE.md).

**Overall score (1-5):** Score = min(temp_score, supply_score, alarm_score), each from the Overall Health Score table in [REFERENCE.md](REFERENCE.md): a non-OT alarm gives alarm_score 2, FLAG.OT gives 1. When the alarm flags are not read there is no alarm_score: Score = min(temp_score, supply_score).

---

### Step 4: Generate Recommendations

Apply all matching rules from the recommendation engine in [REFERENCE.md](REFERENCE.md). Prioritize by severity: CRITICAL → HIGH → MEDIUM → INFO.

---

### Step 5: Write Output Files

**⚠️ Write ALL files before giving any summary.** A run that stopped before it had sensor data, and a targeted query, do not reach this step. Use the agent's file creation tool (not Vivado Tcl).

Write the three files below under `vivado_agentic_ai_reports/hw-sysmon/`. Most file creation tools create the folder when they write the first file, so do not create it beforehand. Only if the tool reports that the folder does not exist, run `mkdir -p vivado_agentic_ai_reports/hw-sysmon` (the one terminal command this skill allows; never Vivado Tcl), then write the files.

| File | Format | Content |
|------|--------|---------|
| `report_data.json` | JSON | Structured metrics (schema in [REFERENCE.md](REFERENCE.md)) |
| `REPORT.md` | Markdown | Executive summary (template in [REFERENCE.md](REFERENCE.md)) |
| `dashboard.html` | HTML | Chart.js: temp gauge, voltage bars, alarm panel, min/max chart |

Dashboard loads `report_data.json` via `fetch()` at runtime.

---

## Design-Specific Rules

**All outputs MUST use ACTUAL values. NO generic placeholders.**

| Rule | Wrong | Correct |
|------|-------|---------|
| Temperature | "temperature is fine" | "Die temp: 67.3°C (margin: 57.7°C to OT)" |
| Supply | "VCCINT looks ok" | "VCCINT: 0.848V (nominal 0.850V, -0.24%)" |
| Alarms | "no alarms" | "ALM0-ALM3: CLEAR, OT: CLEAR, OT detection: ENABLED" |
| Part | "the device" | "xcvu9p-flga2104-2L-e" |

---

## Error Handling

| Error | Symptom | Action |
|-------|---------|--------|
| No hw_server | `get_hw_servers` empty | Stop, no files, no score. Guide: `connect_hw_server -url localhost:3121` |
| No hw_target | `get_hw_targets` empty | Stop, no files, no score. Guide: `open_hw_target` |
| No hw_sysmon | `get_hw_sysmons` empty | Stop, no files, no score. Guide: `refresh_hw_device [current_hw_device]` |
| Property missing | `get_property` error | Skip, note as N/A (e.g., VUSER0 on 7 Series) |
| Unknown property | Unfamiliar device/family | `vivado_doc_search` for "hw_sysmon \<family\>" |
| Stale data | `refresh_hw_sysmon` fails | Check: `current_hw_server` |
| Vivado stops responding | `get_hw_sysmon_reg` was called on Versal | Restart the Vivado session (hw_server is not affected). On Versal, read thresholds as `*_TH_*` properties. |
| No cs_server (chipscope-mcp) | Connect returns `CONNECTION_FAILED` for cs_server, or `chipscope_sysmon` returns `CS_SERVER_REQUIRED` | Reconnect without `cs_server_url` so chipscope-mcp can auto-start one. If connect still warns that no cs_server could be started, ask the user for a running cs_server URL (or use Vivado MCP). |

---

## Examples

**"What is the die temperature?"** → Steps 1-2 (the `=== TEMPERATURE ===` lines only) → answer in chat, no files: "Die temp: 45.2°C (max: 67.1°C, min: 23.4°C). OT margin: 79.8°C. GREEN."

**"Full device health check"** → Full workflow Steps 1-5 → JSON + REPORT.md + dashboard.html with all supplies, alarms, recommendations.

**"Full device health check", Step 1 prints `ERROR: No hw_sysmon`** → stop after Step 1, no files, no score → "No SysMon found on xczu9eg, so no sensor was read and there is no health result. Run `refresh_hw_device [current_hw_device]`, then ask again."

**"Check health on ZU+ board"** → Discover 2 hw_sysmons (PS + PL) → Read both → Unified report with PS/PL sections.

---

## Chipscope-mcp Path

First choice on Versal (see Routing). Session lifecycle per VIVADO-PATTERNS.md Pattern 19 (vivado-skill-creator):

```
chipscope_session(action="connect", hw_server_url="TCP:<host>:3121")
chipscope_device(action="list")                                  # the Versal device; if several, the one the user named, else ask
chipscope_device(action="select", device_selector="index:<N>")
chipscope_sysmon(action="read_all")
chipscope_session(action="disconnect")                           # a session this skill opened, also after an error
```

Pass `cs_server_url` only when the user names a `cs_server` that is already running. Omitting it lets chipscope-mcp reuse a `cs_server` at `<host>:3042` or start one automatically; an explicit `cs_server_url` disables auto-start and fails with `CONNECTION_FAILED` if nothing listens there.

This replaces Steps 1-2; continue with Step 3. If no listed device is Versal, disconnect and use Vivado MCP from Step 1.

`chipscope_sysmon` actions: `list_sensors`, `read`, `read_all`, `poll` (confirmed against `chipscope-mcp/src/chipscope_mcp/tools/chipscope_sysmon.py`). Use `read_all` for the full health-check workflow; `read` with a `sensors` list for a targeted query (e.g. "what is the die temperature").

- It reads only the sensors in the design's SysMon measurement schedule (`list_sensors`). `list_sensors(include_all=true)` also lists sensors that are not scheduled; reading one fails with `INVALID_PARAMETER` because the hardware does not measure it. Report such a rail as not measured.
- **No alarms or thresholds.** `read_all` returns the temperature (current, max, min) and the scheduled supply voltages only: no `FLAG.*`, OT state, thresholds or calibration. Report the alarms, `ot_active`, `ot_enabled` and `margin_to_ot` as not read (`null`), not as clear, and score from temperature and supplies. Do not fill the gap with `get_hw_sysmon_reg`: on Versal its second call in a Vivado session hangs Vivado.
- `DEVICE_NOT_PROGRAMMED` on a Versal device means no design is loaded: tell the user in chat and stop, with no files and no score; do not program the device or switch to Vivado MCP unless the user asks. On other families `chipscope_sysmon` returns the same error even when the device is configured, so use Vivado MCP there.

---

## Integration

**Downstream:** `hw-ila-debug` / `hw-vio-debug` (if anomalies found), IBERT Eye Scan (if supply marginal)
**Complementary:** congestion-analysis (if running hot from switching activity)
**Multi-SLR:** On SSIT devices (VU9P, VU13P, etc.), iterate all `[get_hw_sysmons]` and report per-SLR health

---

## Metadata

**Keywords:** sysmon, health, temperature, voltage, VCCINT, VCCAUX, VCCBRAM, alarm, OT, thermal, hw_sysmon, dashboard
**Confidence Threshold:** 0.80
