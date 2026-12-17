---
name: vmc-hdl-block-library
description: >-
  Reference for the Vitis Model Composer HDL block library (XilinxModelComposer/HDL). Use when adding or configuring HDL blocks (Gateway In/Out, Digital FIR Filter, Vector FFT/IFFT, AXI-S DSP, Memory blocks, FDATool), choosing fixed-point representation (fixdt), setting Gateway In sample rate / bit width / binary point, navigating the SSR vector DSP hierarchy, or wiring an HDL signal chain bounded by Gateway blocks and a Hub.
license: MIT
compatibility: Requires Vitis Model Composer 2026.1+ (2026.2 when MATLAB is R2026a) and Simulink Agentic Toolkit (SATK) 2026.11.a or later via the Agentic Toolkit Installer, with VMC loaded in MATLAB. addpath and satk_initialize are not required; if startup.m has them, ask the user to remove them (do not edit it). Depends on vmc-query-block-library, vmc-hub-configuration, vmc-setup, vmc-aie-block-library, vivado-simulate-rtl, and vivado-ip-configurator.
metadata:
  author: "Rob Graessle"
  version: "1.1.2"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# HDL Block Library

Reference for `XilinxModelComposer/HDL`. Use the Simulink Agentic Toolkit's `model_edit` to add and configure these blocks. For Hub block configuration, use the `vmc-hub-configuration` skill.

> For `model_edit` block naming, follow `building-simulink-models` (`type` + `ReferenceBlock` from `.satk/library-kg/` when configured).

## Library hierarchy

`XilinxModelComposer/HDL` (load with `load_system('XilinxModelComposer')` if not already loaded):

| Subpath | Contents |
|---|---|
| `Interfaces` | Boundary blocks: `Gateway In`, `Gateway Out`, AXI-Stream variants |
| `DSP/Non AXI-S` | Core DSP without AXI-Stream — includes `Digital FIR Filter`, `FFT`, `DSP Macro`, `CIC` |
| `DSP/AXI-S` | DSP with AXI-Stream interfaces — includes `DDS Compiler` |
| `Basic Elements` | Arithmetic & data ops: `AddSub`, `Mult`, `Scale`, `Convert`, `Accumulator`, `Register` |
| `Logic and Bit Operations` | `Concat`, `Logical`, `Inverter`, `Assert` |
| `Memory/Non AXI-S` | `Delay`, `Memory` (single/dual port, distributed RAM), `ROM` (`sprom`), `Single Port RAM`, `Dual Port RAM` |
| `Memory/AXI-S` | AXI-Stream memory variants |
| `SSR` | Vectorized SSR hierarchy (interfaces, DSP, memory, sources) |
| `SSR/DSP/Non AXI-S` | SSR vector DSP: `Vector FFT`, `Vector IFFT`, float variants, `Vector DDFS`, `Vector Complex Mult` |
| `SSR/DSP/AXI-S` | SSR AXI-stream DSP: `Vector FIR` |
| `Sources` | `Constant`, `Counter`, `Reset Generator` |
| `Sinks` | `Scope`, `Display`, `To Workspace` |
| `Tools` | `FDATool` (filter design), probes, sample-time utilities |
| `User-Defined Functions` | `Black Box`, `MCode`, `Vitis HLS` |

The Hub block lives at `XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub`.

## Block documentation (VMC_Help)

Per-block reference markdown lives at:

```
https://raw.githubusercontent.com/Xilinx/VMC_Help/2026.1/HDL/<block_name>/README.md
```

`<block_name>` for HDL is lowercase, but it is **not** a mechanical transform of the display name — most are run together with no separator (`gatewayin`, `gatewayout`, `sprom`, `spram`, `bitbasher`, `counter`, `shift`, `reinterpret`), while Vivado IP wrappers carry a version suffix (`fir_compiler_v7_2`, `dds_compiler_v6_0`, `xfft_v9_1`, `dsp_macro_v1_0`) and SSR variants take an `_ssr` suffix (`addsub_ssr`, `fft_ssr`). Guessing `gateway_in` or `digital_fir_filter` yields a 404. When unsure, browse https://github.com/Xilinx/VMC_Help/tree/2026.1/HDL for the exact directory name first.

Use `WebFetch` to retrieve the markdown when block-level parameter detail is needed.

## Gateway blocks (mandatory boundary)

