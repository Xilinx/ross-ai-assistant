<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Input Detection, Stop Rules and RP Selection

Detail for [SKILL.md](../SKILL.md) Steps 1 and 2. Commands verified on Vivado
2026.1 unless noted otherwise.

## 1. Read the Facts Before Opening Anything

`open_project` can upgrade and rewrite an `.xpr` (`Project 1-230`) before any
check has run. Read what the files already state with `grep`/`read_file`
first, and only then copy and open:

| Input | Part | Already DFX? | Top |
|---|---|---|---|
| `.xpr` | `<Option Name="Part" Val="..."/>` | `<Option Name="PRFlow" Val="TRUE"/>` or a `<PRFlow>` block | `TopModule` option of `sources_1`, if set |
| `.dcp` | Open the **copy** with `open_checkpoint`, then `get_property PART [current_design]` | `get_cells -hier -filter {HD.RECONFIGURABLE==1}` | `get_property TOP [current_design]` |
| RTL folder | Not stored in RTL. Ask the user. | — | Ask, or infer one module that is never instantiated |

Use only the user's design files and the user's statements. Test-harness
metadata (`testinfo.yml`, `run.command`, wrapper scripts) is not part of the
design: if it is the only source of a fact, show it to the user and ask them
to confirm it. **Never invent a part** just to be able to run
`synth_design -rtl`. If the part is missing or sources disagree (for example
two different parts), list every value and its source and ask the user which
one applies. Do not continue until they answer.

## 2. Map the Part to a Device Family

Classify from `get_property ARCHITECTURE [get_parts <part>]`, which does not
need an open design. `FAMILY [current_design]` can be empty after
`synth_design -rtl` or `open_checkpoint`.

| `ARCHITECTURE` value (examples) | Family | This skill |
|---|---|---|
| `kintex7`, `virtex7`, `artix7`, `zynq` | 7 series | Refuse |
| `kintexu`, `virtexu` | UltraScale | Refuse |
| `kintexuplus`, `virtexuplus`, `zynquplus`, `spartanuplus` | UltraScale+ | Supported |
| `versal` (any `FAMILY`, e.g. `versalaicore`, `versalpremium`, `versalaiedge`, `versalaiedge2`) | Versal | Supported |

Artix UltraScale+ parts report `ARCHITECTURE kintexuplus` with `FAMILY
artixuplus`; both are UltraScale+. UG909 (v2026.1) supports DFX on every
production UltraScale+ family **including Spartan UltraScale+** and on
production Versal Prime, AI Core, Premium, AI Edge and HBM devices.
Engineering-sample (ES) parts can be place-and-routed, but bitstream
generation is disabled by default; Versal ES1 DFX is license-gated. Vivado
has no Tcl query that reports DFX support for a part, so for an ES part, or
a part whose architecture is not in this table, report the part and point
the user to UG909 Appendix A (Supported Devices) for their release instead of
guessing.

## 3. Order of the Stop Rules

Apply the rules in this order and stop at the first one that fires. Make no
change before rule 4 passes.

1. **Unsupported family.** Read the part as in section 1, without opening
   anything if possible. If it is 7 series or UltraScale, refuse at once,
   even if the design could not be opened or is already DFX:
   > `<part>` is a `<family>` device. This skill converts designs for
   > UltraScale+ and Versal devices only, so no changes were made.
2. **Missing or conflicting facts.** The part or top is unknown, or sources
   disagree: ask the user (section 1).
3. **Design cannot be loaded.** Report the exact error and the missing files
   or environment variables. Make no DFX change.
4. **Already DFX** (section 5): stop and ask. Do not convert again.

Then continue with Step 2 (candidates) and Step 3 (validation).

## 4. Get a Live Hierarchy (Project Mode)

Candidates and validation need a live netlist. Use the first option that
works, always on the output copy:

1. **Existing synthesized result, read-only.** If `synth_1` is complete and
   not out of date, `open_run synth_1` (or `open_checkpoint` on its DCP).
   This is fastest for large designs. Synthesis may have flattened or
   uniquified hierarchy, so check that the candidate cells still exist.
