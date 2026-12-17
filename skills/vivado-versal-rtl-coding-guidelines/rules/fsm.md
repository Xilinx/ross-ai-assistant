# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Finite State Machine Coding Guidelines (Versal)

Sources: UG901 *One-Hot/Gray/Sequential State Encoding*, *FSM_ENCODING*, *FSM_ENCODING
Verilog Example*. Inline ❌/✅ Verilog + verify-Tcl per guideline.

---

## FSM-1 — Use the canonical 3-process (or 2-process) FSM structure

**Why:** Vivado's FSM extraction recognizes a clean separation of next-state logic,
state register, and outputs. A monolithic block with mixed combinational/sequential
assignments defeats extraction and the `fsm_encoding` optimization. (UG901: FSM templates)

❌ **Bad** — outputs and state tangled, no clear state register
```systemverilog
always_ff @(posedge clk) begin
  case (state)
    A: begin out <= 1; state <= (go ? B : A); end   // hard to extract/optimize
    B: begin out <= 0; state <= A; end
  endcase
end
```

✅ **Golden** — registered state + combinational next-state + registered outputs
```systemverilog
typedef enum logic [1:0] {A, B, C} state_t;
state_t state, next;

always_ff @(posedge clk)
  if (rst) state <= A; else state <= next;          // state register

always_comb begin                                   // next-state logic
  next = state;
  unique case (state)
    A: if (go)  next = B;
    B: if (rdy) next = C;
    C:          next = A;
  endcase
end

always_ff @(posedge clk) begin                      // registered outputs
  if (rst) out <= 1'b0;
  else     out <= (state == B);
end
```

🔍 **Verify:** synth log reports FSM extraction; check the state reg exists:
```tcl
get_cells -hier -filter {NAME =~ *state* && PRIMITIVE_TYPE =~ REGISTER.*}
```

---

## FSM-2 — Choose the encoding intentionally with `fsm_encoding`

**Why:** One-hot is the default up to 32 states and is usually best for speed/power in
fabric. Sequential (binary) minimizes flip-flops for area; gray reduces switching for
low-power/CDC pointers. Let the tool auto-encode, or pin it with the attribute when you
have a reason. (UG901: *One-Hot/Gray/Sequential State Encoding*, *FSM_ENCODING*)

❌ **Bad** — hand-encoded binary constants, fighting the optimizer
```systemverilog
localparam A=2'b00, B=2'b01, C=2'b10;
reg [1:0] my_state;                  // tool can't re-encode opaque constants well
```

✅ **Golden** — symbolic states + explicit encoding attribute
```systemverilog
(* fsm_encoding = "one_hot" *) reg [7:0] my_state;   // or "sequential" / "gray" / "auto"
```
With `enum` states (FSM-1), simply add the attribute on the declaration:
```systemverilog
(* fsm_encoding = "sequential" *) state_t state, next;   // area-optimized
```

🔍 **Verify:** FF count reflects the chosen encoding (one-hot ≈ #states FFs; sequential ≈ log2):
```tcl
report_utilization -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/inference.rpt
```

---

## FSM-3 — Make the FSM safe: full case + default/reset to a known state

**Why:** Unlisted states (especially after one-hot encoding) can hang the machine if a
glitch or SEU corrupts the state. Provide a `default` arm and a reset to a defined idle
state. Use `unique case` to catch overlaps in simulation. (UG901: FSM coding)

❌ **Bad** — no default; unreachable encodings hang the FSM
```systemverilog
always_comb
  case (state)            // missing default
    A: next = B;
    B: next = A;
  endcase
```

✅ **Golden** — default recovers to idle; reset defined
```systemverilog
always_comb begin
  next = A;                          // safe default
  unique case (state)
    A: if (go)  next = B;
    B: if (rdy) next = A;
    default:    next = A;            // recover from illegal states
  endcase
end
```

🔍 **Verify:** no inferred latch from the combinational block, and a reset on the state reg:
```tcl
puts "LATCH: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ REGISTER.LATCH.*}]]"
```

---

## Self-review checklist

- [ ] State register, next-state logic, and outputs are cleanly separated
- [ ] States are symbolic (`enum`/`localparam` names), not magic numbers
- [ ] `fsm_encoding` chosen intentionally (one_hot default; sequential for area; gray for low-power/CDC)
- [ ] `case` has a `default` arm and the state register has a reset to idle
- [ ] No inferred latch in the next-state `always_comb` block
