---
name: vivado-convert-flat-to-dfx
description: >
  Convert a flat Vivado design to a DFX-ready project for a supported
  UltraScale+ (including Spartan UltraScale+) or Versal part. The user
  supplies only the module instance name(s); detect Project/Non-Project mode,
  exact part/family, and whether each selected module is RTL or BD/BDC.
  Validate RP boundaries, convert selected modules, create the Standard DFX
  configuration, migrate timing and physical constraints into new
  static/RM-scoped XDCs without modifying source XDCs, and for Versal convert
  affected NoC paths (INI or virtual NoC interface) and validate ownership. Do
  not create pblocks, implement, or run pr_verify. Use when asked to convert a
  flat Vivado design to DFX.
compatibility: >-
  Requires Vivado 2021.1+ (first production release of Project-mode DFX with
  block design containers and of Versal DFX); Tcl and NoC details validated
  on Vivado 2026.1, with fixes from reports on 2026.2. Targets
  supported UltraScale+ and Versal parts. Links to the segcfg-dfx and
  vivado-revision-control skills.
license: MIT
metadata:
  version: "1.1.2"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vivado Convert Flat Design to DFX

Converts a flat Vivado design into a DFX-ready project for supported
UltraScale+ and Versal parts. The user supplies the module instance name(s) to
make reconfigurable. The skill detects Project/Non-Project mode, target
part/family, hierarchy type (RTL or BD/BDC) and design structure; do not ask
the user for facts that can be read from the design. Ask only for facts the
design does not contain (for example the part of an RTL-only folder).

**Out of scope:** pblock creation/sizing, implementation
(`opt_design`/`place_design`/`route_design`/`launch_runs` of design runs),
`pr_verify`, Abstract Shell or Both DFX modes, alternate RMs, and extending a
design that is already DFX. The skill validates the selected RPs, creates the
DFX structure, migrates constraints into new files, and converts affected
Versal NoC paths. It never modifies the original RTL/BD/XDC inputs and never
claims implementation signoff.

**Outputs:**
- Reports in `vivado_agentic_ai_reports/vivado-convert-flat-to-dfx/` under
  the directory the agent was started in (write its absolute path in the
  report), never inside the input or the output copy. `REPORT.md` is written
  for **every** run, also when it stops early;
  `constraint-migration-report.md` when Step 7 runs.
- The converted design in the output copy, `<input_name>_dfx/` next to the
  input unless the user names another place: the copied `.xpr` (Project
  mode), or a written DCP plus `convert_to_dfx.tcl` (Non-Project mode).

**Project-mode conversion is one-way.** Setting `PR_FLOW` (or generating a
DFX-enabled BDC) converts the project and cannot be undone in place. It can
also delete implementation runs (2026.1: `impl_2`/`impl_3` removed, `impl_1`
kept). Explain this and get confirmation (Step 4) before
setting `PR_FLOW` or generating a DFX-enabled block design.

---

## Prerequisites

| Requirement | Details |
|---|---|
| Vivado edition | No separate license; DFX is in every Vivado edition since 2019.1 |
| Target family | UltraScale+ (Artix, Kintex, Virtex, Zynq, **Spartan** UltraScale+) or Versal. Refuse 7 series and UltraScale before changing anything ([reference/input-and-selection.md](reference/input-and-selection.md) sections 2–3) |
| Design state | Elaborated or synthesized; each selected RP is a distinct, un-flattened hierarchical cell |
| Project mode input | A Vivado project (`.xpr`). Project DFX API: `PR_FLOW`, `create_partition_def`, `create_reconfig_module`, `create_pr_configuration` |
| Non-Project mode input | A folder of RTL or `.dcp` files plus top and part. API: `HD.RECONFIGURABLE`, `update_design -black_box`, `read_checkpoint -cell`, `write_checkpoint` ([reference/non-project-flow.md](reference/non-project-flow.md)) |
| Vivado session | Connected through the Vivado MCP server (`vivado_start`/`vivado_connect`) |

