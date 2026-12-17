<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Outputs, exports and the verdict

Five files are always written to the output folder, `power_rail.xdc` on Versal parts, and
`dashboard.html` when the user asked for the dashboard; all are checked by
`scripts/validate_outputs.py`. Without the
dashboard, `power_data.json` carries `"dashboard": {"requested": false}`, `controls` and
`combination.clusters` are empty, and a `dashboard.html` left in the folder from an earlier run
fails the check.

| File | How |
|---|---|
| `power_data.json` | `pdm_execute`; the shared schema is its contract |
| `dashboard.html` | only if requested: `scripts/render_dashboard.py power_data.json dashboard.html` |
| `REPORT.md` | file tool; shape in `references/report-skeleton.md` (estimate skeleton) |
| `power_model.pdm` | `prj.save(path)`; it has no overwrite flag, so remove an old file first |
| `power_model.py` | `write_model_script(path, part)` from the helpers |
| `power.pwr` | `prj.export_text(path, format='pwr', overwrite=True)` |
| `power_rail.xdc` | `prj.export_xdc(path, thermal_constraints=<legal value>, enable_rails=True, overwrite=True)`; Versal parts only |

- Pass **absolute** paths to every export. The engine adds the expected extension if it is
  missing.
- `thermal_constraints` takes a value from `prj.xdc_thermal_constraints`; read the list, do
  not type one. Keep `enable_rails=True`: turning it off removes the supply-rail lines the file
  exists to carry.
- Read each file back (exists, not empty) before listing it as written.
- **Save the model last, by its path.** After the final change to the model, with any sweep
  restored, remove `power_model.pdm` and call `prj.save('<output>/power_model.pdm')`. Do not use
  a bare `prj.save()`: it writes to the file the project was last saved to, which after the
  checkpoint in `references/build-order.md` is `cache/before_logic.pdm`, and leaves
  `power_model.pdm` at an earlier state. Read `prj.total_power` back and check it equals
  `baseline.total_w` before writing `power_data.json` and `REPORT.md`.
- `export_xdc` raises on UltraScale+ and Kria parts: PDM exports rail constraints for Versal
  only. Then record `"xdc": {"written": false, "reason": "<the message>"}` in `power_data.json`,
  leave no `power_rail.xdc` in the folder, and say so in the report. The validator accepts the
  missing file only with that record, and never on a Versal part.
- `export_python` does not exist on 2026.1, which is why the script is recorded from
  `record_step()` instead of exported. If a later engine has it, the recorded script is still
  the one this skill ships.

## Replay: the script must rebuild the number

1. Write `power_model.py`.
2. Start a **second** engine session with a new `session_id` and its own `working_dir`.
3. In that session set `REPLAY_DIR` to a folder inside the output and run the script text with
   `runpy.run_path(path, init_globals=globals())`. It prints `TOTAL <watts>`.
4. Record the printed total in `model_replay.total_w`, the number of recorded steps in
   `model_replay.steps`, and the session id. Stop the second session.
5. The validator fails the run if the replayed total differs from the estimate beyond the drift
   tolerance. A mismatch means a write was not recorded; record the missing writes with
   `record_step()` and replay again.

## Rails

`read_rails(prj)` returns the `rails` object. It reads the power design's
`power_rail_characteristics` and `power_delivery_design` summaries and the rail-consolidation
setting. The column names are the engine's own. A part with no power design gives
`available: false` and a note; add a `gaps[]` entry saying so. Do not change the consolidation
setting unless the user asks, and report which one the figures were read under.

## Verdict

Recomputed by the validator, so compute it the same way:

| Total against the stated budget | `verdict.status` |
|---|---|
| below 80% of the budget | `OK` |
| 80% up to and including the budget | `AT_RISK` |
| above the budget | `OVER` |
| no budget stated | `NO_BUDGET` |

`verdict.basis` is one sentence with the total, the budget and the margin; `margin_w` is the
budget minus the total (negative when OVER). The verdict is the first line of the report and
the banner on the dashboard. With no budget, say so there: nothing in the page says whether
the figure fits.

The 80% margin is a skill default. It is a single constant in the
validator and the schema text, so it can change in one place.

## Comparing across versions

A total from one PDM release is not comparable with a total from another. To compare, keep
both runs' `power_model.py` and `power_data.json`, replay the same script on each engine, and
compare the two results; do not compare numbers taken from different runs.
