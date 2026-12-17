# Power estimate — XC2VE3558-SFVA1440-2MP-E-S (edge vision box)

**OK** — 19.880 W against a 30 W budget, 10.120 W margin (66 % of budget)
19.880 W · 1.568 W static / 18.312 W dynamic · XC2VE3558-SFVA1440-2MP-E-S · process Typical · Tj 45 °C (forced)
PDM 2026.1; server 2026.11.1, reference built for PDM 2026.1, PDM 2026.2.
Engine requested: none asked.

The two largest contributors are I/O (3.79 W, almost all LPDDR5 PHY I/O on the four controllers) and the APU domain (3.57 W, four A78 cores running ungated at 1875 MHz). The figure is built from the product brief. Everything the brief does not state is an engine default or a derived value, and each one is listed under Assumptions.

> **Corner warning:** the verdict holds at the brief's operating point (Typical, 45 °C). At **Maximum process the margin shrinks quickly with temperature: 27.0 W at 85 °C and 31.5 W at 100 °C, which is over budget.** The verdict depends on the die staying near 45 °C.

## Device

| Part | Value | Fixed by |
|---|---|---|
| Base device | XC2VE3558 | stated by you (brief §8) |
| Package | SFVA1440 | stated by you (brief §8) |
| Speed grade | -2MP | stated by you (brief §8) |
| Temperature grade | E (Extended, 0–100 °C) | stated by you (brief §8) |

Family: Versal AI Edge Series Gen 2. The part was resolved exactly in this installation. Junction temperature was set with `Force Tj`. Total is **die (on-chip) power**.

The bare part with nothing configured reads 1.507 W at the engine defaults (Maximum, 25 °C) and 1.496 W at Typical, 45 °C.

## Requirements this model was built to

| id | Requirement | Source | Block | Value held | Status |
|---|---|---|---|---|---|
| R1 | Target device | §8 | — | XC2VE3558-SFVA1440-2MP-E-S | modelled |
| R2 | Tj 45 °C | §8 | Environment | Force Tj, 45 °C | modelled |
| R3 | Process Typical | §8 | Environment | Typical | modelled |
| R4 | Budget 30 W | §8 | — | verdict only | modelled |
| R5 | PMC always on, 50 % | §6 | ps | load 50 % (IRO 400 MHz) | modelled |
| R6 | RPU 1 core × 5 clusters, 875 MHz, 50 % | §6 | ps | active_blocks 1, 875 MHz, 0.5 | modelled |
| R7 | LPD interconnect 875 MHz, 50 % | §6 | ps | 875 MHz, 0.5 | modelled |
| R8 | APU 1 core × 4 clusters, 1875 MHz, 50 %, never gated | §6 | ps | 1875 MHz, Mid‑50 %, gate 0 | modelled |
| R9 | FPD interconnect 50 % of 1875 MHz, 50 % | §6 | ps | 937.5 MHz, 0.5 | modelled |
| R10 | ASU 500 MHz, 50 % | §6 | ps | 500 MHz, 0.5, gate 0 | modelled |
| R11 | 1× I3C, 1× SPI, 1× UART from PS MIO | §3 | ps | bank 500, used = 1 each | modelled |
| R12 | 4× LPDDR5 8533, 1 ch ×32, no ECC | §5 | noc_ddrmc5 | 4× DDRMC5E as stated | modelled |
| R13 | 6000 MB/s read / 4000 MB/s write per controller | §5 | noc_ddrmc5 | 6000 / 4000 | modelled |
| R14 | NoC 1000 MHz | §5 | noc_ddrmc5 | 1000 MHz | modelled |
| R15 | ISP tile 0, memory output, 1080p60 over MIPI | §1 | isp | LIMO, 1 sensor, 4 MP step, 60 fps, MIPI RX | modelled (quantised) |
| R16 | Codec enc+dec 4K, 12 bpc, 4:4:4, 950/1050 MHz | §3 | vcu | as stated, 3840×2160 | modelled |
| R17 | PCIe Gen5 ×2 + 10GbE on one MMI quad | §4 | mmi | "PCIe0 x2, 10GbE x1", Gen5 | modelled |
| R18 | USB + DP ×2 | §4 | mmi | "USB, DP x2" | modelled |
| R19 | GPU slices 525 MHz, 50 % | §4 | mmi | both slices 525 MHz, 0.5 | modelled |
| R20 | PL clocks 100 / 400 MHz, internal, no MMCM/PLL | §7 | clock | clk_100, clk_400, Internal | modelled |
| R21 | 35k LUT + 60k FF @ 100 MHz | §7 | logic | pl_ctrl_100 | modelled |
| R22 | 50k LUT + 100k FF @ 400 MHz | §7 | logic | pl_datapath_400 | modelled |
| R23 | 9000 LUTRAM @ 400 MHz | §7 | logic | pl_lutram_400 | modelled |
| R24 | 100 DSP58 @ 400 MHz | §7 | dsp | pl_dsp58_400 | modelled |
| R25 | 32-bit GPIO, HDIO, bidir, LVCMOS 1.8 V, 100 MHz | §3 | io | pl_gpio_irq, HD, 32 bidir @ clk_100 | modelled |
| R26 | Default toggle rates | §7 | logic | 12.5 % | modelled (default) |
| R27 | AI Engine present, static only | §2, §9 | aie_ml2 | not configured; 0.262 W static | modelled |
| R28 | *Engine-added:* MIPI/ISP soft logic + 9 BRAM36 @ 200 MHz, MIPI D-PHY I/O | engine | logic | engine-owned | modelled |
| R29 | *Engine-added:* LPDDR5 PHY I/O, 8 X5PLLs, 16 NoC paths | engine | noc_ddrmc5 | engine-owned | modelled |
| R30 | *Engine-added:* GTYP lanes for PCIe Gen5 ×2 and 10GbE | engine | gtyp | engine-owned | modelled |

