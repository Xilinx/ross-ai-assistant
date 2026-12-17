# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Rehearsals rebuild a CED seed from its saved write_bd_tcl script instead of instantiating it."""

from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

SKILLS = Path(__file__).resolve().parents[3]

FIXTURE = r'''
set ::board xilinx.com:vek385_1:part0:1.1
set ::part xc2ve3858-ssva2112-2MP-e-S
set ::cells {}
set ::nets {}
set ::instantiated 0
set ::ced_cells {/ps_wizard_0 /Master_NoC /NoC_C0_C1 /VCU_hier /VCU_hier/vcu}
set ::ced_nets {/ps_FPD0 /ps_FPD1 /ini0}
proc ipiasm::_need_plan {args} { return "" }
proc ipiasm::_need {args} { return "" }
proc ipcfg::_build_key {} { return 2026.2/7419999 }
proc current_project {args} { return proj }
proc current_bd_design {args} { return bd1 }
proc get_property {args} {
    switch -- [lindex $args end-1] {
        BOARD_PART { return $::board }
        PART { return $::part }
        DIRECTORY { return $::project_dir }
    }
    return {}
}
proc get_example_designs {} { return {xilinx.com:design:edf_base:2.0 xilinx.com:design:edf_base:3.0} }
proc instantiate_example_design {args} {
    incr ::instantiated
    set ::cells $::ced_cells
    set ::nets $::ced_nets
}
proc get_bd_cells {args} { return $::cells }
proc get_bd_intf_nets {args} { return $::nets }
proc get_bd_nets {args} { return {} }
proc get_bd_ports {args} { return {} }
proc get_bd_intf_ports {args} { return {} }
proc delete_bd_objs {args} { set ::cells {}; set ::nets {} }
proc write_bd_tcl {args} {
    set c [open [lindex $args end] w]
    puts $c "set design_name x\nproc create_root_design {parent} {set ::cells [list $::cells]; set ::nets [list $::nets]}\ncreate_root_design \"\""
    close $c
}
proc fresh_bd {} { set ::cells {}; set ::nets {}; file delete -force [file join $::project_dir .ipiasm_ced_seed] }
proc seed {} { return [ipiasm::instantiate_ced xilinx.com:design:edf_base:3.0 {}] }
'''


def run(steps):
    with tempfile.TemporaryDirectory() as tmp:
        script = textwrap.dedent(f"""
            set ::env(IPIASM_CACHE_DIR) {{{tmp}/cache}}
            set ::project_dir {{{tmp}/proj}}
            file mkdir $::project_dir
            source {{{SKILLS / 'vivado-ip-configurator/lib/ipcfg/ipcfg.tcl'}}}
            source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
        """) + FIXTURE + steps
        result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=60)
        return result.stdout + result.stderr


