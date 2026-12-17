<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# SKU lock and the requirement table

Two checks that come before any model is built. Neither is optional: a model built for a
SKU the user did not confirm, or for requirements nobody agreed, is a number nobody can
defend.

Parts named in this file are illustrations of shape, never defaults. Read the parts the
engine lists in this installation and propose only those.

---

## Check 1 — the SKU lock

`new_project()` runs once, after all four parts of the SKU are fixed by the user. Do the
checks in this order and stop at the first that fails.

1. **Engine version.** If the user or the spec asked for a PDM version, compare it with
   `engine_version` from the `pdm_start` reply. A difference is stated, and the user
   chooses whether to continue. Record `tool.requested_engine_version` and
   `tool.version_match`; a mismatch also goes in `gaps[]` because a number from another
   release is not comparable. If no version was asked for, record `null` and `true`.
2. **Part available.** Look the part up with `get_parts` (and `get_enabled_ea()` where it
   exists). Nothing found means the part is not enabled in this installation; say that, never
   that it does not exist, and offer what the installation does list.
3. **Part fully specified.** The engine must resolve the request to exactly one ordering code
   with a base device, a package, a speed grade and a temperature grade. A family name, or a
   shortened name that matches several codes, stops here: list the matches and ask which. Do
   not pick one, even when one looks most likely.
4. **Echo and confirm.** Print the four parts with who fixed each:

       Base device     <from the part>     stated by you
       Package         <from the part>     stated by you
       Speed grade     <from the part>     confirmed by you
       Temperature     <from the part>     confirmed by you

   `user` means the user stated it; `user_confirmed` means the agent proposed it from the
   engine's list and the user accepted. There is no third value. If any part was chosen by
   the agent without the user seeing it, the check has not passed.
5. **Then `new_project()` once.** A second call in the same session invalidates the first
   handle. Record `device.sku_lock`, and `source.part_requested` with what the user
   actually typed.

The part string the engine returns must contain all four values; the validator compares them.

---

## Check 2 — the requirement table

Before any PDM write, turn the user's answers (and the spec or product brief, if one was
given) into a table, print it, and get a yes. Then model what is in it and nothing else.

| Column | Meaning |
|---|---|
| `rid` | R1, R2 ... |
| `claim` | The power-relevant requirement in the user's words |
| `source` | The answer to a question, the spec section, or the engine |
| `source_type` | `user`, `default`, `pdm_api`, `assumption` or `gap` |
| `target_block` | The block the engine reported that models it, found with discovery |
| `expected_value` | What the model should hold for it |

- Find `target_block` by looking at the blocks this device reports; never from a list in this
  skill. A requirement no block can model gets `target_block` null and status `gap`, and goes
  in `gaps[]` with its rid in `what`.
- A part-number-only run still has a table: operating conditions, each clock domain, the logic
  and memory the user gave, and each defaulted input (`default`).
- After a hard block is added, the engine can add records of its own. Read them back and add
  each as a new row with `source_type: pdm_api`, so the table matches the model.
- The table is also the audit: `audit[]` gets exactly one row per requirement (`rid` set),
  saying whether the model holds the value after read-back.
- Print the table as text and end the turn; do not hide it behind a question dialog.

---

## Budget

Ask for a power budget in watts in the first round, with the operating conditions. It is not
a model input; it only sets the verdict. No budget is a valid answer: the verdict is
`NO_BUDGET` and the report says so plainly. See `outputs.md` for the verdict rule.