Gateway blocks define the boundary between Simulink's continuous-time / double-precision domain and the FPGA's discrete-time / fixed-point domain. Everything between `Gateway In` and `Gateway Out` is what gets synthesized.

### Gateway In

`XilinxModelComposer/HDL/Interfaces/Gateway In`

| Parameter | Meaning | Example |
|---|---|---|
| `period` | Sample period in Simulink seconds | `'1/20e6'` for 20 MHz |
| `n_bits` | Total bit width | `'16'` |
| `bin_pt` | Binary point position (fractional bits) | `'14'` |
| `arith_type` | `Boolean` / `Signed (2's comp)` / `Unsigned` / `Floating-point` | `'Signed (2''s comp)'` |

Sample rate must satisfy Nyquist for the highest signal frequency and be coherent with the target FPGA clock implied by the Hub's `FPGAClockPeriod`.

### Gateway Out

`XilinxModelComposer/HDL/Interfaces/Gateway Out`. Almost always inherits its configuration from the upstream FPGA path; usually no parameters need to be set explicitly. Marks the end of the synthesizable region.

## Hub block

Mandatory for every VMC design. See the **`vmc-hub-configuration`** skill for the full configuration story (4-arg `vmchub_set_param`/`vmchub_get_param`, SelectHardware probing, scope semantics). Add the block with `model_edit` using display name `Vitis Model Composer Hub` and `ReferenceBlock` `XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub` (see `building-simulink-models`). Place outside the signal flow (corner of canvas).

## Digital FIR Filter

`XilinxModelComposer/HDL/DSP/Non AXI-S/Digital FIR Filter`

Key parameters: `filter_type` (architecture: distributed arithmetic, systolic MAC, etc.), `coefficientvector` (coefficient expression — see FDATool linking below), `rate`, `num_channels`.

### FDATool dynamic linking

`FDATool` (in `Tools`) designs filters interactively. **Place the `FDATool` block at the model root (`<model>/FDATool`), never inside `DUT` or any other subsystem.** Then link a Digital FIR Filter to it by setting the FIR's `coefficientvector` parameter to:

```matlab
"xlfda_numerator([bdroot, '/FDATool'])"
```

This is a literal string parameter value that VMC evaluates at simulation/codegen time. `bdroot` resolves the model root from a FIR inside a subsystem, but the `/FDATool` suffix is a fixed root-level path: an FDATool inside a subsystem fails with *"No FDATool block named `<model>/FDATool` could be found"*. Editing the FDATool design propagates to the FIR coefficients automatically.

To pull coefficients into the MATLAB workspace directly:

```matlab
coeffs = xlfda_numerator([modelName '/FDATool']);
```

**Before wiring, and again after wiring, run the check.** A misplaced FDATool only fails later, at simulation, and `xlfda_numerator` does not check the design is FIR: an IIR design returns only its numerator taps (denominator dropped, no warning); a second-order-section or cascade design fails with a generic "error accessing the internal filter object". (The dialog route, `coeff_source = 'on'`, rejects anything but a direct-form FIR with *"Only Direct Form Finite Impulse Response(FIR) design methodology is supported."*)

```matlab
addpath('<SKILL_DIR>/scripts');     % <SKILL_DIR> is the "Base directory for this skill" shown when the skill loaded
hdl_check('<model>')
```

Run it exactly as written. `<SKILL_DIR>` is the "Base directory for this skill" path printed when this skill loaded, and the script is in its `scripts/` folder. Do not Glob, `ls` or Read to confirm the script exists, and do not read its source; a wrong path shows up as a MATLAB error.

`hdl_check` inspects the model without changing it and returns one JSON object:

| Field | Use |
|---|---|
| `verdict` | `PASS`, or `FAIL` when a required check failed |
| `checks` | Each with `name`, `ok`, `detail` Required checks: `gateway_in`, `gateway_out`, `fdatool_at_root` (when a FIR links to FDATool), `fir_link_expression`, `fdatool_design_is_fir`, `hub_at_root` |
| `first_failure` | The first failed required check, verbatim, with the fix |
| `facts` | Gateway In `period`, `n_bits`, `bin_pt`, FIR `coefficientvector`, block reference paths |
| `next` | What to do next |
| `answer` | A draft of the final summary. Reuse its facts |

On `FAIL`, fix that one check and rerun; do not report the model as built until the verdict is `PASS`. The most common failure is `fdatool_at_root`: move the block to `<model>/FDATool`.

## Fixed-point representation

