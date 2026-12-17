<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Block Design Container (BDC) DFX Flow

Use this reference when the reconfigurable hierarchy lives inside an IP
Integrator block design rather than plain RTL. This is invoked from
[SKILL.md](../SKILL.md) Step 5.

## Why BDC is Required

DFX requires the Reconfigurable Module boundary to be a **container**, not a
plain hierarchy cell in the block design. A regular (non-container) BD
hierarchy cannot be marked `IS_RECONFIGURABLE` — attempting
`set_property CONFIG.ENABLE_DFX {true}` on a non-container cell fails or has
no effect.

Before enabling DFX on a BDC, make sure the project owner has explicitly
confirmed conversion to DFX and has saved or archived a flat copy. Generating
a design containing a DFX-enabled BDC can convert the project to DFX
automatically, and that conversion cannot be undone in place (UG909/UG947).

## Step-by-Step Conversion

Commands below were checked on Vivado 2026.1 unless a message number from a
later release is quoted.

### 1. Make sure the RP is a BD hierarchy

Only a hierarchical BD cell can become a container. Classify the selected cell
first:

| Selected cell | `TYPE` | `CONFIG.ACTIVE_SYNTH_BD` | Action |
|---|---|---|---|
| Plain hierarchy | `hier` | empty | Convert (section 2) |
| Existing container | `hier` (2026.1) | non-empty | Do **not** convert again; go to section 3 |
| Leaf IP or module reference (`xilinx.com:module_ref:*`) | `ip` | — | Group it first (below); converting it directly fails with `BD 41-1746 ... is not a hierarchical cell` |

To group a leaf cell, or several cells, into a hierarchy, on the output copy
and with the user's approval:

```tcl
group_bd_cells <hier_name> [get_bd_cells <cell1> <cell2> ...]
```

If the user wants the RP path to stay the same as the original leaf cell,
rename the leaf inside the new hierarchy first and give the hierarchy the
original name. Report the final RP path. UG909 requires custom RTL inside a
BDC RM to be a module reference or packaged IP, so module references are
valid inside the new hierarchy.

### 2. Convert the hierarchy into a Block Design Container

Before `create_bd_design -cell`:

- the top BD must be validated (`BD 41-1747 Current design is not validated`);
  with several RPs, run `validate_bd_design` again before **each** conversion;
- on Versal, if the hierarchy has a NoC INI on its boundary, set the INI
  strategy first ([noc-conversion.md](noc-conversion.md) section 2); with
  `auto`, `create_bd_design -cell` fails with `BD 41-2560`;
- no BD named `<bdc_name>` may exist yet (`BD 5-874 A design with the name
  ... already exists`).

The container must be created in the **parent** of the hierarchy. For a
hierarchy at the root, `<parent>` is `/`. For a nested hierarchy such as
`/periph/slaves`, it is `/periph`; with the root instead,
`replace_bd_cell` fails with `BD 41-83 objects are not on same level of
design`.

```tcl
current_bd_design <top_bd>; current_bd_instance /; validate_bd_design; save_bd_design
create_bd_design -cell [get_bd_cells <hier_path>] <bdc_name>
current_bd_design <top_bd>; current_bd_instance <parent>
set new_cell [create_bd_cell -type container -reference <bdc_name> <bdc_name>_temp]
replace_bd_cell [get_bd_cells <hier_path>] $new_cell
delete_bd_objs [get_bd_cells <hier_path>]
set_property name <hier_name> $new_cell
current_bd_instance /
```

Chain these as one semicolon-separated `vivado_execute` call. Vivado creates a
child source `<bdc_name>.bd` and replaces the hierarchy in the top BD with a
container cell. Finish with `current_bd_instance /`: if the BD is left scoped
to a sub-instance, `validate_bd_design` fails with `BD 5-275 ... cannot be run
directly on a scoped block diagram`.

**After a failed conversion**, `create_bd_design -cell` may already have
created `<bdc_name>.bd` (and temporary `bd_<hash>` designs) and made it the
current BD. A retry with the same name then fails with `BD 5-874`. Clean up
before fixing the cause and retrying once:

```tcl
set f [get_files -quiet <bdc_name>.bd]
if {[llength [get_bd_designs -quiet <bdc_name>]]} { close_bd_design [get_bd_designs <bdc_name>] }
if {[llength $f]} { remove_files $f; file delete -force [file dirname $f] }
current_bd_design <top_bd>; current_bd_instance /
```

Check that `<hier_path>` still exists unchanged in the top BD before
retrying. This applies to `BD 41-83`, `BD 41-2560`, `BD 41-2614` and any other
failure after `create_bd_design -cell`.

### 3. Enable DFX on the container

```tcl
set_property -dict [list CONFIG.ENABLE_DFX {true} CONFIG.LOCK_PROPAGATE {true}] [get_bd_cells <rp_path>]
```