---

## Efficiency Guidelines

- **Pass `session_id`** to every `vivado_execute` call.
- **Use the design's actual names** in every command (`u_top/filter_0`, `rp_filter`, `rp_filter_rm1`), never the `<...>` templates in this skill.
- **Write reports to file**; give only a short summary in chat.
- **Do NOT** use `shell ls`/`find`/`glob` to locate files (Tcl `glob` inside `vivado_execute` is fine). **Do NOT** read files with Vivado Tcl (`exec cat`, `open`); use `grep`/`sed` or `read_file`.
- **Do NOT** retry a failed Tcl command with different syntax. The only retries allowed are the documented recoveries (Error Handling table): clean up, fix the cause, retry **once**.
- **Do NOT** retry `vivado_doc_search` more than 2–3 times; use this skill's references instead.
- **Do NOT** open, elaborate or generate anything in the original input; work only on the copy (Step 1).
- **Do NOT** flatten or re-synthesize before the RP boundaries are captured.
- **Do NOT** create, resize or delete pblocks, run implementation or `pr_verify`.
- **Do NOT** select an RP for the user, and do not set `HD.RECONFIGURABLE`, `PR_FLOW` or `CONFIG.ENABLE_DFX` before the user has selected exact instance paths from the live design and Step 3 has validated them.
- **Do NOT** set `PR_FLOW` in Non-Project mode, and do not set `PR_FLOW` without the Step 4 confirmation.
- **Do NOT** launch `synth_1`, an RM run or an implementation run. Only the per-IP out-of-context runs (`<ip>_synth_1`) may be launched, when elaboration or `validate_noc` needs IP stubs; tell the user first.
- **Do NOT** set `DFX_MODE` or use Abstract Shell/Both; Standard DFX is the default.

---

## Decision Tree

```
Read part, PR_FLOW and top from the input files (no Vivado yet)
  ├─ 7 series / UltraScale ─────────────→ refuse (no changes)
  ├─ part or top missing / conflicting ─→ ask the user
  ├─ already DFX (PR_FLOW, HD.RECONFIGURABLE, DFX BDC) → stop and report
  └─ copy input → load copy in Vivado
       ├─ Project mode (.xpr)
       │    ├─ RP inside a block design → BDC flow (reference/bdc-flow.md)
       │    └─ RP in RTL ───────────────→ partition definition (reference/rtl-partition.md)
       │       (mixed RTL + BD and several RPs are supported)
       └─ Non-Project (DCP / RTL folder) → HD.RECONFIGURABLE + black box
            (reference/non-project-flow.md; BD conversion needs Project mode)
```

---

## Workflow

**⚠️ Execute steps SEQUENTIALLY. Wait for each command to complete.**

**⚠️ The workflow is incomplete until REPORT.md exists**, also when it stops
early. Invoke the write tool first, then summarize.

```
Flat-to-DFX Progress:
- [ ] Step 1: Read facts from files, apply stop rules, copy input, load the copy
- [ ] Step 2: List marked RP candidates and get the user's selection
- [ ] Step 3: Validate the selected RPs
- [ ] Step 4: Record runs, confirm the one-way conversion
- [ ] Step 5: Convert the RTL and BD/BDC modules
- [ ] Step 6: Create the Standard DFX configuration
- [ ] Step 7: Migrate constraints into new scoped files
- [ ] Step 8: Convert and validate affected Versal NoC paths
- [ ] Step 9: Write REPORT.md
```

### Step 1: Detect, Copy and Load

Follow [reference/input-and-selection.md](reference/input-and-selection.md)
sections 1–5:

1. **Read before opening.** Get the part, `PR_FLOW` and top from the input
   files with `grep`/`read_file` (`.xpr` options). `open_project` can rewrite
   an `.xpr`, so do not open the original.
2. **Apply the stop rules in order:** unsupported family → refuse with the
   fixed message; part/top missing or conflicting → ask; design cannot be
   loaded → report; already DFX → stop and report. Never invent a part, and
   never take a fact from test-harness files without the user's confirmation.
