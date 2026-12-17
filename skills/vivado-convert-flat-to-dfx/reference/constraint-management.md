<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Constraint Management: Flat vs. DFX (UG909)

Constraint migration is a required part of this skill, even though pblock
creation and implementation are out of scope. Read the active flat-design
XDCs, classify constraints, create new static and per-RM XDC files, apply them
to the new DFX output, and record every move/rewrite/open item in the report.
Never modify source XDCs or the original flat project. Source: **UG909**,
"Managing Constraints for a DFX Design" and "Design Criteria" /
"Constraints and Properties" chapters.

## Why This Matters

In a flat design, all constraints are applied once, globally, against a
single netlist. In a DFX design, the static logic and every Reconfigurable
Module (RM) are synthesized and (re-)assembled independently per
configuration. A constraint written the "flat" way — referencing objects
inside an RM directly — can silently stop applying once that RM is carved
into a black box (`update_design -cells <rp> -black_box`), because the
objects it references no longer exist at that point in the flow. This is the
single most common constraint-migration mistake when converting a flat
design to DFX.

## Global vs. Scoped Constraints

| Type | Applies to | Typical use |
|---|---|---|
| **Global** | Full-hierarchy object references, evaluated once against the whole design | Static-only constraints |
| **Scoped** | A module or a specific instance, applied automatically wherever the RM is used | RM constraints |

Scoping is set on the constraint **file**, not the individual constraint:

```tcl
set_property SCOPED_TO_REF   <rm_module_name>        [get_files <rm.xdc>]
set_property SCOPED_TO_CELLS <rp_instance_path>       [get_files <rm.xdc>]
```

- `SCOPED_TO_REF` — ties the file to a module name; applies to **every**
  instantiation of that RM. All hierarchical references inside the XDC can
  omit the full top-level path — they start at the RM top.
- `SCOPED_TO_CELLS` — ties the file to one specific hierarchical instance;
  required whenever a constraint is instance/location-specific (physical
  constraints on a partition that is instantiated more than once) — otherwise
  `SCOPED_TO_REF` would apply the same physical constraint to every instance.
