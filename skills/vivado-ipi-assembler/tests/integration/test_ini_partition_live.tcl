# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# Source in a fresh Vivado console from a disposable working directory.
# The fixture supplies the VCK190 PS. A compiled plan builds and checks both partitions.
set here [file dirname [file normalize [info script]]]
set skill [file dirname [file dirname $here]]
set root [file join [pwd] .ipiasm ini_[pid]_probe]
create_project ini $root -part xcvc1902-vsva2197-2MP-e-S
set_property board_part xilinx.com:vck190:part0:3.4 [current_project]
create_bd_design ini
set c [create_bd_cell -type ip -vlnv xilinx.com:ip:versal_cips ps]
apply_bd_automation -rule xilinx.com:bd_rule:cips -config {board_preset Yes boot_device Auto debug_config JTAG design_flow {Full System} mc_type None num_mc 1 pl_clocks 1 pl_resets 1} $c
set_property CONFIG.PS_PMC_CONFIG [dict replace [get_property CONFIG.PS_PMC_CONFIG $c] PMC_USE_PMC_NOC_AXI0 1] $c
source -notrace [file join $skill lib ipiasm.tcl]
set compiled [file join $root partition.tcl]
ipcfg::python_script [file join $skill scripts compile_assembly_plan.py] [file join $here ini_partition_plan.json] --out $compiled
set built [source -notrace $compiled]
if {![string match ASSEMBLY_PLAN:PASS* $built]} {error $built}
puts $built
set reachable [get_bd_addr_segs -addressables -of_objects [get_bd_intf_pins ps/PMC_NOC_AXI_0]]
foreach seg {/blockA/gpio/S_AXI/Reg /blockB/bram/S_AXI/Mem0} {
    if {$seg ni $reachable} {error "missing reachable segment $seg: $reachable"}
}
set wrong [ipiasm::hier_ini connect static_noc/M01_INI blockA/S_INI blockA/noc/S00_INI]
if {![string match INI_FAIL:* $wrong]} {error "replaced a live connection: $wrong"}
set repeat [ipiasm::hier_ini connect static_noc/M00_INI blockA/S_INI blockA/noc/S00_INI]
if {![string match INI:OK* $repeat]} {error "replay: $repeat"}
set wrong [ipiasm::check_ini_partition static_noc/M01_INI blockB/S_INI blockB/noc/S00_INI blockB/bram/S_AXI/Mem0 ps/PMC_NOC_AXI_0 0x020100000000 16384]
if {![string match PARTITION_FAIL:WINDOW_SCOPE_FAIL:* $wrong]} {error "moved window: $wrong"}
set absent [ipiasm::check_memory_subsystem 1]
if {![string match MEM_FAIL:* $absent]} {error "missing requested controller: $absent"}
# An independent scalar with an INI-like name is not a physical member of the interface.
create_bd_pin -dir I /blockA/S_INI_unrelated
set argsA {static_noc/M00_INI blockA/S_INI blockA/noc/S00_INI blockA/gpio/S_AXI/Reg ps/PMC_NOC_AXI_0 0x020100000000 65536}
set dirty [ipiasm::check_ini_partition {*}$argsA]
if {![string match {PARTITION_FAIL:validate the current BD first*} $dirty]} {error "stale validation: $dirty"}
validate_bd_design
set extra [ipiasm::check_ini_partition {*}$argsA]
if {$extra ne "PARTITION_FAIL:unexpected boundary signal /blockA/S_INI_unrelated"} {error $extra}
puts "INI_PARTITIONS:PASS reachable=$reachable"