3. **Copy** the whole input (project, RTL or DCP directory) to the output
   location, and do everything from now on against the copy only. Commands
   such as `open_project`, `synth_design -rtl` and `generate_target` rewrite
   files on disk. If a copy from an earlier attempt exists, reuse it.
4. **Load the copy** and get a live hierarchy: an existing synthesized result
   read-only, or `synth_design -rtl` after generating IP output products and
   running the per-IP out-of-context runs (`Synth 8-439` otherwise). Classify
   the family from `ARCHITECTURE [get_parts <part>]`. Keep this design open
   for Steps 2, 3 and 7.

### Step 2: Candidates and Selection

List hierarchical candidates from the live design, each marked `OK`,
`REVIEW: <reason>` or `BLOCK: <reason>` using the quick Step 3 checks, with
its exact path, RTL or BD/BDC type, and a boundary summary
([reference/input-and-selection.md](reference/input-and-selection.md)
section 6). Then ask:

> Which of these instance path(s) should become reconfigurable partitions?
> Name one instance for a single-RP design, or several for a multi-RP design.

Repeat the answer as "N RP(s): <paths>" before Step 3. Never choose for the
user, even when there is only one obvious candidate. If a name is ambiguous,
show the matching paths. If the user's request already names exact paths and
asks for a non-interactive run, take those as the selection and record it.

### Step 3: Validate the Selected RPs

Apply every rule in [reference/rp-validation.md](reference/rp-validation.md)
to each selected path on the live netlist:

- **BLOCK:** path not exactly one hierarchical cell; nested or overlapping
  RPs; configuration primitives (BSCAN, STARTUP, ICAP, FRAME_ECC, ...) inside;
  no conversion route (for example a BD inside an RTL partition); a hardened
  AIE/CIPS-to-NoC connection through the BD hierarchy (`BD 41-2614`); in
  Project mode, only some instances of a multiply-instantiated module
  selected (a partition definition makes **all** instances RPs). Offer the
  remedies from the reference, then return to the Step 2 question.
- **WARN** (the user decides once per group): direct RP-to-RP paths (legal;
  UG909 recommends a static register, `HDPR-34/35`); constant, unconnected or
  unloaded boundary ports, grouped per bus; existing pblocks on the RP or its
  parents.
- **REVIEW** (record and continue): clocking, I/O, transceiver and hard
  blocks inside an RP; debug cores probing RP nets, including cores inserted
  by implementation-only XDCs.

Keep the boundary port inventory and every finding for the report.

### Step 4: Record Runs and Confirm the Conversion

The original input must still be untouched; check it before continuing.
In Project mode:

1. Record every run with its parent and strategy:
   `foreach r [get_runs] { puts "$r PARENT=[get_property PARENT $r] STRATEGY=[get_property STRATEGY $r]" }`.
2. Explain to the user, then ask for confirmation of both:
   - setting `PR_FLOW` is irreversible, and it deletes the extra
     implementation runs (list them by name; they can be recreated later as
     DFX child runs);
   - the flat copy they will keep. The original input stays as it is. If they
     want an archive too: `archive_project <path>.xpr.zip -exclude_run_results`
     on the **copy** before `PR_FLOW`. Say that files outside the project
     directory (scripts, data files, external sources) are not in the
     archive.
3. Only with both confirmations, set `PR_FLOW 1` on the copy. If they are
   missing, stop and write `REPORT.md`. A request that already states the
   confirmation and names the flat copy counts as confirmed. **"Run
   non-interactively" / "do not ask further questions" is not, by itself,
   confirmation of either point** — it only waives the *act* of asking; it
   does not supply the missing answer. If the request doesn't independently
   state that the conversion is irreversible/one-way and name or describe an
   archived flat copy, treat the confirmation as missing: stop before
   `PR_FLOW` and write `REPORT.md` explaining what confirmation is needed.