- **Both together** — `SCOPED_TO_CELLS` is resolved *inside* the module
  named by `SCOPED_TO_REF` (UG903: "applied to each cell of the
  SCOPED_TO_CELLS list, located inside the module specified by
  SCOPED_TO_REF"). So `SCOPED_TO_REF <rm_module>` + `SCOPED_TO_CELLS
  <rp_instance>` does **not** target that RP instance: Vivado 2026.1 skips
  the file with `CRITICAL WARNING [Designutils 20-1275] Could not find cell
  '<rp_instance>' within module '<rm_module>'`.
- **Per-instance physical constraints** (multi-instantiated RM) — set only
  `SCOPED_TO_CELLS <rp_instance_path>` (no `SCOPED_TO_REF`) on one XDC per
  RP instance, or set `SCOPED_TO_REF` to the RP's *parent* module with
  `SCOPED_TO_CELLS` relative to it. Verify the result with
  `get_property LOC` on the target cell after loading constraints.

In the GUI, the equivalent action is: **right-click the XDC in the Partition
Definitions view → Move to Reconfigurable Module**, then set the
`SCOPED_TO_REF`/`SCOPED_TO_CELLS` property in Source File Properties.
`PROCESSING_ORDER` can be set to `LATE` on these RM constraint files to
ensure they are applied after all top-level constraints have been processed.

## The Constraint Categories AMD Recommends

| Category | Scope | When applied | Re-applied per configuration? |
|---|---|---|---|
| **Static** | Global — static-only objects | Once, at the first (parent) configuration's static synthesis/implementation | **No** — baked into the locked static checkpoint (`lock_design -level routing`); must not be reapplied |
| **Boundary** | Global, but must reference the RP's **interface pins**, not internal RM objects | Once, at the first configuration | **No**, if written correctly against pin-level objects (see below) |
| **General RM** | Scoped (`SCOPED_TO_REF`) — applies regardless of which RP instance | At RM synthesis | Baked into the RM checkpoint; travels with the RM automatically |
| **RP-specific RM** (physical: `LOC`, package/I/O constraints that target RM-owned ports or objects) | Scoped to the RP instance with `SCOPED_TO_CELLS` only (not combined with `SCOPED_TO_REF` of the RM module — see above) | At RM implementation for that RP | **Yes** — retain in that RM's per-instance XDC |
| **Embedded I/O** | Scoped, physical | At RM implementation | **Yes** — IOB-related constraints are wiped during carving; reapply per RM. Set `IO_BUFFER_TYPE=NONE` at the top RTL if the RM's IP already instantiates its own I/O buffers |

### Writing boundary constraints correctly

```tcl
# Correct — boundary exception terminates on the RP interface pin
set_false_path -from [get_pins rst_reg/C] -through [get_pins u_top/filter_0/rst]

# Wrong — reaches inside the RM; the internal object disappears once the
# RM is carved into a black box, silently dropping the constraint
set_false_path -from [get_pins rst_reg/C] -to [get_pins u_top/filter_0/acc_reg/D]
```

## Classify by Resolved Objects, Not by Text

The path text of a constraint does not show which objects it reaches.
`get_cells -hier *_meta_reg*` can match cells in static **and** in the RP,
`set_false_path -to $x` hides its objects in a Tcl variable, and
`PACKAGE_PIN` on a top-level port belongs to the RP when that port's I/O buffer
is inside the RP. Classify on the **flat** netlist, before any RP is carved:

1. Replay each constraint file in order in a Tcl interpreter that has the
   flat design open, so that `set` variables get their values.
2. For every `get_cells`/`get_pins`/`get_nets`/`get_ports`/`get_clocks`
   query in a constraint (including `-hier`, wildcards and `-filter`),
   evaluate the query and record the objects it returns.
3. Place each object: inside RP `<rp>` when its name matches `<rp>/*`;
   for a port, inside the RP when one of its leaf buffers is:
   `get_cells -of_objects [get_pins -leaf -of_objects [get_nets -of_objects [get_ports <port>]]]`.
   Otherwise static. Clocks follow their source pin or port.
4. Category from the placements:

| Resolved objects | Category | Destination |
|---|---|---|
| All static | Static | Static XDC, unchanged |
| All inside one RP, logical | General RM | RM XDC (`SCOPED_TO_REF`), paths relative to the RM |
| All inside one RP, physical (`LOC`, `BEL`, `PACKAGE_PIN`, I/O standards) | RP-specific RM | Per-instance XDC (`SCOPED_TO_CELLS` only) |
| A port whose I/O buffer is inside the RP | Embedded I/O | RM XDC, reapplied for every configuration (below) |
| Static and RP objects on different sides of a path | Boundary | Static XDC, rewritten against RP pins |
| One wildcard query matches static **and** RP objects | Split | Static part stays (query rewritten to exclude the RP, e.g. `-filter {NAME !~ <rp>/*}`); RP part goes to the RM XDC. If the user's intent is unclear, keep the original and record an open item |
| Matches nothing | Stale | Keep unchanged in the static XDC; record an open item |
| Cannot be evaluated (`source`d Tcl, `foreach` over computed lists) | Manual review | Keep unchanged; open item |

Record the resolved object count per side in the migration report, so that
the classification can be checked.

### Embedded I/O

A top-level port whose I/O buffer is inside an RP has embedded I/O.
This follows UG909 "Embedded I/O Usage Guidelines":

- its `PACKAGE_PIN`, `IOSTANDARD` and related I/O constraints are cleared when
  the RM is carved, so they go into the **RM XDC** and are reapplied for every
  configuration, even if all RMs use the same pins;
- set `IO_BUFFER_TYPE NONE` on that top-level port in the RTL, so that
  Vivado does not infer a second buffer at the top;
- the I/O bank must belong to that RP alone. Sharing it with static or another
  RP is unsupported (`HDPR-29`); report it as a review item.

Only ports whose buffers are in static keep their package constraints in the
static XDC.

## Tcl Constraint Files, Pblocks and Debug Cores

- **Tcl constraint files** (`.tcl` in a constraint set, or `source`d from an
  XDC) can set physical properties such as `PHYSICAL_LOC`. Migrate their
  commands the same way when they can be replayed. Otherwise copy them
  unchanged, keep them enabled for the static design, and list each one as
  manual review. Report it when two files set different values for the same
  object.
- **Pblocks:** this skill does not create, resize or delete pblocks. Existing
  `create_pblock`/`add_cells_to_pblock`/`resize_pblock` commands are
  migrated, not created. A pblock that holds only static cells stays in the
  static XDC. A pblock for an RP, or one whose cells include RP cells, is
  copied unchanged into the static XDC, commented out, and listed as an open
  item for the floorplanning step. Never silently drop it.
- **Debug cores:** `create_debug_core`/`connect_debug_port` whose probes land
  inside an RP belong to that RM. Keep them out of the static XDC and list them
  as review items ([rp-validation.md](rp-validation.md) rule 11).

## Heuristics When the Netlist Is Not Available

Only when a query cannot be evaluated (for example the netlist cannot be
elaborated):

- a constraint that crosses from static logic into RM logic is **boundary**
  until proven otherwise; flag every endpoint inside the RM for a rewrite
  against the RP interface;
- physical constraints shared by several instances of one RM module are
  **ambiguous** until the instance mapping is explicit;
- a constraint needed during RM out-of-context synthesis is not reached by
  top-level `SCOPED_TO_CELLS` alone; add it to the OOC run's constraint set.

Mark every such classification "not verified" in the report.

## Where RM Constraints Live (Project Mode)

Add each generated RM constraint file to the corresponding Reconfigurable
Module fileset in the new DFX project rather than leaving it only in the
top-level constraints fileset:

```tcl
add_files -norecurse <rm_constraints.xdc> -of_objects [get_reconfig_modules <rm_name>]
set_property SCOPED_TO_REF <rm_module_name> [get_files <rm_constraints.xdc>]
```

`add_files -fileset <rm_name>` is rejected ("Adding files to a fileset
created by RM is not supported"), and RM filesets are not returned by
`get_filesets`. Vivado 2026.1 finds an RM file with `get_files <rm.xdc>`. To get it through
its RM:

```tcl
set f [get_files -of_objects [get_reconfig_modules <rm_name>] *<rm_constraints>.xdc]
set_property SCOPED_TO_REF <rm_module_name> $f
```

Vivado does not set `SCOPED_TO_REF` automatically on files added this way;
set it explicitly. RM objects have no `TOP` property: `<rm_module_name>` is the
module passed to `-define_from`. The static XDC goes into `constrs_1`
(`add_files -fileset constrs_1 <static.xdc>`); without `-fileset` it lands in
the active fileset, usually `sources_1`, where it is not read as constraints.

## Verifying the Generated Files

After conversion, the RM sources live in the RM fileset, and
`synth_design -rtl` of the static project fails on the RM module. RM-scoped
constraints therefore cannot be resolved against the converted project within
this skill. Verify instead:

- **before conversion**, on the flat netlist (open from Step 1): evaluate
  each generated file's queries with the scope it will have. For an RM file,
  prefix each relative path with each RP instance path and check that it
  resolves to the same objects as the source constraint;
- **after conversion**: check file placement and properties only:
  `get_files -of_objects [get_reconfig_modules <rm>]`, `SCOPED_TO_REF`,
  `SCOPED_TO_CELLS`, `USED_IN`, `IS_ENABLED`, and the static file in
  `constrs_1`.

Report "resolved on flat netlist" and "attached" as separate results. Full
resolution in the DFX flow is a follow-up after RM synthesis.

In the GUI this is **Partition Definitions view → right-click the RM →
Move to Reconfigurable Module**. After moving the file, set
`SCOPED_TO_REF`/`SCOPED_TO_CELLS` and optionally `PROCESSING_ORDER LATE`
in the Source File Properties panel (or via `set_property` as shown above).

Non-Project mode has no project files to scope; use `read_xdc -ref`/`-cells`
([non-project-flow.md](non-project-flow.md)).

### OOC Synthesis Constraints (IP Integrator / BDC)

For RM blocks synthesized Out-of-Context inside IP Integrator, constraints
scoped via `SCOPED_TO_CELLS` at the top-level do **not** reach into the OOC
synthesis run. Add the XDC directly to the OOC run's constraint set instead:

```tcl
add_files -fileset [get_property CONSTRSET [get_runs <ooc_synth_run>]] <rm_constraints.xdc>
```

This is required for CDC or timing constraints that must be enforced during
the RM's own OOC synthesis pass (see UG909 "Scoping Constraints to the
Module Reference Block in the IP Integrator").

## Applying Generated Constraint Files

In Vivado 2024.2 and earlier, child implementation runs do **not** reapply
constraints unless explicitly told to; enable with:

```tcl
set_property APPLY_CONSTRSET <constrs_set_name> [get_runs <child_run>]
```

In Vivado 2025.1 and later, RM-level XDC sources can be added directly to each
RM under the Partition Definition. Verify in the active release that the new
files are applied to the required synthesis/implementation stages. Where
child runs or OOC synthesis do not inherit the appropriate constraint set,
attach the generated files directly or configure `APPLY_CONSTRSET` as
appropriate for that release.

Without either mechanism, a child run inherits only what is already baked into
the static + RM checkpoints — it does not re-source the top-level constraints
fileset. This differs from a flat design, where every implementation run
always re-applies the full constraint set.

## Reusing an Already-Routed RM Checkpoint

If an RM is reused via `read_checkpoint -cell <rp> <rm.dcp>` after a prior
`route_design`:

- Physical constraints are already resolved in the checkpoint.
- **Timing** constraints scoped to that RM, and any boundary constraints
  referencing RM objects, are **not** stored in the DCP and must still be
  reapplied from XDC.

## Required Migration Deliverables

- A trimmed static XDC containing static constraints and only those common-RM
  constraints intentionally kept at top level.
- A new XDC per RM containing that RM's logical and physical constraints,
  including `LOC` and I/O constraints on objects owned by the RM and the
  package/I/O constraints of every port whose I/O buffer is inside the RP
  (embedded I/O). Package constraints of ports whose buffers are in static
  remain in the static XDC.
  Scope with `SCOPED_TO_REF`; when the same RM is instantiated multiple
  times and constraints are RP-instance-specific, put them in a separate XDC
  per instance scoped with `SCOPED_TO_CELLS` only.
- Boundary constraints rewritten to use RP interface pins. Do not leave a
  timing exception terminating on an RM-internal object in the static XDC.
- XDC files applied to the new DFX project or Non-Project flow. Source flat
  XDC files and project remain untouched.
- A report mapping every source constraint to its output file, classifying it
  as static, boundary, RM, or open/manual review. Unresolved constraints are
  not counted as completed migration.

## Quick Comparison Summary

| | Flat design | DFX design |
|---|---|---|
| Constraint sets | One, applied once | Split by category (static / boundary / general RM / RP-specific RM / embedded I/O) |
| Re-application | Always, every run | Static/boundary: once only. RM physical + I/O: every configuration |
| Scoping mechanism | None needed | `SCOPED_TO_REF` (per-module) or `SCOPED_TO_CELLS` (per-instance) |
| Object references | Any object, any time | Constraints reaching into an RM's internals are dropped once that RM is carved to a black box — must reference RP boundary pins instead |
| Physical (LOC/pblock) constraints | Persist for the life of the run | Cleared on every carve; must live in the RM's own XDC, not the top-level one |

## References

- **UG909**: "Managing Constraints for a DFX Design" (Ch. 5), "Constraints
  and Properties" (Ch. 3), "Adding Reconfigurable Module Constraints" (Ch. 4),
  "Scoping Constraints to the Module Reference Block in the IP Integrator"
- **UG903**: Vivado Design Suite User Guide — Using Constraints,
  "XDC File Scoping Properties" (`SCOPED_TO_REF`, `SCOPED_TO_CELLS`)
