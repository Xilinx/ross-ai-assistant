# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""connect_axi_auto must name a MicroBlaze data port the way Vivado's axi4 rule accepts it."""

from pathlib import Path
import subprocess
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[3]
CONFIGURATOR = SKILLS / "vivado-ip-configurator/lib/ipcfg/ipcfg.tcl"
ASSEMBLER = SKILLS / "vivado-ipi-assembler/lib/ipiasm.tcl"

# connect_automation is replaced so the test sees the Master option the helper builds,
# without Vivado. A fallback to connect_intf is an error, so the test also proves
# automation was attempted and not skipped.
STUBS = r'''
proc get_bd_intf_pins {args} {return [lindex $args end]}
proc ipiasm::_need_inventory {args} {return {}}
proc ipiasm::connect_intf {args} {error "manual fallback must not execute"}
proc ipiasm::connect_automation {pin rule {config {}}} {
    puts "PIN=$pin"
    puts "CONFIG=$config"
    return "SUCCESS:automation $rule on $pin new_cells={}"
}
'''


class ConnectAxiMasterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

    def connect_axi_auto(self, master, config=None):
        call = f"ipiasm::connect_axi_auto {master} uart/S_AXI xilinx.com:bd_rule:axi4"
        if config is not None:
            call += f" {{{config}}}"
        script = (
            f"set root {{{self.temporary.name}}}\n"
            f"source {{{CONFIGURATOR}}}\n"
            f"source {{{ASSEMBLER}}}\n"
            + STUBS
            + f"set result [{call}]\n"
            + "puts \"RESULT=$result\"\n"
        )
        result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        return values

    def test_microblaze_data_port_uses_bus_label(self):
        values = self.connect_axi_auto("mb/M_AXI_DP")
        self.assertEqual(values["CONFIG"], "Master {/mb (Periph)}")
        self.assertEqual(values["RESULT"], "AUTO:SUCCESS:automation xilinx.com:bd_rule:axi4 on uart/S_AXI new_cells={}")

    def test_hierarchical_microblaze_v_data_port_uses_bus_label(self):
        values = self.connect_axi_auto("/grp/mbv/M_AXI_DP")
        self.assertEqual(values["CONFIG"], "Master {/grp/mbv (Periph)}")
        self.assertTrue(values["RESULT"].startswith("AUTO:SUCCESS:"), values["RESULT"])

    def test_other_masters_keep_pin_form(self):
        values = self.connect_axi_auto("dma/M_AXI_MM2S")
        self.assertEqual(values["CONFIG"], "Master dma/M_AXI_MM2S")

    def test_caller_config_is_passed_through(self):
        values = self.connect_axi_auto("mb/M_AXI_DP", "Master {/mb (Cached)} Clk Auto")
        self.assertEqual(values["CONFIG"], "Master {/mb (Cached)} Clk Auto")


if __name__ == "__main__":
    unittest.main()
