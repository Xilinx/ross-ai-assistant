# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""ipcfg::restore_board must write back only the board sub-keys Vivado dropped.

After the board bind, each change to an axi_noc2's NUM_SI, NUM_MI or NUM_CLKS makes
Vivado regenerate CONFIG.DDRMC5_CONFIG without 15 board-written sub-keys, or with them
again (measured on Vivado 2026.2). restore_board re-enters the missing ones. It must not
re-assert a sub-key that now holds a different value (that is a hand-write for
audit_board to report), must leave a spec override alone, and must not report success
when Vivado regenerates the value again. The Vivado commands are stubbed with an
in-memory property store; tests/integration/test_board_restore_live.tcl in the
assembler covers the real NoC. Skipped when no tclsh exists.
"""
import shutil
import subprocess
import unittest
from pathlib import Path

TCLSH = shutil.which('tclsh')
LIBRARY = Path(__file__).resolve().parents[2] / 'lib' / 'ipcfg' / 'ipcfg.tcl'

# A one-cell Vivado: get_bd_cells/get_property/set_property over ::props. With
# ::regenerate set, a write is accepted and then ignored, as a regenerating IP does.
STUBS = r'''
array set ::props {}
set ::regenerate 0
set ::writes 0
proc get_bd_cells {args} {
    set name [lindex $args end]
    if {[info exists ::props($name,exists)]} { return $name }
    return ""
}
proc get_property {args} {
    set obj [lindex $args end]; set k [lindex $args end-1]
    if {![info exists ::props($obj,$k)]} { error "no property $k" }
    return $::props($obj,$k)
}
proc set_property {args} {
    incr ::writes
    if {[lindex $args 0] ne "-dict"} { error "stub takes -dict only" }
    if {$::regenerate} { return }
    foreach {k v} [lindex $args 1] { set ::props([lindex $args 2],$k) $v }
}
'''

SETUP = r'''
set ::props(noc,exists) 1
set board {DDRMC5_DRAM_WIDTH x16 DDRMC5_DEVICE_TYPE Components DDRMC5_BG_WIDTH 2}
set ::props(noc,CONFIG.DDRMC5_CONFIG) $board
set ::props(noc,CONFIG.NUM_MC) 4
set ::ipcfg::board_owned [dict create noc [list [list [list CONFIG.DDRMC5_CONFIG $board] [list CONFIG.NUM_MC 4]] {board preset}]]
'''


def tcl(body):
    script = STUBS + 'source {%s}\n' % LIBRARY + SETUP + body
    done = subprocess.run([TCLSH], input=script, text=True, capture_output=True, timeout=60)
    # tclsh reading stdin reports an error and carries on, so stderr is the failure signal.
    if done.returncode or done.stderr:
        raise AssertionError(done.stderr or done.stdout)
    return [line for line in done.stdout.splitlines() if not line.startswith('LIBRARY:')]


@unittest.skipUnless(TCLSH, 'tclsh not found')
class RestoreBoard(unittest.TestCase):
    def test_dropped_sub_keys_are_written_back_onto_the_live_value(self):
        out = tcl(r'''
set ::props(noc,CONFIG.DDRMC5_CONFIG) {DDRMC5_DRAM_WIDTH x16 DDRMC5_LIVE_ONLY 7}
puts [ipcfg::restore_board]
set v $::props(noc,CONFIG.DDRMC5_CONFIG)
puts "[dict get $v DDRMC5_DEVICE_TYPE] [dict get $v DDRMC5_BG_WIDTH] [dict get $v DDRMC5_LIVE_ONLY]"
puts [lindex [split [ipcfg::audit_board] \n] 0]
puts [ipcfg::restore_board noc]
''')
        self.assertEqual(out[0], 'BOARD:restored noc/DDRMC5_CONFIG(2)')
        self.assertEqual(out[1], 'Components 2 7')
        self.assertTrue(out[2].startswith('BOARD:OK'), out[2])
        self.assertEqual(out[3], 'BOARD:intact')

    def test_a_changed_value_is_left_for_the_audit(self):
        out = tcl(r'''
set ::props(noc,CONFIG.DDRMC5_CONFIG) {DDRMC5_DRAM_WIDTH x8 DDRMC5_DEVICE_TYPE Components DDRMC5_BG_WIDTH 2}
puts [ipcfg::restore_board]
puts "writes=$::writes"
puts [lindex [split [ipcfg::audit_board] \n] 0]
''')
        self.assertEqual(out[:2], ['BOARD:intact', 'writes=0'])
        self.assertTrue(out[2].startswith('BOARD_FAIL:1/'), out[2])

    def test_a_spec_override_is_not_restored(self):
        out = tcl(r'''
set ::ipcfg::board_override [dict create noc [list [list CONFIG.DDRMC5_CONFIG {spec says so}]]]
set ::props(noc,CONFIG.DDRMC5_CONFIG) {DDRMC5_DRAM_WIDTH x16}
puts [ipcfg::restore_board]
puts "writes=$::writes"
''')
        self.assertEqual(out, ['BOARD:intact', 'writes=0'])

    def test_a_write_vivado_regenerates_away_is_a_failure(self):
        out = tcl(r'''
set ::props(noc,CONFIG.DDRMC5_CONFIG) {DDRMC5_DRAM_WIDTH x16}
set ::regenerate 1
puts [ipcfg::restore_board]
''')
        self.assertTrue(out[0].startswith('BOARD_FAIL:restore noc/DDRMC5_CONFIG<DDRMC5_'), out[0])
        self.assertIn('still missing after the write', out[0])

    def test_an_unbound_or_deleted_cell_is_skipped(self):
        out = tcl(r'''
puts [ipcfg::restore_board other]
unset ::props(noc,exists)
puts [ipcfg::restore_board]
''')
        self.assertEqual(out, ['BOARD:intact', 'BOARD:intact'])


if __name__ == '__main__':
    unittest.main()
