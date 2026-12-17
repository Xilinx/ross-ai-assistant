# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

# Board-owned DDR settings on a memory NoC must survive the NoC being resized.
# After attach_board_memory, each change to an axi_noc2's NUM_SI, NUM_MI or NUM_CLKS
# makes Vivado regenerate CONFIG.DDRMC5_CONFIG without 15 board-written sub-keys, or
# with them again, so delivery passed or failed on how many resizes a plan made. This
# test shows Vivado still does that, then that the library makes the result
# independent of the count: ipcfg::restore_board re-enters the dropped sub-keys,
# add_noc_si restores after its own resize, and ipiasm::checkpoint restores before it
# saves (and refuses a design whose board values still differ).
# Run in a fresh Vivado batch process from any directory:
#   vivado -mode batch -source test_board_restore_live.tcl \
#       -tclargs <RAVE2 board_files dir> [<scratch dir>]
# Prints BOARD_RESTORE_LIVE:PASS assertions=<n> or stops at the first ASSERT.

namespace eval board_restore_live {
    variable skills [file normalize [file join [file dirname [info script]] ../../..]]
    variable assertions 0
    variable reproduced 0
}
proc board_restore_live::assert {expression message} {
    if {![uplevel 1 [list expr $expression]]} {error "ASSERT:$message"}
    incr ::board_restore_live::assertions
}
# First line of the board audit, which is all a verdict needs.
proc board_restore_live::audit {} {
    return [lindex [split [ipcfg::audit_board] \n] 0]
}

if {[llength $argv] < 1} {error "usage: -tclargs <board_files dir> ?scratch dir?"}
set board_files [file normalize [lindex $argv 0]]
set scratch [expr {[llength $argv] > 1 ? [file normalize [lindex $argv 1]] : [file join [pwd] board_restore_live_[clock seconds]]}]
file mkdir $scratch
cd $scratch
foreach library {{vivado-ip-configurator lib ipcfg ipcfg.tcl} {vivado-ipi-assembler lib ipiasm.tcl}} {
    uplevel #0 [list source -notrace [file join $::board_restore_live::skills {*}$library]]
}
create_project board_restore [file join $scratch project] -part xc2ve3558-sfva1440-2MP-e-S
board_restore_live::assert {[string match BOARD_REPO:OK* [ipiasm::register_board_repo $board_files]]} "register board files"
ipiasm::stage board
board_restore_live::assert {[string match READY:* [ipiasm::require_board_preset amd.com:rave2:part0:1.3]]} "board preset"
create_bd_design design_1
# The cells under test are made outside a plan, and add_noc_si runs before an
# inventory exists; both gates exist for agents, not for this fixture.
ipiasm::gate_override plan {live fixture: board restore after NoC resizes}
ipiasm::gate_override inventory {live fixture: board restore after NoC resizes}
board_restore_live::assert {[string match SUCCESS:* [ipiasm::create_cell xilinx.com:ip:axi_noc2 memory_noc {}]]} "create NoC"
set regions {{name legacy base 0x0 size 0x80000000} {name medium base 0x800000000 size 0x380000000}}
board_restore_live::assert {[string match SUCCESS:board_memory* [ipiasm::attach_board_memory memory_noc 4 $regions]]} "bind board memory"
board_restore_live::assert {[string match BOARD:OK* [board_restore_live::audit]]} "board values intact after the bind"
set noc [get_bd_cells memory_noc]

# Vivado's own behaviour. If a release stops dropping the sub-keys, say so and go on:
# the restore must then be a no-op, which the rest of the test still checks.
set_property CONFIG.NUM_SI 2 $noc
set board_restore_live::reproduced [string match BOARD_FAIL:* [board_restore_live::audit]]
puts "BOARD_RESTORE_LIVE:vivado_drops_board_keys=$board_restore_live::reproduced"

set restored [ipcfg::restore_board memory_noc]
if {$board_restore_live::reproduced} {
    board_restore_live::assert {[string match "BOARD:restored memory_noc/DDRMC5_CONFIG(*)" $restored]} "restore names what it wrote: $restored"
} else {
    board_restore_live::assert {$restored eq "BOARD:intact"} "nothing to restore: $restored"
}
board_restore_live::assert {[string match BOARD:OK* [board_restore_live::audit]]} "board values intact after restore"
board_restore_live::assert {[ipcfg::restore_board memory_noc] eq "BOARD:intact"} "a second restore writes nothing"
board_restore_live::assert {[get_property CONFIG.NUM_SI $noc] == 2} "restore keeps the new NUM_SI"

# Odd and even numbers of resizes through the library both end intact.
for {set i 1} {$i <= 3} {incr i} {
    set r [ipiasm::add_noc_si memory_noc ""]
    board_restore_live::assert {[string match SUCCESS:noc* $r]} "add_noc_si $i: $r"
    board_restore_live::assert {[string match BOARD:OK* [board_restore_live::audit]]} "board values intact after add_noc_si $i"
}

# A raw resize in a plan's set_property op is repaired at the stage checkpoint.
set_property -dict {CONFIG.NUM_MI 5 CONFIG.NUM_CLKS 3} $noc
set r [ipiasm::checkpoint cells]
board_restore_live::assert {[string match CHECKPOINT:cells* $r]} "checkpoint after a raw resize: $r"
board_restore_live::assert {[string match BOARD:OK* [board_restore_live::audit]]} "board values intact after checkpoint"
board_restore_live::assert {[get_property CONFIG.NUM_MI $noc] == 5 && [get_property CONFIG.NUM_CLKS $noc] == 3} "checkpoint keeps the resize"

# A ledger resumed into a rebuilt BD names board-bound cells a later stage creates; a
# checkpoint before that stage must not read them as hand-written (measured: a rebuild
# stopped at the board stage on 22 "(missing)" GPIO values).
dict set ::ipcfg::board_owned /gpio_not_built_yet [list [list [list CONFIG.C_GPIO_WIDTH 8]] {board preset}]
set r [ipiasm::checkpoint board]
board_restore_live::assert {[string match CHECKPOINT:board* $r]} "checkpoint skips a bound cell the BD does not have yet: $r"
set ::ipcfg::board_owned [dict remove $::ipcfg::board_owned /gpio_not_built_yet]

puts "BOARD_RESTORE_LIVE:PASS assertions=$board_restore_live::assertions"
