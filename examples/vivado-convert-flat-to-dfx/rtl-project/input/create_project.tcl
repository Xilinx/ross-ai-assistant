# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# Creates the flat RTL project flat_rtl/flat_rtl.xpr from src/ and constraints/.
set here [file dirname [file normalize [info script]]]
create_project flat_rtl [file join $here flat_rtl] -part xcku5p-ffvb676-2-e -force
add_files -norecurse [glob [file join $here src *.v]]
add_files -fileset constrs_1 -norecurse [file join $here constraints top.xdc]
import_files -force
import_files -fileset constrs_1 -force
set_property top top [current_fileset]
update_compile_order -fileset sources_1
close_project
