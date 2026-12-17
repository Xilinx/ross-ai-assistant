<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S6: FSM coded as a single clocked process

**Severity:** LOW | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s6_single_process_fsm`

## Root Cause

A one-process FSM mixes the state register, next-state logic and
registered outputs in one clocked block. It simulates correctly, but FSM
extraction and encoding control are less predictable, and output
assignments scattered across states become extra registers with their own
enables. Separating the state register from the next-state logic gives
synthesis a clean FSM to extract and makes `fsm_encoding` take effect
reliably.

## Detection

The scanner flags a `case` on a state variable inside a clocked block that
also assigns that variable. This is a style finding; reject it if the team
standard is single-process FSMs and QoR is acceptable.

## Before

```verilog
module ctrl_fsm (
    input  wire clk, rst, start, last,
    output reg  busy
);
    localparam IDLE = 2'd0, RUN = 2'd1, DONE = 2'd2;
    reg [1:0] state;
    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            busy  <= 1'b0;
        end else begin
            case (state)
                IDLE: if (start) begin state <= RUN; busy <= 1'b1; end
                RUN:  if (last) state <= DONE;
                DONE: begin state <= IDLE; busy <= 1'b0; end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
```

## After

```verilog
module ctrl_fsm (
    input  wire clk, rst, start, last,
    output reg  busy
);
    localparam IDLE = 2'd0, RUN = 2'd1, DONE = 2'd2;
    reg [1:0] state, next_state;
    always @(posedge clk) begin
        if (rst) state <= IDLE;
        else     state <= next_state;
    end
    always @(*) begin
        next_state = state;
        case (state)
            IDLE: if (start) next_state = RUN;
            RUN:  if (last)  next_state = DONE;
            DONE: next_state = IDLE;
            default: next_state = IDLE;
        endcase
    end
    always @(posedge clk) begin
        if (rst) busy <= 1'b0;
        else     busy <= (next_state == RUN) || (next_state == DONE);
    end
endmodule
```

## Validation

```tcl
set target {state}   ;# state register (state for state_reg) from the finding
set regs [get_cells -hier -quiet -filter "NAME =~ *${target}*_reg* && IS_SEQUENTIAL"]
puts "State register bits for $target: [llength $regs]"
foreach r $regs { puts "  $r FSM_ENCODED_STATES=[get_property -quiet FSM_ENCODED_STATES $r]" }
```

The synthesis log should report the FSM as extracted, with its encoding.
Simulate both versions with the same stimulus to confirm `busy` matches.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: Finite state machines