## Where the power goes

| Block (engine's name) | W | % of dynamic |
|---|---:|---:|
| Interface (I/O, mostly 4× LPDDR5 PHY) | 3.785 | 20.7 |
| FPD (PS) — APU + FPD interconnect | 3.573 | 19.5 |
| Hard MC (4× DDRMC5E) | 1.759 | 9.6 |
| Clocking | 1.742 | 9.5 |
| *Static (leakage, all blocks)* | 1.568 | — |
| MMI (GPU, PCIe/10GbE, USB/DP, display) | 1.438 | 7.9 |
| LPD (PS) — RPU, LPD interconnect, ASU, PMC | 1.408 | 7.7 |
| Logic (incl. LUTRAM, MIPI soft logic) | 1.261 | 6.9 |
| NoC | 1.177 | 6.4 |
| GTYP (MMI lanes) | 1.142 | 6.2 |
| VCU (encoder + decoder) | 0.649 | 3.5 |
| DSP | 0.219 | 1.2 |
| ISP | 0.133 | 0.7 |
| BRAM | 0.025 | 0.1 |

Static by domain: PL 0.628, PS 0.476, AIE 0.262, NoC+DDRMC5 0.167, GTYP 0.034 W. Memory traffic dominates, as expected: DDR I/O, controllers and NoC together are about 6.7 W, a third of the total.

## Power rails

Read under the engine's default rail consolidation, **SoC Mode**. These are the largest rails (V × total current):

| Rail | V | A | W |
|---|---:|---:|---:|
| VCC_FPD | 0.80 | 6.377 | 5.10 |
| VCC_SOC | 0.80 | 4.073 | 3.26 |
| VCCINT | 0.80 | 4.067 | 3.25 |
| VCCO 1.0 V (LPDDR5) | 1.00 | 2.195 | 2.20 |
| VCCAUX | 1.50 | 1.036 | 1.55 |
| VCC_LPD | 0.80 | 1.872 | 1.50 |
| VCC_MMD | 0.80 | 1.059 | 0.85 |
| VCC_IO | 0.80 | 1.008 | 0.81 |
| VGTYP_AVTT / AVCC | 1.2 / 0.92 | 0.432 / 0.348 | 0.52 / 0.32 |
| VCC_AIE | 0.80 | 0.364 | 0.29 |

Consolidated delivery: the **0V8_SOC** supply (VCC_LPD, VCC_FPD, VCC_SOC, VCC_MMD, VCC_IO, MIPI, USB) carries **14.4 A**, and 0V8 (VCCINT + VCC_RAM) carries 4.07 A. Full tables are in `power_data.json` → `rails`, `power.pwr` and `power_rail.xdc`.

## What moves it

All of these were measured by PDM, each restored to the baseline (drift tolerance 0.005 W).

| Setting | Range measured | Total range | Span |
|---|---|---|---:|
| Junction temperature | 0 → 100 °C | 18.83 → 26.18 W | 7.35 W |
| Process corner | Typical → Maximum | 19.88 → 21.16 W | 1.28 W |
| PL logic + LUTRAM toggle (default) | 6.25 → 50 % | 19.39 → 22.80 W | 3.41 W |
| DSP58 toggle (default) | 6.25 → 50 % | 19.81 → 20.33 W | 0.52 W |
| Codec frame rate (default) | 15 / 30 / 60 fps | 19.42 → 19.88 W | 0.46 W |
| LPDDR5 data pattern (default) | Low → Hammer | 19.87 → 19.95 W | 0.08 W |
| ISP resolution step (derived) | 4 / 5 / 8 MP | 19.88 → 19.91 W | 0.03 W |
| GPIO output-enable rate (default) | 0 → 1 | 19.87 → 19.88 W | 0.01 W |

Junction temperature and process corner interact strongly: Maximum at 100 °C measured **31.524 W**, against 27.456 W if the two effects simply added (+4.07 W). That pair is a fully measured 12-cell grid on the dashboard. All other pairs measured add up exactly (interaction 0.000 W at a 0.1 W threshold).

| Process \ Tj | 0 °C | 25 °C | 45 °C | 65 °C | 85 °C | 100 °C |
|---|---:|---:|---:|---:|---:|---:|
| Typical | 18.83 | 19.21 | **19.88** | 21.13 | 23.40 | 26.18 |
| Maximum | 19.27 | 19.99 | 21.16 | 23.28 | 27.02 | **31.52** |

Measurement cost: about 0.4 s per point, and the grid took 5 s.

## Does the model match the requirements

All 30 requirements were read back from the model after writing. 28 are OK and 2 are marked REVIEW:

- **R15:** 1920×1080 (2.1 MP) is entered as the 4 MP step, the smallest the engine offers. This errs high, by less than 0.01 W.
- **R25:** the GPIO output-enable rate is left at the engine default. It *reads* 0.0 but prices the same as 1.0 until it is written. Writing 0.0 back during the sweep lowered the total by 0.012 W. The record was then recreated from its recorded statement, and 19.880 W returned exactly.

Every utilisation record carries a clock reference:

- `pl_ctrl_100` → clk_100
- `pl_datapath_400`, `pl_lutram_400`, `pl_dsp58_400` → clk_400
- engine-owned `mipi_isp_logic` and `mipi_isp_bram` → mipi_isp_clk, 200 MHz

`power_model.py` was replayed in a separate engine session and rebuilt **19.880 W** from its 25 recorded steps.

## Not represented

| Block / IP | State | What would include it |
|---|---|---|
| AI Engine array (aie_ml2) | powered, **not configured** (by design, §2/§9) | Only its 0.262 W static is counted. The later inference network needs an AIE compiler .xpe or aie_config records, and will raise the total. |
| PL PCIe5 hard block (pl_pcie5) | not configured | PCIe runs through MMI. Add only if a PL-side PCIe link exists. |
| MRMAC | not configured | 10GbE runs through MMI. |
| PL GTYP transceivers (other than MMI's two engine-owned records) | not configured | Add a GTYP IP for any PL serial link. |
| URAM; BRAM for the user datapath | not configured | The brief gives no block RAM counts. Only the engine's 9 × RAMB36 for MIPI are in. Any datapath frame/line buffers will add power. |
| ISP tiles 1–2 (engine tile2/3) and tile 0 core 1 | disabled | About 0.13 W per extra active core at this setting. |
| MMI PCIe1 | not used | Per §4. |
| Other PS MIO peripherals (QSPI, OSPI, eMMC, SD, UFS, GEM, CAN-FD, TTC, I2C) | not configured | Not named in the brief. |
| PL clock managers (MMCM/DPLL/X5PLL) | none | The brief says none. The 8 X5PLLs present belong to the DDR controllers. |
| Board power: LPDDR5 devices, x86 host, regulators, off-chip termination | outside the die total | Needs a board-level budget. |

## Assumptions

Everything the brief did not state, as requested: defaults are used and listed here.

| Tag | Assumption | Effect on total |
|---|---|---|
| default | PL toggle rate 12.5 % (engine default) on logic, LUTRAM, DSP58, GPIO | Logic 6.25–50 %: 19.39–22.80 W |
| default | GPIO LVCMOS 1.8 V **4 mA** drive, 0 pF load, output-enable rate engine default | ≤ 0.012 W |
| default | I3C, SPI and UART on **PMC MIO bank 500** (bank not stated) | about 0.04 W |
| derived | LPDDR5 forces dram_type **Component_x16** (the only LPDDR5 type offered) | none (forced) |
| default | DDR data pattern **Typical**, access **Sequential**, no inline crypto | Low..Hammer: 19.87–19.95 W |
| derived | DDR NoC endpoints ISP, PL, VCU, MMI. The engine splits each controller's traffic evenly (1500/1000 MB/s per path). AIE is excluded. | not swept |
| derived | ISP tile 0 ↔ engine `isp_tile1_config` Core 0. "Memory output" = **LIMO**. 1080p is quantised to **4 MP**. | < +0.01 W |
| default | MIPI D-PHY: engine-created 4 data lanes + clock at 1500 Mb/s, plus 3.3k LUT / 4.8k FF / 9 BRAM36 of MIPI soft logic @ 200 MHz | about 0.06 W |
| derived/default | Codec "4K" = **3840×2160**. HEVC, **60 fps**, 1 stream are not stated. The decoder's power is reported in the encoder row. | 15/30/60 fps: 19.42/19.57/19.88 W |
| derived | FPD interconnect 937.5 MHz. APU load "Mid - 50%". a78_clock_gate 0, which was measured: 1 gates the cluster off. ASU clock_gate 0. RPU active_blocks 1 = one core per cluster. | gating one APU cluster would save 0.46 W |
| default | PL clocks Internal, engine-default fanout and enable rates | — |
| default | MMI DP controller Normal, USB Host; GPU slices not power-gated | — |
| default | VCCINT Mid 0.8 V, PS LPD/FPD 0.8 V; rail consolidation SoC Mode | not swept |
| user | Process **Typical** is not a worst case | Maximum: +1.28 W at 45 °C; 31.52 W at 100 °C |

## What this does not cover

This is a PDM model of the brief, not a measurement:

- **Outside this estimate:** behaviour against a real design, silicon measurement, and anything the brief leaves out, mainly user BRAM/URAM, the actual toggle rates and the future AIE workload.
- **Verdict basis:** the verdict is only as good as the 30 W budget and the 45 °C / Typical operating point behind it. Confirm that the thermal solution holds Tj near 45 °C. If the budget must cover worst-case silicon, re-run the verdict at Maximum.

## Files

`REPORT.md`, `power_data.json`, `dashboard.html`, `power_model.pdm`, `power_model.py`, `power.pwr`, `power_rail.xdc`. Scratch files (checkpoint, replay project) are in `cache/`.
