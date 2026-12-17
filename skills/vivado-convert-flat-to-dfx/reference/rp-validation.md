<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# RP Validation and Conversion Routes

Detail for [SKILL.md](../SKILL.md) Step 3. Run these checks on the live
netlist of the **output copy** before `PR_FLOW`, `HD.RECONFIGURABLE` or
`CONFIG.ENABLE_DFX` is set. Use them in Step 2 to mark candidates too
([input-and-selection.md](input-and-selection.md)). Source: UG909 (v2026.1)
"Design Criteria", "Design Elements Inside Reconfigurable Modules",
"Embedded I/O Usage Guidelines" and "Using Vivado Debug Cores".

Paths in an opened DCP or synthesized netlist are relative to the top: strip
a leading `<top>/` from user-given paths. Synthesis can uniquify modules
(`worker__1`, `bram18_leaf__parameterized99`): match modules on
`ORIG_REF_NAME` and fall back to `REF_NAME` when it is empty.

## Result Levels

| Level | Meaning | What the agent does |
|---|---|---|
| **BLOCK** | The cell cannot be an RP as it is | Explain the reason and the remedies, then return to the Step 2 question |
| **WARN** | Legal, but needs the user's decision | Show the findings once, grouped; continue only after the user decides, and record the decision |
| **REVIEW** | Legal; follow-up work is needed later | Record in `REPORT.md` under "Review items" and continue |

If the user asked for a non-interactive run, record every WARN as "accepted
without review — open item" in `REPORT.md` and continue. A BLOCK still stops.

## Rules

| # | Check | Level |
|---|---|---|
| 1 | The path resolves to exactly one hierarchical, non-primitive cell | BLOCK |
| 2 | No selected RP contains or is contained by another selected RP | BLOCK |
| 3 | No configuration primitive inside the RP (`PRIMITIVE_GROUP == CONFIGURATION`: BSCAN, STARTUP, ICAP, FRAME_ECC, USR_ACCESS, ...). UltraScale+ exception: `DNA_PORTE2` may be in an RP if no other configuration site element is used | BLOCK |
| 4 | A conversion route exists for the selected object type (table below) | BLOCK |
| 5 | No hardened AIE/CIPS-to-NoC AXI connection passes through the BD hierarchy boundary (`BD 41-2614`) | BLOCK |
| 6 | Project mode: every instance of the RP's module is selected, or the selected ones are uniquified first | BLOCK until resolved |
| 7 | Direct RP-to-RP paths (no static synchronous element between two RPs) | WARN |
| 8 | Constant, unconnected or unloaded RP boundary ports | WARN |
| 9 | Existing pblocks on the RP or its parents | WARN |
| 10 | Clocking, I/O, transceiver, PCIe/CMAC/ILKN/SYSMON or Versal hard blocks inside the RP | REVIEW |
| 11 | Debug cores or `MARK_DEBUG` nets inside the RP, from the netlist or from any XDC | REVIEW |

### 3 and 10 — primitives inside the RP

```tcl
set rp <rp_path>; set prims [get_cells -hier -quiet -filter "IS_PRIMITIVE && NAME =~ $rp/*"]
foreach g {CONFIGURATION CLOCK I/O} { puts "$g: [lsort -unique [get_property -quiet REF_NAME [filter -quiet $prims "PRIMITIVE_GROUP == $g"]]]" }
puts "OTHER_HARD: [lsort -unique [get_property -quiet REF_NAME [filter -quiet $prims {REF_NAME =~ GT* || REF_NAME =~ PCIE* || REF_NAME =~ CMAC* || REF_NAME =~ ILKN* || REF_NAME =~ SYSMON* || REF_NAME =~ PS9* || REF_NAME =~ DDRMC* || REF_NAME =~ NOC_* || REF_NAME =~ AIE*}]]]"
```

On UltraScale+ and Versal, clock-modifying logic (MMCM, PLL, BUFG*), I/O,
transceivers, PCIe, CMAC, ILKN and SYSMON can be inside an RP. Each one needs
later floorplan work, so record it as REVIEW:

- **Clocking:** the RP pblock must contain the clock regions the clocking
  logic uses, and the global clock budget into the RP is limited.
- **I/O:** the whole I/O bank must be in the RP (no sharing with static or
  another RP; otherwise `HDPR-29`). Embedded I/O constraints are cleared when
  the RM is carved and must be reapplied for every configuration (Step 7).
- **Transceivers and hard blocks:** the RP pblock must contain their sites.
  NoC endpoints are handled in Step 8. On Versal, report PS9/CIPS, DDRMC or
  AIE interface cells inside an RP to the user and check them against the
  UG909 Versal chapter for the release before continuing.

### 6 — module instantiated more than once (Project mode)

A Project-mode partition definition applies to the module, so **every**
instance becomes an RP. The generated `hd_reconfig.xdc` sets
`HD.RECONFIGURABLE` on all cells whose `ORIG_REF_NAME`/`REF_NAME` matches, even
if `create_pr_configuration` names only some of them.

