---
name: vitis-platform
description: Annotate an open, validated Vivado block design as an extensible Vitis hardware platform for kernel linking. Use for Vivado block design PFM properties (PFM.CLOCK, PFM.AXI_PORT, PFM.IRQ, PFM.AXIS_PORT) and platform identity. For a Vitis software platform component or embedded app from an existing XSA, use vitis-embedded. Export from Vivado is a separate step.
license: MIT
compatibility: Requires a Vivado Tcl session (Vivado MCP server, Tcl console, or a `vivado -mode batch` script), Vivado 2025.2 or later. Vivado 2026.2 ships the ::vitis::pfm commands; earlier releases use the bundled copy. Tested on Versal and Zynq UltraScale+ with 2025.2 and 2026.2.
metadata:
  version: "1.2.1"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Annotate a Vivado Block Design as a Vitis Platform

This skill adds Vitis platform (PFM) annotation to an existing IP Integrator block design: the interfaces the `::vitis::pfm` commands discover, and the platform identity. Its input is an open block design that already validates. It does not create, connect or reconfigure IP, generate output products, create wrappers, synthesize, or write the XSA.

Run this workflow through the user's Vivado Tcl interface. Do not invent command results. If no Tcl execution tool is available, give the commands in small stages and ask the user to paste each stage's output before interpreting it. A headless `vivado -mode batch` run is not a persistent session, so use the [Batch mode](#batch-mode) route instead of staging.

Keep backslashes out of Tcl sent through the Vivado MCP server: version 0.6.9 delivers every `\` as `/`, so a pattern such as `{MC_\d+}` silently matches nothing. Use `[0-9]` and similar bracket classes instead.

Read [references/tcl-api.md](references/tcl-api.md) before issuing candidate or application commands. Read [references/platform-pitfalls.md](references/platform-pitfalls.md) before annotating a platform that `v++ --link` will use.

## Errors and design changes

The only changes this skill makes are the PFM properties on block-design cells, the platform identity properties, and saving the block design. Never edit the user's block design to get past an error or a missing interface: do not add or remove IP, connect or disconnect pins, or change an IP's configuration, even when the fix looks obvious. When a command fails or the design lacks something, stop, report the exact error and the last successful step, propose a fix, and wait for the user to make it or approve it.

## Bundled files

- [scripts/autopfm.tcl](scripts/autopfm.tcl): the `::vitis::pfm::*` Tcl commands for Vivado releases before 2026.2. Its code matches the copy that ships in Vivado 2026.2. `scripts/platform_defaults.tcl` sources it when Vivado does not already define the commands (step 2).
- [scripts/platform_defaults.tcl](scripts/platform_defaults.tcl): `::vitis_platform::*` procedures that apply the step 4 limitations and declare the Zynq UltraScale+ PS ports. Source it on every release (step 2).
- [references/tcl-api.md](references/tcl-api.md): inspection and application command reference.
- [references/platform-pitfalls.md](references/platform-pitfalls.md): platform failures seen in real `v++` builds.

## Batch mode

Use this route when the only Tcl route is a headless `vivado -mode batch -source <script>` run. Each run is a new Vivado process: it starts with no open project and none of the Tcl variables from an earlier run. The staged path in [Workflow](#workflow) does not apply. Put the workflow in one script, in this order:

1. `open_project` the `.xpr` file, then `open_bd_design` the block design, then the step 1 checks (`version -short`, `current_project`, `current_bd_design`, `validate_bd_design`). Stop on any error, report it, and do not edit the design.
2. `source` the helper with its absolute path (step 2), and record its return value.
3. Run steps 3 to 5 in the same script: the identifier check, discovery, the selections, and the apply calls. Keep candidate lists in variables and pass them to the `set_*` calls in that same run.
4. `save_bd_design`, then `::vitis_platform::annotation` to read back the properties.

If the user must choose candidates first, end the first run after discovery, report the lists, and then run the whole script again with the choices written into it. Do not rely on variables saved by an earlier run.

## Workflow

Maintain progress across turns and resume at the first unfinished step.

### 1. Require an open, validated block design

Ask the user to open in Vivado the block design they want to annotate. Stop until they confirm it is open. If they have no block design yet, the `vivado-ipi-assembler` skill builds one. Then verify:

```tcl
version -short
current_project
current_bd_design
validate_bd_design
```

Do not proceed if `current_project` or `current_bd_design` returns empty or errors. Record the Vivado version for step 2.

`validate_bd_design` must pass. An expected, nonblocking critical warning is for an unconnected interrupt-controller input such as `axi_intc_0/intr` (`v++` connects kernel interrupts to it at link time). Critical warnings about interfaces the design leaves open for kernels, such as an undriven NoC `S_AXI` or `[BD 41-1630]` for an interface whose segments are all excluded, do not block either; only errors do. For any error, follow "Errors and design changes": the user fixes the design, then this step runs again.

### 2. Load the PFM Tcl commands

Run this only after step 1, with the block design open: Vivado 2026.2 defines the commands when IP Integrator initializes. Source the skill's helper script on its own, as one `vivado_execute` call containing only this line. In batch mode, source it in the same script, after the project and block design are open (see [Batch mode](#batch-mode)). Build the path from the absolute path of the directory that contains this `SKILL.md`; never hard-code a path from another machine. Vivado must be able to read the file, so if Vivado runs on a different host, copy the `scripts` directory there first.

```tcl
source {<absolute path of this skill directory>/scripts/platform_defaults.tcl}
```

It loads the skill's helper procedures and, only when Vivado does not provide the `::vitis::pfm` commands, the bundled copy in `scripts/autopfm.tcl`. It returns `builtin` or `bundled`; record that value. Never load `autopfm.tcl` directly: over the shipped commands it would replace them. The braces must match: a stray `]` in place of the closing `}` leaves Vivado waiting for the rest of the command, and every later command times out.

If it raises an error, stop and report it. The bundled copy is tested on Vivado 2025.2. On an older release, tell the user it is untested there and offer the manual path in step 6.

### 3. Validate the platform identifier

Obtain a platform identifier in exactly this form:

```text
vendor:board:name:major.minor
```

Require nonempty `vendor`, `board`, and `name` fields and integer `major` and `minor` components. Ask for a corrected value if invalid. Check it only after steps 1 and 2 have run, even when the identifier in the request is plainly invalid: run the step 1 checks, including `validate_bd_design`, first, then report any design errors together with the request for a corrected identifier. Never fill in a missing field yourself, even when the user asks for defaults: defaults cover interface choices, not the platform's identity. Until you have a valid identifier, set no properties. If the user supplies an output type, check that the running Vivado release supports it before proceeding.

### 4. Inspect the current annotation and check interfaces

Keep discovery read-only. Resolve every explicitly requested interface and clock before applying any annotation, including the platform identity. First run `::vitis_platform::annotation` to inspect the existing `PFM_NAME`, project identity and design-intent settings, and PFM properties. For an already-annotated design, preserve them and identify the exact requested changes. An identity-only update skips candidate selection and `apply_defaults`. For an interface update, compare discovery with the existing annotation and validate the proposed settings together. Then merge the explicitly selected entries into their existing property dictionaries and write each changed property once. A full re-annotation requires an explicit request and a reviewed set of replacements.

For a new annotation or requested interface changes, run discovery, apply the filters, and retain the returned list elements unchanged:

```tcl
set control_candidates   [::vitis_platform::control_candidates [::vitis::pfm::get_control_candidates]]
set clock_candidates     [::vitis_platform::clock_candidates [::vitis::pfm::get_clock_candidates]]
set memory_candidates    [::vitis_platform::memory_candidates [::vitis::pfm::get_memory_candidates]]
set interrupt_candidates [::vitis_platform::interrupt_candidates]
set stream_candidates    [::vitis::pfm::get_stream_candidates]
list control $control_candidates clock $clock_candidates memory $memory_candidates interrupt $interrupt_candidates stream $stream_candidates
```

Each category has a requirement level:

| Category | What discovery finds | Level |
| --- | --- | --- |
| Control | SmartConnect cells whose slave side traces back to a processor's AXI master (`versal_cips`, `ps_wizard` or `psx_wizard` `M_AXI*`), or to an external AXI slave port with an assigned aperture, for a processor that is off-chip. NoCs only when no such interconnect qualifies. | Mandatory |
| Clock | Clock pins that drive a `proc_sys_reset` `slowest_sync_clk`, with that reset block, plus the clock wizard's other `<clk>_o<n>` MBUFGCE outputs when the reset is on the slowest of them. In clock wizard pin order. | Mandatory |
| Memory | NoC or SmartConnect cells whose master side reaches a memory resource: NoC DDR or HBM controllers, the AI Engine array's NSUs, other memory-usage address segments, or external AXI master ports with an assigned aperture. BRAM controllers do not count: AMD's Zynq UltraScale+ and Kria platforms declare the PS ports, not the SmartConnect in front of a BRAM, so a cell that reaches only BRAM is not offered. The processor's own NoC (no controller of its own, driven by the processor, and reaching only memory other candidates offer) is dropped. Expected means at least one candidate reaches a DDR memory controller. | Expected |
| Interrupt | Undriven interrupt inputs: a PL interrupt controller's `intr`, or, when there is none, processor inputs such as `pl_ps_irq*` | Expected |
| Stream | Free AXI4-Stream master and slave interfaces | Optional |

Check each requested clock against the eligible clock candidates, even when the clock list contains other usable clocks. If the requested default or any other requested clock has no compatible `proc_sys_reset`, name the clock and missing reset and ask the user to fix the design or choose an eligible clock. Stop before setting the identity, applying defaults, or writing any PFM property. A named clock still needs a compatible reset in the manual path. An external port driving a reset is outside the automated setter's scope. For that case, use the documented manual port syntax after verifying the clock and reset.

Before writing clock properties, check that the final selection has exactly one default clock and, for `v++` clock automation, at least one `status fixed` reference. An MBUFGCE output may be the default and carry `fixed_non_ref`, but requires a separate fixed reference. Use `::vitis_platform::clock_status <pin>` to inspect prospective cell clock statuses. If the selection has no fixed reference, explain the issue and ask which eligible reference to include or what design change the user wants to make.

When a list is empty, ask the user to clarify before you declare anything:

- **Mandatory (control, clock):** stop. Name the empty category, explain what discovery looks for, and ask the user either to fix the design so discovery finds it, or to name the cell and interface to declare through the manual path in step 6. Rerun step 4 after a design change.
- **Expected (memory, interrupt):** report it and ask whether to continue without that category or to resolve it first, as for a mandatory category.
- **Optional (stream):** tell the user none were found and continue.

On Zynq UltraScale+, discovery does not see the `zynq_ultra_ps_e` cell, so control and memory are usually empty. When the design has one `zynq_ultra_ps_e` cell, the PS ports from `::vitis_platform::declare_zynq_ps_ports` (step 6) supply the control and memory interfaces: tell the user, and do not treat those empty lists as missing.

When the user needs to choose, group candidates by category and number them from zero. Explain each candidate’s `cell`, `kind`, and `resource` (or `resources` for memory) in design-specific terms. Also explain the cross-category roles:

- Control paths let software on the processor configure accelerators.
- Memory paths give accelerators access to buffers and addressable storage.
- Clocks and their associated resets define timing/reset domains for platform logic.
- Interrupts let hardware signal asynchronous events to software.
- Streams expose direct AXI4-Stream data paths; they complement rather than replace memory-mapped control and memory.

Explain observed relationships from shared cells/resources and connectivity, but do not claim connectivity absent from the returned dictionaries.

Known limitations of the commands, present in both the 2026.2 and bundled versions:

- **External ports are not followed.** The commands reach a peer only through a pin of the opposite mode, but a block-design port has the same mode as the pin it connects to, so they never return a path that ends at an external port. `::vitis_platform::control_candidates` and `memory_candidates` add the SmartConnect and NoC cells whose paths end at external ports. They also drop any candidate whose only terminals are external ports without an assigned aperture: a nonempty `APERTURES` property, or an assigned (not excluded) address segment. If the user expects a cell that is not offered, check whether its path ends at a port without an aperture and tell them; assigning the aperture is their change to make.

- **Clocks are found only through a `proc_sys_reset`.** The raw command returns one clock per reset block. The automatic setter needs a clock owned by a cell, so discovery for defaults skips clocks driven by an external BD port. `::vitis_platform::clock_candidates` adds the MBUFGCE siblings of a clock wizard output (`clk_out1_o1` to `clk_out1_o4` share one reset on the slowest, `clk_out1_o4`, in AMD's VEK385 platform), because they are divided copies of one MMCM output. Any other clock that drives no `slowest_sync_clk`, such as a reserved clock-wizard output, is not offered, even when it is the platform's intended default clock. Vivado needs exactly one default clock (`[BD 41-2088]`). Tell the user which clock sources discovery did not report, and ask which to declare; do not invent or drop clocks.
- **Every PS-reachable NoC is a control candidate.** On a Versal PS the commands offer every NoC the PS reaches (five on the VEK385). AMD's platforms declare control only on the SmartConnect, and `v++` cascades more as needed, so `::vitis_platform::control_candidates` keeps the SmartConnect cells when there are any.
- **The processor's own NoC is a memory candidate.** A NoC that the PS drives directly and that reaches other NoCs' controllers over INI (`Master_NoC` on the VEK385) offers no memory of its own. `::vitis_platform::memory_candidates` drops it when every resource it reaches is offered by another candidate.
- **Zynq UltraScale+ PS ports are not discovered.** The commands look for `versal_cips`, `ps_wizard` and `psx_wizard` only, so the `zynq_ultra_ps_e` HPM masters and HP/HPC slaves are never offered. Declare them with `::vitis_platform::declare_zynq_ps_ports` (step 6), which includes any the PS configuration leaves disabled.
- **DFX platforms get no candidates.** In a DFX platform (UG1701 "DFX-Based Hardware Platform", such as the `versal_dfx_platform` example), memory is exported from an AXI NoC inside the Vitis region block design container, which reaches DDR over INI. That block design has no PS and no memory controller, so the commands return no memory or control candidates for it. Declare DFX platform interfaces as the example's `pfm_decls.tcl` does, or tell the user this workflow does not cover them.
- **Interrupt discovery can list an interrupt controller's own output.** For example, `axi_intc` returns both `intr` (its input, the real candidate) and `irq` (its output). `::vitis_platform::interrupt_candidates` keeps the candidates whose pin `DIR` is `I`. Processor inputs such as `pl_ps_irq*` are valid: XD101 allows them for simple designs, up to 16. When a PL interrupt controller qualifies, the wrapper drops the processor inputs, as AMD's platforms declare only the controller.
- **An unconnected external port can stop the raw interrupt command.** `::vitis::pfm::get_interrupt_candidates` fails with `[Common 17-161] Invalid option value '' specified for 'object'.` when a scalar block-design port, input or output and not an interface port, connects to nothing. `::vitis_platform::interrupt_candidates` (step 4) skips those ports without an error, but it does not report them. Before step 4, list the ports that connect to nothing:

```tcl
foreach p [get_bd_ports -quiet -filter {INTF==false}] {
  if {![llength [find_bd_objs -quiet -relation connected_to $p]]} { puts "UNCONNECTED [get_property NAME $p] [get_property DIR $p]" }
}
```

Tell the user each listed port. Ask them to connect it or remove it from the design, then rerun step 4. Do not edit the user's design yourself.
- **`set_memory` on a NoC declares too many ports.** It declares `S<nn>_AXI` slots up to `NUM_PL_NMU + NUM_AIE_NMU + CONFIG.NUM_SI`. Vivado 2026.2 flags ports at or above `NUM_PL_NMU + NUM_AIE_NMU` with `[BD 41-2940] ... not in the supported range`, but they are still declared. AMD's VEK385 platform provisions each memory NoC "for up to AIE_NMU + PL_NMU". After `set_memory` on a NoC, drop the slots at or above `NUM_PL_NMU + NUM_AIE_NMU`; the procedure returns how many slots remain:

```tcl
::vitis_platform::trim_noc_ports [get_bd_cells <noc cell>]
```

### 5. Apply the annotation

Resolve the user's selections and per-candidate values before applying the identity or any PFM settings. Defaults apply to choices the user delegated. Once all requested resources are eligible, apply the interface settings and then set the platform identity. If applying the interface settings fails, stop and report the error before setting the identity.

#### Platform identity

For a new annotation, use the validated identifier with `::vitis_platform::set_identity {vendor:board:name:major.minor}`. It sets `PFM_NAME` on the BD file and the matching project identity, makes the design extensible, and sets all four design intents explicitly. Embedded intent is true, including for a design with an off-chip host. The default output is `sd_card`. To request another output type, pass `1` and the type after the identifier.

For an already-annotated design, pass `0` after the identifier to update only the identity. Pass a third argument only if the user also requested a different output type. Vivado 2026.2 supports `sd_card`, `xclbin`, `hw_export`, `qspi`, and `undefined`. Read back the resulting project properties and check all intended values before reporting completion.

#### Interface settings

For an unannotated design, if the user delegates interface selection, apply the defaults in one call:

```tcl
::vitis_platform::apply_defaults
```

It selects every candidate from step 4 (as filtered there) and declares the defaults below, including the Zynq UltraScale+ PS ports. Its `pfm_api` value says which copy of the commands ran: `bundled` when step 2 loaded `autopfm.tcl`, `builtin` when Vivado provided them; report that value, not a guess. Declare nothing else afterwards: no further `set_*` calls and no `PFM.*` properties set by hand. If it raises an error, report it; do not fall back to declaring ports yourself. The defaults it applies:

- Memory: every memory candidate from step 4, each NoC then trimmed with `::vitis_platform::trim_noc_ports`. Tags follow AMD's VCK190 and VEK385 platforms:
  - The AI Engine array: `AIE`, `auto false`, so kernels opt in to the AIE memory map.
  - Each NoC with its own controllers: `<type><n>` (`DDR`, `LPDDR` or `HBM`), numbered from the NoC the processor maps at its lowest address, then by name. That one is shared with the PS and gets `auto false`.
  - A NoC that reaches the controllers of two or more other NoCs: the bare type (`LPDDR`, or `MEMORY` for mixed types) and `auto preferred`. Without one, the first controller NoC not shared with the PS is preferred.
  - Anything else, such as a SmartConnect to an external memory port: `MEMORY0`, `MEMORY1`, ...
- Control: every control candidate from step 4. No `sptag` and `auto preferred`. XD101 keeps control-port `sptag` empty because it applies only to AXI slave interfaces.
- Zynq UltraScale+ PS: `::vitis_platform::declare_zynq_ps_ports <n>` (step 6), where `<n>` is the number of `MEMORYn` tags already used.
- Clock: unique IDs starting at `0` in clock wizard pin order. `is_default true` on the clock closest to 300 MHz (lower ID on a tie): AMD's platforms default to 312.5 MHz, and `v++` compiles HLS kernels at the default clock. `status fixed_non_ref` on MBUFGCE outputs (`<clk>_o<n>`), which cannot be a reference clock, and `fixed` on the rest.
- Interrupt: the candidates `::vitis_platform::interrupt_candidates` returns; unique IDs starting at `0`. An `axi_intc` `intr` input gets `range 32` (UG1701) and takes 32 IDs; other pins omit `range`.
- Stream: unique `sptag` values `STREAM0`, `STREAM1`, ....

If the user wants every resource but names tags or numbering, still use one `apply_defaults` call and pass their values as options; anything they leave out keeps its default above. For example, "tag every memory port DDR, number the clocks from 3 and the interrupts from 5":

```tcl
::vitis_platform::apply_defaults -memory_sptag DDR -clock_first_id 3 -interrupt_first_id 5
```

- `-memory_sptag <tag>`: one `sptag` for equivalent hardware resources, meaning the same memory through the same port type. For mixed resources, keep the separate default tags or ask the user for distinct tags.
- `-stream_sptag <tag>`: a prefix for unique stream tags. For example, pass `AXIS` for `AXIS0`, `AXIS1`, and so on.
- `-clock_first_id <n>`: the first clock's ID; the rest count up from it.
- `-default_clock <pin>`: the default clock's pin, such as `/clk_wizard_0/clk_out2`; it must be a clock candidate.
- `-interrupt_first_id <n>`: the first interrupt's ID; the rest count up from it.

If the selected interrupts need IDs past 127, do not silently truncate them: ask the user which to declare, because interrupt IDs are limited to 0 through 127. `apply_defaults` raises an error when the IDs would pass 127.

When the user picks individual candidates or gives values per candidate, pass each selected candidate's original list element from step 4 directly to its matching `set_*` function. Do not reconstruct or edit candidate dictionaries, and index the lists exactly as step 4 built them. An interrupt output that `::vitis_platform::interrupt_candidates` drops is not applicable: do not pass it to `set_interrupt` and do not set `PFM.IRQ` on its cell by hand. Replace each `<...>` with the user's value for that candidate:

```tcl
::vitis::pfm::set_memory [lindex $memory_candidates <i>] [dict create sptag <memory tag> auto preferred]
::vitis::pfm::set_control [lindex $control_candidates <i>] [dict create auto preferred]
::vitis::pfm::set_clock [lindex $clock_candidates <i>] [dict create id <clock id> is_default <true for the default clock>]
::vitis::pfm::set_interrupt [lindex $interrupt_candidates <i>] [dict create id <interrupt id> range <32 for an axi_intc intr, else omit>]
::vitis::pfm::set_stream [lindex $stream_candidates <i>] [dict create sptag <stream tag>]
```

Construct one call per selection. After each `set_memory` on a NoC, run `::vitis_platform::trim_noc_ports` on it. On a new annotation, after the clocks, run `::vitis_platform::set_clock_status`: `set_clock` writes no `status`, and the procedure adds `fixed` or `fixed_non_ref` as in the defaults above. It raises an error when no declared clock is `fixed`; then stop and report, as in "Errors and design changes". A port's tag is its `sptag`, the name `v++ --connectivity.sp` uses: when the user names a tag for memory or stream ports, put it in `sptag`, not in `memory`, which names the address segment. Equivalent memory ports may share one `sptag`. Stream interfaces use distinct tags. Validate all application arguments against the API reference before execution.

Then save the block design and read back every `PFM.*` property, so the report shows what the design holds rather than what was requested:

```tcl
save_bd_design
::vitis_platform::annotation
```

Report completion after readback confirms the requested changes. For a new annotation, verify the identity, the selected project intents, exactly one default clock, the fixed reference when needed for clock automation, and a control AXI port.

### 6. Manual path

Use this path when the user names an interface discovery did not find (such as the Zynq UltraScale+ PS ports), or when the commands cannot be loaded. Set the PFM property directly on the owning BD object with `set_property`, using the syntax in UG1701 "Adding Hardware Interfaces". Confirm it for the user's release with `vivado_doc_search` before running it. Each PFM property type must be set in one `set_property` call per owning object, because a second call replaces the first.

Before declaring a clock manually, verify its reset is clocked by that output or is the shared reset for its supported MBUFGCE clock group. If the reset is missing or incompatible, stop at step 4 with the design and platform properties unchanged.

On Zynq UltraScale+, XD101 exports the PS interfaces the design leaves unused: HPM masters as control and HP/HPC slaves as memory, as in the AMD `MPSoC_Ext_Platform` example. XD101 uses `M_AXI_HPM0_LPD` for platform control and keeps `M_AXI_HPM0_FPD` and `M_AXI_HPM1_FPD` for kernels, so declare `M_AXI_HPM0_LPD` only when neither FPD master is free. This includes interfaces that are disabled in the PS configuration and so have no pin in the block design: `v++` enables a declared PS interface when it links a kernel to it. Do not skip a port because the PS does not show it, and do not change the PS configuration. Skip only interfaces the design already connects. `::vitis_platform::declare_zynq_ps_ports` applies these rules and declares the ports in a single `set_property` call. Pass the number of `MEMORYn` tags already used (0 if none), and show the user the returned `PFM.AXI_PORT` value:

```tcl
::vitis_platform::declare_zynq_ps_ports 0
```

Then save and read back as at the end of step 5.

## Next steps

The annotated block design is the input to the hardware platform export, which this skill does not run. Tell the user:

- **Export the XSA:** See [XSA export handoff](references/xsa-export.md) for the destination check, flat export, and the completion checks for Segmented Configuration.
- **Software platform (`.xpfm`):** `vitis-embedded`, platform step, with the exported XSA.
- **Kernel linking with `v++`:** `vitis-system`, against the `.xpfm`.
