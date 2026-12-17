# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Regressions from the bloom-filter-hello Phase 9 run (VCK190 3.4, Vivado 2026.1,
SKILL_FEEDBACK.md "ipi-assembler / vivado-ip-configurator"): a NoC-free CIPS + HLS IP +
AXIS VIO/ILA design with one 300 MHz PL clock. No Vivado calls."""

from pathlib import Path
import subprocess
import textwrap
import unittest

import test_feasibility as feasibility

SKILLS = Path(__file__).resolve().parents[3]
IPCFG = SKILLS / "vivado-ip-configurator/lib/ipcfg/ipcfg.tcl"

# The run's only clock: CIPS pl0_ref_clk asked for 300 MHz, achieved 299,999,725 Hz,
# driving the VIO clock directly (no generator, so input = reference = driver).
DIRECT_CLOCK = r'''
set drivers {/debug_vio/clk /processing_system/pl0_ref_clk}
set clock_properties {
    /processing_system/pl0_ref_clk {TYPE clk DIR O CLASS bd_pin CONFIG.FREQ_HZ 299999725}
    /debug_vio/clk {TYPE clk DIR I CLASS bd_pin CONFIG.FREQ_HZ 299999725}
}
set clock_check {id vio.clock kind clock_frequency subject /debug_vio/clk expected 300000000
    source spec#/clocks/pl0 stage clocks driver /processing_system/pl0_ref_clk
    input /processing_system/pl0_ref_clk reference /processing_system/pl0_ref_clk
    reference_hz 300000000 tolerance_hz 3000000}
'''


class DirectClockContractTests(unittest.TestCase):
    clock_setup = feasibility.TclFeasibilityTests.clock_setup
    run_gate = feasibility.TclFeasibilityTests.run_gate

    def check(self, change=""):
        return self.run_gate(self.clock_setup() + DIRECT_CLOCK + change +
                             "\nipiasm::check_feasibility [list $clock_check] clocks $sources $fingerprint")

    def test_achieved_reference_frequency_passes(self):
        # What the run had to register: the achieved frequency as reference_hz.
        self.assertIn("FEASIBILITY:OK", self.check("\ndict set clock_check reference_hz 299999725"))

    def test_nominal_reference_within_the_contract_tolerance_passes(self):
        # 300 MHz +/- 3 MHz, as a user states it. For a direct clock the reference is the
        # subject's own driver, so tolerance_hz must cover it; it is checked with tolerance 0
        # and fails with "achieved frequency mismatch ... expected=300000000 tolerance=0".
        self.assertIn("FEASIBILITY:OK", self.check())

    def test_reference_outside_the_contract_tolerance_still_fails(self):
        result = self.check("\ndict set clock_check tolerance_hz 100")
        self.assertIn("achieved frequency mismatch", result)

    def test_generator_reference_stays_exact_in_preflight_and_validation(self):
        setup = self.clock_setup() + "\ndict set clock_check tolerance_hz 3000000\ndict incr clock_check reference_hz 1\n"
        self.assertIn("CLOCK_PREFLIGHT_FAIL:", self.run_gate(setup + "ipiasm::preflight_clock_plan [list $clock_check] {}"))
        self.assertIn("tolerance=0", self.run_gate(setup + "ipiasm::check_feasibility [list $clock_check] clocks $sources $fingerprint"))


# One CIPS whose own address spaces hold its windows, and no PL master.
NO_PL_MASTER = r'''
proc ipiasm::_ps_cells {} {return /processing_system}
proc get_bd_addr_spaces {args} {
    if {"-of_objects" in $args} {return {/processing_system/FPD_CCI_NOC_0 /processing_system/PMC_NOC_AXI_0}}
    return [concat {/processing_system/FPD_CCI_NOC_0 /processing_system/PMC_NOC_AXI_0} $::pl_spaces]
}
proc get_bd_addr_segs {args} {
    set space [string trimright [lindex $args end] /*]
    return [expr {[dict exists $::segs $space] ? [dict get $::segs $space] : {}}]
}
proc get_property {args} {
    set object [lindex $args end]
    if {[lindex $args end-1] eq "NAME"} {return [lindex [split $object /] end]}
    return {}
}
set pl_spaces {}
set segs {}
proc list_property {space} {return [expr {$space eq "/gpio/MemMap" ? {} : {SECURE_READ}}]}
'''


def run_overmap(body):
    script = textwrap.dedent(f"""
        source {{{IPCFG}}}
        source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
    """) + NO_PL_MASTER + textwrap.dedent(body)
    result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=60)
    return result.stdout + result.stderr


class OvermapDefaultTests(unittest.TestCase):
    def test_explicit_zero_limit_passes_without_pl_masters(self):
        self.assertIn("OVERMAP:OK", run_overmap("puts [ipiasm::check_overmap 0]"))

    def test_default_limit_passes_without_pl_masters(self):
        # validate_bundle calls check_overmap with the 5th argument's default "";
        # with 0 PL masters the run got "OVERMAP_FAIL:DesignSpec visibility limit
        # is required; observed 0 processing-system window(s) from 0 PL master(s)".
        out = run_overmap("puts [ipiasm::check_overmap]")
        self.assertNotIn("OVERMAP_FAIL", out)
        self.assertRegex(out, r"OVERMAP:(OK|NA)")

    def test_default_limit_is_still_required_with_a_pl_master(self):
        out = run_overmap("""
            set pl_spaces {/dma/Data}
            dict set segs /dma/Data {/dma/Data/SEG_processing_system_DDR_LOW}
            puts [ipiasm::check_overmap]
        """)
        self.assertIn("OVERMAP_FAIL:DesignSpec visibility limit is required", out)

    def test_unmapped_pl_master_still_requires_a_limit(self):
        self.assertIn("OVERMAP_FAIL", run_overmap("set pl_spaces /dma/Data\nputs [ipiasm::check_overmap]"))

    def test_pl_slave_memory_map_is_not_a_pl_master(self):
        self.assertIn("OVERMAP:OK 0 window(s) from 0 PL master(s)", run_overmap("set pl_spaces /gpio/MemMap\nputs [ipiasm::check_overmap]"))

    def test_explicit_invalid_limit_is_not_ignored(self):
        self.assertIn("OVERMAP_FAIL", run_overmap("puts [ipiasm::check_overmap -1]"))


if __name__ == "__main__":
    unittest.main()
