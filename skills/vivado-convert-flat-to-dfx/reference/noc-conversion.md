<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Versal NoC Conversion

Detail for [SKILL.md](../SKILL.md) Step 8. Run it when a selected RP contains a
NoC endpoint or a NoC path crosses the future static/RP boundary. Do not
change unrelated NoC paths. Source: UG909 (v2026.1) "INI Ownership Concept"
and the RTL Modular NoC flow. Use the INI in the IP Integrator BDC flow and
virtual NoC interfaces in RTL; UG909 says not to use INI across custom RTL.

## 1. Inventory

For every affected path, record the source NMU, destination NSU, which of them
is inside which RP, the connection attributes (bandwidth, burst, traffic
class) and the address window. In a BD, read the windows from the masters'
address spaces (see [bdc-flow.md](bdc-flow.md) section 4). Before changing
anything, record `validate_noc` output, including the
`NoC TrafficSpec | Checksum`, so that you can compare after the split.

## 2. Block Design: INI Strategy per Boundary INI

`CONFIG.INI_STRATEGY` accepts `auto`, `driver` and `load` (2026.1).
`load` is UG909 "Single Load: driver owns the path"; `driver` is "Single
Driver: load owns the path". Choose **per INI connection**, from the NMU's
location, and set the same value on both ends of that INI:

| NMU (driver side) | NSU (load side) | Owner | `INI_STRATEGY` on both ends |
|---|---|---|---|
| Static | In an RP | Static | `load` |
| In an RP | Static | Static (default for this skill) | `driver` |
| In RP A | In RP B, through a static NoC | Static | one INI per boundary crossing: `driver` on the RP A INI, `load` on the RP B INI |
| In an RP | Static, and the user asks for RP ownership | RP | `load` |

Static ownership is required for any path between two RPs; otherwise
`validate_bd_design` reports `BD 41-2478 NoC DFX Rule: NoC path between two
RPs must be static ... owned by /<rp>`. Setting `load` on every INI is correct
only when every NMU is static. Several RPs sharing a static NoC need the
per-INI choice above (verified: `driver` on the INI out of RP 1, `load` on
the INI into RP 2, then the conversion, `generate_target`,
`create_pr_configuration` and `validate_noc` all succeed).

Set the strategy **before** the BDC conversion. With `auto`,
`create_bd_design -cell` fails with `BD 41-2560`.

```tcl
set_property CONFIG.INI_STRATEGY <load|driver> [get_bd_intf_pins {<static_noc>/<Mxx_or_Sxx>_INI <hier>/<rp_noc>/<Sxx_or_Mxx>_INI}]
validate_bd_design
```

Run `validate_bd_design` right after setting the strategies, before the
conversion, so ownership errors (`BD 41-2477/2478/2479/2480/2577`) appear
while the design is still easy to change.

Each NoC endpoint in the RP gets its own INI (1:1). On the static side,
several NMUs may share one INI with `load`, or several NSUs one INI with
`driver` (N:1). Export each boundary endpoint once.

## 3. Block Design: Apertures and Validation

Set the flat design's address window on each BDC boundary interface
([bdc-flow.md](bdc-flow.md) section 4) and check that no apertures overlap.
Then:

```tcl
validate_bd_design; save_bd_design; generate_target all [get_files <top_bd>.bd]; validate_noc
```

Check that `BD 41-2477`, `41-2478`, `41-2479`, `41-2480` and `41-2577` are
absent.

**Ownership check without an open design.** `report_noc` needs an open
synthesized or implemented design. Within this skill none can be opened after
conversion: `synth_design -rtl` fails on the RM module (`Synth 8-439`), and
RM synthesis is out of scope. Use these instead and report them:

- `validate_bd_design` and `validate_noc` reporting none of the ownership
  DRCs above (these DRCs are the ownership rules);
- the `CONFIG.INI_STRATEGY` on both ends of every boundary INI, with the
  owner it implies (table in section 2);
- the `validate_noc` TrafficSpec checksum compared with the flat design.

State in `REPORT.md` that the `report_noc` ownership table is a follow-up
after RM synthesis.

## 4. RTL Modular NoC (XPM NMU/NSU and XDC)

