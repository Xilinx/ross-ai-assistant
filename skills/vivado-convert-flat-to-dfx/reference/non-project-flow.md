<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Non-Project Flow

Detail for [SKILL.md](../SKILL.md) Steps 5 and 7 in Non-Project mode (a
folder of RTL or DCP files, no `.xpr`). Never set `PR_FLOW` here. BD/BDC
conversion is not supported in this path; use Project mode for it.

## Paths and Module Names

- Paths in an opened DCP or a synthesized netlist are relative to the top.
  `get_cells np_top/u_w0` fails (`Vivado 12-180`); use `u_w0`. Strip a leading
  `<top>/` from paths the user gives.
- Synthesis uniquifies modules (`worker__1`, `worker__2`,
  `bram18_leaf__parameterized99`). Match modules on `ORIG_REF_NAME`, falling
  back to `REF_NAME` when it is empty. This matters for `read_xdc -ref` below.
- `current_project` succeeds after `open_checkpoint` or `synth_design -rtl`
  (an in-memory project), so it does not tell you whether a design is loaded.
  Use `current_design -quiet` instead. Before any design is loaded, the error
  is `Coretcl 2-88`.

## Mark the RP and Load an RM

Choose one form, depending on what exists.

**A. One flat DCP, or an RTL folder, no RM checkpoint yet** (the usual
case). `update_design` does not work on an RTL-elaborated netlist
(`Coretcl 2-77 Netlist editing is not allowed on an RTL netlist`). An RTL
folder therefore needs a synthesized copy first. Ask the user before
synthesizing, and keep every RP's hierarchy; check that each RP cell still
exists afterwards:

```tcl
open_checkpoint <copy>/<flat>.dcp
# RTL folder instead: read the copied sources, then
# synth_design -top <top> -part <part> -flatten_hierarchy none; write_checkpoint -force <out>/<top>_flat.dcp
set_property HD.RECONFIGURABLE true [get_cells <rp>]
update_design -cells [get_cells <rp>] -black_box
write_checkpoint -force <out>/<top>_static_dfx.dcp
```

Record in the report that this synthesis was run on the copy only, with
`-flatten_hierarchy none`, for the conversion, and that it does not replace
the user's own synthesis settings. Run Step 3 on the RTL-elaborated design
first if the user does not want synthesis; the result is then validation
and the `convert_to_dfx.tcl` script only.

**B. A flat DCP plus an RM checkpoint for the RP:**

```tcl
open_checkpoint <copy>/<flat>.dcp
set_property HD.RECONFIGURABLE true [get_cells <rp>]
update_design -cells [get_cells <rp>] -black_box
read_checkpoint -cell [get_cells <rp>] <copy>/<rm>.dcp -strict
write_checkpoint -force <out>/<top>_<rm>_dfx.dcp
```

`read_checkpoint -cell` works only on a black box (`Vivado 12-12243 ... is not
a black-box`), so `update_design -black_box` must run first.
`HD.RECONFIGURABLE` alone does not make the cell a black box. `-strict`
enforces exact port matching. Any Tcl variable that holds design objects is
invalid after `read_checkpoint -cell`; query again with `get_cells`/`get_pins`.

**C. Separate static and RM checkpoints** (UG909 recommended linking form):

```tcl
create_project -in_memory -part <part>
add_files <copy>/<static>.dcp <copy>/<rm>.dcp
set_property SCOPED_TO_CELLS {<rp>} [get_files <copy>/<rm>.dcp]
link_design -top <top> -part <part> -reconfig_partitions {<rp>}
write_checkpoint -force <out>/<top>_dfx.dcp
```

**Do not run `link_design -reconfig_partitions` on a design that was opened
with `open_checkpoint` (forms A and B).** It replaces the open design: on a
2026.2 test, `top=np_top cells=227` became `top=worker cells=38` after it. Use
`link_design` only in form C, where the sources were added with `add_files`
and `-top`/`-part` are given.

The DCP written at the end is the result of the Non-Project conversion.
Nothing else persists after the Vivado session closes. Also write the Tcl
commands you ran to `<out>/convert_to_dfx.tcl`, so that the user can repeat
the conversion.

If the RP already had a pblock, setting `HD.RECONFIGURABLE` changes it and
can change its parent pblock ([rp-validation.md](rp-validation.md) rule 9);
ask before setting the property.

## Constraints in Non-Project Mode (Step 7)

`SCOPED_TO_REF`/`SCOPED_TO_CELLS` are properties of project files. In
Non-Project mode, scope with `read_xdc` options instead:

```tcl
read_xdc <out>/static.xdc
read_xdc -ref <rm_module> <out>/<rm>.xdc        ;# general RM constraints
read_xdc -cells <rp> <out>/<rm>_<inst>.xdc      ;# per-instance constraints
```

- `-ref` needs the module name **as it is in the loaded netlist**. If
  synthesis uniquified the module (`ORIG_REF_NAME` differs from `REF_NAME`),
  use `-cells <rp>`. A separately synthesized RM can have another name again;
  record this as a review item.
- **Constraints inside a DCP:** a DCP carries its constraints and no XDC
  files (`get_files *.xdc` is empty). `write_xdc -force <out>/from_dcp.xdc`
  reconstructs them, but the result is not the original source: comments
  and Tcl structure are lost, and some physical constraints (for example GT
  `LOC`s) may be missing. Use it as the input for classification, say in
  the migration report that it is a reconstruction, and list anything that
  cannot be traced to a source file. If the user has the original XDC files,
  prefer them.
- **No duplication:** re-reading XDCs into a DCP that already contains the
  same constraints duplicates them. Either black-box the RP first (its
  constraints are removed with it) and read only the RM and boundary files,
  or write the static XDC for future builds without applying it to the
  loaded DCP. Say which in the report.
- **Only files the flow reads:** classify the XDC/Tcl files the flow
  actually reads (the build script's `read_xdc`/`source` lines, or the
  DCP's own constraints). A file that is present but never read (for example
  one that only has comments) is "not used"; do not migrate it.
- **No constraints at all:** report "nothing to migrate" with the evidence
  (no XDC read by the flow, `write_xdc` output empty), and write no output
  XDC files.

### What Cannot Be Verified Here

- `read_xdc` accepts `LOC` on cells that do not exist yet (for example
  `mem_reg_bram_N`, which exists only after synthesis) without a warning, and
  placement properties cannot be read back on an elaborated design
  (`Vivado 12-1808`). Mark such constraints "applied, not verifiable before
  synthesis", not "verified".
- RM-scoped constraints cannot be resolved against a black-box RP. Check them
  on the flat netlist before carving (resolve every query there, as in
  [constraint-management.md](constraint-management.md)), and record the
  result.
