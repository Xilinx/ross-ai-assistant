# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Rule Library Index — Versal RTL Coding Guidelines

Load only the file(s) for the topic in scope. Each rule = **rule → why → ❌ bad / ✅ golden
Verilog → verify-Tcl**, with a self-review checklist at the end of every file.

| File | Topic | Rule IDs |
|------|-------|----------|
| [reset.md](reset.md) | Resets | RST-1 sync/no-mix · RST-2 reset-before-enable · RST-3 minimize reset · RST-4 polarity/no set+reset · RST-5 sync deassertion |
| [clocking.md](clocking.md) | Clocking | CLK-1 enable not gating · CLK-2 no fabric clocks · CLK-3 BUFGCE · CLK-4 simple enables · CLK-5 power gating |
| [memory.md](memory.md) | Block RAM / UltraRAM | MEM-1 sync read · MEM-2 output register · MEM-3 no reset on RAM regs · MEM-4 write mode/URAM · MEM-5 read-data fanout |
| [dsp.md](dsp.md) | DSP58 | DSP-1 full pipeline · DSP-2 single reset type · DSP-3 pattern detect · DSP-4 use_dsp control |
| [fsm.md](fsm.md) | State machines | FSM-1 structure · FSM-2 fsm_encoding · FSM-3 safe/default state |
| [cdc.md](cdc.md) | Clock-domain crossing | CDC-1 2-FF ASYNC_REG · CDC-2 no bus bit-sync · CDC-3 gray pointers · CDC-4 reset deassertion |
| [general.md](general.md) | General coding | GEN-1 no latch · GEN-2 width match · GEN-3 blocking/non-blocking · GEN-4 control sets · GEN-5 high-fanout · GEN-6 feedback loops · GEN-7 SV-safety idioms |
| [xpm-macros.md](xpm-macros.md) | XPM macros | XPM-1 memory · XPM-2 FIFO · XPM-3 CDC · XPM-4 library enable |
| [interfaces.md](interfaces.md) | AXI / ready-valid | IF-1 valid≠f(ready) · IF-2 stable payload · IF-3 skid buffer · IF-4 AXI-Lite FSM |
| [timing-driven.md](timing-driven.md) | Fmax-aware coding | TD-1 logic levels · TD-2 retiming-friendly · TD-3 SRL vs FF · TD-4 wide fan-in |
| [versal-hardblocks.md](versal-hardblocks.md) | Hard-block interfaces | HB-1 NoC · HB-2 AIE · HB-3 DDRMC · HB-4 GT · HB-5 PCIe/CPM |
| [safety-reliability.md](safety-reliability.md) | Functional safety / reliability | SAF-1 ECC mem · SAF-2 TMR DONT_TOUCH · SAF-3 safe-recovery FSM · SAF-4 parity/CRC · SAF-5 resettable supervisory |
| [security.md](security.md) | Security / anti-tamper | SEC-1 protect keys · SEC-2 zeroization · SEC-3 constant-time · SEC-4 isolate secure logic |
| [rf-datapath.md](rf-datapath.md) | RF & wide datapath | RF-1 RFdc SSR stream · RF-2 I/Q alignment · RF-3 wide-bus fanout · RF-4 gearbox FIFO |
| [streaming-video.md](streaming-video.md) | Video / image pipelines | VID-1 SOF/EOL framing · VID-2 line/frame buffers · VID-3 pipelined per-pixel · VID-4 video FIFO |
| [packet-processing.md](packet-processing.md) | Networking / packets | PKT-1 TKEEP/TLAST bus · PKT-2 pipelined parser · PKT-3 hashed lookup · PKT-4 header edit |
| [dsp-datapath.md](dsp-datapath.md) | DSP building blocks | DSPD-1 FIR cascade · DSPD-2 complex MAC · DSPD-3 CORDIC pipeline · DSPD-4 FFT |
| [high-speed-io.md](high-speed-io.md) | Serial protocol / gearbox | HSIO-1 alignment · HSIO-2 elastic FIFO · HSIO-3 gearbox · HSIO-4 lane deskew |

See [../references/segment-playbook.md](../references/segment-playbook.md) to route a market
segment → the rule files to load, [../references/ug-index.md](../references/ug-index.md) for the
topic → UG section map, [../references/rtl-xdc-pairing.md](../references/rtl-xdc-pairing.md) for
companion constraints, and [../references/rule-check-map.md](../references/rule-check-map.md) for
the rule → verify-check map.
