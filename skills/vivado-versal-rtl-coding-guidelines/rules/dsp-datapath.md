# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# DSP Datapath Building-Block Guidelines (FIR / FFT / CORDIC / Complex)

Sources: AM004 *Versal DSP58*; UG949 RAM/DSP performance; PG149/PG109 (FIR/FFT IP behavior).
Segments: **wireless & 5G (DFE, DPD, channel est, FEC front-ends), radar/EW (pulse
compression, beamforming), test & measurement, audio/SDR**. These apps decompose into a few
canonical DSP modules. This file gives the *coding patterns* that make them map cleanly to
DSP58 cascades and hit Fmax. Builds on dsp.md (DSP-1..4). Inline ❌/✅ + verify.

---

## DSPD-1 — Code FIR filters as DSP58 cascade chains (use cascade ports, full pipeline)

**Why:** A transposed/systolic FIR maps tap-per-DSP58 using the dedicated **cascade**
(`ACIN/ACOUT`, `PCIN/PCOUT`) paths — no fabric adder tree. Code the multiply-add so each tap
is a registered MAC and the accumulation chains through `PCOUT→PCIN`. (AM004; DSP-1)

❌ **Bad** — fabric adder tree across taps (no cascade, poor Fmax)
```systemverilog
always_ff @(posedge clk) begin
  for (i=0;i<NTAP;i++) acc = acc + coef[i]*x[i];   // one-cycle, fabric add tree
  y <= acc;
end
```

✅ **Golden** — pipelined systolic MAC chain (infers DSP58 cascade)
```systemverilog
genvar t;
generate for (t=0;t<NTAP;t++) begin : tap
  always_ff @(posedge clk) begin
    xr[t]  <= (t==0) ? x_in : xr[t-1];             // sample delay line
    p[t]   <= coef[t]*xr[t] + ((t==0)? '0 : p[t-1]); // registered MAC → PCIN/PCOUT cascade
  end
end endgenerate
assign y = p[NTAP-1];
```

🔍 **Verify:** DSP count ≈ taps, cascade used:
```tcl
puts "DSP:[llength [get_cells -hier -filter {PRIMITIVE_TYPE =~ ARITHMETIC.DSP.*}]] (≈ NTAP, cascaded)"
```

---

## DSPD-2 — Keep complex (I/Q) multiplies balanced; consider DSP58 complex/3-mult forms

**Why:** A complex multiply is 4 real mults + 2 adds (or the 3-mult form). Code I and Q with
**identical pipeline depth** so they stay aligned, and let each real product map to a DSP58.
Unbalanced I/Q paths rotate the constellation. (RF-2; AM004)

✅ **Golden** — balanced complex MAC
```systemverilog
always_ff @(posedge clk) begin
  ac <= ar*br; bd <= ai*bi; ad <= ar*bi; bc <= ai*br;  // 4 DSP58, same depth
  re <= ac - bd; im <= ad + bc;                        // aligned outputs
end
```

🔍 **Verify:** 4 (or 3) DSPs per complex mult; I/Q latency equal in sim.

---

## DSPD-3 — Pipeline CORDIC/iterative kernels one stage per iteration (no combinational unroll)

**Why:** CORDIC (rotations, atan2, magnitude, sin/cos) and other iterative kernels must be
**one registered stage per iteration** — a fully combinational unroll is a deep shift/add cone
that fails timing. (TD-1; UG949)

❌ **Bad** — combinational CORDIC unroll
```systemverilog
always_comb for (i=0;i<N;i++) {x,y,z} = rotate(x,y,z,i);  // N-deep cone
```

✅ **Golden** — pipelined CORDIC
```systemverilog
always_ff @(posedge clk) for (int i=0;i<N;i++) begin
  xs[i+1] <= xs[i] - (dir(zs[i])? -(ys[i]>>>i) : (ys[i]>>>i));
  ys[i+1] <= ys[i] + (dir(zs[i])? -(xs[i]>>>i) : (xs[i]>>>i));
  zs[i+1] <= zs[i] - atan_lut[i];                          // 1 stage / iteration
end
```

🔍 **Verify:** logic levels bounded; latency = N stages; timing met.

---

## DSPD-4 — FFT/large transforms: use the FFT IP or a pipelined radix, buffer in BRAM — don't infer a flat butterfly

**Why:** A multi-thousand-point FFT as flat combinational butterflies is unroutable. Use a
**pipelined/streaming radix** (or the FFT IP) with stage buffers in **BRAM/URAM** and twiddle
ROMs; map butterfly mults to DSP58. (PG109; memory.md, dsp.md)

✅ **Golden:** per-stage butterfly registered, inter-stage data in BRAM, twiddles in BRAM ROM,
DSP58 for the complex mult (DSPD-2). Prefer the FFT IP unless you need a custom transform.

🔍 **Verify:** BRAM for stage/twiddle storage, DSP for butterflies; no giant LUT/comb butterfly array.

---

## Self-review checklist

- [ ] FIR coded as registered systolic/transposed MAC chain → DSP58 cascade (≈ tap count)
- [ ] Complex (I/Q) multiplies balanced in depth; 3/4 real products map to DSP58
- [ ] CORDIC/iterative kernels pipelined one stage per iteration (no combinational unroll)
- [ ] FFT/large transforms use pipelined radix or IP; stage/twiddle storage in BRAM/URAM
- [ ] DSP count matches intent; multipliers not left in fabric (`use_dsp`); timing met