class CedSeedTests(unittest.TestCase):
    def test_delivery_instantiates_the_ced_and_saves_its_seed(self):
        out = run("puts R1=[seed]; puts N=$::instantiated; puts S=[llength [glob -nocomplain $::env(IPIASM_CACHE_DIR)/ced_seeds/edf_base_*.tcl]]\n")
        self.assertIn("R1=CED:OK ced=xilinx.com:design:edf_base:3.0 cells=5\n", out)
        self.assertIn("N=1", out)
        self.assertIn("S=1", out)

    def test_delivery_never_uses_the_seed(self):
        out = run("seed; fresh_bd; puts R2=[seed]; puts N=$::instantiated\n")
        self.assertIn("N=2", out)
        self.assertNotIn("saved seed", out)

    def test_rehearsal_rebuilds_from_the_seed_without_instantiating(self):
        out = run("seed; fresh_bd; set ::ipiasm::rehearsing 1; puts R2=[seed]; puts N=$::instantiated; puts C=$::cells\n")
        self.assertRegex(out, r"R2=CED:OK ced=xilinx.com:design:edf_base:3.0 cells=5 \(rehearsal: rebuilt from the saved seed \S+/ced_seeds/edf_base_[0-9a-f]{8}\.tcl\)")
        self.assertIn("N=1", out)
        self.assertIn("C=/ps_wizard_0 /Master_NoC /NoC_C0_C1 /VCU_hier /VCU_hier/vcu", out)

    def test_rehearsal_without_a_seed_instantiates_and_saves_one(self):
        out = run("set ::ipiasm::rehearsing 1; puts R1=[seed]; fresh_bd; puts R2=[seed]; puts N=$::instantiated\n")
        self.assertIn("R1=CED:OK ced=xilinx.com:design:edf_base:3.0 cells=5\n", out)
        self.assertIn("saved seed", out[out.index("R2="):])
        self.assertIn("N=1", out)

    def test_a_different_board_part_or_options_rebuild_fresh(self):
        for change in ("set ::board xilinx.com:vek385:part0:1.0",
                       "set ::part xc2ve3858-ssva2112-1LP-e-S",
                       "proc ipcfg::_build_key {} { return 2026.2/7420000 }"):
            out = run(f"seed; fresh_bd; {change}; set ::ipiasm::rehearsing 1; puts R2=[seed]; puts N=$::instantiated\n")
            self.assertIn("N=2", out, change)
            self.assertNotIn("saved seed", out, change)
        out = run("seed; fresh_bd; set ::ipiasm::rehearsing 1; "
                  "puts R2=[ipiasm::instantiate_ced xilinx.com:design:edf_base:3.0 {Preset PL}]; puts N=$::instantiated\n")
        self.assertIn("N=2", out)

    def test_a_seed_that_rebuilds_a_different_design_falls_back_to_the_ced(self):
        out = run("seed; fresh_bd; set ::ipiasm::rehearsing 1; "
                  "set f [lindex [glob $::env(IPIASM_CACHE_DIR)/ced_seeds/edf_base_*.tcl] 0]; "
                  "set c [open $f w]; puts $c {proc create_root_design {parent} {set ::cells {/ps_wizard_0}}}; close $c; "
                  "puts R2=[seed]; puts N=$::instantiated; puts C=[llength $::cells]\n")
        self.assertIn("N=2", out)
        self.assertIn("C=5", out)
        self.assertNotIn("saved seed", out)

    def test_a_seed_script_that_fails_falls_back_to_the_ced(self):
        out = run("seed; fresh_bd; set ::ipiasm::rehearsing 1; "
                  "set f [lindex [glob $::env(IPIASM_CACHE_DIR)/ced_seeds/edf_base_*.tcl] 0]; "
                  "set c [open $f w]; puts $c {proc create_root_design {parent} {set ::cells {/x}; error boom}}; close $c; "
                  "puts R2=[seed]; puts N=$::instantiated\n")
        self.assertIn("R2=CED:OK ced=xilinx.com:design:edf_base:3.0 cells=5\n", out)
        self.assertIn("N=2", out)

    def test_the_seed_keeps_only_the_procs_of_the_written_script(self):
        out = run("seed; set c [open [lindex [glob $::env(IPIASM_CACHE_DIR)/ced_seeds/edf_base_*.tcl] 0]]; "
                  "puts SEED=[string map {\\n |} [read $c]]; close $c\n")
        self.assertIn("SEED=proc create_root_design", out)
        self.assertNotIn("design_name", out)
        self.assertNotIn('create_root_design ""', out)

    def test_a_script_without_create_root_design_saves_no_seed(self):
        out = run("proc write_bd_tcl {args} {set c [open [lindex $args end] w]; puts $c {create_bd_design x}; close $c}; "
                  "seed; puts S=[llength [glob -nocomplain $::env(IPIASM_CACHE_DIR)/ced_seeds/*]]\n")
        self.assertIn("S=0", out)

    def test_rehearse_plan_leaves_the_rehearsal_flag_cleared(self):
        out = run("puts F=$::ipiasm::rehearsing\n")
        self.assertIn("F=0", out)


if __name__ == "__main__":
    unittest.main()
