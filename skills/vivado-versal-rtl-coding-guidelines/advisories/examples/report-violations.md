<!-- Copyright (C) 2026 AMD; SPDX-License-Identifier: MIT -->
# Versal RTL Design Advisories Report

**Design:** sh_top
**Part:** xcvc1902-vsva2197-2MP-e-S
**Generated:** 2026-10-09T21:31:16Z
**Inputs:** 9 source file(s); synthesized design: yes; placed design: no

## Gate: FAIL

8 HIGH, 4 MEDIUM, 2 LOW findings. The gate passes only with zero HIGH and zero MEDIUM findings.

| Status | Checks |
|---|---:|
| FINDING | 14 |
| PASS | 24 |
| SKIPPED | 3 |
| NOT_VERIFIED | 2 |

2 check(s) could not be verified with the inputs provided; they are listed under *Not verified* with what each one needs. NOT_VERIFIED is not a pass.

## Findings

### 1. [HIGH] VRDA-D1: Pattern detect coded as if/else instead of an equality expression

- **Location:** `sensor-hub/rtl/sh_dsp.v:36`
- **Category:** DSP inference
- **What was found:** Equality on 'acc' coded as if/else setting 'hit'.

**Current code:**

```verilog

    always @(posedge clk) begin
        if (acc == LIMIT)
            hit <= 1'b1;
        else
            hit <= 1'b0;
    end
```

**Why it matters:** The if/else form is not recognized as a pattern-detect candidate and is built in fabric.

**Fix:** Assign the comparison directly (det <= (p == PATTERN);) so synthesis can map it to the DSP58 PATTERNDETECT logic instead of fabric LUTs.

**Recommended pattern:**

```verilog
module mac_det (
    input  wire               clk,
    input  wire signed [26:0] a,
    input  wire signed [23:0] b,
    output reg  signed [57:0] acc,
    output reg                hit
);
    reg signed [50:0] prod;
    always @(posedge clk) begin
        prod <= a * b;
        acc  <= acc + prod;
        hit  <= (acc == 58'h0);
    end
endmodule
```

**Resolution guide:** `resolution/dsp-pattern-detect.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-D1; UG901: DSP block inference, pattern detect; AM004: Pattern detect logic

### 2. [HIGH] VRDA-C1: Complex multiply output not registered

- **Location:** `sensor-hub/rtl/sh_cplx.v:14`
- **Category:** DSPCPLX cascade
- **What was found:** Complex product 'pr' is formed combinationally with no output register.

**Current code:**

```verilog
    end

    assign pr = ar_d * br_d - ai_d * bi_d;
    assign pi = ar_d * bi_d + ai_d * br_d;
endmodule

```

**Why it matters:** An unregistered DSPCPLX output path is too long for typical Versal clock rates.

**Fix:** Register the DSPCPLX output (PREG) and add an output register in fabric; budget about 7 cycles of latency for an FFT butterfly instead of 5.

**Recommended pattern:**

```verilog
module cplx_comb (
    input  wire               clk,
    input  wire signed [17:0] ar, ai, br, bi,
    output reg  signed [36:0] pr, pi
);
    reg signed [17:0] ar_d, ai_d, br_d, bi_d;
    reg signed [36:0] pr_d, pi_d;
    always @(posedge clk) begin
        ar_d <= ar; ai_d <= ai; br_d <= br; bi_d <= bi;
        pr_d <= ar_d * br_d - ai_d * bi_d;
        pi_d <= ar_d * bi_d + ai_d * br_d;
        pr   <= pr_d;
        pi   <= pi_d;
    end
endmodule
```

**Resolution guide:** `resolution/dspcplx-output-register.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-C1; AM004: DSPCPLX; UG1344: DSPCPLX primitive (PREG_RE, PREG_IM)

### 3. [HIGH] VRDA-M5: True dual-port UltraRAM not coded as NO_CHANGE

