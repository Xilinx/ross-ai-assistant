// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: MIT
// Candidate reconfigurable module: multiply-accumulate filter.
(* use_dsp = "no" *)
module rp_filter (
  input  wire       clk,
  input  wire       rst,
  input  wire [7:0] coef,
  input  wire [7:0] din,
  output reg  [7:0] dout
);
  reg [15:0] acc;
  reg [7:0]  coef_q;

  always @(posedge clk) begin
    if (rst) begin
      acc    <= 16'd0;
      coef_q <= 8'd0;
      dout   <= 8'd0;
    end else begin
      coef_q <= coef;
      acc    <= acc + din * coef_q;
      dout   <= acc[15:8];
    end
  end
endmodule
