# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# RTL ↔ XDC Pairing Reference

Many RTL guidelines are only *complete* when paired with a matching timing constraint. A
synchronizer, an async FIFO, or a slow control path will silently fail timing closure (or
worse, pass with a meaningless path) unless the RTL author also emits the companion XDC.
Whenever you generate RTL matching a row below, also generate the paired constraint and add
it to the design's `.xdc`. Single-line Tcl/XDC where shown.

Sources: UG903 *Using Constraints* (CDC, false path, multicycle, max_delay); UG949
*Constraining Clock Domain Crossings*; UG911/UG903 datapath-only `set_max_delay`.

---

## CDC 2-FF synchronizer → `set_max_delay -datapath_only`

**RTL (rules/cdc.md CDC-1):** `(* ASYNC_REG="TRUE" *)` 2-FF synchronizer.
**Paired XDC:** bound the crossing so place/route keeps the source→first-sync-FF short and
prevents false over-optimism. Use datapath-only so source clock skew is ignored.

```tcl
set_max_delay -datapath_only -from [get_clocks src_clk] -to [get_pins {u_sync/sync_ff_reg[0]/D}] 5.0
```
(Value ≈ destination clock period; tighten as needed.)

---

## Async FIFO / handshake bus → `set_max_delay` + `set_bus_skew`

**RTL (rules/cdc.md CDC-3, xpm-macros XPM-2):** XPM_FIFO async or gray-coded pointer bus.
**Paired XDC:** datapath-only max_delay on the gray pointer/data bus, plus bus skew so all
bits land within one destination period.

```tcl
set_max_delay -datapath_only -from [get_cells {u_fifo/wr_ptr_gray_reg[*]}] -to [get_cells {u_fifo/wr_ptr_sync_reg[*]}] 5.0; set_bus_skew -from [get_cells {u_fifo/wr_ptr_gray_reg[*]}] -to [get_cells {u_fifo/wr_ptr_sync_reg[*]}] 5.0
```
(XPM_FIFO/XPM_CDC carry internal CDC constraints via their scoped XDC — prefer them so you
don't hand-write these.)

---

## Genuinely slow control/config path → `set_multicycle_path`

**RTL:** a register updated rarely (config, status) whose downstream logic has multiple
cycles to settle. **Paired XDC:** relax with a multicycle path (setup N, hold N-1).

```tcl
set_multicycle_path 2 -setup -from [get_cells cfg_reg_reg[*]] -to [get_cells use_cfg_reg[*]]; set_multicycle_path 1 -hold -from [get_cells cfg_reg_reg[*]] -to [get_cells use_cfg_reg[*]]
```
Only when the protocol guarantees the slow update — never to mask a real violation.

---

## Static/quasi-static signal → `set_false_path`

**RTL:** reset-synchronizer output, mode strap, or truly static config that never needs a
timed capture. **Paired XDC:**

```tcl
set_false_path -from [get_cells mode_strap_reg] -to [get_cells {u_*/use_mode_reg*}]
```
Use sparingly; a false path tells the tool "never check this." Prefer max_delay if any
relationship exists.

---

## Asynchronous reset assertion → reset synchronizer + (optional) false_path on assert

**RTL (rules/reset.md):** async-assert/sync-deassert reset synchronizer. The *deassertion*
edge is timed by the synchronizer FFs; the *assertion* may be declared async.

```tcl
set_false_path -from [get_ports ext_arst_n] -to [get_cells {u_rst_sync/rst_sync_reg[*]}]
```

---

## Pairing summary

| RTL construct (rule) | Companion XDC |
|----------------------|---------------|
| 2-FF synchronizer (CDC-1) | `set_max_delay -datapath_only` source→first FF |
| Async FIFO / gray bus (CDC-3, XPM-2) | `set_max_delay -datapath_only` + `set_bus_skew` (or XPM scoped XDC) |
| Slow config path | `set_multicycle_path -setup/-hold` |
| Static strap / reset-sync output | `set_false_path` |
| Async reset input | `set_false_path` on assertion edge |

**Rule of thumb:** prefer XPM_CDC/XPM_FIFO (constraints built in) over hand-coded crossings +
hand-written XDC. When you must hand-code, never ship the RTL without its paired constraint.
