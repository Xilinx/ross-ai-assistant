<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S2: Very large FSM left on automatic encoding

**Severity:** MEDIUM | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s2_large_fsm_encoding`

## Root Cause

With `fsm_encoding` unset, synthesis extracts the state machine and picks
an encoding itself. For FSMs with hundreds of states, the automatic choice
can be a poor fit (for example a very wide one-hot vector) and FSM
extraction can add significant runtime. Choosing the encoding explicitly
gives predictable area, timing and runtime.

## Detection

The scanner flags state types or enums with 256 or more states (counting
SystemVerilog `NAME[N]` ranges) and Verilog modules with 256 or more state
constants, when the file has no `fsm_encoding` attribute. Check whether an
XDC sets FSM_ENCODING on the state register before confirming.

## Before

```systemverilog
module microseq (
    input  logic clk, rst, step,
    output logic last
);
    typedef enum logic [8:0] { ST[260] } state_t;
    state_t state;
    always_ff @(posedge clk) begin
        if (rst) state <= ST0;
        else if (step) begin
            case (state)
                ST259:   state <= ST0;
                default: state <= state_t'(state + 1);
            endcase
        end
    end
    assign last = (state == ST259);
endmodule
```

## After

```systemverilog
module microseq (
    input  logic clk, rst, step,
    output logic last
);
    typedef enum logic [8:0] { ST[260] } state_t;
    (* fsm_encoding = "sequential" *) state_t state;
    always_ff @(posedge clk) begin
        if (rst) state <= ST0;
        else if (step) begin
            case (state)
                ST259:   state <= ST0;
                default: state <= state_t'(state + 1);
            endcase
        end
    end
    assign last = (state == ST259);
endmodule
```

Use `"one_hot"` instead when the FSM is on the critical path and the state
count is moderate; use `"sequential"` or `"gray"` for very large FSMs.

## Validation

```tcl
set target {state}   ;# state register (state for state_reg) from the finding
set regs [get_cells -hier -quiet -filter "NAME =~ *${target}*_reg* && IS_SEQUENTIAL"]
puts "State register bits for $target: [llength $regs]"
foreach r $regs { puts "  $r FSM_ENCODED_STATES=[get_property -quiet FSM_ENCODED_STATES $r]" }
```

The synthesis log lists each extracted FSM with its encoding
("encoded FSM with state register ... using encoding ...").

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: FSM_ENCODING