In Non-Project mode there is no `PR_FLOW` and no confirmation step. The
`HD.RECONFIGURABLE` change happens only in the copy's session and the
written checkpoint.

### Step 5: Convert the Selected Modules

Mixed RTL + BD and several RPs may use both routes in one project. Stop if
Vivado shows that the selected topology is unsupported.

**Project mode, RTL RP** ([reference/rtl-partition.md](reference/rtl-partition.md)):

```tcl
create_partition_def -name <partdef_name> -module <rm_module_name>; create_reconfig_module -name <rm_name> -partition_def [get_partition_defs <partdef_name>] -define_from <rm_module_name>; puts "PD=[get_partition_defs <partdef_name>] RM=[get_reconfig_modules -quiet <rm_name>]"
```

If `create_reconfig_module` fails with `Vivado 12-4868` (parameter/generic
overrides, `entity LIB.mod`, library mismatch), follow the bounded recovery in
[reference/rtl-partition.md](reference/rtl-partition.md): remove only the
orphan partition definition (`delete_partition_defs -merge`), fix the cause in
the output copy, close and reopen the project, and retry once.

**Project mode, BD RP** ([reference/bdc-flow.md](reference/bdc-flow.md)).
A leaf IP or module reference must first be grouped into a hierarchy
(`BD 41-1746` otherwise). If `CONFIG.ACTIVE_SYNTH_BD` of the cell is
non-empty, it is already a container: skip the conversion below and run only
its last command (enable DFX). On Versal, set the INI strategy of every
boundary INI first ([reference/noc-conversion.md](reference/noc-conversion.md)
section 2; `BD 41-2560` otherwise). For
each hierarchy, with `<parent>` = `/` for a root-level hierarchy, or the
hierarchy's parent for a nested one (`BD 41-83` otherwise):

```tcl
current_bd_design <top_bd>; current_bd_instance /; validate_bd_design; save_bd_design; create_bd_design -cell [get_bd_cells <hier_path>] <bdc_name>; current_bd_design <top_bd>; current_bd_instance <parent>; set new_cell [create_bd_cell -type container -reference <bdc_name> <bdc_name>_temp]; replace_bd_cell [get_bd_cells <hier_path>] $new_cell; delete_bd_objs [get_bd_cells <hier_path>]; set_property name <hier_name> $new_cell; current_bd_instance /; set_property -dict [list CONFIG.ENABLE_DFX {true} CONFIG.LOCK_PROPAGATE {true}] [get_bd_cells <hier_path>]
```

Validate the top BD again before converting the next hierarchy
(`BD 41-1747`). If a conversion fails after `create_bd_design -cell`, remove
the orphan `<bdc_name>.bd` before retrying once (`BD 5-874` otherwise;
[reference/bdc-flow.md](reference/bdc-flow.md) section 2). Then set the
boundary apertures from the flat address map (section 4).

**Non-Project mode** ([reference/non-project-flow.md](reference/non-project-flow.md)).
Paths are relative to the top (strip `<top>/`); match modules on
`ORIG_REF_NAME`.

```tcl
set_property HD.RECONFIGURABLE true [get_cells <rp>]; update_design -cells [get_cells <rp>] -black_box
```

If an RM checkpoint exists, follow with
`read_checkpoint -cell [get_cells <rp>] <rm.dcp> -strict`, which works only on
a black box (`Vivado 12-12243`). `update_design` needs a synthesized netlist
(`Coretcl 2-77` on RTL): for an RTL folder, ask before synthesizing the copy
with `-flatten_hierarchy none`. Re-query objects afterwards. **Do not run
`link_design -reconfig_partitions` on a design opened with `open_checkpoint`**:
it replaces the static top with the RM. `link_design` is only for the
`add_files` + `link_design -top -part -reconfig_partitions` form. Finish with
`write_checkpoint` and save the commands as `convert_to_dfx.tcl`.

### Step 6: Create the Standard DFX Configuration (Project Mode)

