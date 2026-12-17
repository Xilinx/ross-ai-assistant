# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Memory (Block RAM / UltraRAM) Coding Guidelines (Versal)

Sources: UG901 *Single-Port/Simple-Dual-Port Block RAM* templates (write-first/read-first/
no-change), *RAM HDL Coding Techniques*, `RAM_STYLE`; UG1387/UG949 *Scenarios Preventing
Block RAM Output Register Inference*, *Performance Considerations When Implementing RAM*,
*Checking for Reset Signals on the Address/Read-Data Registers*, *Checking for Multi-Fanout
on the Output of Read Data Registers*. Inline ❌/✅ Verilog + verify-Tcl per guideline.

---

## MEM-1 — Use a synchronous read with a registered address (no async read)

**Why:** Block RAM and UltraRAM have **synchronous** read ports. An asynchronous read
(`assign dout = ram[addr];`) cannot map to BRAM/URAM and falls back to distributed LUTRAM
or registers — exploding area for anything large. Always read inside a clocked process.
(UG901: RAM templates)

❌ **Bad** — asynchronous read → forced to LUTRAM/fabric
```systemverilog
logic [15:0] ram [0:1023];
always_ff @(posedge clk) if (we) ram[addr] <= di;
assign dout = ram[addr];                 // async read: not a BRAM
```

✅ **Golden** — synchronous read (write-first, recommended single-port template `rams_sp_wf`)
```systemverilog
logic [15:0] ram [0:1023];
logic [15:0] dout;
always_ff @(posedge clk)
  if (en) begin
    if (we) begin ram[addr] <= di; dout <= di; end   // write-first
    else                            dout <= ram[addr];
  end
```

🔍 **Verify:** the array maps to BLOCKRAM, not LUTRAM:
```tcl
puts "BRAM: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.BRAM.*}]] LUTRAM: [llength [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ CLB.LUTRAM.*}]]"
```

---

## MEM-2 — Add the output (read-data) register to hit BRAM/URAM speed

**Why:** The BRAM/URAM output register (the optional second pipeline stage) is required for
high-Fmax operation, and is **mandatory** for UltraRAM cascades. Without it, synthesis maps
to a slow BRAM mode (or cannot use URAM). Add one pipeline register on the read data.
(UG1387/UG949: *Scenarios Preventing Block RAM Output Register Inference*; *Performance
Considerations When Implementing RAM*)

❌ **Bad** — single read stage, no output register
```systemverilog
always_ff @(posedge clk)
  if (en) rd <= ram[addr];
assign dout = rd;                         // no BRAM output-reg stage
```

✅ **Golden** — second pipeline stage = BRAM/URAM output register
```systemverilog
logic [15:0] rd, rd_q;
always_ff @(posedge clk) begin
  if (en) rd <= ram[addr];                // BRAM array read
  rd_q <= rd;                             // output register stage
end
assign dout = rd_q;
```

🔍 **Verify:** the BRAM has its output register enabled:
```tcl
foreach b [get_cells -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}] { puts "$b DOA_REG=[get_property -quiet DOA_REG $b] DOB_REG=[get_property -quiet DOB_REG $b]" }
```

---

## MEM-3 — Do not reset the address or read-data registers

**Why:** A reset on the address register or the read-data/output register prevents the
register from packing into the BRAM/URAM primitive, forcing extra fabric registers and
killing performance. Leave RAM pipeline registers unreset. (UG1387/UG949: *Checking for
Reset Signals on the Address/Read-Data Registers*)

❌ **Bad** — reset on the read-data/output register
```systemverilog
always_ff @(posedge clk)
  if (rst)     rd_q <= '0;                // blocks BRAM output-reg packing
  else if (en) rd_q <= ram[addr];
```

✅ **Golden** — enable only, no reset on RAM pipeline regs
```systemverilog
always_ff @(posedge clk)
  if (en) rd_q <= ram[addr];              // packs into BRAM/URAM output register
```

🔍 **Verify:** no fabric FFs feeding/after the BRAM data pins (clean packing):
```tcl
puts "BRAM out-reg packed if no REGISTER.SDR cells on rd_q path"; get_cells -hier -filter {NAME =~ *rd_q* && PRIMITIVE_TYPE =~ REGISTER.*}
```

---

## MEM-4 — Choose the write mode explicitly; pick UltraRAM for deep memories

**Why:** Write-first / read-first / no-change change both behavior and achievable Fmax.
Use the documented template for the mode you need (write-first is the general recommended
default). For very deep/wide memories (≥ a few Mb), code for **UltraRAM**: both ports on the
**same clock**, output register required, no reset on data (URAM has no settable SRVAL — only a
`0` reset value is supported). In **true-dual-port** URAM only **NO_CHANGE** mode is supported,
and you must never read and write the same address in the same cycle (RTL and post-synth sim
can otherwise differ). To fully pipeline a multi-URAM deep RAM, add **(rows + columns)** output
registers in RTL — synthesis does not insert them for you.
(UG901: *Inferring UltraRAM in Vivado Synthesis*; UG1387: URAM coding)

