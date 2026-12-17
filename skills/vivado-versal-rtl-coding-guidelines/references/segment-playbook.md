# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AMD
# Versal Market-Segment → RTL Playbook (Router)

**Purpose:** whatever market segment the customer is in, this table routes the agent to the
right rule files. Identify the requested module and its segment/application, then load the
rules for its actual constructs and interfaces. Foundation principles apply to every
Versal design; this is not an instruction to read every foundation document on every task.

> **Foundation topics, selected by relevance:** reset · clocking · memory · dsp · fsm · cdc ·
> general · xpm-macros · interfaces · timing-driven, plus any required companion XDC
> (references/rtl-xdc-pairing.md). Read memory/DSP/CDC/XPM guidance when the module uses those
> constructs. The segment column lists possible additional topics, not mandatory reading
> for every module in that market. A packet parser starts with packet-processing and
> interfaces; unrelated crypto, DSP or PCIe guidance is needed only if requested by its scope.

---

## Segment → application → protocol → RTL module → rules

| Segment (series) | Typical applications | Protocols / interfaces | Recurring RTL modules | Add these rules |
|------------------|----------------------|------------------------|------------------------|-----------------|
| **Wireless / 5G** (RF, AI Core) | DFE, DPD, CFR, beamforming, channel est., OFDM, FEC front-end, massive MIMO | eCPRI/CPRI, O-RAN 7.2x, JESD204B/C, RFdc, AXI4-Stream | FIR/polyphase, FFT/iFFT, NCO/DDS, CORDIC, mixers, decim/interp, complex MAC | dsp-datapath, rf-datapath, high-speed-io, versal-hardblocks |
| **Radar / EW / SIGINT** (RF, defense) | pulse compression, SAR, Doppler, beamforming, SDR | JESD204, Aurora, SRIO, anti-tamper | matched filter (FIR), FFT, CORDIC, beamformer, crypto | dsp-datapath, rf-datapath, high-speed-io, security, safety-reliability |
| **Data center / compute** (AI Core, Premium, HBM) | AI inference, SmartNIC, NIC offload, OVS, storage (NVMe-oF), compression, crypto | PCIe Gen5/CXL, 100/200/400G Ethernet, RDMA/RoCE, HBM, AXI | packet parser/editor, hash/CAM lookup, scheduler, DMA, AES/SHA, systolic MAC | packet-processing, security, dsp-datapath, versal-hardblocks |
| **Networking / transport** (Premium) | routers, switches, SmartNIC, fronthaul transport, MACsec/IPsec | 400G Ethernet, Interlaken, MACsec, AXI4-Stream/segmented | parsing, classification, lookup, header edit, traffic mgmt, crypto | packet-processing, high-speed-io, security |
| **Automotive / AI Edge** (AI Edge) | ADAS, sensor fusion, camera/LiDAR/radar, in-vehicle ML | MIPI CSI-2, Automotive Ethernet/TSN, CAN-FD, ISP | ISP/image pipeline, sensor IF, ML accel, **safety monitors** | streaming-video, safety-reliability, dsp-datapath |
| **Broadcast / Pro-AV** (Prime) | scaling, CSC, deinterlace, mixing, transcode front-ends | SMPTE SDI (12G), HDMI, DisplayPort, ST 2110, AXI4-Stream Video | scaler, CSC, frame/line buffer, OSD/mixer, chroma resample | streaming-video, high-speed-io, versal-hardblocks |
| **Medical / machine vision** (AI Edge, Prime) | imaging, CT/ultrasound, inspection, vision ML | MIPI CSI-2, GigE Vision, Camera Link, AXI4-Stream Video | image pipeline, line buffer, filters, ML accel, **ECC/safety** | streaming-video, safety-reliability, dsp-datapath |
| **Aerospace & defense** (any + RF) | secure comms, radar, image intel, SDR, avionics | JESD204, Aurora, SRIO, anti-tamper, DO-254 | DSP chains, crypto, TMR/ECC logic, SEU-hardened FSM | security, safety-reliability, dsp-datapath, high-speed-io |
| **Industrial / T&M** (Prime, RF) | motor control, PLC, high-speed DAQ, instrumentation | EtherCAT/PROFINET/Ethernet-IP, encoders, JESD204 (T&M) | PWM, encoder IF, PID/control loop, DAQ datapath | timing-driven, fsm, safety-reliability, rf-datapath (DAQ) |

---

## Pattern notes (modules that reuse foundation rules)

- **Control loops / motor control / PID:** deterministic latency → keep the loop a clean
  pipelined `always_ff` FSM (fsm.md), reset supervisory state (RST/safety), bound logic levels
  (TD-1). No new rule file needed.
- **DMA engines / descriptors:** AXI4 master (interfaces.md IF-*), descriptor FIFO (xpm-macros
  XPM-2), CDC for cross-domain rings (cdc.md).
- **Crypto cores (AES/SHA/PQC):** security.md (SEC-*) + dsp-datapath for any arithmetic +
  constant-time (SEC-3).
- **Sensor interfaces (MIPI/encoder/SPI):** treat the parallel side as a stream
  (interfaces.md), CDC to system clock (cdc.md), buffer in BRAM (memory.md); framing per the
  sensor IP.
- **AI/ML accelerators (systolic arrays):** DSP58 MAC tiling (dsp.md, dsp-datapath DSPD-1/2),
  weight/activation in BRAM/URAM (memory.md), wide-bus fanout discipline (RF-3).

---

## How the agent uses this file (Step 1 of the workflow)

1. From the user's request, identify segment **or** the concrete module being built.
2. Load the always-apply foundation rules for the constructs in the module.
3. Add the segment-specific rule files from the table (or the pattern note).
4. Generate RTL from the golden templates, then run the verify loop (lint → inference →
   advisories) and emit any paired XDC.

If the segment is unclear, ask once; otherwise infer from the protocol/module keywords
(e.g. "SDI"→broadcast, "JESD"→RF/high-speed-io, "packet/TKEEP"→networking, "frame/pixel"→video,
"ECC/TMR/ISO 26262"→safety, "key/zeroize"→security).
