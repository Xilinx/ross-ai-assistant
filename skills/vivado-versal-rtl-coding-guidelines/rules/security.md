# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Security & Anti-Tamper RTL Guidelines (Versal)

Sources: UG901 `DONT_TOUCH`; UG1387/Versal security methodology. Segments that demand this:
**aerospace & defense**, **data center / Premium (crypto, KMS)**, **automotive (secure boot)**,
**networking (IPsec/MACsec)**. Cryptographic and key-handling RTL has the opposite goal of
normal QoR: the tool must **not** optimize, merge, or replicate secret-bearing logic in ways
that leak or weaken it. Inline ❌/✅ + verify.

---

## SEC-1 — Protect key/secret registers from optimization & merging (`DONT_TOUCH`)

**Why:** Synthesis may merge a key register with an equivalent net, replicate it across the
die (more leakage surface), or prune "unused" zeroization logic. Mark secret registers and
their clear logic `DONT_TOUCH` so they are preserved exactly as written. (UG901 `DONT_TOUCH`)

❌ **Bad** — key reg the tool may merge/replicate/prune
```systemverilog
logic [255:0] key_q;                      // unconstrained: may be duplicated or merged
always_ff @(posedge clk) if (load) key_q <= key_in;
```

✅ **Golden** — key path preserved
```systemverilog
(* dont_touch = "true" *) logic [255:0] key_q;
always_ff @(posedge clk)
  if (zeroize)   key_q <= '0;             // zeroization kept (not pruned)
  else if (load) key_q <= key_in;
```

🔍 **Verify:** key reg kept and not fanned out widely:
```tcl
puts "key cells:[llength [get_cells -hier key_q_reg*]] (kept, single copy)"
```

---

## SEC-2 — Guarantee zeroization actually clears secrets

**Why:** If the only consumer of a secret is later optimized away, the tool may decide the
clear is unnecessary, or leave stale copies in pipeline/holding registers. Drive every
secret-holding register (including shadow/pipeline copies) from the same `zeroize` and keep
them. Anti-tamper requires provable erase. (Security methodology)

✅ **Golden** — all secret stages clear together
```systemverilog
(* dont_touch = "true" *) logic [255:0] key_q, key_pipe;
always_ff @(posedge clk) begin
  if (zeroize) begin key_q <= '0; key_pipe <= '0; end   // every copy cleared
  else begin key_q <= key_in; key_pipe <= key_q; end
end
```

🔍 **Verify:** in sim, after `zeroize` all secret regs read 0; no extra unconstrained copies
exist (`get_cells -hier` shows only the intended registers).

---

## SEC-3 — Avoid data-dependent timing/branching on secrets (constant-time)

**Why:** Key-dependent early-exit or variable-latency paths leak secrets through timing side
channels. Cryptographic datapaths should take the same number of cycles regardless of key/
data values. (Side-channel hardening)

❌ **Bad** — secret-dependent early termination
```systemverilog
if (key_bit) extra_round();   // latency depends on the key → timing leak
```

✅ **Golden** — fixed-latency, mask instead of branch
```systemverilog
always_ff @(posedge clk) acc <= acc ^ (data & {WIDTH{key_bit}});  // constant-time select
```

🔍 **Verify:** pipeline latency is constant in sim across key values; no key on FSM/enable
that changes path length.

---

## SEC-4 — Isolate secure logic; don't let it share control sets / nets with untrusted logic

**Why:** Mixing secure and non-secure signals in the same control set or high-fanout net can
expose secrets to observation or fault injection. Keep secure-domain registers in their own
hierarchy (optionally with `KEEP_HIERARCHY`/`DONT_TOUCH`) for review and partition isolation.

✅ **Golden:** wrap the crypto core in its own module marked `(* keep_hierarchy = "yes" *)`;
do not share `zeroize`/`key` nets as generic enables elsewhere.

🔍 **Verify:** `report_design_analysis -hierarchical`; secure module boundary preserved;
secret nets do not fan into unrelated logic.

---

## Self-review checklist

- [ ] Key/secret registers and zeroization logic marked `DONT_TOUCH` (no merge/prune/replicate)
- [ ] Every secret-holding stage (incl. pipeline/shadow copies) is cleared by `zeroize`
- [ ] Crypto datapaths are constant-time; no key-dependent latency/branching
- [ ] Secure logic isolated in its own hierarchy; secret nets not reused as generic controls
- [ ] No secret on a high-fanout/shared control set that widens the leakage/fault surface