When the NoC endpoints are `xpm_nmu_*`/`xpm_nsu_*` XPMs in RTL and the
connectivity is in an XDC (`get_noc_interfaces`, `create_noc_connection`,
`USED_IN synthesis_pre`), split each path that crosses the selected RP with a
**virtual NoC interface**, not an INI (UG909 RTL Modular NoC flow;
Vivado-Design-Tutorials `NoC_Design_Flows/RTL/DFX_Foundational`). This is
supported for an NSU in the RP fed by a static NMU, and for an NMU in the RP
targeting a static NSU.

1. **Static NoC XDC (new).** Create the virtual interface under the RP
   instance and connect the static endpoint to it. Keep the original
   connection's bandwidth/burst properties here, so that the static region
   owns the path:
   ```tcl
   set vif [create_noc_interface -mode vnsu -type AXIMM <rp_inst>/<vif_name>]   ;# vnmu when the NMU is in the RP
   set c [create_noc_connection -source <static_nmu> -target $vif]              ;# or -source $vif -target <static_nsu>
   set_property -dict [list READ_BANDWIDTH ... WRITE_BANDWIDTH ...] $c
   set_property APERTURES [list {<base>:<high>}] $vif
   ```
   `APERTURES` is **required on every virtual NoC interface**, including an
   NMU-side (`vnmu`) one, even if the flat path had no aperture
   (`DRC MODNOC-25 ... must specify one or more address apertures`).

   The aperture must be a free address range. Reuse the flat design's range
   for this exact path if it had one. Otherwise list the apertures of every
   existing NoC endpoint (`get_property APERTURES` on each
   `get_noc_interfaces` object, or `report_noc` when a design is open) and
   pick a range that overlaps none of them (`BD 41-2322 ... address
   overlaps`). Never copy another endpoint's range.
2. **RM NoC XDC (new).** Create the same `<vif_name>` with the **same
   `-mode`** (path relative to the RM): `vnsu` on both sides when the NSU is
   in the RP, `vnmu` on both sides when the NMU is in the RP. Connect it to the
   RM's own XPM endpoint and repeat the aperture. `-mode` describes which
   endpoint type is inside the RP, so it never differs between the two files;
   a name match with a different mode does not connect (`ModularNoC 90-3`).
   This rule is complete: do not spend `vivado_doc_search` retries on it.

   With an NSU in the RP (`vnsu`), also set the same `APERTURES` on the real
   NSU object: `set_property APERTURES [list {<base>:<high>}] [get_noc_interfaces <xpm_nsu_instance>/M_AXI_nsu]`.
   Otherwise Vivado may auto-assign an address to the real NSU that overlaps
   another endpoint (`BD 41-2322`), even though the virtual interface's range
   is correct. An NMU has no address space, so this is not needed for `vnmu`.
   Attach the file with `add_files ... -of_objects [get_reconfig_modules <rm>]`.
3. **`USED_IN`.** Set `synthesis_pre` on both new NoC XDCs:
   `set_property USED_IN {synthesis implementation synthesis_pre} [get_files <xdc>]`
   (for an RM file, get it with `get_files -of_objects [get_reconfig_modules <rm>]`).
   The default omits `synthesis_pre`, and the NoC compiler then does not see
   the split. Disable the original flat NoC XDC in the output project
   (`IS_ENABLED false`), and make sure the static XDC does not reference XPM
   instances inside the RP.
4. **Validate.** `generate_target` on the top BD, then `validate_noc -force`.
   `validate_noc` returns success even when the split is wrong, so read its
   messages: `CRITICAL WARNING [ModularNoC 90-3]` (virtual interface missing on
   one side) or `[DRC MODNOC-2]` (unresolved DFX region) means the conversion
   failed. `WARNING [Project 1-5087] Failed to merge RM module` also appears
   for correct project-mode designs, including the AMD tutorial, and is not a
   failure on its own. Compare the TrafficSpec checksum with the flat design;
   a change means connection attributes were lost or changed.

## 5. When to Stop

NoC interface and strategy options depend on the release. Inspect
`list_property` on the actual INI pins and NoC interfaces instead of guessing
property names. If single ownership, matching interfaces, preserved
apertures or clean validation cannot be shown, stop the NoC conversion and
record the specific open item in `REPORT.md`.
