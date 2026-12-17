<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Platform Pitfalls

Failures seen when a platform annotated by this skill reaches `v++ --link`. Check these
before annotating; the ones that need a design change are for the user to make.

## Zynq UltraScale+ PS control masters

`v++` connects kernel AXI-Lite control slaves to a platform master declared with
`memport "M_AXI_GP"`. Leave its `sptag` empty. Use
`::vitis_platform::declare_zynq_ps_ports` for the PS HPM masters, as described
in step 6 of [SKILL.md](../SKILL.md). A platform can also expose control
through an interconnect where the design requires it.

## External ports without an I/O standard

**Problem:** A platform whose constraints set `PACKAGE_PIN` but no `IOSTANDARD` for an
external port annotates and reaches `v++ --link` without an error at annotation time.
The link then runs for hours and fails at bitgen, after place and route. Reported on
2026.2 with a design of about 3 hours:

```text
ERROR: [VPL NSTD-2] UNDEFINED I/O Standard issue: 2 out of 32 logical ports use I/O standard (IOSTANDARD) value 'UNDEFINED' ... Problem ports: RX_REFCLK_N_OUT, and RX_REFCLK_P_OUT.
ERROR: [VPL 12-1345] Error(s) found during DRC. Bitgen not run.
```

**Root cause:** The I/O standard is a constraint in the XDC that the XSA carries, not a
block-design property. The PFM commands in this skill do not read it, so nothing
before `v++ --link` reports the missing line.

**Resolution:** Before export, check that the XDC sets both `PACKAGE_PIN` and `IOSTANDARD`
for every external port, including each pair of a differential port. Add any missing
`IOSTANDARD` line to the XDC. The XDC is part of the user's design, so the user makes this
change; the skill does not edit it. A `v++ --link` that already failed at bitgen with this
message needs the XSA re-exported and the link run again.

## Versal: Custom Platform PS-NoC Clock Routing Failure

**Problem:** Manually creating `axi_noc` IP instances in Vivado and connecting them to
CIPS PS CCI / PS RPU / PS PMC interfaces causes `v++ --link` to fail during VPL
implementation with:

```text
ERROR: [VPL 35-19] Pin mapping failure, cannot reach driver pin:
  .../PSPSNOCCCIAXI0CLK at site PS9_X0Y0
```

**Root cause:** The `noc_nmu` sub-IP generated inside a manually created `axi_noc` is
always a PL-type NMU with fabric clocking. Even when `CONFIG.CATEGORY` is set to
`ps_cci` at the BD level, the generated NMU still expects PL clock routing. However,
PS CCI dedicated NMU sites (e.g., `NOC_NMU128_X0Y6`) require direct clock routing
from the PS9 hard block — these dedicated clock paths are only established by Vivado's
board automation during initial platform creation or by vendor-provided base platforms.

**Resolution:** Build the CIPS-to-NoC connections with board automation (or the Vivado
Platform Creation Wizard), not manual Tcl NoC construction, before tagging the design
with this skill. If the design cannot be rebuilt that way, use a release-matched AMD VCK190 base
platform from `$XILINX_VITIS/base_platforms` for the `v++ --link` flow instead of the
custom platform.
