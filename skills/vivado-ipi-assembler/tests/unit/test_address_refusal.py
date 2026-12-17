# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Address placement reports Vivado's refusal instead of forcing past it.

Measured on Vivado 2026.1 (xc2ve3858): assign_bd_address into a master address space that has
no path to the slave prints "ERROR: [BD 5-126] Cannot assign <seg> into Address Space <space>"
to the log and throws only "[Common 17-39] 'assign_bd_address' failed due to earlier errors".
The same call with -force then succeeds and leaves a window no transaction can use.
"""

from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


SKILLS = Path(__file__).resolve().parents[3]

FIXTURE = r'''
ipiasm::_gate_set inventory 1 fixture
set ::calls {}
set ::reachable {/b0/S_AXI/Mem0}
set ::refuse {}
set ::force_works 1
set ::manual_works 1
proc log_line {text} {
    set c [open $::ipcfg::native_log_path a]
    puts $c $text
    close $c
}
proc get_bd_cells {args} {return {}}
proc get_bd_addr_spaces {args} {
    set name [lindex $args end]
    if {$name eq "-quiet"} {return {}}
    return /[string trimleft $name /]
}
proc get_bd_intf_pins {args} {
    if {"-of_objects" in $args} {return /vip/M_AXI}
    return {}
}
proc get_bd_intf_ports {args} {return {}}
proc get_bd_addr_segs {args} {
    if {"-addressable" in $args} {return $::reachable}
    if {"-of_objects" in $args} {return {}}
    return /[string trimleft [lindex $args end] /]
}
proc get_property {args} {return {}}
proc assign_bd_address {args} {
    lappend ::calls [list assign {*}$args]
    if {"-force" in $args} {
        if {$::force_works} {return {}}
        log_line "ERROR: \[BD 41-1075\] forced placement refused"
        error "ERROR: \[Common 17-39\] 'assign_bd_address' failed due to earlier errors."
    }
    if {$::refuse ne ""} {
        log_line $::refuse
        error "ERROR: \[Common 17-39\] 'assign_bd_address' failed due to earlier errors."
    }
    return {}
}
proc create_bd_addr_seg {args} {
    lappend ::calls [list manual {*}$args]
    if {$::manual_works} {return {}}
    log_line "ERROR: \[BD 41-79\] Exec TCL: Specified object 'w' already exists."
    error "ERROR: \[Common 17-39\] 'create_bd_addr_seg' failed due to earlier errors."
}
'''


def run(body):
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "vivado.log"
        log.write_text("# Vivado native log\n")
        script = textwrap.dedent(f"""
            source {{{SKILLS / 'vivado-ip-configurator/lib/ipcfg/ipcfg.tcl'}}}
            source {{{SKILLS / 'vivado-ipi-assembler/lib/ipiasm.tcl'}}}
            set ::ipcfg::native_log_path {{{log}}}
        """) + FIXTURE + body
        result = subprocess.run(["tclsh"], input=script, capture_output=True, text=True, timeout=120)
    out = result.stdout + result.stderr
    return out[out.index("RESULT="):] if "RESULT=" in out else out


class AddressRefusalTests(unittest.TestCase):
    def test_a_slave_the_master_cannot_reach_is_refused_and_not_forced(self):
        out = run(r'''
set ::refuse "ERROR: \[BD 5-126\] Cannot assign </b1/S_AXI/Mem0> into Address Space </vip/Master_AXI>"
puts RESULT=[ipiasm::add_addr_seg vip/Master_AXI b1/S_AXI/Mem0 bram1 0xA0010000 64K]
puts CALLS=$::calls
''')
        result = out[:out.index("CALLS=")]
        self.assertIn("RESULT=ADDR_FAIL:", result)
        self.assertNotIn("SUCCESS", result)
        self.assertIn("b1/S_AXI/Mem0 cannot be addressed from vip/Master_AXI", result)
        self.assertIn("[BD 5-126] Cannot assign </b1/S_AXI/Mem0> into Address Space </vip/Master_AXI>", result)
        self.assertNotIn("Common 17-39", result)
        calls = out[out.index("CALLS="):]
        self.assertNotIn("-force", calls)
        self.assertNotIn("manual", calls)

    def test_a_reachable_window_vivado_refuses_is_still_forced(self):
        out = run(r'''
set ::refuse "ERROR: \[BD 41-1075\] Cannot assign slave segment '/b0/S_AXI/Mem0' ... overlaps ..."
puts RESULT=[ipiasm::add_addr_seg vip/Master_AXI b0/S_AXI/Mem0 bram0 0xA0000000 64K]
''')
        self.assertIn("RESULT=SUCCESS:seg bram0 @ 0xA0000000 (64K) in vip/Master_AXI (forced)", out)

    def test_a_placement_every_route_refuses_quotes_vivados_reasons(self):
        out = run(r'''
set ::refuse "ERROR: \[BD 41-1075\] Cannot assign slave segment '/b0/S_AXI/Mem0' at '0xA000_0100 \[ 64K \]' is misaligned."
set ::force_works 0
set ::manual_works 0
puts RESULT=[ipiasm::add_addr_seg vip/Master_AXI b0/S_AXI/Mem0 bram0 0xA0000100 64K]
''')
        self.assertIn("RESULT=ADDR_FAIL:", out)
        self.assertIn("[BD 41-1075] Cannot assign slave segment '/b0/S_AXI/Mem0' at '0xA000_0100 [ 64K ]' is misaligned.", out)
        self.assertIn("[BD 41-79] Exec TCL: Specified object 'w' already exists.", out)

    def test_auto_address_quotes_the_reason_vivado_logged(self):
        out = run(r'''
set ::refuse "ERROR: \[BD 5-126\] Cannot assign </b1/S_AXI/Mem0> into Address Space </vip/Master_AXI>"
puts RESULT=[ipiasm::auto_address]
''')
        self.assertIn("RESULT=ADDR_FAIL:", out)
        self.assertIn("[BD 5-126] Cannot assign </b1/S_AXI/Mem0> into Address Space </vip/Master_AXI>", out)

    def test_without_a_native_log_the_unreachable_slave_is_still_refused(self):
        out = run(r'''
set ::ipcfg::native_log_path {}
proc ipcfg::discover_native_log {} {return {}}
proc log_line {text} {}
set ::refuse "ERROR: \[BD 5-126\] Cannot assign </b1/S_AXI/Mem0> into Address Space </vip/Master_AXI>"
puts RESULT=[ipiasm::add_addr_seg vip/Master_AXI b1/S_AXI/Mem0 bram1 0xA0010000 64K]
puts CALLS=$::calls
''')
        self.assertIn("RESULT=ADDR_FAIL:b1/S_AXI/Mem0 cannot be addressed from vip/Master_AXI", out)
        self.assertNotIn("-force", out[out.index("CALLS="):])


if __name__ == "__main__":
    unittest.main()
