# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# High-Speed Serial Protocol & Gearbox RTL Guidelines (Versal)

Sources: PG242 *JESD204C*; Aurora 64B66B (PG074); PG314/PG203 Ethernet; UG949 CDC. Segments:
**RF/data-converter links (JESD204B/C), aerospace/defense (Aurora, SRIO), data center
(Interlaken, Ethernet), broadcast (SDI)**. These connect a transceiver (GTY/GTM, see HB-4) to
fabric, where the recurring RTL job is **alignment, gearboxing, and elastic buffering** of the
parallel stream. Inline ❌/✅ + verify.

---

## HSIO-1 — Align the parallel word before use (comma/block alignment), don't process raw GT data

**Why:** Raw transceiver parallel output is not word/block aligned. 8B/10B links align on
**comma** characters; 64B/66B links (JESD204C, Aurora, Interlaken) align on **block sync
headers**. Processing before alignment yields garbage. Use the GT/IP alignment, then gate your
logic on an `aligned`/`lane_up` flag. (PG242 receiver alignment)

❌ **Bad** — consume GT data immediately
```systemverilog
always_ff @(posedge clk) sym <= gt_rxdata;     // not yet aligned → misframed
```

✅ **Golden** — wait for alignment, then process
```systemverilog
always_ff @(posedge clk)
  if (rx_aligned) word <= align_barrel(gt_rxdata, blk_offset);  // aligned word
// hold downstream FSM in reset until rx_aligned/lane_up
```

🔍 **Verify:** downstream logic enabled only after `aligned`; sim shows correct framing post-align.

---

## HSIO-2 — Cross the GT user clock to the system clock with an elastic/async FIFO

**Why:** The recovered/serial user clock is asynchronous (and rate-different) from the system
clock. Bridge with an **elastic buffer / async FIFO** (XPM_FIFO or the IP's elastic buffer),
which also absorbs ppm clock differences. Hand-rolled pointers get CDC and over/underflow
wrong. (PG242 elastic buffer; cdc.md, xpm-macros.md)

❌ **Bad** — register-cross a multi-bit word between async clocks
```systemverilog
always_ff @(posedge sys_clk) word_sys <= word_gt;   // multi-bit CDC → corruption
```

✅ **Golden** — elastic/async FIFO crossing
```systemverilog
xpm_fifo_async #(.READ_MODE("fwft"), .FIFO_WRITE_DEPTH(64)) u_eb (
  .wr_clk(gt_usr_clk), .rd_clk(sys_clk), .din(word_gt), .dout(word_sys), /* ... */ );
```

🔍 **Verify:** `report_cdc` clean; no over/underflow at line rate in sim; paired CDC XDC present.

---

## HSIO-3 — Gearbox width/rate changes explicitly and keep block boundaries intact

**Why:** Converting between transceiver width and protocol width (e.g. 32↔64, 64b/66b
gearbox) must preserve block/frame boundaries. Code the gearbox as an explicit, registered
accumulate-and-emit state machine; mismatched gearboxing slips the framing. (PG242 multiblock)

✅ **Golden:** registered gearbox FSM that accumulates input beats, emits aligned output words
on the right cadence, and exposes a `valid` that marks complete protocol words.

🔍 **Verify:** output word boundaries match protocol in sim; no bit slip over long runs.

---

## HSIO-4 — Deskew multiple lanes to a common boundary before merging

**Why:** Multi-lane links (JESD204 L>1, 100G/400G Ethernet, Aurora multi-lane) arrive with
inter-lane skew. **Deskew** all lanes to a common multiblock/alignment boundary (via the IP's
buffer) before combining; merging un-deskewed lanes scrambles the data. (PG242 lane alignment)

✅ **Golden:** align each lane into its own elastic buffer, wait for **all** `lane_up`, then
read all lanes on the common boundary; hold the combiner FSM in reset until all-lanes-aligned.

🔍 **Verify:** combined data correct in sim with injected per-lane skew; all-`lane_up` gate present.

---

## Self-review checklist

- [ ] Logic gated on `aligned`/`lane_up`; raw unaligned GT data never processed
- [ ] GT-user ↔ system clock crossing via elastic/async FIFO (XPM_FIFO), not register CDC
- [ ] Width/rate gearbox is an explicit registered FSM; block boundaries preserved
- [ ] Multi-lane links deskewed to a common boundary before merging (all-lanes-up gate)
- [ ] `report_cdc` clean; paired CDC XDC emitted (references/rtl-xdc-pairing.md)
