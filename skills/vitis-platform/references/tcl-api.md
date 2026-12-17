<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Vitis PFM Tcl API Reference

Vivado 2026.2 ships the PFM API in `scripts/ipintegrator/sdsoc_pfm.tcl`. The
skill's loader supplies the bundled copy on older releases. See step 2 of
[SKILL.md](../SKILL.md) for loading instructions.

## Inspection APIs

Each inspection proc discovers candidate BD objects for a given PFM category and returns a
Tcl **list of dicts**. Pass returned elements **unchanged** to the matching application proc.

| Function | Discovers | Return dict keys |
| --- | --- | --- |
| `::vitis::pfm::get_memory_candidates` | `axi_noc`/`smartconnect` cells whose master side reaches a NoC memory controller (`MC_<n>`, HBM), or a `memory`-usage address segment (AI Engine array, BRAM controllers) | `cell`, `kind`, `resources` (list of reachable memory resources) |
| `::vitis::pfm::get_control_candidates` | `axi_noc`/`smartconnect` cells whose slave side traces back to any AXI master of a `versal_cips`, `ps_wizard` or `psx_wizard` cell | `cell`, `kind`, `resource` (list of driving interfaces) |
| `::vitis::pfm::get_clock_candidates` | Clock pins that drive a `proc_sys_reset` `slowest_sync_clk` | `cell`, `kind`, `resource` (dict with `clock` pin and `reset` cell) |
| `::vitis::pfm::get_interrupt_candidates` | Unconnected interrupt pins of either direction. An unconnected external scalar port can cause the raw command to error | `cell`, `kind`, `resource` (interrupt pin) |
| `::vitis::pfm::get_stream_candidates` | Undriven AXI4-Stream master/slave interfaces | `cell`, `kind`, `resource` (AXIS interface) |

- `cell` — the BD cell the property will be set on.
- `kind` — the `name` field of the cell's VLNV.
- `resource` / `resources` — the accessible resource(s) the candidate exposes.

The external-port branches above never fire: the commands follow only a pin of the
opposite mode, and a block-design port has the same mode as the pin it connects to.
`scripts/platform_defaults.tcl` wraps the two affected functions. Pass each result through
its wrapper and use the wrapper's list in their place; elements keep the same keys:

| Wrapper | Adds | Keeps |
| --- | --- | --- |
| `::vitis_platform::control_candidates` | SmartConnect/NoC cells whose slave side reaches an external AXI slave port with an assigned aperture; the port joins `resource` | candidates with at least one terminal that is not a port, or is a port with an aperture; only the non-NoC ones when any remain |
| `::vitis_platform::memory_candidates` | SmartConnect/NoC cells whose master side reaches an external AXI master port with an assigned aperture; the port joins `resources` | same rule, minus a processor-driven NoC with no controller of its own whose resources other candidates all offer |
| `::vitis_platform::clock_candidates` | the clock wizard's other `<clk>_o<n>` outputs, with the reset of the slowest one when the candidate is that slowest one | cell-owned candidates, sorted by pin |
| `::vitis_platform::interrupt_candidates` (no arguments) | discovers interrupt endpoints safely around unconnected external scalar ports | unconnected input pins, preferring PL interrupt controllers over processor inputs |

Vivado accepts four `PFM.CLOCK` statuses: `changeable`, `scalable`, `fixed`, and
`fixed_non_ref`. A missing status defaults to `changeable`. Clock automation selects
its references from clocks marked `fixed`. A default clock marked `fixed_non_ref`
can supply a kernel clock while a separate `fixed` clock supplies the reference.

`::vitis_platform::set_clock_status` fills omitted statuses on new annotations:
`fixed_non_ref` on an MBUFGCE output and `fixed` otherwise. The vendor's
`set_clock` command leaves the status unset. When the declared clocks include no
`fixed` clock, it raises an error and writes no status.

A port has an assigned aperture when its `APERTURES` property is nonempty, or when it has
an assigned (not excluded) address segment: a slave port through its address space, a
master port through the segments mapped onto its own.

## Application APIs

Each application proc takes **two arguments**: (1) one element returned by the matching
inspection proc, exactly as returned; (2) a dict of additional instructions. The procs
check no keys: a key left out is left out of the underlying `set_property` without an
error. "Always pass" below marks keys the skill must supply for a usable platform.

| Function | Instruction dict keys | Sets |
| --- | --- | --- |
| `::vitis::pfm::set_memory` | `sptag` (always pass); `auto` = `true`/`false`/`preferred`; `hbm` | `PFM.AXI_PORT` |
| `::vitis::pfm::set_control` | `sptag` (leave empty, per XD101); `auto` = `true`/`false`/`preferred` | `PFM.AXI_PORT` |
| `::vitis::pfm::set_clock` | `id` (always pass; integer ≥ 0, unique); `is_default` = `true`/`false` | `PFM.CLOCK` |
| `::vitis::pfm::set_interrupt` | `id` (always pass; integer 0–127, unique); `range` | `PFM.IRQ` |
| `::vitis::pfm::set_stream` | `sptag` (always pass) | `PFM.AXIS_PORT` |

## Usage pattern

```tcl
# 0. With a block design open, load the helpers; this also loads the bundled copy of the
#    commands when Vivado lacks them, and returns builtin or bundled
source {<absolute path of the skill directory>/scripts/platform_defaults.tcl}

# 1. Discover
set memory_candidates [::vitis_platform::memory_candidates [::vitis::pfm::get_memory_candidates]]

# 2. Apply the first candidate, unchanged, with an instruction dict (skip if the list is empty)
::vitis::pfm::set_memory [lindex $memory_candidates 0] [dict create sptag DDR0 auto preferred]
```

## Delegated defaults

See steps 4 and 5 of [SKILL.md](../SKILL.md) for eligibility, `apply_defaults` options,
and the targeted update workflow for an existing annotation.
