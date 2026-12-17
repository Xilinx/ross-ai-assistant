# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""check_memory_subsystem: want_mc is the design's total; PG313's NUM_MC rule binds each NoC."""

from pathlib import Path
import subprocess
import textwrap
import unittest

SKILLS = Path(__file__).resolve().parents[3]

FIXTURE = r'''
set ::nocs {}
proc noc {cell mc {mcp 2}} {
    lappend ::nocs $cell
    set ::props($cell) [list VLNV xilinx.com:ip:axi_noc2:1.1 CONFIG.NUM_MC $mc CONFIG.NUM_MCP $mcp]
}
proc get_bd_cells {args} { return $::nocs }
proc get_property {args} {
    set name [lindex $args end-1]; set object [lindex $args end]
    if {[info exists ::props($object)] && [dict exists $::props($object) $name]} { return [dict get $::props($object) $name] }
    return {}
}
proc list_property {args} { return {} }
proc ipiasm::_noc_ddr_segs {} { return {/NoC_C0_C1/DDR_MC_PORTS/DDR_CH0_LEGACY} }
proc ipiasm::_dram_masters {} { return {/ps_wizard_0/ps11_0_a78_0} }
'''

# AMD's VEK385 "Versal Embedded Common Platform - No PL" CED (edf_base 3.0).
CED = "noc /NoC_C0_C1 2; noc /NoC_C2_C3 2; noc /NoC_C4 1\n"


def run(design, want):
    script = textwrap.dedent(f"""
        source {{{SKILLS / 'vivado-ip-configurator/lib/ipcfg/ipcfg.tcl'}}}
        source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
    """) + FIXTURE + design + f"\nputs RESULT=[ipiasm::check_memory_subsystem {{{want}}}]\n"
    result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=60)
    out = result.stdout + result.stderr
    return out[out.index("RESULT="):] if "RESULT=" in out else out


class MemorySubsystemTests(unittest.TestCase):
    def test_ced_with_five_controllers_over_three_nocs_passes(self):
        out = run(CED, 5)
        self.assertIn("RESULT=MEM:OK num_mc=5 (interleaved)", out)
        self.assertIn("NoC_C0_C1:NUM_MC=2,NUM_MCP=2; NoC_C2_C3:NUM_MC=2,NUM_MCP=2; NoC_C4:NUM_MC=1", out)

    def test_ced_total_that_does_not_match_fails_on_the_count(self):
        self.assertIn("RESULT=MEM_FAIL:num_mc=5 want=4", run(CED, 4))
        self.assertIn("RESULT=MEM_FAIL:num_mc=5 want=0", run(CED, 0))

    def test_one_noc_with_four_controllers_passes(self):
        self.assertIn("RESULT=MEM:OK num_mc=4 (interleaved)", run("noc /noc 4", 4))

    def test_total_one_noc_cannot_carry_fails_before_counting(self):
        for want in (3, 5):
            out = run("noc /noc 2", want)
            self.assertIn(f"RESULT=MEM_FAIL:want_mc={want} is not a legal NUM_MC for one NoC", out)
            self.assertIn("the design has 1 NoC(s) with controllers {noc:NUM_MC=2,NUM_MCP=2}", out)

    def test_total_without_any_memory_noc_still_needs_a_legal_count(self):
        self.assertIn("RESULT=MEM_FAIL:want_mc=3 is not a legal NUM_MC for one NoC", run("", 3))

    def test_illegal_count_on_one_of_several_nocs_fails_naming_it(self):
        out = run("noc /NoC_C0_C1 3; noc /NoC_C2_C3 2", 5)
        self.assertIn("RESULT=MEM_FAIL:{NoC_C0_C1:NUM_MC=3} is not a legal NUM_MC for one NoC", out)

    def test_want_mc_must_be_a_count(self):
        self.assertIn("RESULT=MEM_FAIL:want_mc=-1 is not a controller count", run(CED, -1))
        self.assertIn("RESULT=MEM_FAIL:want_mc=two is not a controller count", run(CED, "two"))


if __name__ == "__main__":
    unittest.main()
