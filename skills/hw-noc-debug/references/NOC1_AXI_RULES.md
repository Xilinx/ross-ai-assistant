<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# NoC1 AXI Transaction Rules

The rules a NoC1 (Versal Gen1, for example VC1902) NMU or NSU checks on every AXI-MM transaction.
Use this table to list every rule a transaction breaks, and to check a proposed fix.

Source: sys-dbg-util `sys_dbg_util/data/NoC1-error-handling.csv`, categories "AXI Rules", "Xilinx Rules" and "Xilinx Rules Info".
The Rule text column is the CSV Description, copied as written.
NoC2 devices have their own rule file (`NoC2-error-handling.csv`). This table is for NoC1 only.

## Units

- `axsize` is log2 of the bytes per beat: 2 = 4 B (32-bit), 3 = 8 B, 4 = 16 B (128-bit), 5 = 32 B, 6 = 64 B.
- `axlen` is beats minus 1. Total bytes = (`axlen` + 1) x 2^`axsize`.
- A slave's data width in `axsize` terms: 32-bit = 2, 64-bit = 3, 128-bit = 4.
- Modifiable means AxCACHE bit 1 is set (`axcache` 0x2, 0x3, 0x6, ...). Non-modifiable means bit 1 is clear (`axcache` 0x0).
- `axburst`: 0 = FIXED, 1 = INCR, 2 = WRAP. Exclusive means AxLOCK = 1.

## Rule table

ISR bits are `REG_ISR` bit positions, read / write. The family is the ISR bit name without `_rd`/`_wr`.

