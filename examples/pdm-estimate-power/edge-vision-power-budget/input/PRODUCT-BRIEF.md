<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Product brief — edge vision box

This is the requirements document for the hardware. It describes what the product does and the operating point to estimate, not how the design is built. The aim is a power estimate for the Versal device, checked against the power budget in section 8.

The unit is an automotive-style edge vision box on a carrier that pairs an AMD Versal AI Edge
Gen2 device with an x86 CPU. The Versal does sensor capture, image processing and acceleration using the ISP tiles present, the video codec engaged at 4K,
and PCIe Gen5 sharing its quad with 10 Gb Ethernet; the x86 runs the application and owns the PCIe link.

---

## 1. The camera path

Video arrives as a MIPI CSI-2 link from a GMSL2 camera (IMX728) whose deserialiser is on the carrier. The camera resolution is 1920 × 1080 with a Frame rate of 60 fps coming over MIPI D-PHY.

Raw sensor data is processed by the device's **hardened image signal processor**, configured for **memory output** (the ISP masters onto the NoC and writes processed frames to DRAM; it presents no live video port to the fabric).
Everything downstream reads frames back from DRAM.

**The camera feeds ISP tile 0 over MIPI.** The single camera's MIPI stream is routed into **tile 0** of the ISP block, which processes it and writes the frames to DRAM. 

## 2. Pre-processing and acceleration

Frames in memory are pre-processed for machine-learning inference — format conversion, scaling
and normalisation — by the PL fabric and DSP58 datapath described in §7, reading from and writing
back to DRAM through the NoC. This traffic is included in the §5 per-controller DRAM totals; it
is not an AI Engine workload.

The target device has an **AI Engine array**, but **no workload runs on it in this version of the
product**: it is present and unused, and the inference network comes in a later version. Do not
estimate any AI Engine activity; count only the device's own static power for it.

## 3. What else the unit does

The unit also provides the following functions.

- **Video compression at 4K.** A hardware codec with **both encode and decode enabled** at 4K resolution, 12 bpc colour depth and 4:4:4 colour format. Encoder runs at 950 MHz while decoder at 1050 MHz.
- **Sensor control.** Configure and monitor sensors, deserialisers and the ISP tiles over I3C. Use **one** I3C interface from the MIO Banks of Processing System (PS).
- **Boot flash access.** Host reach to the boot ROM over SPI, with control lines. Use **one** SPI interface from the MIO Banks of Processing System (PS).
- **Serial consoles.** **One** UART for debug coming from MIO Banks of Processing System (PS).
- **Interrupts.** A 32-bit GPIO Peripheral interrupts aggregated and delivered to the host. The GPIOs are from Programmable Logic using HDIO banks, **Bidirectional** using **LVCMOS 1.8 V**, clocked at **100 MHz**.

## 4. The host interface

The Versal is a **PCIe endpoint**, via the MMI hardened block.
All the below interfaces from MMI block, 
- **PCIe Gen5, ×2**, sharing its quad with **10 GbE**.
- **USB and DisplayPort (×2)** are present along with GPU slices clocked at **525 MHz** with 50% load.

## 5. Memory

Four **LPDDR5** controllers are the product's main bandwidth path — capture,
pre-processing, codec and overlay traffic all cross DRAM.

Each controller's interface is configured as **LPDDR5 at 8533 Mb/s, a single 32-bit channel,
ECC disabled**, with the **NoC at 1000 MHz**.

Sustained DRAM traffic per controller is **6000 MB/s read and 4000 MB/s write** — the
capture-plus-codec read load dominates the write-back path.

## 6. Processing System

PMC is always On with a 50% loading of its clock. 

The LPD real-time processor (RPU) runs 1 core in each of its 5 clusters ( one per cluster), all clocked at it **Fmax 875MHz** for this device speedgrade with 50% load.  The LPD interconnect runs at its **Fmax 875MHz** with 50% load. 

The FPD  applications processor (APU) runs 4 cores in the 4 clusters ( one per cluster) , all clocked at it **Fmax 1875 MHz** for this device speedgrade with 50% load i.e. the cores are assumed to be busy roughly half the time, a moderate steady-state workload rather than idle or flat-out. **These cores run continuously and are never clock-gated** — the 50% figure is workload, not duty cycle. Feeding those cores, the FPD interconnect runs at **50% of its Fmax 1875 MHz** with 50% load. 

The Application Security/System Unit (ASU) runs at it **Fmax 500 MHz** with 50% load. 

## 7. Programmable Logic

For the soft logic built into the PL fabric for the glue, control, and datapath logic that surrounds the hardened blocks — use the values below, derived from similar reference designs. Use default toggle rates for this first estimate.

**PL clock sources.** Internally generated two PL-clock outputs at **100 MHz** and **400 MHz** that drive the PL directly. The 100 MHz output supplies the control/housekeeping logic, registers, and the §3 GPIO peripheral; the 400 MHz output supplies the fast datapath logic, registers, LUTRAM, and DSP58. These are the two PL clock domains. Neither is an external clock input or the output of a separate clock manager (MMCM, XPLL or DPLL); the design has no such block.

**LUTs (logic)** — About 85,000 LUTs used as logic across the design with the breakdown per clock region:

35,000 in the 100 MHz domain — the slow control/housekeeping logic.
50,000 in the 400 MHz domain — the fast datapath logic 

**Registers**
About 160K registers used in the design with the breakdown per clock region:

60,000 at 100 MHz & 100,000 at 400 MHz. 

**LUTRAM** 

About 9000 LUTs configured as LUTRAM at 400 MHz

**DSP58**
About 100 DSP58, all clocked at 400 MHz. These are the hardened multiply-accumulate blocks used for any arithmetic in the fabric (scaling, filtering, format conversion helpers around the ISP/pre-processing paths). 


## 8. Constraints

- **Target device:** `XC2VE3558-SFVA1440-2MP-E-S`
- **Junction temperature:** 45 °C, the operating point of an automotive-style edge vision box
- **Process corner:** Typical
- **Power budget:** 30 W

## 9. Out of scope for this estimate

- Object-detection inference on the AI Engine. The array is present and connected; the
network comes later. 