`CONFIG.LOCK_PROPAGATE` is the GUI option **Freeze the boundary of this
container** (UG947 `enable_dfx_bdc.tcl`). UG909: it locks the RP boundary and
reduces the chance of RM out-of-context runs becoming out of date. Both
properties must be set **after** `PR_FLOW` is set on the project.

Recognize a container by a non-empty `CONFIG.ACTIVE_SYNTH_BD`; its `TYPE` is
`hier`, like a plain hierarchy.

Expected messages after `CONFIG.ENABLE_DFX`:

| Message | Meaning | Action |
|---|---|---|
| `INFO BD 41-2642` apertures inferred automatically | Vivado chose coarse apertures | Set manual apertures (section 4) |
| `WARNING BD 41-2914` no manual apertures set | — | Set manual apertures (section 4) |
| `WARNING BD 41-4000` segment size differs from the assigned range | An aperture or assignment does not match a segment of the flat map | Compare with the segments recorded in section 4; correct the aperture to cover the whole segment, or report the difference |
| `BD 41-2180` memory initialization reset | BRAM initialization in the container was reset when it was created | Report it; the user must restore the initialization file in the RM if needed |
| `BD 41-4023` Versal CIPS without an EOS signal | No end-of-startup signal reaches the DFX logic | Report it; connecting EOS is a design decision for the user (UG909 "Access to End of Startup") |

### 4. Preserve the address map on the boundary

The address window of each boundary interface is not stored on the hierarchy
pins. It is in the **address segments of the masters** that reach the
interface. Before conversion, record every segment whose slave is inside the
hierarchy:

```tcl
foreach sp [get_bd_addr_spaces] { foreach s [get_bd_addr_segs -quiet -of_objects $sp] {
  set slv [get_bd_addr_segs -quiet -of_objects $s]
  if {[string match "<hier_path>/*" $slv]} { puts "$s OFFSET=[get_property OFFSET $s] RANGE=[get_property RANGE $s] SLAVE=$slv" } } }
```

Map each slave to the boundary interface that leads to it (follow the
interface net from the slave interface up to the hierarchy pin). For each
boundary interface, the aperture is every recorded segment behind it, as
`{<offset> <range>}` pairs. After `CONFIG.ENABLE_DFX`:

```tcl
set_property APERTURES {{0x4000_0000 64K}} [get_bd_intf_pins <rp_path>/S_AXI]
validate_bd_design
```

Use the pin property `APERTURES`: `CONFIG.APERTURES` is read-only on a
container pin (`BD 41-737`) and leaves `BD 41-2914`. Then read the segments
again and compare. Require identical offsets and ranges and no overlap. Report
any interface whose window cannot be preserved; do not change the flat
design's map to make validation pass.

### 5. Generate, wrapper and configuration

Vivado creates the partition definition and the RM of a DFX container only
when the top BD's output products are generated (`Project 1-1718`/`1-1719`;
no run is launched). It also creates the run objects
`<rm>_synth_1`/`<rm>_impl_1`; do not launch them.

```tcl
generate_target all [get_files <top_bd>.bd]
get_partition_defs; get_reconfig_modules
```

Generated names (2026.1): partition `<top_bd>_<rp_path with / as __>` (for
example `design_1_rp1`, or `top_bd_periph__slaves` for `/periph/slaves`), and
RM `<bdc_name>_inst_0`.

`create_pr_configuration` needs a top module that instantiates the BD. If
`sources_1` has no top (for example a project rebuilt from BD Tcl), it fails
with `filemgmt 20-730` and `Vivado 12-4899 Partition Cell ... is not instance
of ...`. Create and set the wrapper first:

```tcl
make_wrapper -files [get_files <top_bd>.bd] -top -import
set_property top <top_bd>_wrapper [current_fileset]
create_pr_configuration -name config_1 -partitions [list <top_bd>_i/<rp_path_without_leading_slash>:<bdc_name>_inst_0]
```

The partition cell path is under the wrapper instance (`<top_bd>_i/...`).

**Versal hierarchy constraint:** if NoC or SmartConnect IP is to be
dynamically reconfigured, use IP Integrator and BDCs. Do not put a block
design inside an RTL partition definition; UG909 documents that combination
as unsupported.

### 6. NoC-connected RMs (Versal)

See [noc-conversion.md](noc-conversion.md): INI strategy per path, apertures
and validation.


## Common Failure: Referencing an Instance That Doesn't Exist

```
ERROR: [BD 41-1279] Block Container 'rp_container' is referencing
an instance 'rp1rm1' that does not exist in the design.
```

Cause: the RM's `.bd` Tcl script wasn't sourced before the static top-level
`.bd` script during project regeneration. Fix the source order (RM scripts
first, static/top BD script last) — see
[vivado-revision-control/dfx-revision-control](../../vivado-revision-control/dfx-revision-control/REFERENCE.md).

## After Conversion

The BDC is now a reconfigurable module for its partition. Pblock creation,
implementation, and `pr_verify` are out of scope for this skill and are left
as next steps for the user or a follow-up skill.
