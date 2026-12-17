# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Interface & Handshake Coding Guidelines (AXI / ready-valid)

Sources: UG949 *Control Signals and Control Sets*; AXI protocol (ARM IHI 0022) ready/valid
rules; UG1037 *AXI Reference*. Almost every Versal application moves data over AXI4,
AXI4-Lite, or AXI4-Stream. Getting the ready/valid handshake wrong causes deadlock, dropped
data, or timing failures on the handshake combinational paths. Inline ❌/✅ + verify.

---

## IF-1 — Never make `valid` depend combinationally on `ready` (and avoid the reverse)

**Why:** If `valid` is a function of `ready` *and* `ready` is a function of `valid`, you
create a combinational loop / protocol violation. `valid` must assert based on the
producer's own state and stay asserted until `ready & valid`. (AXI handshake rule)

❌ **Bad** — valid driven by ready
```systemverilog
assign m_valid = s_ready & have_data;   // valid must NOT depend on downstream ready
```

✅ **Golden** — valid from local state only; data held until accepted
```systemverilog
assign m_valid = have_data;             // independent of m_ready
// transfer happens when both are high:
wire fire = m_valid & m_ready;
always_ff @(posedge clk)
  if (rst) have_data <= 1'b0;
  else if (load_new) have_data <= 1'b1;
  else if (fire)     have_data <= 1'b0;
```

🔍 **Verify:** no combinational loop warnings; `report_cdc`/`report_drc` clean; in sim,
`valid` never deasserts before `ready`.

---

## IF-2 — Hold payload stable while `valid` is high until the transfer fires

**Why:** AXI requires that once `valid` is asserted, neither `valid` nor the payload may
change until the handshake completes (`valid & ready`). Changing data mid-handshake drops
or corrupts beats. (AXI rule)

❌ **Bad** — data updated every cycle regardless of acceptance
```systemverilog
always_ff @(posedge clk) m_data <= next_data;   // changes even while stalled
assign m_valid = have_data;
```

✅ **Golden** — payload frozen until fire
```systemverilog
always_ff @(posedge clk)
  if (load_new && !have_data) m_data <= next_data;  // load only when slot free
```

🔍 **Verify:** protocol checker / sim assertion: `valid && !ready |=> $stable(m_data) && valid`.

---

## IF-3 — For full-throughput pipelining, use a skid (register-slice) buffer

**Why:** Registering `valid`/`ready`/data to break a timing-critical handshake path naively
loses throughput or violates the protocol. A 2-deep skid buffer registers both directions
and sustains one-transfer-per-cycle. (AXI register slice pattern)

✅ **Golden** — minimal skid buffer
```systemverilog
logic        full;
logic [W-1:0] skid;
assign s_ready = !full;                       // can accept when not full
assign m_valid = full | s_valid;
assign m_data  = full ? skid : s_data;
always_ff @(posedge clk)
  if (rst) full <= 1'b0;
  else begin
    if (s_valid && s_ready && m_valid && !m_ready) begin
      full <= 1'b1; skid <= s_data;           // downstream stalled → capture
    end else if (m_valid && m_ready) full <= 1'b0;
  end
```
For standard interfaces prefer the AXI Register Slice IP or `XPM_FIFO` (FWFT) instead of rolling your own.

🔍 **Verify:** throughput = 1 beat/cycle in sim under continuous valid/ready; the handshake
path is registered (improved WNS on that path post-route).

---

## IF-4 — AXI4-Lite: keep it simple, one outstanding, decode cleanly

**Why:** AXI4-Lite has no bursts and typically one outstanding transaction. Over-engineering
it (deep pipelines, reordering) wastes area and invites protocol bugs. Use a small FSM:
idle → addr → data → resp. (UG1037)

✅ **Golden pattern:** register `AWADDR`/`WDATA` on accept, drive `BVALID` after the write
commits, `RVALID` after the read mux settles; never assert `*READY` combinationally on the
opposite channel's `*VALID` in a way that creates a loop.

🔍 **Verify:** AXI protocol checker (sim) passes; `report_drc` clean.

---

## Self-review checklist

- [ ] `valid` depends only on producer state, never combinationally on `ready`
- [ ] Payload and `valid` are held stable until `valid & ready` fires
- [ ] Timing-critical handshakes use a skid/register-slice (or AXI Register Slice IP / XPM_FIFO)
- [ ] AXI4-Lite uses a simple idle→addr→data→resp FSM, one outstanding
- [ ] No combinational loops across the handshake; protocol checker passes in sim