- **Location:** `sensor-hub/rtl/sh_mem.v:18`
- **Category:** Memory inference
- **What was found:** True dual-port UltraRAM 'samples' port reads outside the no-write branch.

**Current code:**

```verilog
    always @(posedge clk) begin
        if (wea) samples[addra] <= dina;
        douta <= samples[addra];
    end
    always @(posedge clk) begin
        if (web) samples[addrb] <= dinb;
        doutb <= samples[addrb];
```

**Why it matters:** True dual-port UltraRAM only supports NO_CHANGE mode.

**Fix:** Read only when not writing on each port (NO_CHANGE) or set WRITE_MODE_A and WRITE_MODE_B to "no_change".

**Recommended pattern:**

```verilog
module uram_tdp (
    input  wire        clk,
    input  wire        wea, web,
    input  wire [11:0] addra, addrb,
    input  wire [71:0] dina, dinb,
    output reg  [71:0] douta, doutb
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk) begin
        if (wea) mem[addra] <= dina;
        else
            douta <= mem[addra];
    end
    always @(posedge clk) begin
        if (web) mem[addrb] <= dinb;
        else
            doutb <= mem[addrb];
    end
endmodule
```

**Resolution guide:** `resolution/uram-tdp-no-change.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-M5; UG901: UltraRAM inference capabilities

### 4. [HIGH] VRDA-M5: True dual-port UltraRAM not coded as NO_CHANGE

- **Location:** `sensor-hub/rtl/sh_mem.v:22`
- **Category:** Memory inference
- **What was found:** True dual-port UltraRAM 'samples' port reads outside the no-write branch.

**Current code:**

```verilog
    always @(posedge clk) begin
        if (web) samples[addrb] <= dinb;
        doutb <= samples[addrb];
    end

    (* ram_style = "block" *) reg [15:0] cal_tab [0:31];
    always @(posedge clk) begin
```

**Why it matters:** True dual-port UltraRAM only supports NO_CHANGE mode.

**Fix:** Read only when not writing on each port (NO_CHANGE) or set WRITE_MODE_A and WRITE_MODE_B to "no_change".

**Recommended pattern:**

```verilog
module uram_tdp (
    input  wire        clk,
    input  wire        wea, web,
    input  wire [11:0] addra, addrb,
    input  wire [71:0] dina, dinb,
    output reg  [71:0] douta, doutb
);
    (* ram_style = "ultra" *) reg [71:0] mem [0:4095];
    always @(posedge clk) begin
        if (wea) mem[addra] <= dina;
        else
            douta <= mem[addra];
    end
    always @(posedge clk) begin
        if (web) mem[addrb] <= dinb;
        else
            doutb <= mem[addrb];
    end
endmodule
```

**Resolution guide:** `resolution/uram-tdp-no-change.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-M5; UG901: UltraRAM inference capabilities

### 5. [HIGH] VRDA-T2: Debug cores or DONT_TOUCH on high-fanout nets during timing closure

- **Location:** `net tap_en`
- **Category:** Timing / constraints
- **What was found:** DONT_TOUCH on a net with fanout above 100

**Current code:**

```text
DONT_TOUCH net tap_en with fanout 128
```

**Why it matters:** Debug cores and DONT_TOUCH block the replication and optimization closure needs.

**Fix:** Remove debug cores before final timing closure, remove DONT_TOUCH from high-fanout nets, and set CLOCK_BUFFER_TYPE NONE on reset nets that should not get a global buffer.

**Recommended pattern:**

```verilog
module ctrl_bcast (
    input  wire         clk,
    input  wire         en_in,
    input  wire [127:0] d,
    output reg  [127:0] q
);
    reg en_r;
    always @(posedge clk) begin
        en_r <= en_in;
        if (en_r) q <= d;
    end
endmodule
```

