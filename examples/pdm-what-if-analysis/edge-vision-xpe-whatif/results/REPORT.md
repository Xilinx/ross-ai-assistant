# Power what-if: rave2_ecp_top

**26.064 W** imported baseline · 7.762 W static / 18.301 W dynamic
XC2VE3558-SFVA1440-2MP-E-S · Versal AI Edge Series Gen 2 · process Typical · Tj 100 °C (forced) · PDM 2026.1
Server 2026.11.1, reference built for PDM 2026.1 / 2026.2. This matches the running engine.
Total is the **die** total. Source: `vivado_timing_closed.xpe`, routed design, Vivado 2026.1 export, vectorless activity.

The largest lever is junction temperature. Holding the die at 85 °C instead of 100 °C saves 2.74 W, and 25 °C saves 6.87 W, all of it leakage. At the Maximum process corner the same 100 °C → 85 °C step is worth 4.45 W.

## Where the design came from
The Vivado Report Power export `input/vivado_timing_closed.xpe` was imported once, into a fresh PDM 2026.1 session. Files in this folder:
- `baseline.xpe`: the export as supplied.
- `baseline.txt`: PDM's own text report of the imported model, written before any change.
- `rp_whatif.json`: every measurement.
- `dashboard.html`: the interactive page.
- `rp_whatif.pdm`: the model, at the imported operating point.

## What the import assumed
- **24 clocks were invented** for logic and IO the export left unclocked. One is `Unassigned_Clock` at 750 MHz for 4 LUTs in `axi_dbg_hub`; the other 23 are LPDDR5X and MIPI PHY PLL clock buffers. The power these carry is PDM's guess, not Vivado's.
- **4 DDR memory controllers had no name.** PDM named them `DDRMC_Inst0` to `DDRMC_Inst3`.
- **Some names appear twice.** 2 BRAM names and 1 DSP name each cover two records with different values. PDM can only write them together. See "Is the model still the imported model".
- **Some imported values are outside the engine's legal range**, for example toggle rates of 2.0, 2.42 and 1.024 where the limit is [0, 1]. These 2 logic records and 6 IO records (plus 1 read-only IO record) keep their imported values in every sweep.

## Where the power goes
Dynamic power by block (18.301 W total):

| Block | W | % of dynamic |
|---|---|---|
| FPD (PS) | 3.361 | 18.4 |
| Interface | 3.300 | 18.0 |
| Clocking | 1.782 | 9.7 |
| NoC | 1.703 | 9.3 |
| ISP | 1.559 | 8.5 |
| Hard MC | 1.315 | 7.2 |
| GTYP | 1.232 | 6.7 |
| LPD (PS) | 1.186 | 6.5 |
| MMI | 0.891 | 4.9 |
| VCU | 0.859 | 4.7 |
| Logic | 0.628 | 3.4 |
| DSP | 0.421 | 2.3 |
| BRAM | 0.064 | 0.3 |

Static power (7.762 W): PL 2.796, PS 2.490, AIE-ML v2 1.736, NoC+DDRMC 0.690, GTYP 0.050.

This is a hard-block design. The A78 CPU complex and the IO (mostly four LPDDR5X interfaces) lead, while the programmable logic draws only 0.63 W. The AI Engine array draws 1.74 W static and nothing dynamic, so it looks unused but powered.

## What moves it
Every figure below is a PDM recompute, measured with all other settings at their imported values.

| Setting | Range measured | Totals (W) | Span (W) | Rebuild? |
|---|---|---|---|---|
| Junction temperature | 25 to 100 °C | 19.196 / 20.098 / 21.088 / 23.320 / **26.064** | 6.868 | no |
| Process corner | Typical, Maximum | **26.064** / 31.355 | 5.291 | no (silicon spread) |
| IO output enable rate | ×0.5 to ×2 of imported | 25.424 / 25.744 / **26.064** / 26.480 / 26.896 | 1.472 | yes |
| A78 CPU load | Idle 1% to High 75% | 25.216 / 25.631 / **26.064** / 26.496 | 1.280 | no (software) |
| A78 CPU clock | 1000 to 1866.648 MHz | 25.197 / 25.397 / 25.597 / 25.797 / **26.064** | 0.867 | yes (PS configuration) |
| PL logic toggle rate | ×0.5 to ×2 | 25.820 / 25.942 / **26.064** / 26.308 / 26.552 | 0.732 | yes |
| IO toggle rate | ×0.5 to ×2 | 25.987 / 26.025 / **26.064** / 26.143 / 26.221 | 0.234 | yes |
| Clock slice enable rate | ×0.5 to ×2 | 25.993 / 26.029 / **26.064** / 26.134 / 26.185 | 0.192 | yes |
| DDRMC read+write bandwidth | ×0.5 to ×2 | 26.057 / 26.060 / **26.064** / 26.070 / 26.076 | 0.019 | yes |

Bold marks the imported value. Temperature and process corner matter most, and both act only through leakage: static power goes from 0.895 W at 25 °C to 7.762 W at 100 °C (Typical), and to 13.054 W at 100 °C (Maximum). Among design settings, the IO output-enable rate and the A78 workload lead, each worth about 1.3 to 1.5 W across its range.

## What settings do to each other
All 36 pairs were measured (one combined point each), with a threshold of **0.02 W**:
- **Tj × process corner: −4.51 W.** Not additive. Maximum-corner leakage falls much faster with temperature. Gridded, 10 cells.
- **A78 clock × A78 load: +0.39 W.** Not additive. Lowering both saves less than the two savings added together: 1000 MHz with Idle load gives 24.743 W, not 24.349 W. Gridded, 20 cells.
- **IO toggle × IO output enable: +0.029 W.** Marginal, but gridded, 25 cells.
- The other 33 pairs add up to within 0.001 W. Four spot checks at intermediate stops (logic toggle × slice enable, Maximum corner × IO output enable, A78 load × logic toggle, Tj 65 °C × A78 1400 MHz) all measured 0.000 W of interaction.