| ID | Unit | Burst | ISR family | ISR bits rd / wr | Severity | Rule text (broken when) |
|----|------|-------|------------|------------------|----------|-------------------------|
| 3a | NMU | AnyBurstType | `axi_rules` | 0 / 16 | Fatal | Burst cross 4K boundary |
| 3b | NMU | INCR | `axi_rules` | 0 / 16 | Fatal | AXI3: AxLen > 15 |
| 3c | NMU | FIXED | `axi_rules` | 0 / 16 | Fatal | AxLen > 15 |
| 3d | NMU | WRAP | `axi_rules` | 0 / 16 | Fatal | AxLen != 1, 3, 7, 15 |
| 3e | NMU | WRAP | `axi_rules` | 0 / 16 | Fatal | start address unaligned to AxSize |
| 3f | NMU | EXCLUSIVE | `axi_rules` | 0 / 16 | Fatal | Total number of byte is not power of 2 (1,2,4,8,16,32,64,128)B |
| 3g | NMU | EXCLUSIVE | `axi_rules` | 0 / 16 | Fatal | AxLen > 15 |
| 4a | NMU | FIXED | `xlx_rules` | 1 / 17 | Fatal | For FIXED, Axsize > 4 |
| 4b | NMU | FIXED | `xlx_rules` | 1 / 17 | Fatal | For FIXED, DST to DDRMC |
| 4c | NMU | WRAP | `xlx_rules` | 1 / 17 | Fatal | For WRAP, WRAP Read with total size != 32B or 64B For WRAP, WRAP write with total size != 64B |
| 4d | NMU | WRAP | `xlx_rules` | 1 / 17 | Fatal | For WRAP, WRAP Read/write with AxSize != 2, 3, 4 |
| 4e | NMU | EXCLUSIVE | `xlx_rules` | 1 / 17 | Fatal | Any Exclusive Access with AxBurst != INCR |
| 4f | NMU | AXI STREAM | `xlx_rules` | 1 / 17 | Fatal | AXI Stream Access, change TID not in 64B boundary without TLAST |
| 4g | NMU | AXI STREAM | `xlx_rules` | 1 / 17 | Fatal | AXI Stream Access, change TDEST not in 64B boundary without TLAST |
| 11a | NMU | INCR | `xlx_infos` | 2 / 18 | Non-fatal | For non-modifiable transaction, if AxSizeMaster > AxSizeNoC(128), NMU is forced to downsize. |
| 11b | NMU | INCR | `xlx_infos` | 2 / 18 | Non-fatal | For non-modifiable transaction targeted to DDRMC, if AxSizeMaster < AxSizeNoC(4), NMU is forced to upsize to AxSizeMC(4). |
| 11c | NMU | INCR | `xlx_infos` | 2 / 18 | Non-fatal | For non-modifiable INCR burst transaction, when there is programmable-chop applied |
| 11d | NMU | EXCLUSIVE | `xlx_infos` | 2 / 18 | Non-fatal | Any Exclusive Access larger than programmable chop size. (Exclusive Access won't be chopped) |
| 11e | NMU | EXCLUSIVE | `xlx_infos` | 2 / 18 | Non-fatal | Exclusive Access with AxLen > 0 and AxSize < 4 for DDRMC (refer to AXI support and restrictions section) |
| 11f | NMU | FIXED | `xlx_infos` | 2 / 18 | Non-fatal | For non-modifiable FIXED burst transaction, when there is programmable-chop applied |
| 3a | NSU | EXCLUSIVE | `axi_rules` | 0 / 12 | Fatal | AXI3: Any Exclusive Access that requires downsize chopping TotalSize 128B, InterfaceWidth 4B AxSize3, AxLen15 AxSize4, AxLen7 |
| 4a | NSU | FIXED | `xlx_rules` | 1 / 13 | Fatal | FIXED: AxSize(NPP) > AxWidth (Slave) |
| 4b | NSU | WRAP | `xlx_rules` | 1 / 13 | Fatal | WRAP: AxSize(NPP) > AxWidth (Slave) *AxWidth is 2 or 3 |
| 10a | NSU | INCR | `xlx_infos` | 2 / 14 | Non-fatal | For non-modifiable transaction, if AxSizeNoC(narrow_transfer from master) > AxSizeSlave, NSU is forced to downsize. |

Fatal rules stop the transaction at that unit (DECERR). A transaction stopped at the NMU never reaches the NSU, so an NSU rule it also breaks shows up only after the NMU rule is fixed.
Non-fatal rules let the transaction continue, resized or chopped, and still latch an error.

## Legal transaction, by burst type

A transaction is legal only when it passes every line for its burst type and the "Any burst" line.
These lines restate the table; the IDs point back to it.

- **Any burst:** does not cross a 4 KB boundary (3a). The address decodes to a slave (otherwise `addr_map_*`).
- **INCR:** AXI3 masters keep `axlen` <= 15 (3b). A non-modifiable INCR is resized or chopped when `axsize` > 4 (11a), when `axsize` < 4 to DDR (11b), when it is longer than the NMU chop size (11c), or when `axsize` is wider than the slave (NSU 10a). AxCACHE[1] = 1 clears all four.
- **FIXED:** `axlen` <= 15 (3c), `axsize` <= 4 (NMU 4a), `axsize` <= the slave width (NSU 4a), destination is not DDR (4b). A FIXED burst is never resized, so AxCACHE does not help 4a. A non-modifiable FIXED burst longer than the chop size is chopped (11f).
- **WRAP:** `axlen` in {1, 3, 7, 15} (3d), address aligned to 2^`axsize` (3e), `axsize` in {2, 3, 4} (4d), `axsize` <= the slave width when the slave is 32- or 64-bit (NSU 4b), total bytes 64 for a write and 32 or 64 for a read (4c). Legal writes: (`axlen`, `axsize`) = (15, 2), (7, 3), (3, 4). Legal 32 B reads add (7, 2), (3, 3), (1, 4).
- **Exclusive (AxLOCK = 1):** INCR only (4e), total bytes a power of 2 up to 128 (3f), `axlen` <= 15 (3g). It is not chopped (11d), and to DDR with `axlen` > 0 and `axsize` < 4 it is modified (11e). An exclusive access that the NSU would have to downsize and chop is dropped (NSU 3a).