**Resolution guide:** `resolution/debug-cores-closure.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-T2; UG908: Debug cores; UG912: DONT_TOUCH, CLOCK_BUFFER_TYPE

### 6. [HIGH] VRDA-B1: Cascaded, initialized block RAM not validated before hardware

- **Location:** `memory u_rom/lin_reg`
- **Category:** BRAM safety
- **What was found:** cascaded block RAM holding initial contents

**Current code:**

```text
16 cascaded RAMB36E5_INT cell(s) (u_rom/lin_reg*) with initial contents; CASCADE_ORDER_A FIRST/LAST/MIDDLE
```

**Why it matters:** Cascading combined with optimization of initialized RAM contents has caused hardware-only failures.

**Fix:** Before hardware, re-synthesize with CASCADE_HEIGHT 1 on the memory (RTL attribute or XDC property) and compare post-synthesis simulation of both netlists. If behavior changes, keep CASCADE_HEIGHT 1 and contact AMD support.

**Recommended pattern:**

```verilog
module coef_rom (
    input  wire        clk,
    input  wire [15:0] addr,
    output reg  [3:0]  dout
);
    (* cascade_height = 1 *) reg [3:0] coef [0:65535];
    initial $readmemh("coef.mem", coef);
    always @(posedge clk) dout <= coef[addr];
endmodule
```

**Resolution guide:** `resolution/bram-hardware-safety.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-B1; UG901: CASCADE_HEIGHT; UG912: CASCADE_HEIGHT; UG900: Post-synthesis simulation

### 7. [HIGH] VRDA-G1: Migrated design limited by carry chains on critical paths

- **Location:** `endpoints u_acc/ts_reg[*]`
- **Category:** UltraScale+ to Versal migration
- **What was found:** migrated design: failing setup paths through LOOKAHEAD8 cells
- **Also matches:** VRDA-A2 (same location, reported once)

**Current code:**

```text
slack -0.765 ns, 10 logic levels, 7 LOOKAHEAD8: u_acc/x_r_reg[0]/C -> u_acc/ts_reg[57]/D (62 failing endpoint(s) on u_acc/ts_reg[*])
```

**Why it matters:** Arithmetic depth that met timing with CARRY8 does not with LOOKAHEAD8.

**Fix:** Restructure the arithmetic on those paths; Versal carry chains need shorter arithmetic depth than the UltraScale+ design used.

**Recommended pattern:**

```verilog
module ts_counter (
    input  wire        clk,
    input  wire        tick,
    output reg  [63:0] ts
);
    reg [31:0] lo, hi;
    reg        wrap;
    always @(posedge clk) begin
        if (tick) lo <= lo + 32'd1;
        wrap <= tick && (lo == 32'hFFFF_FFFF);
        if (wrap) hi <= hi + 32'd1;
        ts <= {hi, lo};
    end
endmodule
```

