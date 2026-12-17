<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# SysMon Health Check — Reference Data

## Nominal Supply Voltages

Typical values from each family's data sheet, Recommended Operating Conditions table. Where a row lists several values, the nominal depends on the device's grade, shown in brackets: for Versal the voltage class, the letter after the speed-grade digit in the part number (`-2MP` is M); for the other families the speed grade, with the voltage option where named (`-2LE`, `-3E`). Where a row starts with an unlabelled value, that is the standard one, and values after `;` apply only to the grades named; Versal rows with several values label every value. SKILL.md Step 3 says how to pick one. "Versal" means the AI Core, AI Edge, Prime and Premium series. A rail with no row for its family has no nominal here.

| Supply | Family | Nominal | Source |
|--------|--------|---------|--------|
| VCCINT | 7 Series | 1.000V; 0.950V (-1LI, -2LI), 0.900V (-2LE 0.9V, Virtex-7 -1C with VID) | DS181, DS182, DS183 Table 2 |
| VCCINT | Zynq-7000 | 1.000V; 0.950V (-1LI) | DS187 Table 2 |
| VCCINT | UltraScale | 0.950V; 0.900V (Kintex -1L), 1.000V (Kintex -3, Virtex 1.0V devices) | DS892, DS893 Table 2 |
| VCCINT | UltraScale+, Zynq US+ | 0.850V; 0.720V (-1LI, -2LE at 0.72V), 0.900V (-3E) | DS922, DS923, DS925 Table 1 |
| VCCINT | Versal | 0.700V (L), 0.725V (-2LLI, and AI Edge XA L parts), 0.800V (M), 0.880V (H) — a -2LLI part powers up at 0.725V and its PMC may lower VCCINT to 0.700V above 25 °C, so both are normal | DS956–DS959 Table 1 |
| VCCAUX | 7 Series, Zynq-7000, UltraScale, UltraScale+, Zynq US+ | 1.800V | DS181–DS183, DS187, DS892, DS893 Table 2; DS922, DS923, DS925 Table 1 |
| VCCAUX, VCCAUX_PMC | Versal | 1.500V | DS956–DS959 Table 1 |
| VCCBRAM | 7 Series | 1.000V; 0.950V (-1LI, -2LI), 0.900V (Kintex-7 -2LE 0.9V, Virtex-7 -1C with VID) | DS181, DS182, DS183 Table 2 |
| VCCBRAM | Zynq-7000 | 1.000V; 0.950V (-1LI) | DS187 Table 2 |
| VCCBRAM | UltraScale | 0.950V; 1.000V (Kintex -3, Virtex 1.0V devices) | DS892, DS893 Table 2 |
| VCCBRAM | UltraScale+, Zynq US+ | 0.850V; 0.900V (-3E) | DS922, DS923, DS925 Table 1 |
| VCC_PMC, VCC_PSFP, VCC_PSLP | Versal | 0.700V (L), 0.800V (M), 0.880V (H, or an L or M grade run in overdrive; ask) | DS956–DS959 Table 1 |
| VCC_SOC, VCC_RAM | Versal | 0.800V (L, M), 0.880V (H) | DS956–DS959 Table 1 |
| VCC_PSINTFP, VCC_PSINTLP | Zynq US+ | 0.850V; 0.900V (-3E) | DS925 Table 1 |
| VCC_PSAUX | Zynq US+ | 1.800V | DS925 Table 1 |
| VUSER0-3 | UltraScale+ | user-defined | — |

## Versal chipscope-mcp Sensor Names (Beyond HW_SYSMON Properties)

