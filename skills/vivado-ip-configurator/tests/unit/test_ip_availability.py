# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""ipcfg::ip_availability: which verdict a WRONG_PART candidate beside an AVAILABLE one gets.

Runs lib/ipcfg/ipcfg.tcl in tclsh with a stubbed IP catalog. The NoC rows match Vivado 2026.1
on xcvc1902-vsva2197-2MP-e-S: axi_noc ("AXI NoC") is supported there, axi_noc2 ("AXI NoC2")
supports only Versal Gen2 parts, and no part supports both.
"""
from pathlib import Path
import subprocess
import textwrap
import unittest

SKILL = Path(__file__).resolve().parents[2]
PART = 'xcvc1902-vsva2197-2MP-e-S'

STUBS = r'''
set ::part {PART}
set ::catalog {
    xilinx.com:ip:axi_noc:1.1 {AXI NoC} {xcvc1902-vsva2197-2MP-e-S xcvm1802-vsva2197-2MP-e-S}
    xilinx.com:ip:axi_noc2:1.1 {AXI NoC2} {xc2ve3558-sbva1440-2MP-e-S xc2vm3858-ssva2112-2MP-e-S}
    xilinx.com:ip:clk_wizard:1.0 {Clocking Wizard} {xcvu9p-flga2104-2L-e}
    xilinx.com:ip:clkx5_wiz:1.0 {Clocking Wizard} {xcvc1902-vsva2197-2MP-e-S}
    xilinx.com:ip:cmac_usplus:3.1 {UltraScale+ 100G Ethernet Subsystem} {xcvu9p-flga2104-2L-e}
    xilinx.com:ip:flexo_100g_rs_fec:1.0 {100G RS-FEC} {xcvc1902-vsva2197-2MP-e-S}
    vendor.com:ip:mac:1.0 {Ethernet MAC} {xcvu9p-flga2104-2L-e}
    vendor.com:ip:mac2:1.0 {PCS Block} {xcvc1902-vsva2197-2MP-e-S}
}
proc current_project {} {return p}
proc get_ipdefs {args} {
    set patterns [lsearch -all -inline -not -glob $args -*]
    set out {}
    foreach {vlnv display parts} $::catalog {
        if {![llength $patterns] || [string match [lindex $patterns 0] $vlnv]} { lappend out $vlnv }
    }
    return $out
}
proc get_property {args} {
    set args [lsearch -all -inline -not -exact $args -quiet]
    lassign $args prop obj
    if {$prop eq "PART"} { return $::part }
    foreach {vlnv display parts} $::catalog {
        if {$vlnv eq $obj} { return [expr {$prop eq "DISPLAY_NAME" ? $display : $parts}] }
    }
    return ""
}
'''.replace('{PART}', PART)


def availability(candidates):
    """Return the IPAVAIL line for <candidates> on the stubbed project part."""
    script = (f'source {{{SKILL / "lib/ipcfg/ipcfg.tcl"}}}\n' + STUBS
              + textwrap.dedent(f'puts [ipcfg::ip_availability {{{candidates}}}]\n'))
    result = subprocess.run(['tclsh'], input=script, capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith('IPAVAIL')]
    if result.returncode or len(lines) != 1:
        raise AssertionError(result.stdout + result.stderr)
    return lines[0]


class IpAvailabilityVariantTests(unittest.TestCase):
    def test_axi_noc2_on_a_versal_gen1_part_is_the_local_noc_edition_not_a_part_swap(self):
        out = availability('axi_noc axi_noc2')
        self.assertIn(f'IPAVAIL: part={PART} ', out)
        self.assertIn('axi_noc=AVAILABLE:xilinx.com:ip:axi_noc:1.1', out)
        self.assertIn('axi_noc2=WRONG_PART:xilinx.com:ip:axi_noc2:1.1', out)
        self.assertIn('VARIANT_OF:{axi_noc2~axi_noc}', out)
        self.assertNotIn('SELECT_RULE', out)
        self.assertNotIn('SWAP THE PART', out)

    def test_a_glob_shortlist_reaches_the_same_verdict(self):
        out = availability('*axi_noc*')
        self.assertIn('VARIANT_OF:{axi_noc2~axi_noc}', out)
        self.assertNotIn('SELECT_RULE', out)

    def test_the_same_display_name_is_still_a_variant(self):
        out = availability('clk_wizard clkx5_wiz')
        self.assertIn('VARIANT_OF:{clk_wizard~clkx5_wiz}', out)
        self.assertNotIn('SELECT_RULE', out)

    def test_a_different_ip_beside_a_wrong_part_one_still_gets_the_selection_rule(self):
        out = availability('cmac_usplus flexo_100g_rs_fec')
        self.assertIn('SELECT_RULE:{cmac_usplus} need a part swap while {flexo_100g_rs_fec}', out)
        self.assertNotIn('VARIANT_OF', out)

    def test_names_that_differ_by_a_digit_are_not_variants_when_their_display_names_differ(self):
        out = availability('mac mac2')
        self.assertIn('SELECT_RULE:{mac} need a part swap while {mac2}', out)
        self.assertNotIn('VARIANT_OF', out)


if __name__ == '__main__':
    unittest.main()