Create one Standard DFX configuration that selects one RM for every RP. Do
not set `DFX_MODE`: it is not a project property (`Common 17-54`), and
Standard is the default.

1. For DFX containers, `generate_target all [get_files <top_bd>.bd]` creates
   the partition definition and RM (no run is launched). Read the names with
   `get_partition_defs`/`get_reconfig_modules`.
2. The project needs a top that instantiates the BD. If `sources_1` has none
   (`filemgmt 20-730`, then `Vivado 12-4899` from
   `create_pr_configuration`), run
   `make_wrapper -files [get_files <top_bd>.bd] -top -import` and
   `set_property top <top_bd>_wrapper [current_fileset]`.
3. Create the configuration and attach it to the existing parent run:
   ```tcl
   create_pr_configuration -name <config_name> -partitions [list <rp_cell_1>:<rm_1> <rp_cell_2>:<rm_2>]
   set_property PR_CONFIGURATION <config_name> [get_runs impl_1]
   puts [get_property PARTITION_CELL_RMS [get_pr_configurations <config_name>]]
   ```
   BD partition cells are under the wrapper instance (`<top_bd>_i/<rp>`). Use
   the parent implementation run that remains after `PR_FLOW`.

Vivado creates the run objects `<rm>_synth_1` and `<rm>_impl_1`. Do not launch
them; list them in the report with the runs removed by `PR_FLOW`.

### Step 7: Migrate Constraints (Required)

Constraint migration is mandatory. Never modify the source constraint files.
Detail: [reference/constraint-management.md](reference/constraint-management.md);
Non-Project: [reference/non-project-flow.md](reference/non-project-flow.md).

1. **Inputs.** List the constraint files the flow actually reads (XDC and
   Tcl, enabled, with `USED_IN`). For a DCP without XDC files, reconstruct
   them with `write_xdc` and mark that as a reconstruction. If there are no
   constraints, report "nothing to migrate".
2. **Classify by resolved objects, on the flat netlist from Step 1.** Replay
   each file so that Tcl variables are set, evaluate every object query
   (including `-hier` wildcards), and place each object inside an RP or in
   static. A top-level port whose I/O buffer is inside an RP is embedded
   I/O. Categories: static, boundary (rewrite against RP pins), general RM
   (`SCOPED_TO_REF`), per-instance RM (`SCOPED_TO_CELLS` only, never together
   with `SCOPED_TO_REF`: `Designutils 20-1275`), embedded I/O (RM XDC,
   reapplied per configuration), split (a wildcard that hits static and RP
   objects), stale, and manual review. Do not classify from path text alone.
3. **Write new files** under the output copy: a static XDC and one XDC per RM
   (plus per-instance files when needed). Existing pblock commands that touch
   an RP are copied, commented out, and listed as open items; this skill does
   not create or change pblocks.
4. **Apply them.** Project mode: static XDC with
   `add_files -fileset constrs_1 <static.xdc>` (without `-fileset` it lands in
   `sources_1` and is never read); RM XDC with
   `add_files -norecurse <rm.xdc> -of_objects [get_reconfig_modules <rm>]`,
   then `set_property SCOPED_TO_REF <rm_source_module>` on
   `[get_files -of_objects [get_reconfig_modules <rm>] *<rm>.xdc]`
   (`get_files <rm.xdc>` alone can fail, `Vivado 12-818`).
   `<rm_source_module>` is the real module passed to `-define_from`, never the
   RM name. Disable the migrated source files in the copy
   (`IS_ENABLED false`). Non-Project: `read_xdc`, `read_xdc -ref`,
   `read_xdc -cells`.
5. **Verify** each generated query on the flat netlist with its future scope,
   and after conversion check only file placement and properties. Do not
   claim the migration is correct because the flat constraint resolved, a
   path became shorter, or a file moved into an RM fileset.