`chipscope_sysmon` on a Versal device (see SKILL.md's Chipscope-mcp Path section) can report additional sensor names that the UG912 `HW_SYSMON` property table above does not cover — observed via live EAS-25 hardware testing on a VCK190. Where no fixed nominal exists, SKILL.md Step 3's "no row for the rail and family" rule already applies (report as INFO, no colour); this table only adds nominals where one genuinely exists.

| Sensor | Role | Nominal | Source |
|--------|------|---------|--------|
| `GTY_AVCC_<quad>` | GTY transceiver core supply (per quad, e.g. `_103`, `_200`) | 0.880V | DS957 Table 1 — every GTY quad read within 0.5% of this nominal across three independent VCK190 boards, both manual sessions and PR CI |
| `GTY_AVTT_<quad>` | GTY transceiver termination supply | 1.200V | DS957 Table 1 |
| `GTY_AVCCAUX_<quad>` | GTY transceiver auxiliary supply | 1.500V (same rail as `VCCAUX`) | DS957 Table 1 |
| `VCCAUX_SMON` | SysMon auxiliary supply | 1.500V (same rail as `VCCAUX_PMC`, not `VCCAUX`) | DS956–DS959 Table 1 |
| `VCC_BATT` | RTC battery-backed rail | No fixed nominal — depends on the board's external battery/connection; report the value as-is, do not score it against a nominal | — |
| `VP_VN` | Dedicated analog input pair | Not a supply rail — informational only, no nominal | — |
| `VCCO_<bank>` | I/O bank supply (bank number suffix, e.g. `_306`, `_700`) | Per-design, set by the I/O standard in use on that bank — no fixed device nominal. Use the nearest standard I/O rail voltage (1.1V/1.2V/1.5V/1.8V/3.3V etc.) only as a sanity check, not a strict pass/fail nominal | — |

## Temperature Thresholds

| Condition | Status | Action |
|-----------|--------|--------|
| Temp < 70°C | GREEN | Normal operation |
| 70–85°C | YELLOW | Monitor closely; check cooling |
| 85–100°C | ORANGE | Reduce workload or improve cooling |
| ≥ 100°C | RED | Critical — approaching OT shutdown |
| OT alarm active | CRITICAL | Device at risk of damage |

## Overall Health Score (1-5)

Overall score = min(temp_score, supply_score, alarm_score). Each of the three is the lowest score in its column whose condition applies:

| Score | temp_score | supply_score | alarm_score (`alarm_status`) |
|-------|------------|--------------|------------------------------|
| 5 | Every temperature GREEN | Every supply GREEN | No alarm: every `FLAG.ALMx` and `FLAG.OT` is 0 (CLEAR) |
| 4 | A temperature YELLOW | — | — |
| 3 | — | A supply YELLOW | — |
| 2 | A temperature ORANGE | A supply ORANGE | Non-OT alarm: a `FLAG.ALMx` is 1 (ORANGE) |
| 1 | A temperature RED | A supply RED (outside ±10%) | OT alarm: `FLAG.OT` is 1 (CRITICAL) |

- A supply reported as N/A or INFO has no colour and is not scored.
- Alarm flags not read (a Versal hw_sysmon object has no `FLAG.*`, and chipscope-mcp returns no alarms): `alarm_status` is NOT_READ, never CLEAR. There is no alarm_score, so the overall score = min(temp_score, supply_score).
- `CONFIG_REG.OT` == 1 (OT shutdown disabled) is not an alarm and is not scored: `alarm_status` and the overall score are the same as with OT shutdown enabled. It is reported as `ot_enabled: false` and as the HIGH recommendation in the Recommendation Engine.
- `overall_status` is the worst of the temperature, supply and alarm statuses, in the order GREEN, YELLOW, ORANGE, RED, CRITICAL. CLEAR counts as GREEN, and NOT_READ is left out.

## Alarm Threshold Register Map (UG580 — UltraScale/US+)

Not on Versal: `get_hw_sysmon_reg` blocks the Vivado session there (SKILL.md, Step 2). Versal thresholds are the `*_TH_UPPER` / `*_TH_LOWER` properties.

| Register | Address | Description | Alarm |
|----------|---------|-------------|-------|
| Temp Upper | 50h | Temperature alarm upper | ALM[0] |
| VCCINT Upper | 51h | VCCINT alarm upper | ALM[1] |
| VCCAUX Upper | 52h | VCCAUX alarm upper | ALM[2] |
| OT Upper | 53h | Over-temp upper (LSB[3:0]=0011 to activate) | OT |
| Temp Lower | 54h | Temperature alarm lower | ALM[0] |
| VCCINT Lower | 55h | VCCINT alarm lower | ALM[1] |
| VCCAUX Lower | 56h | VCCAUX alarm lower | ALM[2] |
| OT Lower | 57h | Over-temp lower | OT |
| VCCBRAM Upper | 58h | VCCBRAM alarm upper | ALM[3] |
| VCCBRAM Lower | 5Ch | VCCBRAM alarm lower | ALM[3] |
| VUSER0 Upper | 60h | User supply 0 upper (US+ only) | ALM[8] |
| VUSER1 Upper | 61h | User supply 1 upper (US+ only) | ALM[9] |
| VUSER2 Upper | 62h | User supply 2 upper (US+ only) | ALM[10] |
| VUSER3 Upper | 63h | User supply 3 upper (US+ only) | ALM[11] |
| VUSER0 Lower | 68h | User supply 0 lower (US+ only) | ALM[8] |
| VUSER1 Lower | 69h | User supply 1 lower (US+ only) | ALM[9] |
| VUSER2 Lower | 6Ah | User supply 2 lower (US+ only) | ALM[10] |
| VUSER3 Lower | 6Bh | User supply 3 lower (US+ only) | ALM[11] |

## Status Register Map (UG580 — address → sensor)

| Address | Sensor |
|---------|--------|
| 00h | Temperature |
| 01h | VCCINT |
| 02h | VCCAUX |
| 03h | VP/VN |
| 04h | VREFP |
| 05h | VREFN |
| 06h | VCCBRAM |
| 10h–1Fh | VAUXP[0:15]/VAUXN[0:15] |
| 20h | Max Temperature |
| 21h | Max VCCINT |
| 22h | Max VCCAUX |
| 24h | Min Temperature |
| 25h | Min VCCINT |
| 26h | Min VCCAUX |

## HW_SYSMON Properties (UG912)

**Read-only sensor properties** (names read with `list_property` on a Zynq UltraScale+ and a Versal device, Vivado 2026.1; rails depend on the design):
- UltraScale+: TEMPERATURE, MAX_TEMPERATURE, MIN_TEMPERATURE, TEMPERATURE_SCALE;
  VCCINT, VCCAUX, VCCBRAM, VP_VN, VUSER0-VUSER3, VCC_PSINTLP, VCC_PSINTFP, VCC_PSAUX (Zynq US+);
  the Zynq US+ PS SysMon (a second hw_sysmon object) adds VCCO_PSIO0-3, VCCO_PSDDR, PS_MGTRAVCC, PS_MGTRAVTT;
  min/max as `MAX_<rail>` and `MIN_<rail>` (for example MAX_VCCINT)
- Versal: DEVICE_TEMP, DEVICE_TEMP_MAX, DEVICE_TEMP_MIN, DEVICE_TEMP_SCALE;
  rails such as VCCAUX, VCC_PMC, VCC_PSFP, VCC_PSLP, VCC_SOC, each with `<rail>_MAX` and `<rail>_MIN`

**Alarm flag properties (read-only; UltraScale+, none on Versal):**
FLAG.ALM0 (temp), FLAG.ALM1 (VCCINT), FLAG.ALM2 (VCCAUX), FLAG.ALM3 (VCCBRAM),
FLAG.ALM4 (VCC_PSINTLP), FLAG.ALM5 (VCC_PSINTFP), FLAG.ALM6 (VCC_PSAUX) (UG580 Table 4-12),
FLAG.ALM8–ALM11 (VUSER0–3), FLAG.OT, FLAG.JTGD (JTAG disable), FLAG.JTGR, FLAG.REF (reference)

**Config properties (read-write):**
CONFIG_REG.OT, CONFIG_REG.ALM0–ALM6,
CONFIG_REG.SEQ (sequencer mode), CONFIG_REG.AVG (averaging),
CONFIG_REG.CH (channel selection), CONFIG_REG.PD, CONFIG_REG.BU,
CONFIG_REG.EC, CONFIG_REG.MUX, CONFIG_REG.ACQ

**Calibration (read-only):**
ADC_OFFSET, ADC_GAIN, SUPPLY_OFFSET (as read on Zynq UltraScale+; none on Versal)

## Recommendation Engine

| Condition | Severity | Recommendation |
|-----------|----------|---------------|
| FLAG.OT == 1 | CRITICAL | Reduce device activity immediately. Check heatsink/fan. |
| Temp > 100°C | CRITICAL | Approaching OT shutdown. Reduce clock frequency. |
| Temp > 85°C | HIGH | Verify heatsink contact, airflow, ambient temperature. |
| CONFIG_REG.OT == 1 (disabled) | HIGH | OT shutdown disabled. Enable: `set_property CONFIG_REG.OT 0 $s; commit_hw_sysmon $s` |
| Supply outside ±10% | CRITICAL | Check board power delivery, decoupling, regulator output. |
| Supply outside ±5% | HIGH | Supply rail marginal. Monitor under load. |
| VCCINT min < nominal - 5% | HIGH | VCCINT drooped. Check IR drop, decoupling capacitors. |
| Any FLAG.ALMx == 1 (non-OT alarm) | MEDIUM | Review threshold: `get_hw_sysmon_reg $s <addr>` (UltraScale/US+/7 Series); on Versal, the `*_TH_UPPER` / `*_TH_LOWER` property |
| Temp max >> current | MEDIUM | Temperature spiked earlier. Review thermal design. |

## report_data.json Schema

```json
{
  "metadata": {
    "skill": "hw-sysmon", "version": "1.0.0",
    "timestamp": "<ISO8601>", "device": "<part>",
    "device_family": "versal|ultrascale-plus|ultrascale|7series|zynq-us-plus",
    "sysmon_description": "<DESCRIPTION, e.g. SysMon>", "temperature_scale": "Celsius"
  },
  "temperature": {
    "current": 45.2, "max_recorded": 67.1, "min_recorded": 23.4,
    "ot_threshold": 125.0, "margin_to_ot": 79.8, "status": "GREEN"
  },
  "supplies": [
    { "name": "VCCINT", "current": 0.851, "nominal": 0.850,
      "max_recorded": 0.862, "min_recorded": 0.840,
      "deviation_pct": 0.12, "status": "GREEN" }
  ],
  "alarms": {
    "ot_active": false, "ot_enabled": true, "active_alarms": [],
    "threshold_registers": {}
  },
  "calibration": { "adc_a_offset": "0x007e", "adc_a_gain": "0x0000" },
  "assessment": {
    "temperature_status": "GREEN", "supply_status": "GREEN",
    "alarm_status": "CLEAR|ORANGE|CRITICAL|NOT_READ", "overall_score": 5, "overall_status": "GREEN"
  },
  "recommendations": []
}
```

## REPORT.md Template

```markdown
# Device Health Check Report

**Device:** [part] | **Family:** [family] | **Date:** [timestamp]

## Executive Summary

| Metric | Value | Status |
|--------|-------|--------|
| Overall Health | X/5 | 🟢/🟡/🔴 |
| Die Temperature | XX.X °C | 🟢/🟡/🔴 |
| OT Margin | XX.X °C | ✅/⚠️/❌ |
| VCCINT | X.XXX V | 🟢/🟡/🔴 |
| VCCAUX | X.XXX V | 🟢/🟡/🔴 |
| Active Alarms | N | ✅/❌ |

## Supply Voltages
| Supply | Current | Nominal | Deviation | Min | Max | Status |
|--------|---------|---------|-----------|-----|-----|--------|

## Alarm Status
| Alarm | Status | Threshold |
|-------|--------|-----------|

## Recommendations
[Prioritized list]
```

## Tcl Command Quick Reference

| Command | Purpose |
|---------|---------|
| `get_hw_sysmons` | List SysMon objects on current device |
| `refresh_hw_sysmon $s` | Refresh all properties from hardware |
| `get_property TEMPERATURE $s` | Read formatted temperature |
| `get_property VCCINT $s` | Read formatted supply voltage |
| `get_hw_sysmon_reg $s 00` | Read raw register at hex address (UltraScale/US+/7 Series only, never on Versal) |
| `set_hw_sysmon_reg $s 50 <hex>` | Write alarm threshold register (UltraScale/US+/7 Series register map) |
| `commit_hw_sysmon $s` | Commit property changes to hardware |
| `report_property -all $s` | List all properties on this SysMon |

## References

- **UG908**: Vivado Programming and Debugging — hw_sysmon Tcl commands
- **UG912**: Vivado Properties Reference — HW_SYSMON properties
- **UG835**: Vivado Tcl Commands Reference — get_hw_sysmons, refresh_hw_sysmon, get/set_hw_sysmon_reg
- **UG580**: UltraScale System Monitor User Guide — register map, alarms, SYSMONE1/E4
- **AM006**: Versal System Monitor Architecture Manual — PMC SysMon, Q8.7 format
- **UG480**: 7 Series XADC User Guide
- **UG1085**: Zynq UltraScale+ TRM Ch.9 — PS/PL SYSMON
