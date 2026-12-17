<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# QEMU target over GDB remote

Vitis ships `qemu-system-aarch64` (`<Vitis>/data/emulation/qemu/comp/qemu_edf/...`). Started with
`-M xlnx-zcu102 -gdb tcp:127.0.0.1:<port> -S`, it is a debug target XSDB reaches without a hw_server.
Verified with Vitis 2026.1 and 2026.2 XSDB.

## Connect

```tcl
gdbremote connect 127.0.0.1:<port>
targets
#   1  GdbClient (127.0.0.1:<port>)
#      2  p1
#         3  cortex-a53-arm-cpu apu-cpu[0] (Suspended)
#         ...
#         6  cortex-a53-arm-cpu apu-cpu[3] (Suspended)
targets 3                ;# APU core 0
catch {stop}             ;# sync the run state (see quirks)
```

## Symbols for a program loaded by someone else

```tcl
memmap -file /abs/path/app.elf     ;# symbols only; does not touch target memory
```

`dow` would also give symbols, but it reloads the program: initialized data goes back to the ELF's values and
the PC to the entry point. Use it only when asked to (re)load.

## Addresses: use the symbol table

```bash
nm app.elf | grep -w buffer         # 0000000000101428 B buffer
readelf -s app.elf | grep -w buffer
```

From XSDB itself, `exec nm <elf>` works too. Prefer these over `print &var`, whose output is easy to misread:
XSDB prints a pointer as its 8 bytes, low byte first, **in decimal**:

```
print &buffer     ;# &buffer   : 40 20 16 0 0 0 0 0   -> 0x28 0x14 0x10 -> 0x00101428
print &main       ;# &main     : 1053148              -> a function prints as one decimal number (0x1011dc)
```

Reading `40 20 16` as hex digits gives 0x162040, a valid-looking wrong address: reads and writes there succeed,
so nothing warns you (this is how a model failed two XMB memory items). Compute element and member addresses
yourself from the base: `buffer[3]` = base + 3 * 4; a struct member = base + index * sizeof + offset.

## Quirks

| Symptom | Cause | What to do |
|---|---|---|
| `connect -url TCP:<host>:<gdb port>` never returns | `connect` speaks the hw_server protocol, which a GDB server does not answer | `gdbremote connect <host>:<port>`; never `connect` to a GDB port |
| `gdbremote connect` refused / "Resource temporarily unavailable" | XSDB's `xrt_server` keeps the previous client's GDB connection for its ~10 s idle timeout | wait and retry |
| `con` → "Already running", `stop` → "Already stopped" | QEMU halted the CPUs on connect, XSDB still shows *Running* | `catch {stop}` once, then `state` |
| `fpga -state` → "No supported FPGA device found" | no PL / JTAG chain behind a GDB remote | unsupported on this target |
| `jtag targets` empty, no PMC / PSU / PL target | the GDB remote exposes only the CPUs | unsupported on this target |
| PS/PMU registers (e.g. `0xFFCA....`, `0xFF5E....`) → "Memory read error" | the model does not implement them | do not infer a value from the error |
| The core is halted after your session ends | QEMU keeps the CPU where the debugger left it | to leave it halted somewhere, stop it there before you finish |

## Exception levels

Without EL3 firmware the A53s start at EL1: read `cpsr` (bits [3:2] are the EL) and use the `_EL1` system
registers (`ESR_EL1`, `ELR_EL1`, `FAR_EL1`, `VBAR_EL1`).