Ambiguous, stale or unverifiable constraints stay unchanged and become open
items. Write
`vivado_agentic_ai_reports/vivado-convert-flat-to-dfx/constraint-migration-report.md`
with every input file, and for each constraint: its category, the resolved
object counts (static/RP), the destination file, the action (kept, moved,
rewritten, split, commented out), and its verification result.

### Step 8: Convert Versal NoC Paths (Versal Only)

Run when a selected RP contains a NoC endpoint or a NoC path crosses the
future boundary. Detail:
[reference/noc-conversion.md](reference/noc-conversion.md).

- **Block design:** choose `CONFIG.INI_STRATEGY` **per INI** from where the
  NMU is, and set the same value on both ends, **before** the BDC conversion:
  static NMU → `load`; NMU in an RP → `driver` (static owns the path).
  Between two RPs, use `driver` on the INI out of RP A and `load` on the INI
  into RP B. `load` on every INI is wrong when any NMU is in an RP
  (`BD 41-2478` with several RPs). Run `validate_bd_design` right after
  setting it.
- **RTL Modular NoC (XPM + XDC):** split with a virtual NoC interface, with
  the same `-mode` (`vnsu` if the NSU is in the RP, `vnmu` if the NMU is) and
  name in the new static and RM NoC XDCs; `APERTURES` on every virtual
  interface (and on the real NSU for `vnsu`) using a free or the flat range;
  `USED_IN` including `synthesis_pre` on both files; disable the flat NoC XDC.
- **Validate:** apertures equal to the flat map without overlap;
  `validate_bd_design`, `generate_target`, `validate_noc` with none of
  `BD 41-2477/2478/2479/2480/2577`, `ModularNoC 90-3` or `MODNOC-2`; the
  TrafficSpec checksum unchanged from the flat design. `report_noc` needs an
  open design, which cannot be opened after conversion without RM synthesis:
  report the ownership from the strategies and DRCs instead, and list the
  `report_noc` table as a follow-up.
- **Netlist only (DCP, no BD or NoC XDC):** if a NoC endpoint is inside an RP,
  stop. Ownership cannot be converted from a netlist alone.

### Step 9: Write REPORT.md

Write `vivado_agentic_ai_reports/vivado-convert-flat-to-dfx/REPORT.md` under
the start directory (Outputs, at the top), for **every** run. Start with a
status line: `Completed`, `Completed with open items`, or
`Stopped at Step <n>: <reason>`. Then include the sections that apply:

- **Input and target:** Vivado version, mode, input path, output copy path,
  part and family (and where each fact came from), top.
- **Selection:** the candidates offered with their marks, the user's
  selection, and "N RP(s)".
- **Validation:** every Step 3 finding with its level, and the user's
  decision for each WARN group (or "accepted without review — open item").
- **Runs (Project mode):** runs before `PR_FLOW`, runs removed by it, the
  RM runs created and not launched, and the per-IP runs launched for
  elaboration.
- **DFX objects:** per RP, the path, route (RTL partition, BDC or
  `HD.RECONFIGURABLE`), partition definition and RM names, `PR_FLOW`, the
  configuration and `PARTITION_CELL_RMS`; in Non-Project mode the written
  checkpoint and `convert_to_dfx.tcl`; any RTL recovery (cause, edits in the
  copy, resolved values, cleanup, retry).
- **Constraints:** a summary of the migration report (counts per category,
  output files, open items).
- **NoC (Versal):** changed paths, the INI strategy per INI with the owner it
  implies, virtual interface names, apertures before and after, the
  validation results and DRCs, and the `report_noc` follow-up.
- **Inputs untouched:** state that the original RTL/BD/XDC files were not
  modified.
- **Next steps** (not executed): RM synthesis (and RM checkpoints in
  Non-Project mode), pblock creation and sizing, implementation, `pr_verify`,
  plus every open item. For a stopped run, list what the user must provide or
  change to continue.

Invoke the write tool first, then give a short summary in chat.

---

## Error Handling

Unless stated otherwise, fix the cause and retry **once**.

