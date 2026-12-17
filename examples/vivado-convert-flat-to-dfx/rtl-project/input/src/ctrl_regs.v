// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: MIT
// Static control register bank.
module ctrl_regs (
  input  wire       clk,
  input  wire       rst,
  input  wire       load,
  input  wire [7:0] din,
  output reg  [7:0] cfg
);
  always @(posedge clk) begin
    if (rst)
      cfg <= 8'h01;
    else if (load)
      cfg <= din;
  end
endmodule
