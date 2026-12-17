// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: MIT
// Flat UltraScale+ design: static control + one candidate RP (u_filt).
module top (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       load,
  input  wire [7:0] din,
  output wire [7:0] dout,
  output wire       dbg_flag
);
  reg [1:0] rst_sync;
  always @(posedge clk)
    rst_sync <= {rst_sync[0], ~rst_n};
  wire rst = rst_sync[1];

  wire [7:0] cfg;

  ctrl_regs u_ctrl (
    .clk(clk), .rst(rst), .load(load), .din(din), .cfg(cfg)
  );

  rp_filter u_filt (
    .clk(clk), .rst(rst), .coef(cfg), .din(din), .dout(dout)
  );

  dbg_wrap u_dbg (
    .clk(clk), .status(dout), .tdo_flag(dbg_flag)
  );
endmodule