Apart from those three pairs, adding the deltas is exact to 1 mW here.

## Recommended moves
**Operating-point changes, no re-implementation:**
1. Keep the die below 100 °C. 85 °C gives 23.320 W (−2.744 W), 25 °C gives 19.196 W (−6.868 W). At the Maximum corner, 85 °C gives 26.910 W against 31.355 W.
2. Reduce the A78 workload. Idle load gives 25.216 W (−0.848 W).

**Changes that need a design or configuration change:**
3. Lower the A78 clock to 1000 MHz: 25.197 W (−0.867 W). Combined with Low load at 1400 MHz, the measured total is 25.273 W.
4. Halve the IO output-enable rate: 25.424 W (−0.640 W). This is mostly LPDDR5X DQ pins, so in practice it follows the memory traffic pattern.
5. Halve the PL logic toggle rate: 25.820 W (−0.244 W).
6. IO toggle (−0.077 W), clock gating via slice enable (−0.071 W) and DDR bandwidth (−0.007 W) are not worth pursuing for power.

Worst-case planning point (measured): **Maximum corner at Tj 100 °C = 31.355 W**. Thermal and regulator design should use this figure, not the Typical 26.064 W.

## Is the model still the imported model
| Check | Status | Value |
|---|---|---|
| Model against the export's own total (sum of the export's rail powers) | **REVIEW** | export 30.432 W, model 26.064 W: **−4.368 W (−14.4 %)** |
| PDM rail table against the export's rail table | REVIEW | PDM 27.335 W, export 30.432 W |
| Model still matches the import after all sweeps (total, per-block watts, record counts) | OK | 26.064 W, no differences |
| Each of the 9 sweeps returned to the baseline | OK | drift 0.000 W on all |
| BRAM and DSP toggle rate | DEAD | 0.000 W movement |
| DSP records that share one name | REVIEW | see below |

**The model does not reproduce the export.** Most of the difference is one rail. **VCC_FPD (the A78 complex) is 9.024 W in the export but 6.443 W in PDM.** About 1.4 W more sits on rails the export lists but PDM's die total does not include (VCCO_10 for the LPDDR5X IO at 1.34 W, plus USB and MIPI supplies). The model was not tuned to close this gap. If the Vivado figure for the A78 is the one you trust, every absolute total here is about 2.6 W low, though the deltas still hold.

**DSP records that share one name.** Two powered DSP records carry the same name, so a toggle-rate write by name sets both of them (23.6 % and 21.0 % in the export) to one value. Their toggle rate is therefore not offered as a control (see Gaps). **Every number in this report was measured on the model as imported**, which still matches the checkpoint saved right after the import.

## Not represented
- **VCCINT voltage level.** The import fixes it at "Mid - 0.8V" and the engine rejects writes ("Cannot change read-only property"). Tried: "Low - 0.7V".
- **The PL clock `clkout4_primitive_1`** (400 MHz, the largest logic domain, about 0.4 W of logic). It is driven by an MMCM, and the engine refuses a frequency edit unless the source is changed to a plain one, which would permanently detach it from the MMCM. Tried: 300 MHz (refused, model unchanged). The A78 CPU clock serves as the clock setting instead.
- **BRAM toggle rate** (0.064 W): no effect once the duplicate-named records are excluded.
- **DSP toggle rate** (0.421 W): the powered records share a duplicate name and cannot be varied independently. The one remaining record is unclocked and draws 0 W.
- **ISP** (1.559 W): no writable settings.
- **NoC, GTYP, VCU, MMI, LPD (PS)** (5.87 W together): their settings are configuration choices, not operating points, and were not swept. They stay at their imported values.
- **AIE-ML v2** (1.736 W static, 0 W dynamic): not powered down, because that would change the baseline the export describes. If the array really is unused, it is a candidate saving worth checking in the design.

## Assumptions and defaults
You asked for defaults without questions, so these are the choices made:

| Tag | Choice | Effect |
|---|---|---|
| default | Operating point kept as imported: Typical process, Tj forced to 100 °C, VCCINT Mid 0.8 V | Baseline 26.064 W |
| default | Activity settings swept as a uniform scale (×0.5, ×0.75, ×1, ×1.5, ×2) of each record's imported value, clamped to [0, 1] | Keeps the design's activity profile. ×2 saturates records already above 0.5 |
| default | Tj stops 25, 50, 65, 85 and 100 °C, clamped to the device maximum of 100 °C | Nothing above 100 °C |
| default | A78 clock stops 1000 to 1866.648 MHz, down-clocking only. The engine publishes no legal range for this field | No over-clock points |
| default | Interaction threshold 0.02 W; drift tolerance 0.005 W | Decides which pairs are gridded |
| default | No power budget given | No pass/fail verdict |
| default | Output folder `pdm-what-if-analysis/` in the working directory | None |

## Cost
Measured 0.51 s per calculated point on this model. The pass covered 46 single-setting points, 36 interaction pairs, 4 spot checks and 55 grid cells, about 3 minutes of engine time in total. No grid was coarsened.

## Outside this analysis
Behavioural equivalence with the hardware, silicon measurement, and the vectorless activity assumptions in the export itself are outside what this analysis computes. The 14 % gap to the export, especially on VCC_FPD, should be understood before the absolute totals are used for sign-off.
