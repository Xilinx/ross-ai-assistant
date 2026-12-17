<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# `sysdbg_noc` result shape (`subsystem.1.0.0`)

Read only the fields listed here. If a field you need is not listed, report it as unavailable. Do not guess its name or value.

Source: the shared `SubsystemResult` class in sys-dbg-util (`common/results/results.py`). No JSON Schema file is published. This page was written from real VCK190 output (chipscope-mcp 1.5.2, sys-dbg-util 2026.2.0.287 and .297).

## Top level

`success`, `subsystem`, `issue_count`, `output_format`, `verbose`, `result`.

`result`: `schema_version`, `summary`, `modules[]`, `issues[]`.

`result.summary`: `modules_found`, `modules_accessible`, `error_count`, `warn_count`.

## Pages

Newer chipscope-mcp releases cut a reply over 40,000 characters into pages. Older ones (2026.11.1 and before) send the whole reply, and the client may save it to a file.

A cut page repeats the reply's own fields and adds:

- `truncated: true`, `rows_returned`, `rows_requested`.
- `next_page`: call `sysdbg_noc` again with exactly these arguments (they include `cursor`).
- `message`, `report_id`, `read_at`.

The last page has no `truncated` and no `next_page`. Rows are `result.issues[]` first, then `result.modules[]`. A module too big for one page comes as consecutive entries with the same `name`; join their `properties` in order.

## `result.modules[]`

| Field | Notes |
|---|---|
| `name` | For example `NOC_NMU_32`. |
| `module_type` | `NOC_NMU` or `NOC_NSU`. |
| `accessible`, `inaccessible_reason` | `false` plus a reason when the module could not be read. |
| `metadata.base_address` | **Decimal integer.** Format as hex for the report. |
| `properties[]` | One entry per register. See below. |

`properties[]` entry: `name` (`REG_ISR`, `REG_1ST_ERR_NUM`, ...), `value` (integer), `value_formatted` (hex string), `status`, `address` (decimal integer), `details`.

- `status` seen in output: `pass`, `fail`. The shared contract also allows `warn`, `unchecked`, `expected_info`, `not_available`.
- For `REG_ISR`, `details` is keyed by the active bit names (for example `axi_rules_wr`).
- `REG_1ST_ERR_INFO_0` to `_7` appear only with `verbose=true`.

## `result.issues[]`

`issues[]` holds only findings the analyzer matched to a rule or decoded without a match. It does not hold every latched error. Always build the finding list from `modules[]`.

| Field | Notes |
|---|---|
| `module_name`, `node_name` | Join key to `modules[].name`. |
| `module_base_address` | **Hex string** (not decimal). |
| `severity`, `title`, `analysis_state` | `severity` is lowercase. |
| `err_num` | Present for register findings. Absent for analyzer warnings. |
| `isr.active_bits[]` | `name`, `lsb`, `msb`, `value`. |
| `error_registers[]` | `verbose=true` only. Keyed by `register_name`. Same `active_bits` shape. |

`err_num`: `status`, `raw_value`, `decode`, `rule`.

`err_num.rule`: `status`, `rule_id`, `rule_type`, `severity`, `severity_display`, `category_display`, `description`, `burst_type`, `corrective_action`, `error_handling`.

- `rule.status` is `matched` when a rule applies. Other values mean no rule data.
- `corrective_action` can be an empty string. Use the Fix Guidance table then.

**Duplicates:** each issue also repeats the rule data under capitalised keys (`Rule ID`, `Severity`, `Description`, `Corrective Action`, `Decode`, ...). Ignore them. Use `err_num.rule` and `err_num.decode`.

## Trimmed sample (UC3, `verbose=true`)

```json
{
  "success": true, "issue_count": 1,
  "result": {
    "schema_version": "subsystem.1.0.0",
    "modules": [{
      "name": "NOC_NMU_32", "module_type": "NOC_NMU", "accessible": true,
      "metadata": {"base_address": 4140367872},
      "properties": [
        {"name": "REG_ISR", "value_formatted": "0x00010001", "status": "fail",
         "details": ["axi_rules_wr", "axi_rules_rd"]},
        {"name": "REG_1ST_ERR_NUM", "value_formatted": "0x00511142", "status": "fail"}
      ]
    }],
    "issues": [{
      "module_name": "NOC_NMU_32", "module_base_address": "0xF6C90000",
      "severity": "error", "analysis_state": "rule_matched",
      "err_num": {"status": "decoded", "raw_value": "0x00511142",
        "decode": {"error_type": "write", "component": "NMU"},
        "rule": {"status": "matched",
          "rule_id": "axi_rules_start_address_unaligned_to_axsize",
          "severity_display": "Fatal", "burst_type": "WRAP",
          "corrective_action": ""}},
      "isr": {"active_bits": [{"name": "axi_rules_wr", "lsb": 16, "msb": 16, "value": 1}]}
    }]
  }
}
```
