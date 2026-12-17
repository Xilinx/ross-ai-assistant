# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Coherent PS NoC ports are interleaved: used at all, they must all reach one NoC and its memory."""

from pathlib import Path
import subprocess
import textwrap
import unittest

SKILLS = Path(__file__).resolve().parents[3]

# Three coherent ports, one non-coherent (ps_rpu) port that must be ignored.
FIXTURE = r'''
set ::props {
    /ps         {VLNV xilinx.com:ip:ps_wizard:1.0}
    /ps/CCI0    {NAME CCI0 CONFIG.MY_CATEGORY ps_cci}
    /ps/CCI1    {NAME CCI1 CONFIG.MY_CATEGORY ps_cci}
    /ps/CCI2    {NAME CCI2 CONFIG.MY_CATEGORY ps_cci}
    /ps/RPU0    {NAME RPU0 CONFIG.MY_CATEGORY ps_rpu}
    /noc        {VLNV xilinx.com:ip:axi_noc2:1.1}
    /noc/S00    {CONFIG.CONNECTIONS {MC_0 {read_bw {500}} M00_AXI {read_bw {5}}}}
    /noc/S01    {CONFIG.CONNECTIONS {MC_0 {read_bw {500}} M00_AXI {read_bw {5}}}}
    /noc/S02    {CONFIG.CONNECTIONS {M00_AXI {read_bw {5}} MC_0 {read_bw {500}}}}
    /other      {VLNV xilinx.com:ip:axi_noc2:1.1}
    /other/S00  {CONFIG.CONNECTIONS {MC_0 {read_bw {500}} M00_AXI {read_bw {5}}}}
}
set ::links {/ps/CCI0 /noc/S00 /ps/CCI1 /noc/S01 /ps/CCI2 /noc/S02}
set ::cells {/ps}
set ::ps_pins {/ps/CCI0 /ps/CCI1 /ps/CCI2 /ps/RPU0}
proc get_bd_cells {args} {
    if {[set i [lsearch $args -of_objects]] >= 0} { return [file dirname [lindex $args $i+1]] }
    return $::cells
}
proc get_bd_intf_pins {args} {
    if {[string match /* [lindex $args end]]} { return [lindex $args end] }
    return $::ps_pins
}
proc get_property {args} {
    set name [lindex $args end-1]; set object [lindex $args end]
    if {[dict exists $::props $object $name]} { return [dict get $::props $object $name] }
    return {}
}
proc find_bd_objs {args} {
    set pin [lindex $args end]
    if {[dict exists $::links $pin]} { return [list $pin [dict get $::links $pin]] }
    return [list $pin]
}
'''

# AMD's VEK385 "Versal Embedded Common Platform - No PL" CED (xilinx.com:design:edf_base:3.0):
# FPD_AXI_NOC0..7 on Master_NoC S00..S07_AXI. Port n routes to M0<n%4>_INI, which all end at
# controller port MC_0 of NoC_C0_C1, plus M04_INI (NoC_C2_C3) and M05_INI (NoC_C4) and
# M06_INI, the AI Engine's configuration NoC.
CED = r'''
set ::ps_pins {}
set ::links {}
set ::props [dict create /ps {VLNV xilinx.com:ip:ps_wizard:1.0}]
foreach noc {/Master_NoC /NoC_C0_C1 /NoC_C2_C3 /NoC_C4 /AIE_ConfigNoc} {
    dict set ::props $noc {VLNV xilinx.com:ip:axi_noc2:1.1}
}
dict set ::props /ai_engine_0 {VLNV xilinx.com:ip:ai_engine:2.0}
for {set n 0} {$n < 8} {incr n} {
    lappend ::ps_pins /ps/FPD_AXI_NOC$n
    dict set ::props /ps/FPD_AXI_NOC$n [list NAME FPD_AXI_NOC$n CONFIG.MY_CATEGORY ps_cci]
    dict set ::links /ps/FPD_AXI_NOC$n /Master_NoC/S0${n}_AXI
    dict set ::props /Master_NoC/S0${n}_AXI [list CONFIG.CONNECTIONS [list \
        M0[expr {$n % 4}]_INI {read_bw {500}} M04_INI {read_bw {500}} M05_INI {read_bw {500}} \
        M06_INI {read_bw {500}}]]
}
lappend ::ps_pins /ps/LPD_AXI_NOC0
dict set ::props /ps/LPD_AXI_NOC0 {NAME LPD_AXI_NOC0 CONFIG.MY_CATEGORY ps_nci}
for {set i 0} {$i < 4} {incr i} {
    dict set ::links /Master_NoC/M0${i}_INI /NoC_C0_C1/S0${i}_INI
    dict set ::props /NoC_C0_C1/S0${i}_INI {CONFIG.CONNECTIONS {MC_0 {read_bw {500}}}}
}
dict set ::links /Master_NoC/M04_INI /NoC_C2_C3/S00_INI
dict set ::props /NoC_C2_C3/S00_INI {CONFIG.CONNECTIONS {MC_0 {read_bw {500}}}}
dict set ::props /NoC_C2_C3/S01_INI {CONFIG.CONNECTIONS {MC_1 {read_bw {500}}}}
dict set ::links /Master_NoC/M05_INI /NoC_C4/S00_INI
dict set ::props /NoC_C4/S00_INI {CONFIG.CONNECTIONS {MC_0 {read_bw {500}}}}
dict set ::links /Master_NoC/M06_INI /AIE_ConfigNoc/S00_INI
dict set ::props /AIE_ConfigNoc/S00_INI {CONFIG.CONNECTIONS {M00_AXI {read_bw {500}}}}
'''