| Error | Action |
|---|---|
| Part is 7 series or UltraScale | Refuse before any change (fixed message, [reference/input-and-selection.md](reference/input-and-selection.md) section 3) |
| Part missing, guessed, or sources conflict | Ask the user; never invent a part |
| Design already DFX (`PR_FLOW`, `HD.RECONFIGURABLE`, DFX container, RP pblocks) | Stop and report what was found |
| `Common 17-69 Enable PR_FLOW property` from `get_partition_defs` | Normal before conversion; use the checks in [reference/input-and-selection.md](reference/input-and-selection.md) section 5 |
| Original input modified | The copy step was skipped; restore from a pristine source and restart Step 1 on a copy |
| `Synth 8-439 module '<ip>' not found` during elaboration | Generate output products and run all per-IP out-of-context runs, or open the existing synthesized result |
| `Synth 8-439` for an RM module after conversion | Expected; RM synthesis is out of scope. Do full-netlist checks before conversion |
| Step 3 BLOCK | Explain the reason and remedies, and return to the Step 2 question |
| Some instances of a module selected (Project mode) | All instances or uniquify ([reference/rp-validation.md](reference/rp-validation.md) rule 6) |
| `Vivado 12-4868` from `create_reconfig_module` | Bounded recovery in [reference/rtl-partition.md](reference/rtl-partition.md) |
| `BD 41-83 objects are not on same level` | Nested hierarchy: `current_bd_instance <parent>` before `create_bd_cell -type container`; clean up the orphan BD first |
| `BD 5-874 A design with the name ... already exists` | Orphan BD from a failed conversion: `close_bd_design`, `remove_files`, delete its directory ([reference/bdc-flow.md](reference/bdc-flow.md) section 2) |
| `BD 5-275 ... scoped block diagram` | `current_bd_instance /` on the top BD |
| `BD 41-1747 Current design is not validated` | `validate_bd_design; save_bd_design` on the top BD, before each conversion |
| `BD 41-1746 ... is not a hierarchical cell` | Leaf IP or module reference: group into a hierarchy first |
| `BD 41-2614 ... hardened connection` | Move the AIE/CIPS-to-NoC connection out of the hierarchy, or split it with INI ([reference/rp-validation.md](reference/rp-validation.md)) |
| `BD 41-2560 INI Strategy is set to auto` | Clean up the orphan BD, set the INI strategy per path (Step 8), validate, retry |
| `BD 41-2478 NoC path between two RPs must be static` | `load` was set on an INI whose NMU is in an RP; use `driver` on that INI |
| `BD 41-2477/2479/2480/2577` | NoC ownership invalid; check the strategy per INI and the endpoint export |
| `BD 41-2914` / `BD 41-2642` / `BD 41-737` | Set the pin property `APERTURES` (not `CONFIG.APERTURES`) from the flat address segments |
| `BD 41-4000`, `BD 41-2180`, `BD 41-4023` | See [reference/bdc-flow.md](reference/bdc-flow.md) section 3; report |
| `BD 41-2322 ... address overlaps` (RTL NoC) | Pick a free range; for `vnsu` also set `APERTURES` on the real NSU |
| `ModularNoC 90-3` / `MODNOC-2` / `MODNOC-25` | Same virtual interface name and `-mode` on both sides, `synthesis_pre`, apertures on every virtual interface |
| `get_partition_defs` empty after `CONFIG.ENABLE_DFX` | `generate_target all` on the top BD |
| `filemgmt 20-730` and `Vivado 12-4899` from `create_pr_configuration` | `make_wrapper -top -import`, set the top, repeat the same command |
| `Common 17-54 ... does not have a property 'DFX_MODE'` | Do not set it; Standard is the default |
| `Common 17-69 Adding files to a fileset created by RM is not supported` | `add_files ... -of_objects [get_reconfig_modules <rm>]` |
| `Vivado 12-818 No files matched` for an RM XDC | `get_files -of_objects [get_reconfig_modules <rm>] *<name>.xdc` |
| `Designutils 20-1275 Could not find cell ... within module` | Do not combine `SCOPED_TO_REF` and `SCOPED_TO_CELLS`; use `SCOPED_TO_CELLS` only |
| `Vivado 12-12243 ... is not a black-box` | `update_design -cells <rp> -black_box` before `read_checkpoint -cell` |
| `Coretcl 2-77 Netlist editing is not allowed on an RTL netlist` | Synthesize the copy (`-flatten_hierarchy none`, with approval) or open a DCP |
| Top replaced by the RM after `link_design` | Do not run `link_design` on an opened checkpoint; reopen the copy's DCP |
| `Vivado 12-180 No cells matched '<top>/<inst>'` | Strip the top name; paths are relative to the top |
| `Constraints 18-11928/18-11929` after `HD.RECONFIGURABLE` | Existing pblock changed; report it (rule 9) |
| Constraint ambiguous, stale or unverifiable | Keep unchanged, record an open item; never drop or guess |
| `BD 41-1279` container references a missing instance | Source the RM `.bd` scripts before the top BD ([vivado-revision-control dfx-revision-control](../vivado-revision-control/dfx-revision-control/REFERENCE.md)) |

