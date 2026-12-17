// Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
// SPDX-License-Identifier: MIT
// Static debug wrapper containing a configuration primitive (BSCANE2).
// UG909: BSCAN/STARTUP/ICAP/FRAME_ECC must remain in static logic.
module dbg_wrap (
  input  wire       clk,
  input  wire [7:0] status,
  output reg        tdo_flag
);
  wire sel, tdi, drck;

  BSCANE2 #(.JTAG_CHAIN(1)) u_bscan (
    .CAPTURE(), .DRCK(drck), .RESET(), .RUNTEST(), .SEL(sel),
    .SHIFT(), .TCK(), .TDI(tdi), .TMS(), .UPDATE(), .TDO(^status)
  );

  always @(posedge clk)
    tdo_flag <= sel & tdi;
endmodule