```tcl
set m [get_property ORIG_REF_NAME [get_cells <rp_path>]]; if {$m eq ""} { set m [get_property REF_NAME [get_cells <rp_path>]] }
get_cells -hier -filter "ORIG_REF_NAME == $m || REF_NAME == $m"
```

If the selection is a strict subset of these instances, stop and offer:

1. make all instances RPs (one partition definition, all in the configuration), or
2. uniquify the selected instances in the output copy (a renamed module copy
   or a fixed-interface wrapper, as in
   [rtl-partition.md](rtl-partition.md) step 3), with the user's approval, then
   re-elaborate and re-run Step 3.

Non-Project `HD.RECONFIGURABLE` is set per cell, so this rule does not apply
there.

### 7 — paths between two RPs

UG909 recommends against connections between two RPs, including connections
through asynchronous (unregistered) static logic, because every RM combination
must then be verified in timing; `HDPR-34`/`HDPR-35` report them as critical
warnings during implementation. They are legal, so this is a WARN, not a
block.

Trace on leaf pins. A static module that only passes nets through its
hierarchy (no leaf cell between the RPs) still counts as a direct path, and
`get_nets -of_objects <pin>` returns only one hierarchical segment, so use
`-segments`:

```tcl
foreach p [get_pins -of_objects [get_cells <rp_a>] -filter {DIRECTION == OUT}] {
  set ld [get_pins -quiet -leaf -of_objects [get_nets -quiet -segments -of_objects $p] -filter {DIRECTION == IN}]
  set hit [lsearch -all -inline -glob $ld "<rp_b>/*"]
  if {[llength $hit]} { puts "DIRECT $p -> $hit" }
}
```

Repeat in both directions for each pair of selected RPs. On a synthesized
netlist, `all_fanout -from $p -flat -endpoints_only` also finds paths through
static combinational logic. Report each path group, then offer:

- (a) accept, and record that every RM combination must be closed in timing;
- (b) with approval, add a static register stage on the path in the output
  copy's RTL (this changes latency, so the user must confirm the design
  impact); or
- (c) choose different RPs.

### 8 — constant, unconnected and unloaded boundary ports

Netlist (elaborated, synthesized or DCP):

```tcl
set rp <rp_path>; set rows {}
foreach p [get_pins -of_objects [get_cells $rp]] {
  set n [get_nets -quiet -of_objects $p]; set d [get_property DIRECTION $p]
  set bus [regsub {\[\d+\]$} [get_property REF_PIN_NAME $p] {}]
  if {$n eq ""} { lappend rows [list $bus $d UNCONNECTED]; continue }
  set t [get_property TYPE $n]
  if {$d eq "IN" && ($t eq "GROUND" || $t eq "POWER")} { lappend rows [list $bus $d $t]; continue }
  if {$d eq "OUT"} {
    set ld [get_pins -quiet -leaf -of_objects [get_nets -segments -of_objects $p] -filter "DIRECTION == IN && NAME !~ $rp/*"]
    if {![llength $ld] && ![llength [get_ports -quiet -of_objects [get_nets -segments -of_objects $p]]]} { lappend rows [list $bus $d NO_LOAD] }
  }
}
foreach k [lsort -unique [lmap r $rows {join $r :}]] { puts "$k [llength [lsearch -all [lmap r $rows {join $r :}] $k]]" }
```

Net `TYPE` is noisy for clocks (`GLOBAL_CLOCK`/`LOCAL_CLOCK`), and
`IS_CONSTANT` is not reliable on pins, so use only GROUND/POWER, no net, and no
leaf load. Pass pin objects, not names, to these commands (`Common 17-161`).

Block design without an elaborated netlist: check interfaces first with
`get_bd_intf_nets -of_objects [get_bd_intf_pins -of_objects [get_bd_cells <hier>]]`.
Signal pins inside a connected interface show `NET=NONE` on a per-pin query
even though the interface is connected, so check per pin only for pins that
are not part of an interface.

Report one row per bus (name, direction, finding, bit count), not one row per
bit. Some tie-offs are normal: for example AXI4 single-beat and unused
sideband signals (`*LOCK`, `*CACHE`, `*PROT`, `*QOS`, `*REGION`, `*USER`)
from a SmartConnect. Mark these "expected". Ask the user once for a decision
per group (accept, or block and fix the design) and record it in `REPORT.md`.

### 9 — existing pblocks

```tcl
get_pblocks -quiet -of_objects [get_cells <rp_path>]
foreach pb [get_pblocks -quiet] { puts "$pb PARENT=[get_property PARENT $pb] CELLS=[llength [get_cells -quiet -of_objects $pb]]" }
```

Setting `HD.RECONFIGURABLE` on a cell that already has a pblock turns that
pblock into an RP pblock. Its parent pblock can also change (`EXCLUDE_PLACEMENT`,
`CONTAIN_ROUTING`, `SNAPPING_MODE`, removed sites such as NoC grids; `CRITICAL
WARNING Constraints 18-11928/18-11929`) even when the parent holds static
cells. List these pblocks, explain the effect and ask the user before setting
the property. This skill does not create, resize or delete pblocks.

