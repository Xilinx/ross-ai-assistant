<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Project-Mode RTL Partition Definition

Detail for [SKILL.md](../SKILL.md) Step 5, for a selected RP in plain RTL (not
inside a block design). Run only after `PR_FLOW` is set on the output copy.

## Create the Partition and the First RM

Before creating the partition, record the selected cell's elaborated
boundary, effective parameters/generics, source files and VHDL library
bindings, and every other instance of the module
([rp-validation.md](rp-validation.md) rule 6). Choose a new, unambiguous
partition name.

```tcl
create_partition_def -name <partdef_name> -module <rm_module_name>; create_reconfig_module -name <rm_name> -partition_def [get_partition_defs <partdef_name>] -define_from <rm_module_name>; puts "PD=[get_partition_defs <partdef_name>] RM=[get_reconfig_modules -quiet <rm_name>]"
```

`-module` is the module that defines the partition boundary. `-define_from`
is required for the **first** RTL RM of each partition and moves the module's
sources into the RM. Alternate RMs are out of scope.

Vivado then creates the run objects `<rm_name>_synth_1` and
`<rm_name>_impl_1`. Leave them, do not launch them, and list them in
`REPORT.md` as "created, not launched".

**Netlist-only RM (EDIF or DCP):** do not use `-define_from`. UG909 creates
the partition definition, then the RM with `-top <rm_top> -gate_level`, and
then moves the netlist into the RM. Check the exact form in the active
release before using it.

## Recovering a Failed RTL Source Association

`Vivado 12-4868` is a summary, not a diagnosis. Inspect the messages before
it and the selected instance's elaborated hierarchy, parameter/generic values,
source files, compile order and VHDL libraries:

- `filemgmt 20-1744` can indicate a parameter/generic override at the RP
  boundary;
- `filemgmt 56-432` can involve a direct `entity LIB.mod` instantiation;
- `Vivado 12-4865` can hide a component/entity library mismatch.

Do not assume every occurrence has the same cause. Parameters and generics
must be resolved locally at the RP boundary, not passed down from the static
hierarchy.

If the failure has a diagnosed, correctable RTL cause, recover **only in the
output project**:

1. Inventory the failed attempt's partition definition, RM and source
   associations. A failed `create_reconfig_module` can leave an incomplete
   partition definition even though it returned an error. Delete only the
   partition definition created by this attempt; never delete existing or
   other selected partitions. If its default RM holds sources, use
   `delete_partition_defs -merge <original_source_fileset> [get_partition_defs <partdef_name>]`
   to return them to their original fileset; without `-merge`, the RM's
   files are removed from the project. Check the source associations and that
   the orphan is gone. Stop if ownership or a safe merge destination is
   uncertain.
2. Before editing, resolve the real paths of all affected HDL files,
   including symlinks and linked/external project sources. If any points
   outside the output area, make a private copy there and rebind the output
   project to it, keeping library, file type, usage and compile-order
   properties. Never edit generated, shared or original inputs in place.
3. Make the smallest behavior-preserving change for the actual cause. For
   parameter/generic overrides, specialize a unique RP module/entity for the
   selected instance with the **elaborated** values resolved locally, and
   remove the override at that RP boundary. A fixed-interface wrapper around
   the original module, passing the values to the inner instance, is one
   option. Keep widths, directions, types, reset/clock behavior and port
   connections; do not change defaults shared by other instances. Ensure the
   selected boundary is uniquely identified and unselected instances stay
   static. For VHDL direct entity instantiations or library mismatches,
   inspect the files' `LIBRARY` properties, entity/architecture and component
   binding; where needed, use a matching component declaration and an
   explicit binding to the intended library/entity/architecture. Keep generic
   and port maps; do not silently bind to a same-named entity in another
   library.
4. Close and reopen the **output** project to discard stale VHDL parsing,
   refresh compile order and re-elaborate. Re-query the selected path and
   compare its boundary and resolved values with the pre-change inventory;
   check all affected instances and bindings. Re-run Step 3 and review XDC
   references against any changed internal hierarchy. If the interface,
   effective values, binding, isolation or a valid RP boundary cannot be
   established, stop and report the blocker.
5. Recreate that partition definition and retry the same RTL RM association
   **once** with the corrected module/entity. Check the partition, RM, source
   associations and selected RP instances before Step 6. If it still fails,
   clean up the new orphan as in item 1, report the full diagnostics and
   stop; do not keep rewriting RTL or trying other Tcl syntax.

Record the original and copied source paths, edits, resolved values, library
bindings, boundary checks, cleanup and retry results in `REPORT.md`. A
wrapper changes internal hierarchical paths, so migrate and check constraints
against the resulting hierarchy. Do not claim functional equivalence or
implementation signoff from elaboration alone; list further verification as
a follow-up.