---

## Validation

Run after conversion only. The project-mode commands fail while `PR_FLOW` is 0.

**Project mode:**

```tcl
if {[get_property PR_FLOW [current_project]]} { puts "PD=[get_partition_defs] RM=[get_reconfig_modules] CFG=[get_pr_configurations]"; foreach c [get_pr_configurations] { puts "$c [get_property PARTITION_CELL_RMS $c]" }; puts "impl_1 PR_CONFIGURATION=[get_property PR_CONFIGURATION [get_runs impl_1]]" } else { puts "PR_FLOW=0: not converted" }
```

**Non-Project mode:**

```tcl
puts "RPs=[get_cells -hier -filter {HD.RECONFIGURABLE==1}]"; foreach c [get_cells -hier -filter {HD.RECONFIGURABLE==1}] { puts "$c IS_BLACKBOX=[get_property IS_BLACKBOX $c]" }
```

Success: supported part; every selected RP validated and converted; in
Project mode, a Standard configuration naming every RP; generated constraint
files applied and every source constraint migrated or listed as an open item;
for Versal NoC, clean validation, unchanged apertures and TrafficSpec
checksum; the original inputs unchanged; `REPORT.md` written. Pblocks,
implementation and `pr_verify` remain for a follow-up flow.

---

## References

- [reference/input-and-selection.md](reference/input-and-selection.md) — reading facts, family mapping, stop rules, live hierarchy, already-DFX checks, candidate list
- [reference/rp-validation.md](reference/rp-validation.md) — Step 3 rules, Tcl recipes, conversion routes
- [reference/rtl-partition.md](reference/rtl-partition.md) — Project-mode RTL partitions and the `Vivado 12-4868` recovery
- [reference/bdc-flow.md](reference/bdc-flow.md) — block design container conversion, cleanup, apertures, wrapper
- [reference/non-project-flow.md](reference/non-project-flow.md) — Non-Project RP marking, checkpoints, constraints
- [reference/constraint-management.md](reference/constraint-management.md) — constraint categories, classification by resolved objects, scoping
- [reference/noc-conversion.md](reference/noc-conversion.md) — INI strategy per path, RTL Modular NoC, NoC validation
- **UG909** (v2026.1) Dynamic Function eXchange: Design Criteria, Appendix A Supported Devices, INI Ownership Concept, Embedded I/O, Using Vivado Debug Cores
- **UG947** Partial Reconfiguration tutorial (`ipi_bdc_dfx_versal`, `ipi_bdc_dfx_zu`); **UG994** IP Integrator; **UG835** Tcl reference
- Related skills: [segcfg-dfx](../segcfg-dfx/), [vivado-revision-control/dfx-revision-control](../vivado-revision-control/dfx-revision-control/)