### 11 — debug cores

- Netlist: `get_cells -hier -quiet -filter "NAME =~ <rp>/* && (REF_NAME =~ *ila* || REF_NAME =~ *vio* || REF_NAME =~ *debug_hub*)"`
  and `get_nets -hier -quiet -filter "MARK_DEBUG && NAME =~ <rp>/*"`.
- XDC: search every constraint file, including files with
  `USED_IN_SYNTHESIS false`, for `create_debug_core`, `connect_debug_port` and
  `MARK_DEBUG`. Then resolve their probe nets and check whether any is inside
  the RP. Cores inserted only at implementation are not in an elaborated
  netlist.

Debug cores are allowed in RMs, but a core that probes RM nets must be part of
that RM. Before Versal, the RM connects to the static debug hub through the
`S_BSCAN_*` port naming convention; on Versal, debug uses an AXI connection
(Debug Hub in a BD or through the modular NoC). Record each affected core in
`REPORT.md`.

## Conversion Routes (rule 4)

| Selected object | How to detect | Route |
|---|---|---|
| RTL hierarchy, Project mode | Not inside a BD | Partition definition ([rtl-partition.md](rtl-partition.md)) |
| BD hierarchy | `get_bd_cells` with `TYPE hier` and empty `CONFIG.ACTIVE_SYNTH_BD` | BDC conversion ([bdc-flow.md](bdc-flow.md)) |
| Existing block design container | `TYPE hier` and non-empty `CONFIG.ACTIVE_SYNTH_BD` | Do **not** re-run the container chain. Set `CONFIG.ENABLE_DFX`, `CONFIG.LOCK_PROPAGATE` and apertures, then generate ([bdc-flow.md](bdc-flow.md) section 3) |
| Leaf IP in a BD, including a NoC IP | `TYPE ip` | `BD 41-1746 ... is not a hierarchical cell` if converted directly. With approval, group it into a hierarchy first ([bdc-flow.md](bdc-flow.md) section 1); the RP path changes, so report the new path |
| Module reference in a BD | `TYPE ip`, `VLNV` `xilinx.com:module_ref:*` | Same as a leaf IP: group into a hierarchy and convert to a BDC. UG909 requires custom RTL in a BDC RM to be a module reference or packaged IP |
| BD instantiated inside RTL, or an RTL wrapper containing BDs | The cell's module is a BD wrapper, or contains one | BLOCK. UG909 does not support a BD inside an RTL partition definition. Offer to select a hierarchy inside the BD instead (BDC route); restructuring into one top BD is out of scope |
| Cell in a DCP or Non-Project RTL | Non-Project mode | `HD.RECONFIGURABLE` ([non-project-flow.md](non-project-flow.md)) |

**Versal DCP or Non-Project netlist with a NoC but no BD/NoC XDC:** list
NoC cells with `get_cells -hier -filter {REF_NAME =~ NOC_NMU* || REF_NAME =~ NOC_NSU*}`
and check whether any path is under an RP (`string match <rp>/*`). This takes
seconds, unlike a full connectivity scan. If none is inside an RP and none
connects to one, Step 8 does not apply; say so in `REPORT.md`. If one is,
BLOCK: NoC ownership cannot be converted from a netlist alone. The user needs
the source BD or the NoC XDC.

## Hardened Connections Through a BD Hierarchy (rule 5)

`v++ --link` platforms (for example `/VitisRegion` in `vck190_base`) can pass
an AI Engine or CIPS AXI interface straight through a hierarchy to a NoC
(`M00_AXI_bypass_s` → `M00_AXI_bypass_m`). `create_bd_design -cell` then fails
with `BD 41-2614 ... part of a hardened connection`. Detect it before
conversion:

```tcl
foreach ip [get_bd_intf_pins -of_objects [get_bd_cells <hier>]] {
  set inner [get_bd_intf_nets -quiet -boundary_type lower -of_objects $ip]
  set thru [filter -quiet [get_bd_intf_pins -quiet -of_objects $inner] "PATH =~ <hier>/* && PATH != [get_property PATH $ip]"]
  if {[llength $thru]} { puts "FEEDTHROUGH $ip -> $thru" }
}
```

For each feedthrough, check the outer endpoints: an `ai_engine` or
`versal_cips` interface on one side and an `axi_noc` on the other is a hardened
connection (BLOCK). Feedthrough clocks and resets are accepted. Remedies, only
in the output copy and with the user's approval:

- (a) Move the connection out of the hierarchy: delete the two boundary
  interface nets, `connect_bd_intf_net` the AIE/CIPS interface directly to the
  NoC interface at the top level, and delete the feedthrough pins (verified on
  2026.2: conversion then succeeds and the address map is unchanged).
- (b) Split the NoC connection with two NoC instances joined by INI, with the
  hierarchy boundary on the INI, as the error message suggests.
