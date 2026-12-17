# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Packet & Network-Processing RTL Guidelines (Versal)

Sources: PG314 *Versal Integrated 100G Multirate Ethernet MAC (MRMAC)*; PG203 (CMAC);
VitisNetP4; UG949 high-fanout. Segments: **data center / Premium (SmartNIC, NIC offload,
OVS, NVMe-oF), 5G transport/fronthaul, networking, defense comms**. Apps: parsing,
classification, lookup, header edit, scheduling, encryption pipelines. Datapaths are very
wide (e.g. 512–2048 bit) at 100–400G+. Inline ❌/✅ + verify.

---

## PKT-1 — Use a segmented/AXI4-Stream packet bus with TKEEP + TLAST; honor backpressure

**Why:** Versal Ethernet (MRMAC/CMAC) presents packets as wide AXI4-Stream (or segmented LBUS)
with `TLAST` marking end-of-packet and `TKEEP` marking valid bytes in the final beat. Dropping
`TKEEP`/`TLAST` or ignoring `TREADY` corrupts framing or loses packets. (PG314; interfaces.md)
Do not add a "no-stall" or "never backpressure" mode that ties `TREADY` high or drops beats —
every pipeline stage must stall on `TREADY` low.

❌ **Bad** — assumes full-width beats, no end/keep
```systemverilog
always_ff @(posedge clk) data_q <= rx_data;   // no TLAST/TKEEP → can't find packet boundary
```

✅ **Golden** — proper packet beat handling
```systemverilog
wire fire = s_tvalid & s_tready;
always_ff @(posedge clk) if (fire) begin
  beat <= s_tdata;
  eop  <= s_tlast;                              // end of packet
  last_bytes <= s_tkeep;                        // valid-byte mask on final beat
end
assign s_tready = pipe_ready;                   // real backpressure
```

🔍 **Verify:** AXI-Stream protocol checker clean; no dropped/merged packets in sim under stalls.

---

## PKT-2 — Parse headers with a pipelined, fixed-offset extractor (not a deep combinational walk)

**Why:** Walking a packet to extract Eth/IP/TCP fields in one cycle creates a huge
combinational cone that fails timing at line rate. Pipeline the parser stage-per-header, slice
fields at fixed offsets in the wide beat, and carry metadata alongside the data. (TD-1; UG949)

❌ **Bad** — single-cycle multi-header parse
```systemverilog
always_comb begin ip = data[...]; tcp = f(ip,data); /* deep */ end
```

✅ **Golden** — staged parser with metadata pipeline
```systemverilog
always_ff @(posedge clk) begin
  s1_eth  <= data[111:0];                       // stage 1: Ethernet
  s2_ip   <= parse_ip(s1_data);                 // stage 2: IPv4
  s3_l4   <= parse_l4(s2_ip);                   // stage 3: TCP/UDP
  meta    <= {meta_pipe};                       // metadata travels with the beat
end
```

🔍 **Verify:** logic levels bounded (`report_design_analysis -logic_level_distribution`); timing met at line rate.

---

## PKT-3 — Implement lookups/CAM with BRAM/URAM hash or dedicated structures, not wide priority compares

**Why:** Exact/longest-prefix match over thousands of entries as a flat comparator tree is
huge and slow. Use a **hash table in BRAM/URAM**, a TCAM-emulation structure, or VitisNetP4 —
keep the match pipelined and the table in block memory. (memory.md MEM-1; UG949)

❌ **Bad** — N-entry parallel comparator
```systemverilog
for (i=0;i<4096;i++) if (key==tbl[i]) hit=i;   // 4096-way compare → unroutable
```

✅ **Golden** — hashed BRAM lookup, pipelined
```systemverilog
always_ff @(posedge clk) begin
  idx   <= hash(key);                           // stage 1
  entry <= cam_bram[idx];                       // stage 2 (BRAM sync read)
  hit   <= (entry.key == key_q); result <= entry.val;  // stage 3 verify
end
```

🔍 **Verify:** table maps to BRAM/URAM; match pipeline meets timing; no giant LUT comparator.

---

## PKT-4 — Edit headers (insert/strip/rewrite) with byte-aligned barrel shifts, registered

**Why:** Encap/decap (VXLAN, VLAN, MPLS, IPsec) shifts the payload by a header length. A
combinational barrel shifter across a 512–2048-bit bus is timing-critical — register it and
pipeline the shift/merge. (TD-1; rf-datapath RF-3 wide-bus)

✅ **Golden:** compute shift amount in one stage, apply a registered barrel shift in the next,
merge new header bytes with `TKEEP` fix-up; keep `TLAST`/metadata aligned.

🔍 **Verify:** shifted packets byte-correct in sim; `report_high_fanout_nets` clean on the wide bus.

---

## Self-review checklist

- [ ] Packet bus uses AXI4-Stream/segmented with `TLAST` (EOP) + `TKEEP` (byte enables); `TREADY` honored by every stage (no no-stall mode)
- [ ] Header parsing is pipelined at fixed offsets; metadata travels with the beat
- [ ] Lookups use hashed BRAM/URAM (or TCAM/VitisNetP4), not wide comparator trees
- [ ] Header insert/strip uses registered, pipelined barrel shifts; `TKEEP`/`TLAST` re-aligned
- [ ] Wide-bus control/valid registered and fanout-bounded (see RF-3); timing met at line rate