CED_MEMORY = "memory={/NoC_C0_C1:MC /NoC_C2_C3:MC /NoC_C4:MC}"


def run(change=""):
    script = textwrap.dedent(f"""
        source {{{SKILLS / 'vivado-ip-configurator/lib/ipcfg/ipcfg.tcl'}}}
        source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
    """) + FIXTURE + change + "\nputs RESULT=[ipiasm::check_ps_noc_masters]\n"
    result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=60)
    out = result.stdout + result.stderr
    return out[out.index("RESULT="):] if "RESULT=" in out else out


def set_routes(pin, routes):
    return f"dict set ::props {pin} [list CONFIG.CONNECTIONS [list {routes}]]\n"


class PsNocMasterTests(unittest.TestCase):
    def test_full_set_on_one_noc_with_the_same_routes_passes(self):
        self.assertIn("RESULT=PS_NOC:OK coherent_ports=3 memory={/noc:MC}", run())

    def test_partly_connected_set_fails_naming_the_unconnected_ports(self):
        out = run("dict unset ::links /ps/CCI1; dict unset ::links /ps/CCI2")
        self.assertIn("PS_NOC_FAIL", out)
        self.assertIn("coherent NoC ports {CCI1 CCI2} unconnected while {CCI0} are used", out)

    def test_set_split_across_noc_instances_fails(self):
        out = run("dict set ::links /ps/CCI2 /other/S00")
        self.assertIn("reach different NoC instances {/noc /other}", out)

    def test_a_port_without_the_memory_route_fails(self):
        # Memory is striped across every coherent port (AM011), so each one must reach it.
        out = run("dict set ::props /noc/S02 CONFIG.CONNECTIONS {M00_AXI {read_bw {5}}}")
        self.assertIn("reach different memory", out)
        self.assertIn("CCI2->{}", out)

    def test_an_unconnected_ini_does_not_count_as_the_memory(self):
        out = run("dict set ::props /noc/S01 CONFIG.CONNECTIONS {M00_INI {read_bw {500}} M00_AXI {read_bw {5}}}")
        self.assertIn("reach different memory", out)
        self.assertIn("CCI1->{/noc/M00_INI:unconnected}", out)

    def test_an_ini_to_another_noc_without_routes_is_kept_by_name(self):
        out = run("dict set ::props /mem {VLNV xilinx.com:ip:axi_noc2:1.1}; "
                  "dict set ::links /noc/M00_INI /mem/S00_INI; "
                  "dict set ::props /noc/S01 CONFIG.CONNECTIONS {M00_INI {read_bw {500}}}")
        self.assertIn("CCI1->{/mem:no-routes}", out)

    def test_an_ini_to_the_same_memory_counts_as_that_memory(self):
        # A route through an INI into another NoC's controller reaches that controller.
        change = ("dict set ::props /mem {VLNV xilinx.com:ip:axi_noc2:1.1}; "
                  "dict set ::props /mem/S00_INI {CONFIG.CONNECTIONS {MC_0 {read_bw {500}}}}; ")
        for n in range(3):
            change += (f"dict set ::links /noc/M0{n}_INI /mem/S0{n}_INI; "
                       f"dict set ::props /mem/S0{n}_INI {{CONFIG.CONNECTIONS {{MC_0 {{read_bw {{500}}}}}}}}; "
                       f"dict set ::props /noc/S0{n} {{CONFIG.CONNECTIONS {{M0{n}_INI {{read_bw {{500}}}}}}}}; ")
        out = run(change)
        self.assertIn("RESULT=PS_NOC:OK coherent_ports=3 memory={/mem:MC}", out)

    def test_ports_on_different_ports_of_one_memory_controller_pass(self):
        # PG352's lowest-latency layout: each CCI port on its own DDRMC port (BD 41-3265
        # allows one MC port per NoC interface), all reaching the same targets.
        out = run("dict set ::props /noc/S01 CONFIG.CONNECTIONS {MC_2 {read_bw {500}} M00_AXI {read_bw {5}}}; "
                  "dict set ::props /noc/S02 CONFIG.CONNECTIONS {M00_AXI {read_bw {5}} MC_3 {read_bw {500}}}")
        self.assertIn("RESULT=PS_NOC:OK coherent_ports=3", out)

    def test_pl_target_on_only_some_ports_passes_with_an_advisory(self):
        # The PL-via-NoC window is not striped and leaves on one port (AM011), and an NMU
        # reaches at most 16 NSUs, so PL targets are split across the coherent ports.
        out = run("dict set ::props /noc/S01 CONFIG.CONNECTIONS {MC_1 {read_bw {500}}}")
        self.assertIn("RESULT=PS_NOC:OK coherent_ports=3", out)
        self.assertIn("ADVISORY /ps non-memory destinations differ by port", out)
        self.assertIn("CCI1->{}", out)

    def test_unused_set_and_non_coherent_ports_are_left_alone(self):
        self.assertIn("RESULT=PS_NOC:OK coherent_ports=3", run("set ::links {}"))

    def test_no_processing_system_is_not_applicable(self):
        self.assertIn("RESULT=PS_NOC:NA no processing system cell", run("set ::cells {}"))

    def test_stock_vek385_ced_striped_over_four_inis_to_one_controller_port_passes(self):
        out = run(CED)
        self.assertIn(f"RESULT=PS_NOC:OK coherent_ports=8 {CED_MEMORY}", out)
        self.assertNotIn("ADVISORY", out)

    def test_ced_with_one_ini_ending_at_a_different_memory_fails(self):
        # Ports 3 and 7 use M03_INI; moving it to NoC_C2_C3's other controller port leaves
        # them without NoC_C0_C1.
        out = run(CED + "dict set ::links /Master_NoC/M03_INI /NoC_C2_C3/S01_INI\n")
        self.assertIn("PS_NOC_FAIL", out)
        self.assertIn("reach different memory", out)
        self.assertIn("FPD_AXI_NOC3->{/NoC_C2_C3:MC /NoC_C4:MC}", out)
        self.assertIn(f"FPD_AXI_NOC0->{{{CED_MEMORY[len('memory={'):]}", out)

    def test_ced_with_a_port_missing_one_memory_fails(self):
        out = run(CED + set_routes("/Master_NoC/S07_AXI", "M03_INI {read_bw {500}} M04_INI {read_bw {500}}"))
        self.assertIn("PS_NOC_FAIL", out)
        self.assertIn("FPD_AXI_NOC7->{/NoC_C0_C1:MC /NoC_C2_C3:MC}", out)

    def test_ced_with_an_unwired_port_fails(self):
        out = run(CED + "dict unset ::links /ps/FPD_AXI_NOC5\n")
        self.assertIn("coherent NoC ports {FPD_AXI_NOC5} unconnected", out)

    def test_ced_with_an_ini_loop_terminates(self):
        out = run(CED + "dict set ::links /AIE_ConfigNoc/M00_INI /Master_NoC/S08_INI\n"
                  "dict set ::props /AIE_ConfigNoc/S00_INI {CONFIG.CONNECTIONS {M00_INI {read_bw {5}}}}\n"
                  "dict set ::props /Master_NoC/S08_INI {CONFIG.CONNECTIONS {M06_INI {read_bw {5}}}}\n")
        self.assertIn(f"RESULT=PS_NOC:OK coherent_ports=8 {CED_MEMORY}", out)


if __name__ == "__main__":
    unittest.main()