HDL blocks use Simulink's fixed-point type spec:

```
fixdt(signed, width, fraction_length)
```

- `signed`: 1 for signed, 0 for unsigned
- `width`: total bits including sign
- `fraction_length`: bits to the right of the binary point

Example: `fixdt(1, 16, 14)` is 16-bit signed Q1.14 — range `[-2, +2)` with resolution `2^-14 ≈ 6.1e-5`.

## SSR vector DSP

The SSR subhierarchy (`HDL/SSR/DSP/...`) provides vectorized DSP blocks that take `SSR` parallel lanes natively, in contrast to building manual split/merge around a scalar block. Key blocks:

- `Vector FFT`, `Vector IFFT` (Non AXI-S) — the SSR-native FFT used in many AMD reference designs (e.g., `Vector_xFFT_Ex1`)
- `Vector FIR` (AXI-S) — SSR-native FIR
- `Vector DDFS` — direct digital frequency synthesizer
- `Vector Complex Mult` — vector complex multiplier

Prefer the `Vector_*` variants when SSR > 1 — they avoid the manual Selector/Concatenate plumbing.

## Sample rate selection

Gateway In's `period` is the most important timing decision in an HDL design. Note that the parameter holds a **period in seconds**, not a rate in Hz, and that its mask name is `period` — there is no `sample_rate` parameter, and asking for one raises `Gateway In Block block (mask) does not have a parameter named 'sample_rate'`.

- **Above Nyquist:** strictly > 2× the highest signal frequency.
- **Achievable on the target:** the FPGA must close timing at the implied clock. Cross-check against the Hub's `FPGAClockPeriod`.
- **Coherent with downstream blocks:** decimators, interpolators, and rate-changing blocks impose their own constraints.

Worked example: 5 MHz signal → Nyquist > 10 MHz → choose 20 MHz → `set_param(gw, 'period', '1/20e6')`.

## Common patterns

### Minimum HDL signal chain

`Gateway In` → DSP block(s) → `Gateway Out`, plus a Hub block off to the side. Build with `model_edit` (see `building-simulink-models` for `type` + `ReferenceBlock`):

1. `add_block` with type `Gateway In`, `ReferenceBlock` `XilinxModelComposer/HDL/Interfaces/Gateway In`
2. `add_block` for the DSP block(s) — use display name + `ReferenceBlock` from `.satk/library-kg/` when configured
3. `add_block` with type `Gateway Out`, `ReferenceBlock` `XilinxModelComposer/HDL/Interfaces/Gateway Out`
4. `add_block` with type `Vitis Model Composer Hub`, `ReferenceBlock` `XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub`
5. `connect` ops to wire the gateways through the DSP blocks
6. Configure the Hub via the `vmc-hub-configuration` skill

If `model_edit` errors or is not available in the session, build the same chain with `add_block` and `add_line` in `evaluate_matlab_code` (library paths are in the hierarchy table above) instead of troubleshooting the toolkit. Then run `hdl_check` (see FDATool dynamic linking).

### Find an HDL block by keyword

Use the library hierarchy table above first; it names every sublibrary. For a name that is not listed, query only the sublibrary you need (`vmc-query-block-library` runs `query_block('find', '<keyword>')`). A library-wide `find_system('XilinxModelComposer', 'SearchDepth', 10, ...)` is slow; avoid it.

## Common errors

**Cannot generate HDL code** — most often missing Hub block or incomplete Gateway boundary. Confirm with `model_overview` that all three exist.

**Sample-time inconsistency** — the FPGA-side sample rate clashes with downstream Simulink blocks. Check Gateway In's `period` and any rate-changing blocks downstream.

## Next

When a path or mask name is not in this reference, query it with `vmc-query-block-library`. Configure the Hub with `vmc-hub-configuration` after a Gateway-bounded subsystem exists. Session setup is `vmc-setup`. The AI Engine library is `vmc-aie-block-library`. HDL netlist handoff is `vivado-simulate-rtl`. IP Catalog handoff is `vivado-ip-configurator`.

## References

- [VMC HDL Library (UG1483)](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide/HDL-Library)
- [Gateway Blocks (UG1483)](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide/Gateway-In-and-Gateway-Out)
- [Hub Block (UG1483)](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide/Vitis-Model-Composer-Hub-Block)
- VMC_Help block docs: https://github.com/Xilinx/VMC_Help/tree/2026.1/HDL