2. **RTL elaboration.** `synth_design -rtl -name rtl_1` (or
   `open_rtl_design`). With out-of-context IP (the default for BD and IP
   cores) it fails with `Synth 8-439 module '<ip>' not found` until the IP has
   output products **and** synthesized stubs:
   ```tcl
   generate_target all [get_files <top_bd>.bd]; create_ip_run [get_files <top_bd>.bd]
   # repeat for each standalone .xci in sources_1 that is not part of a BD
   generate_target all [get_files <ip>.xci]; create_ip_run [get_files <ip>.xci]
   set ip_runs [get_runs -filter {NAME =~ "*_synth_1" && NAME != "synth_1"}]
   launch_runs $ip_runs -jobs 8; wait_on_runs $ip_runs
   synth_design -rtl -name rtl_1
   ```
   Launch the runs of **all** IP in the design, not only the IP inside the
   selected cells: elaboration needs every stub. These per-IP runs are the
   only runs this skill may launch; tell the user before launching them,
   because they can take a long time and some agent permission layers ask
   for approval. Never launch `synth_1`, an RM run or an implementation run.
3. **Locked or non-upgradable IP.** If IP is locked
   (`get_property IS_LOCKED`) and its output products cannot be generated,
   use option 1. If no synthesized result exists either, stop and report
   which IP must be upgraded first.

On large designs, each elaboration can take 10–20 minutes and 20 GB of
memory. Elaborate once and reuse the open design for Steps 2, 3 and 7.

After conversion (`PR_FLOW` set and RTL sources moved into RM filesets),
`synth_design -rtl` on the static project fails (`Runs 36-341`, then
`Synth 8-439` for the RM module), because the RM is no longer elaborated with
the static design. Do every check that needs the full netlist **before**
conversion, and keep that design open (or saved as a checkpoint) for the
constraint checks of Step 7.

## 5. Detect an Already-DFX Design

`get_partition_defs`, `get_reconfig_modules` and `get_pr_configurations` fail
on a project without `PR_FLOW` (`Common 17-69 Enable PR_FLOW property`). In
Non-Project mode `get_property PR_FLOW [current_project]` returns 0 for the
in-memory project, but the partition commands still fail. Use these checks
instead:

| Check | Project mode | Non-Project / DCP |
|---|---|---|
| Project converted | `PR_FLOW` in the `.xpr` (section 1), or `get_property PR_FLOW [current_project]` | — |
| RTL RPs | `get_partition_defs` (only when `PR_FLOW` is 1) | `get_cells -hier -filter {HD.RECONFIGURABLE==1}` |
| BD containers | Cells with a non-empty `CONFIG.ACTIVE_SYNTH_BD`, and their `CONFIG.ENABLE_DFX` | — |
| Leftover floorplan | `get_pblocks` with `EXCLUDE_PLACEMENT`/`CONTAIN_ROUTING` set, or pblocks named after RPs | same |

If any of these finds DFX structure (including `PR_FLOW 1` on a 7-series
project, or pblocks shaped like RP pblocks without `HD.RECONFIGURABLE`), the
input is not a flat design. Stop and report what was found. Extending an
existing DFX design is out of scope; continue only if the user explicitly
asks to add partitions, and then treat existing RPs and their pblocks as
fixed.

## 6. Build the Candidate List (Step 2)

Before showing candidates, run the quick Step 3 checks on each one
([rp-validation.md](rp-validation.md)) and mark it, so the user is not offered
something that is rejected later:

| Mark | Meaning |
|---|---|
| `OK` | No finding |
| `REVIEW: <reason>` | Legal, but needs a decision (clocking/I/O/GT primitives, debug cores, other instances of the same module, existing pblocks) |
| `BLOCK: <reason>` | Cannot be an RP as it is (configuration primitive, BD inside an RTL partition, hardened AIE/CIPS-to-NoC connection on the boundary, no conversion route) |

For large designs, list a manageable set: hierarchical cells down to a
sensible depth, grouped by module, with instance counts. Do not list
primitives, and do not list both a parent and its child without saying that
they cannot both be selected (nested RPs).

Then ask one question that covers both the instances and the RP count:

> Which of these instance path(s) should become reconfigurable partitions?
> Name one instance for a single-RP design, or several for a multi-RP design.

Before Step 3, repeat the answer back as "N RP(s): <paths>". If the user
already named exact instance paths and asked you not to ask further questions,
take that as the selection and the RP count, and record it in `REPORT.md`.

If Step 3 then blocks a selected instance, explain the reason and the
remedies from [rp-validation.md](rp-validation.md), and go back to this
question. Do not stop the workflow without offering a new selection.
