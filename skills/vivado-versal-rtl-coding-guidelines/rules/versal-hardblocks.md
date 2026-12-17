# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Versal Hard-Block Interface Coding Guidelines

Sources: UG1387 *Versal Architecture*; PG313 (NoC), PG358/UG1273 (AI Engine), PG353 (GT),
PG347 (DDRMC), PG346/CPM. Versal moves most high-bandwidth traffic through hard blocks —
the programmable NoC, AI Engine array, integrated DDRMC, GTs, and CPM/PCIe. Your fabric RTL
should *interface cleanly* to these blocks, not reimplement them. This file covers the RTL
conventions at the boundary. Debugging the hard blocks on hardware is out of scope for this
skill.

---

## HB-1 — NoC traffic: standard AXI4 at the NMU/NSU boundary, no custom flow control

**Why:** The programmable NoC presents AXI4 (and AXI4-Stream for some paths) at its
NMU/NSU master/slave units. Drive it with protocol-correct AXI (see rules/interfaces.md);
the NoC handles QoS, arbitration, and routing. Do not invent sideband flow control or assume
fixed latency — NoC latency is variable. (PG313)

❌ **Bad** — custom sideband flow control + fixed-latency assumption
```systemverilog
assign noc_send = ~noc_busy_strap;       // invented handshake; ignores AXI ready
always_ff @(posedge clk) data_q <= mem[rd_addr + 3];  // assumes fixed NoC latency
```

✅ **Golden:** connect fabric masters via a compliant AXI4 interface; size bursts to the
configured NoC data width; tolerate variable latency with proper ready/valid backpressure
(IF-1..IF-3). Let NoC QoS (configured in IP, not RTL) manage bandwidth.

🔍 **Verify:** AXI protocol checker clean at the NMU boundary.

---

## HB-2 — AI Engine ↔ PL: AXI4-Stream with TLAST/TKEEP, respect the PLIO width/clock

**Why:** Data between the AI Engine array and PL crosses AXI4-Stream PLIO at a defined width
and clock. Framing (`TLAST`) and `TKEEP` must match the AIE graph's expectation, and the PL
stream clock must meet the PLIO constraint. Mismatched framing stalls or corrupts the graph.
(UG1273, PG358)

❌ **Bad** — no framing, wrong width, free-running (drops/corrupts the graph)
```systemverilog
assign aie_tdata = pl_data[31:0];   // width ≠ PLIO; no TLAST/TVALID/TREADY
```

✅ **Golden:** generate AXI4-Stream with correct `TDATA` width, `TVALID/TREADY` handshake
(IF-1..IF-3), and `TLAST` at frame boundaries matching the AIE graph; clock the PLIO at the
rate the AIE compiler reports.

🔍 **Verify:** stream protocol checker; AIE simulation/emulation matches frame counts.

---

## HB-3 — Integrated DDRMC: drive via the NoC AXI interface, don't hand-build a controller

**Why:** Versal DDR memory controllers are hard blocks reached through the NoC's AXI
interface. Author standard AXI masters; never infer a soft memory controller. Calibration,
refresh, and PHY are handled by the DDRMC. (PG347)

❌ **Bad** — inferring a soft DDR controller / bypassing the DDRMC
```systemverilog
// hand-rolled refresh/activate FSM driving DDR pins directly  → never do this
```

✅ **Golden:** standard AXI4 master to the DDRMC's NoC port; align addressing/burst to the
configured DDR geometry.

🔍 **Verify:** traffic completes with proper ready/valid backpressure.

---

## HB-4 — GTY/GTM transceivers: clean PCS/PMA boundary, no logic on raw serial

**Why:** GTs are configured via the transceiver wizard IP; your RTL connects to the parallel
PCS interface (TX/RX data, valid, clocks), not raw serial. Keep the user-clock domain RTL
clean and constrain the GT reference/user clocks properly. (PG353)

✅ **Golden:** register TX/RX parallel data in the GT user clock domain; CDC to the system
domain via XPM_FIFO/XPM_CDC (rules/cdc.md); do not place combinational logic between GT and
its required user logic where the wizard expects direct connection.

❌ **Bad** — combinational logic inserted on the GT parallel data / user clock path
```systemverilog
assign gt_txdata = scramble(raw) ^ mask;  // logic between user logic and GT wizard port
```

🔍 **Verify:** no logic between the user logic and the GT wizard ports; user-clock CDC uses XPM.

---

## HB-5 — PCIe/CPM: use the integrated block + bridge IP, AXI at the user side

**Why:** PCIe is an integrated hard block (CPM or PL PCIe). The user interface is AXI4 /
AXI4-Stream (via the DMA/Bridge subsystem). Author standard AXI; never attempt to build the
link layer in fabric. (PG346 / CPM docs)

❌ **Bad** — attempting link-layer / TLP handling in fabric
```systemverilog
// custom DLLP/TLP state machine in PL  → use the integrated block + bridge instead
```

✅ **Golden:** connect to the bridge/DMA AXI interfaces with correct ready/valid and
backpressure; keep config-space/BAR logic in the provided subsystem.

🔍 **Verify:** user-side AXI passes the protocol checker; no link-layer logic in fabric.

---

## Self-review checklist

- [ ] All hard-block boundaries use protocol-correct AXI4 / AXI4-Stream (see interfaces.md)
- [ ] No soft reimplementation of NoC, DDRMC, GT link layer, or PCIe link layer
- [ ] Variable hard-block latency tolerated via proper ready/valid backpressure
- [ ] CDC between hard-block user clocks and system clock uses XPM_CDC/XPM_FIFO
- [ ] AIE PLIO width/clock and TLAST framing match the AIE graph
