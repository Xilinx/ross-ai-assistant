# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# Flat-design constraints for usp_rtl_flat (xcku5p-ffvb676-2-e).
# Mix of static, RM-internal, boundary and physical constraints for DFX migration tests.

# --- Static: clock and I/O ---
create_clock -period 4.000 -name sys_clk [get_ports clk]
set_input_delay  -clock sys_clk 1.000 [get_ports {din[*] load}]
set_output_delay -clock sys_clk 1.000 [get_ports {dout[*] dbg_flag}]
set_false_path -from [get_ports rst_n]

set_property IOSTANDARD LVCMOS18 [get_ports *]
set_property PACKAGE_PIN AE21 [get_ports clk]
set_property PACKAGE_PIN AF23 [get_ports rst_n]
set_property PACKAGE_PIN AF20 [get_ports load]
set_property PACKAGE_PIN AE18 [get_ports {din[0]}]
set_property PACKAGE_PIN AC16 [get_ports {din[1]}]
set_property PACKAGE_PIN AE26 [get_ports {din[2]}]
set_property PACKAGE_PIN AE25 [get_ports {din[3]}]
set_property PACKAGE_PIN AB26 [get_ports {din[4]}]
set_property PACKAGE_PIN AB25 [get_ports {din[5]}]
set_property PACKAGE_PIN AF25 [get_ports {din[6]}]
set_property PACKAGE_PIN AF24 [get_ports {din[7]}]
set_property PACKAGE_PIN AD26 [get_ports {dout[0]}]
set_property PACKAGE_PIN AC26 [get_ports {dout[1]}]
set_property PACKAGE_PIN AD25 [get_ports {dout[2]}]
set_property PACKAGE_PIN AD24 [get_ports {dout[3]}]
set_property PACKAGE_PIN AC24 [get_ports {dout[4]}]
set_property PACKAGE_PIN AB24 [get_ports {dout[5]}]
set_property PACKAGE_PIN AF22 [get_ports {dout[6]}]
set_property PACKAGE_PIN AE22 [get_ports {dout[7]}]
set_property PACKAGE_PIN AE23 [get_ports dbg_flag]

# --- RM-internal: both endpoints inside u_filt ---
set_multicycle_path 2 -setup -from [get_cells {u_filt/coef_q_reg[*]}] -to [get_cells {u_filt/acc_reg[*]}]
set_multicycle_path 1 -hold  -from [get_cells {u_filt/coef_q_reg[*]}] -to [get_cells {u_filt/acc_reg[*]}]

# --- Boundary: static source, endpoint inside u_filt ---
set_false_path -from [get_cells {u_ctrl/cfg_reg[*]}] -to [get_cells {u_filt/coef_q_reg[*]}]

# --- Physical: placement of an RM-internal cell ---
set_property LOC SLICE_X20Y60 [get_cells {u_filt/dout_reg[0]}]
