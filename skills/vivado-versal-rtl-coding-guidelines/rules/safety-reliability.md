# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Functional-Safety & Reliability RTL Guidelines (Versal)

Sources: AM007 *Versal Memory Resources* (BRAM/UltraRAM ECC); UG901 `DONT_TOUCH`; WP462
SEU mitigation. Segments that demand this: **automotive & AI Edge (ISO 26262)**, **aerospace
& defense (DO-254, SEU)**, **medical**, **industrial**. Safety RTL must detect/correct faults
and must not let synthesis optimize the redundancy away. Inline ❌/✅ + verify.

---

## SAF-1 — Enable ECC on safety-critical memories (UltraRAM has built-in ECC)

**Why:** Each UltraRAM has a built-in 64-bit ECC block per port (single-bit correct,
double-bit detect); block RAM offers ECC modes. For data that must survive a soft error,
use the ECC-enabled memory rather than a plain array, and surface the
single/double-bit-error flags. (AM007 *UltraRAM Error Correction Coding*)

❌ **Bad** — unprotected array holding safety data
```systemverilog
logic [63:0] safe_mem [0:1023];   // no ECC; an SEU silently corrupts data
```

✅ **Golden** — ECC-enabled memory (XPM_MEMORY with ECC, or Block Memory Generator ECC)
```systemverilog
// XPM_MEMORY_SDPRAM with ECC_MODE="both_encode_and_decode";
// expose sbiterr / dbiterr to the safety FSM
xpm_memory_sdpram #(.ECC_MODE("both_encode_and_decode"), .MEMORY_PRIMITIVE("ultra"),
  .ADDR_WIDTH_A(10), .WRITE_DATA_WIDTH_A(64), .READ_DATA_WIDTH_B(64)) u_safe (
  .sbiterrb(sbiterr), .dbiterrb(dbiterr), /* ...ports... */ );
```

🔍 **Verify:** ECC pins exist and memory maps to URAM/BRAM:
```tcl
puts "URAM:[llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.URAM.*}]] (ECC mem expected)"
```

---

## SAF-2 — Preserve redundancy (TMR / duplicated logic) with `DONT_TOUCH`

**Why:** Synthesis merges equivalent registers and prunes "redundant" logic — which silently
destroys triple-modular-redundancy and duplicate checkers. Mark redundant copies and voters
`DONT_TOUCH` so they survive to implementation. (UG901 `DONT_TOUCH` — forward-annotated, no
merge/removal)

❌ **Bad** — three copies the tool will merge back into one
```systemverilog
logic v0, v1, v2;                 // identical → equivalent-register removal collapses them
always_ff @(posedge clk) {v0,v1,v2} <= {f(x),f(x),f(x)};
assign y = (v0&v1)|(v1&v2)|(v0&v2);
```

✅ **Golden** — redundancy protected
```systemverilog
(* dont_touch = "true" *) logic v0, v1, v2;
always_ff @(posedge clk) begin v0<=f(x); v1<=f(x); v2<=f(x); end
(* dont_touch = "true" *) wire y = (v0&v1)|(v1&v2)|(v0&v2);   // majority voter kept
```

🔍 **Verify:** copies survive synthesis:
```tcl
puts "TMR cells kept: [llength [get_cells -hier -filter {DONT_TOUCH==1}]]"
```

---

## SAF-3 — Make safety FSMs fault-recoverable (safe default + reachable recovery)

**Why:** An SEU can push a one-hot/encoded FSM into an illegal state. Safety FSMs need a
`default` that drives a safe state and a guaranteed path back to a known-good state — never a
`full_case` that lets illegal states latch. (Builds on FSM-3; required for ISO 26262 / DO-254.)

❌ **Bad** — no recovery; illegal state hangs
```systemverilog
unique case (st) IDLE:...; RUN:...; endcase   // illegal state has no exit
```

✅ **Golden** — explicit safe default and recovery
```systemverilog
always_comb begin
  nxt = SAFE;                      // default → safe state every cycle
  case (st)
    IDLE: nxt = go ? RUN : IDLE;
    RUN:  nxt = done ? IDLE : RUN;
    SAFE: nxt = clear ? IDLE : SAFE;   // reachable recovery
    default: nxt = SAFE;               // any illegal/SEU state → SAFE
  endcase
end
```

🔍 **Verify:** synth keeps all states incl. SAFE; no `full_case` pragma; `report_drc` clean.

---

## SAF-4 — Add parity/CRC on critical control & interconnect words

**Why:** Beyond memories, safety designs protect control buses and CDC payloads with parity
or CRC so a corrupted word is detected, not acted on. Generate at the source register, check
at the destination, and raise a fault. (DO-254 / ISO 26262 diagnostic coverage)

✅ **Golden** — parity-protected control word
```systemverilog
always_ff @(posedge clk) {par_q, ctrl_q} <= {^ctrl_d, ctrl_d};   // even parity
always_ff @(posedge clk) fault <= (^{par_q,ctrl_q}) ;            // !=0 → corruption
```

🔍 **Verify:** fault path exists in sim (inject a flip → `fault` asserts); no latches.

---

## SAF-5 — Do not disable SEU scrubbing assumptions in RTL; keep config registers resettable

**Why:** Device-level SEU correction (configuration scrubbing) restores the bitstream
transparently, but *user-state* (FFs/BRAM) is yours to protect (SAF-1/2/4). Ensure
safety-critical control registers have a defined reset so a recovered system reaches a known
state. (WP462 SEU; UG1387 reset-on-control-registers)

✅ **Golden:** safety control/status FFs use a synchronous reset to a safe value (see reset.md
RST-1); datapath bulk regs may stay unreset, but supervisory state must be resettable.

🔍 **Verify:** `report_design_analysis -control_sets`; confirm supervisory regs have reset.

---

## Self-review checklist

- [ ] Safety-critical memories use ECC (UltraRAM built-in / XPM ECC); err flags wired to a fault FSM
- [ ] TMR / duplicate logic and voters marked `DONT_TOUCH` (survive synthesis)
- [ ] Safety FSMs have a safe `default` state and a reachable recovery path; no `full_case`
- [ ] Critical control / CDC words carry parity or CRC with a checked fault output
- [ ] Supervisory control/status registers have a defined reset to a safe value
