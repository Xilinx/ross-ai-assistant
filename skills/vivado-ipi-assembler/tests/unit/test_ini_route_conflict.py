# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""set_qos refuses a route that leaves an INI with several drivers and several loads."""

from pathlib import Path
import subprocess
import textwrap
import unittest

SKILLS = Path(__file__).resolve().parents[3]

# The VEK385 No PL CED (edf_base 3.0): Master_NoC/M00_INI is driven by S00, S04, S08, S09 and
# S10 (the display controller) and ends at NoC_C0_C1/S00_INI, which routes only to MC_0.
FIXTURE = r'''
set ::props [dict create]
set ::links {}
foreach noc {/Master_NoC /NoC_C0_C1 /cdma_noc} { dict set ::props $noc VLNV xilinx.com:ip:axi_noc2:1.1 }
proc pin {path mode {routes ""}} {
    dict set ::props $path MODE $mode
    if {$routes ne ""} { dict set ::props $path CONFIG.CONNECTIONS $routes }
}
proc link {a b} { dict set ::links $a $b; dict set ::links $b $a }
foreach s {S00_AXI S04_AXI S08_AXI S09_AXI S10_AXI} {
    pin /Master_NoC/$s Slave {M00_INI {read_bw {500} write_bw {500} initial_boot {true}}}
}
pin /Master_NoC/S01_AXI Slave {M01_INI {read_bw {500} write_bw {500} initial_boot {true}}}
pin /Master_NoC/M00_INI Master
pin /Master_NoC/M01_INI Master
pin /Master_NoC/M11_INI Master
pin /NoC_C0_C1/S00_INI Slave {MC_0 {read_bw {500} write_bw {500} initial_boot {true}}}
pin /NoC_C0_C1/S01_INI Slave {MC_0 {read_bw {500} write_bw {500} initial_boot {true}}}
pin /NoC_C0_C1/S05_INI Slave
pin /NoC_C0_C1/M00_AXI Master
link /Master_NoC/M00_INI /NoC_C0_C1/S00_INI
link /Master_NoC/M01_INI /NoC_C0_C1/S01_INI
link /Master_NoC/M11_INI /NoC_C0_C1/S05_INI
# A single-driver INI from a CDMA NoC that fans out to two loads.
pin /cdma_noc/S00_AXI Slave {M00_INI {read_bw {400} write_bw {400}}}
pin /cdma_noc/S01_AXI Slave
pin /cdma_noc/M00_INI Master
pin /NoC_C0_C1/S06_INI Slave {MC_1 {read_bw {400} write_bw {400}} M00_AXI {read_bw {50} write_bw {50}}}
link /cdma_noc/M00_INI /NoC_C0_C1/S06_INI

proc get_bd_intf_pins {args} {
    if {[set i [lsearch $args -of_objects]] >= 0} {
        set cell [lindex $args $i+1]
        return [lsort [lsearch -all -inline -glob [dict keys $::props] $cell/*]]
    }
    set path /[string trimleft [lindex $args end] /]
    if {[dict exists $::props $path]} { return $path }
    return {}
}
proc get_bd_cells {args} {
    if {[set i [lsearch $args -of_objects]] >= 0} { return [file dirname [lindex $args $i+1]] }
    return {}
}
proc get_property {args} {
    set name [lindex $args end-1]; set object [lindex $args end]
    if {[dict exists $::props $object $name]} { return [dict get $::props $object $name] }
    return {}
}
proc set_property {args} {
    if {[lindex $args 0] eq "-dict"} {
        foreach {k v} [lindex $args 1] { dict set ::props [lindex $args end] $k $v }
    } else {
        dict set ::props [lindex $args end] [lindex $args 0] [lindex $args 1]
    }
}
proc find_bd_objs {args} {
    set pin [lindex $args end]
    if {[dict exists $::links $pin]} { return [list $pin [dict get $::links $pin]] }
    return [list $pin]
}
proc ipiasm::qos_owner {pin} { return own }
'''


def run(call):
    script = textwrap.dedent(f"""
        source {{{SKILLS / 'vivado-ip-configurator/lib/ipcfg/ipcfg.tcl'}}}
        source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
    """) + FIXTURE + f"\nputs RESULT=[{call}]\nputs ROUTES=[get_property CONFIG.CONNECTIONS /NoC_C0_C1/S00_INI]\n"
    result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=60)
    out = result.stdout + result.stderr
    return out[out.index("RESULT="):] if "RESULT=" in out else out


class IniRouteConflictTests(unittest.TestCase):
    def test_pl_route_on_the_ced_ps_ini_is_refused(self):
        out = run("ipiasm::set_qos NoC_C0_C1/S00_INI M00_AXI 5 5")
        self.assertIn("RESULT=QOS_FAIL:NoC_C0_C1/S00_INI -> M00_AXI would give an INI several drivers and several loads", out)
        self.assertIn("Master_NoC/M00_INI -> NoC_C0_C1/S00_INI is driven by Master_NoC "
                      "{S00_AXI S04_AXI S08_AXI S09_AXI S10_AXI} and already ends at {MC_0}", out)
        self.assertIn("BD 41-3992", out)
        self.assertIn("The new routes need no initial_boot", out)
        self.assertNotIn("M00_AXI", out[out.index("ROUTES="):])

    def test_initial_boot_on_the_new_route_does_not_make_it_legal(self):
        # Live on 2026.2: BD 41-3992 stays with initial_boot on the added route.
        out = run("ipiasm::set_qos NoC_C0_C1/S00_INI M00_AXI 5 5 {} 16 true")
        self.assertIn("RESULT=QOS_FAIL:", out)

    def test_qos_on_an_existing_route_of_the_ced_ini_is_allowed(self):
        out = run("ipiasm::set_qos NoC_C0_C1/S00_INI MC_0 800 800")
        self.assertIn("RESULT=SUCCESS:qos NoC_C0_C1/S00_INI -> MC_0 rd=800MB/s", out)
        self.assertIn("initial_boot {true}", out[out.index("ROUTES="):])

    def test_a_new_driver_on_an_ini_with_one_load_is_allowed(self):
        self.assertIn("RESULT=SUCCESS:", run("ipiasm::set_qos Master_NoC/S01_AXI M00_INI 5 5"))

    def test_routes_over_a_new_ini_pair_are_allowed(self):
        out = run("list [ipiasm::set_qos Master_NoC/S00_AXI M11_INI 5 5] [ipiasm::set_qos NoC_C0_C1/S05_INI M00_AXI 5 5]")
        self.assertEqual(out.count("SUCCESS:qos"), 2, out)

    def test_a_second_driver_on_an_ini_with_several_loads_is_refused(self):
        out = run("ipiasm::set_qos cdma_noc/S01_AXI M00_INI 5 5")
        self.assertIn("RESULT=QOS_FAIL:cdma_noc/S01_AXI -> M00_INI", out)
        self.assertIn("cdma_noc/M00_INI -> NoC_C0_C1/S06_INI is driven by cdma_noc {S00_AXI} and ends at {MC_1 M00_AXI}", out)

    def test_a_single_driver_ini_may_gain_loads(self):
        self.assertIn("RESULT=SUCCESS:", run("ipiasm::set_qos NoC_C0_C1/S06_INI M01_AXI 5 5"))


if __name__ == "__main__":
    unittest.main()