**Resolution guide:** `resolution/migration-lookahead-paths.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-G1; UG1273: Migrating to Versal; UG949: Reducing logic levels

### 8. [HIGH] VRDA-G2: UltraScale+ primitives instantiated in Versal RTL

- **Location:** `sensor-hub/rtl/sh_legacy.v:10`
- **Category:** UltraScale+ to Versal migration
- **What was found:** UltraScale+ primitive DSP48E2 ('u_off') instantiated.

**Current code:**

```verilog
    output wire [47:0] mp
);
    DSP48E2 #(
        .AREG(1), .BREG(1), .MREG(1), .PREG(1),
        .USE_MULT("MULTIPLY")
    ) u_off (
        .CLK(clk),
```

**Why it matters:** UltraScale+ primitives are remapped or rejected on Versal, often with worse QoR.

**Fix:** Replace them with behavioral RTL, XPMs, or the Versal primitives so synthesis re-infers the Versal resources.

**Recommended pattern:**

```verilog
module mul_stage (
    input  wire        clk,
    input  wire [26:0] a,
    input  wire [17:0] b,
    output reg  [47:0] p
);
    reg [26:0] a_r;
    reg [17:0] b_r;
    reg [44:0] m_r;
    always @(posedge clk) begin
        a_r <= a;
        b_r <= b;
        m_r <= a_r * b_r;
        p   <= {{3{1'b0}}, m_r};
    end
endmodule
```

**Resolution guide:** `resolution/migration-usplus-primitives.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-G2; UG1273: Migrating to Versal; UG1344: Versal primitives

### 9. [MEDIUM] VRDA-D3: Conditional product negation expected to use the DSP58 NEGATE port

- **Location:** `sensor-hub/rtl/sh_dsp.v:42`
- **Category:** DSP inference
- **What was found:** Select between 'prod' and its negation.

**Current code:**

```verilog
    end

    always @(posedge clk) trim <= neg ? -prod : prod;

    (* use_dsp = "yes" *) reg [32:0] csum_dsp;
    always @(posedge clk) begin
        csum_dsp <= u + v;
```

**Why it matters:** The NEGATE port is not reliably inferred from behavioral code.

**Fix:** Instantiate DSP58 and drive its NEGATE port when the negation must be absorbed in the DSP; behavioral code builds the negation in fabric.

**Recommended pattern:**

```verilog
module neg_mac (
    input  wire        clk,
    input  wire        sub,
    input  wire [26:0] a,
    input  wire [23:0] b,
    output wire [57:0] y
);
    DSP58 #(
        .AREG(1), .BREG(1), .MREG(1), .PREG(1),
        .USE_MULT("MULTIPLY")
    ) u_mac (
        .CLK(clk),
        .A({7'd0, a}),
        .B(b),
        .NEGATE({2{sub}}),
        .OPMODE(9'b000000101),
        .ALUMODE(4'b0000),
        .P(y)
    );
endmodule
```

**Resolution guide:** `resolution/dsp-negate-port.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-D3; AM004: A, B, C, and D ports (NEGATE); UG1344: DSP58 primitive

### 10. [MEDIUM] VRDA-D8: Adder or accumulator forced into a DSP without a functional check

- **Location:** `sensor-hub/rtl/sh_dsp.v:44`
- **Category:** DSP inference
- **What was found:** 'csum_dsp' has use_dsp = "yes" but is only added or subtracted.

**Current code:**

```verilog
    always @(posedge clk) trim <= neg ? -prod : prod;

    (* use_dsp = "yes" *) reg [32:0] csum_dsp;
    always @(posedge clk) begin
        csum_dsp <= u + v;
        csum     <= csum_dsp;
    end
```

**Why it matters:** Adder-only DSP mapping has produced results that differ from RTL simulation.

**Fix:** Re-run post-synthesis functional simulation on that block. If results differ from RTL simulation, remove use_dsp = "yes" (adders default to fabric) or set use_dsp = "no", and report the mismatch to AMD support.

**Recommended pattern:**

```verilog
module sum33 (
    input  wire        clk,
    input  wire [31:0] u, v,
    output reg  [32:0] sum
);
    reg [32:0] sum_r;
    always @(posedge clk) begin
        sum_r <= u + v;
        sum   <= sum_r;
    end
endmodule
```

**Resolution guide:** `resolution/dsp-adder-mapping.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-D8; UG901: USE_DSP; UG900: Post-synthesis functional simulation

### 11. [MEDIUM] VRDA-S1: Counter increment placed after the wrap check instead of in else

- **Location:** `sensor-hub/rtl/sh_line_cnt.vhd:25`
- **Category:** Coding style
- **What was found:** Unconditional increment of 'cnt' follows its wrap check (no else).

**Current code:**

```vhdl
        cnt <= (others => '0');
      end if;
      cnt <= cnt + 1;
    end if;
  end process;

  line <= cnt;
```

**Why it matters:** The overriding assignment builds extra mux logic that is noticeably larger on Versal.

**Fix:** Move the increment into the else branch of the wrap check.

**Recommended pattern:**

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity line_counter is
  generic (MAX_COUNT : natural := 1079);
  port (
    clk  : in  std_logic;
    line : out unsigned(10 downto 0)
  );
end entity;

architecture rtl of line_counter is
  signal cnt : unsigned(10 downto 0) := (others => '0');
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if cnt = MAX_COUNT then
        cnt <= (others => '0');
      else
        cnt <= cnt + 1;
      end if;
    end if;
```

**Resolution guide:** `resolution/vhdl-counter-else.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-S1; UG901: HDL coding techniques (counters)

### 12. [MEDIUM] VRDA-S3: Control register with no initial value and no reset

- **Location:** `sensor-hub/rtl/sh_ctrl.v:14`
- **Category:** Coding style
- **What was found:** Control register 'frame_vld' has no reset branch and no initial value.

**Current code:**

```verilog
    localparam IDLE = 2'd0, CAP = 2'd1, DONE = 2'd2;
    reg [1:0] state;
    reg       frame_vld;

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
```

**Why it matters:** Without INIT or reset, synthesis is free to pick any power-up value.

**Fix:** Give the register an initial value or put it under reset; do not rely on the power-up value synthesis chooses.

**Recommended pattern:**

```verilog
module pkt_ctrl (
    input  wire clk,
    input  wire rst,
    input  wire start,
    input  wire busy_in,
    output reg  out_valid
);
    reg pkt_valid;
    always @(posedge clk) begin
        if (rst) pkt_valid <= 1'b0;
        else     pkt_valid <= start & ~busy_in;
    end
    always @(posedge clk) begin
        if (rst) out_valid <= 1'b0;
        else     out_valid <= pkt_valid;
    end
endmodule
```

**Resolution guide:** `resolution/reg-init-reset.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-S3; UG901: Register initialization; UG949: Resets

### 13. [LOW] VRDA-M9: Shallow memory forced into block RAM

- **Location:** `sensor-hub/rtl/sh_mem.v:25`
- **Category:** Memory inference
- **What was found:** 32-word memory 'cal_tab' forced to block RAM.

**Current code:**

```verilog
    end

    (* ram_style = "block" *) reg [15:0] cal_tab [0:31];
    always @(posedge clk) begin
        if (cal_we) cal_tab[cal_addr] <= cal_din;
        cal_dout <= cal_tab[cal_addr];
    end
```

**Why it matters:** A shallow memory in block RAM wastes a whole RAMB18/RAMB36.

**Fix:** Use ram_style = "distributed" (or MEMORY_PRIMITIVE "distributed") for shallow memories.

**Recommended pattern:**

```verilog
module coef_lut (
    input  wire        clk,
    input  wire        we,
    input  wire [4:0]  addr,
    input  wire [15:0] din,
    output reg  [15:0] dout
);
    (* ram_style = "distributed" *) reg [15:0] lut [0:31];
    always @(posedge clk) begin
        if (we) lut[addr] <= din;
        dout <= lut[addr];
    end
endmodule
```

**Resolution guide:** `resolution/shallow-ram-style.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-M9; UG901: RAM_STYLE

### 14. [LOW] VRDA-S6: FSM coded as a single clocked process

- **Location:** `sensor-hub/rtl/sh_ctrl.v:21`
- **Category:** Coding style
- **What was found:** State register 'state' is decoded and assigned in one clocked block.

**Current code:**

```verilog
            busy  <= 1'b0;
        end else begin
            case (state)
                IDLE: if (start) begin state <= CAP; busy <= 1'b1; end
                CAP:  if (last) state <= DONE;
                DONE: begin state <= IDLE; busy <= 1'b0; end
                default: state <= IDLE;
```

**Why it matters:** Separate next-state logic gives more reliable FSM extraction and encoding control.

**Fix:** Use a two- or three-process FSM (state register, next-state logic, output logic).

**Recommended pattern:**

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

**Resolution guide:** `resolution/fsm-process-style.md` (root cause, before/after code, validation Tcl)

**Reference:** VRDA-S6; UG901: Finite state machines

## Check status

| ID | Category | Severity | Status | Note |
|---|---|---|---|---|
| VRDA-D1 | DSP inference | HIGH | FINDING | 1 finding(s) |
| VRDA-D2 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D3 | DSP inference | MEDIUM | FINDING | 1 finding(s) |
| VRDA-D4 | DSP inference | MEDIUM | NOT_VERIFIED | needs designer intent; no evidence recorded |
| VRDA-D5 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D6 | DSP inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-D7 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D8 | DSP inference | MEDIUM | FINDING | 1 finding(s) |
| VRDA-D9 | DSP inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-D10 | DSP inference | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-C1 | DSPCPLX cascade | HIGH | FINDING | 1 finding(s) |
| VRDA-C2 | DSPCPLX cascade | MEDIUM | PASS | 0 DSPCPLX in RTL, 0 in the netlist |
| VRDA-C3 | DSPCPLX cascade | HIGH | PASS | checked in RTL; no matching code |
| VRDA-C4 | DSPCPLX cascade | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-C5 | DSPCPLX cascade | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-M1 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M2 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M3 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M4 | Memory inference | HIGH | PASS | checked in RTL; no matching code |
| VRDA-M5 | Memory inference | HIGH | FINDING | 2 finding(s) |
| VRDA-M6 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M7 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M8 | Memory inference | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-M9 | Memory inference | LOW | FINDING | 1 finding(s) |
| VRDA-A1 | Carry chain / arithmetic | HIGH | PASS | checked in RTL; no matching code |
| VRDA-A2 | Carry chain / arithmetic | MEDIUM | FINDING | same location reported under VRDA-G1 |
| VRDA-S1 | Coding style | MEDIUM | FINDING | 1 finding(s) |
| VRDA-S2 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S3 | Coding style | MEDIUM | FINDING | 1 finding(s) |
| VRDA-S4 | Coding style | MEDIUM | PASS | checked in RTL; no matching code |
| VRDA-S5 | Coding style | MEDIUM | PASS | 5 control sets |
| VRDA-S6 | Coding style | LOW | FINDING | 1 finding(s) |
| VRDA-S7 | Coding style | MEDIUM | SKIPPED | not applicable: no HLS C/C++ sources in the design |
| VRDA-S8 | Coding style | LOW | PASS | checked in RTL; no matching code |
| VRDA-T1 | Timing / constraints | HIGH | PASS | 0 hard-block cell(s); 0 failing path(s) at their interfaces |
| VRDA-T2 | Timing / constraints | HIGH | FINDING | 1 finding(s) |
| VRDA-T3 | Timing / constraints | MEDIUM | PASS | 0 clock(s) referenced by IO delays; 0 through tool-inserted buffers |
| VRDA-T4 | Timing / constraints | MEDIUM | NOT_VERIFIED | agent review |
| VRDA-T5 | Timing / constraints | MEDIUM | PASS | 0 net(s) above 10000 loads inspected; 0 reset net(s) flagged |
| VRDA-T6 | Timing / constraints | MEDIUM | PASS | 0 LOC-fixed register(s); 0 tool-inserted buffer(s) drive them |
| VRDA-B1 | BRAM safety | HIGH | FINDING | 1 finding(s) |
| VRDA-G1 | UltraScale+ to Versal migration | HIGH | FINDING | 1 finding(s) |
| VRDA-G2 | UltraScale+ to Versal migration | HIGH | FINDING | 1 finding(s) |

## Not verified

- **VRDA-D4** Fabric-only arithmetic without a use_dsp control: needs designer intent; no evidence recorded.
- **VRDA-T4** Wide buses causing routing congestion: agent review.

## Candidate review

15 automated candidate(s) reviewed: 15 confirmed, 0 rejected; 0 finding(s) added by manual review.

---
Generated by the vivado-versal-rtl-design-advisories skill. Advisory IDs (VRDA-xx) are stable; see each resolution guide for the full fix procedure.