❌ **Bad** — read-first written but write-first intended (functional mismatch)
```systemverilog
always_ff @(posedge clk)
  if (en) begin
    dout <= ram[addr];                    // read OLD data first ...
    if (we) ram[addr] <= di;              // ... but design expected NEW data
  end
```

✅ **Golden** — explicit write-first (returns the just-written data)
```systemverilog
always_ff @(posedge clk)
  if (en) begin
    if (we) ram[addr] <= di;
    dout <= we ? di : ram[addr];          // write-first: NEW data on write
  end
```

For UltraRAM, additionally:
```systemverilog
(* ram_style = "ultra" *) logic [71:0] uram [0:8191];   // force URAM mapping
```

The `ram_style` value must be a literal. `(* ram_style = RAM_STYLE *)` driven by a
`parameter string` fails elaboration (`[Synth 8-281] expression must be of a packed type`).
For a selectable style, declare the array once per `generate if` branch, each with a literal
attribute.

🔍 **Verify:** mode and style mapped as intended:
```tcl
foreach b [get_cells -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}] { puts "$b RAM_MODE=[get_property -quiet RAM_MODE $b]" }; puts "URAM: [llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.URAM.*}]]"
```

---

## MEM-5 — Register and replicate high read-data fan-out; one driver per consumer group

**Why:** A BRAM read-data bus feeding many destinations creates a high-fanout net from the
RAM output, hurting timing. Register the read data and let the tool replicate, or manually
duplicate the read-data register per consumer cluster. Apply `max_fanout` only on **local**,
medium/low-fanout registers inside the hierarchy — AMD advises **against** `max_fanout` on
**global** high-fanout nets, where it produces sub-optimal replication. (UG1387/UG949:
*Checking for Multi-Fanout on the Output of Read Data Registers*; UG901 v2026.1: *MAX_FANOUT*)

❌ **Bad** — single read-data register fanning out everywhere
```systemverilog
always_ff @(posedge clk) rd_q <= ram[addr];
// rd_q drives 200+ loads across the chip → high-fanout, poor timing
```

✅ **Golden** — registered read data, replication allowed
```systemverilog
(* max_fanout = 64 *) logic [15:0] rd_q;   // local read-data reg (recommended use)
always_ff @(posedge clk) rd_q <= ram[addr];   // tool replicates rd_q per region
```

🔍 **Verify:** worst read-data fan-out is bounded after synth:
```tcl
report_high_fanout_nets -max_nets 20 -file vivado_agentic_ai_reports/versal-rtl-coding-guidelines/hfn.rpt
```

---

## MEM-6 — Bound deep-RAM cascade depth with CASCADE_HEIGHT

**Why:** When a RAM is larger than one block RAM/URAM, Vivado cascades several primitives.
A long cascade chain adds mux/routing delay and can hurt Fmax. `CASCADE_HEIGHT` bounds the
chain length (applies to **Versal** and UltraScale block RAM and URAM); a smaller value
trades area/power for speed, and `0` or `1` disables cascading. Set it when a deep RAM sits
on a critical path. (UG901 v2026.1: *CASCADE_HEIGHT*)

❌ **Bad** — deep RAM left to the default cascade, long chain on a fast path
```systemverilog
logic [31:0] big_ram [0:32767];                       // long default cascade
```

✅ **Golden** — bound the cascade for timing
```systemverilog
(* cascade_height = 4 *) logic [31:0] big_ram [0:32767];   // shorter chain, better Fmax
```

🔍 **Verify:** cascade height matches intent after synth:
```tcl
foreach b [get_cells -quiet -hier -filter {PRIMITIVE_TYPE =~ BLOCKRAM.*}] { puts "$b CASCADE_HEIGHT=[get_property -quiet CASCADE_HEIGHT $b]" }
```

---

## Self-review checklist

- [ ] Reads are synchronous (clocked), never `assign dout = ram[addr]`
- [ ] An output/read-data pipeline register is present (mandatory for URAM)
- [ ] No reset on address or read-data/output registers
- [ ] Write mode (write-first/read-first/no-change) is explicit and matches intent
- [ ] UltraRAM: both ports same clock; TDP uses NO_CHANGE; deep URAM pipelined by (rows + columns)
- [ ] Deep/wide memories use `ram_style="ultra"`; LUTRAM count is ~0 for large arrays
- [ ] `ram_style` is a literal string, not a parameter (parameterized attributes fail elaboration)
- [ ] Deep RAMs on a critical path bound the cascade with `cascade_height`
- [ ] High read-data fan-out is registered and bounded (`max_fanout` local-only / replication)
