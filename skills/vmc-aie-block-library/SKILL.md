---
name: vmc-aie-block-library
description: >-
  Reference for the Vitis Model Composer AI Engine block library (XilinxModelComposer/AI Engine). Use when adding or configuring AIE blocks (FFT, FIR variants, Mixer, DDS, Window Function, RTP Source, AIE Kernel/Graph, PLIO, FIFO, Shared Buffer), choosing Buffer IO vs Stream IO, sizing Super Sample Rate (SSR), picking AIE data types (cint16/cint32/cfloat), or setting AIE-specific parameters like point_size, input_window_size, shift_val, and rounding modes.
license: MIT
compatibility: Requires Vitis Model Composer 2026.1+ (2026.2 when MATLAB is R2026a) and Simulink Agentic Toolkit (SATK) 2026.11.a or later via the Agentic Toolkit Installer, with VMC loaded in MATLAB. addpath and satk_initialize are not required; if startup.m has them, ask the user to remove them (do not edit it). Depends on vmc-query-block-library, vmc-hub-configuration, vmc-setup, vmc-hdl-block-library, vitis-aie, and vitis-aie-simulation.
metadata:
  author: "Rob Graessle"
  version: "1.0.3"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# AI Engine Block Library

Reference for `XilinxModelComposer/AI Engine`. Use the Simulink Agentic Toolkit's `model_edit` to add and configure these blocks. Use `evaluate_matlab_code` for library introspection (`find_system`) and the parameter set-order workarounds documented below.

> For `model_edit` block naming, follow `building-simulink-models` (`type` + `ReferenceBlock` from `.satk/library-kg/` when configured).

## Design structure: put the AIE blocks in a subsystem

**Every AIE design goes inside a subsystem named `DUT`, even when the user does not ask for one.** The Hub generates code for a subsystem, so a design with AIE blocks loose at the model root cannot be configured for code generation. Do the following before adding the first AIE block:

- Create the subsystem first, then add AIE blocks to it: `model_edit` `add_block` with `built-in/Subsystem` named `DUT`, then use paths of the form `<model>/DUT/<block>`. A new subsystem contains `In1` and `Out1` joined by a line. Delete that line and rename or replace the ports for your signals.
- If AIE blocks are already at the root, select them and wrap them: `Simulink.BlockDiagram.createSubsystem(blockHandles)`, then `set_param(newSubsystem, 'Name', 'DUT')`.
- Keep the Hub block, sources, sinks and scopes at the model root, outside `DUT`. `FDATool` also stays at the root, never inside `DUT`.
- When you report block paths, give the real path from `get_param(block, 'Parent')`, for example `<model>/DUT/FFT`.

## Library hierarchy

`XilinxModelComposer/AI Engine` (load with `load_system('XilinxModelComposer')` if not already loaded):

| Subpath | Contents |
|---|---|
| `DSP/Buffer IO` | Buffer-based DSP primitives: `FFT`, `IFFT`, `DFT`, FIR variants (`FIR Symmetric`, `FIR Asymmetric`, `FIR Halfband`, `FIR Decimation`, `FIR Interpolation`), `Mixer`, `DDS`, `Window Function`, `Matrix Multiply` |
| `DSP/Stream IO` | Stream-based variants: `FFT Stream`, FIR `*_Stream` variants, `DDS Stream` |
| `Interfaces` | `FIFO`, `PLIO`, `Shared Buffer` — AIE↔PL data movement |
| `Signal Routing` | `Bus Creator`, `Bus Selector`, `Goto`, `From` |
| `Sources` | `RTP Source` (run-time parameter input) |
| `Sinks` | `Scope`, `Display`, `To Workspace`, `To File` |
| `Tools` | `FDATool` (filter design), `bfloat16` conversion, size conversion |
| `User-Defined Functions` | `AIE Kernel`, `AIE Class Kernel`, `AIE Graph` — custom compute |

## Block documentation (VMC_Help)

Per-block reference markdown lives at:

```
https://raw.githubusercontent.com/Xilinx/VMC_Help/2026.1/AIE/<block_name>/README.md
```

`<block_name>` is usually the block's display name with spaces changed to underscores and capitalization preserved. These pages follow that rule: `FFT`, `FFT_Stream`, `FIR_Symmetric`, `Window_Function`, `DDS`, `Mixer`. These do not, against the published 2026.1 tree:

| Block | Help directory |
|---|---|
| FIR Halfband | `FIR_Halfband_Decimator` or `FIR_Halfband_Interpolator`, each with a `_Stream` page |
| FIR Decimation | `FIR_Symmetric_Decimation` or `FIR_Asymmetric_Decimation`, each with a `_Stream` page |
| Matrix Multiply | `GEMM` or `GEMV` |
| AIE Kernel | `AIE_Kernel_Function` |
| AIE Class Kernel | `AIE_Class_Kernel_Function` |
| AIE Graph | `AIE_Graph_Function` |
| RTP Source | no page under `AIE/` |

MATLAB mask display names were not re-checked. When the slug is not in this table, browse https://github.com/Xilinx/VMC_Help/tree/2026.1/AIE before fetching a README.

Use `WebFetch` to retrieve the markdown when block-level parameter detail is needed.

## Buffer IO vs Stream IO

| Trait | Buffer IO | Stream IO |
|---|---|---|
| Data transfer | Whole buffers transferred at invocation boundaries | Continuous, sample-at-a-time or small chunks |
| Latency | Higher (must fill buffer first) | Lower |
| Use case | Block-based algorithms (FFT over a window) | Real-time pipelines |

Default to Stream IO for low-latency dataflow; Buffer IO for naturally block-oriented work like windowed FFT.

## Super Sample Rate (SSR)

SSR = number of parallel data lanes processed per AIE invocation. Multiplies throughput at the cost of additional AIE tiles and split/merge logic.

- SSR=1: single port pair
- SSR=N: N input ports + N output ports

**Sample distribution for SSR=N over N samples:** stream `i` (1-indexed) takes indices `i:N:end`. So for SSR=4, stream 1 sees samples 1, 5, 9, 13... and stream 2 sees 2, 6, 10, 14....

Splitting is built with `Selector` blocks (one per stream); merging with `Matrix Concatenate` (each lane passed through `To Fixed Size`). This drop has no SSR reconfiguration skill. When `ssr` changes, rebuild those split and merge subsystems by hand.

## FFT (Buffer IO and Stream variants)

Most-used AIE DSP block. Key parameters:

| Parameter | Meaning | Typical |
|---|---|---|
| `point_size` | FFT length | 64, 128, 256, 512, 1024, 2048, 4096 |
| `input_window_size` | Input buffer size (Buffer IO); usually equals `point_size` | same as `point_size` |
| `ssr` | Super Sample Rate | 1, 2, 4, 8, 16 |
| `shift_val` | Output divide by 2^shift_val (overflow protection) | `floor(log2(point_size))` is a safe starting guess |
| `data_type` | `cint16`, `cint32`, or `cfloat` | `cint16` for most DSP work |
| `twiddle_type` | Twiddle precision | `cint16` typical |
| `rnd_mode` | Rounding | `Round convergent to even` for best numerical properties |
| `sat_mode` | Saturation on the output cast | `1-Asymmetric`. **The default is `0-None`, which wraps.** |

**Set-order trap:** validation requires `input_window_size` to be set before `point_size`. When using `model_edit`'s `configure` op, send `input_window_size` in a separate call before `point_size`, or sequence them deliberately within a single `evaluate_matlab_code` call:

```matlab
fftBlock = 'MyModel/FFT';
set_param(fftBlock, 'input_window_size', '512');   % FIRST
set_param(fftBlock, 'point_size',        '512');   % then this
set_param(fftBlock, 'ssr',               '2');
set_param(fftBlock, 'shift_val',         '9');
set_param(fftBlock, 'sat_mode',          '1-Asymmetric');
```

## FIR variants

| Variant | When to use |
|---|---|
| `FIR Symmetric` | Symmetric coefficients — uses ~half the multipliers |
| `FIR Asymmetric` | General arbitrary coefficients |
| `FIR Halfband` | Specialized 2:1 decimation/interpolation |
| `FIR Decimation` | FIR with downsampling factor |
| `FIR Interpolation` | FIR with upsampling factor |

Common parameters: `coeff_data` (vector or workspace expression), `input_window_size`, `shift_val`, `rnd_mode`, `data_type`, `coeff_type`.

```matlab
coeffs = fir1(31, 0.4);              % design 32-tap lowpass in MATLAB
set_param(firBlock, 'coeff_data', mat2str(coeffs));
```

## AIE data types

| Type | Use |
|---|---|
| `cint16` | Default DSP. Best balance of precision/resources. Hardware-efficient complex math. |
| `cint32` | Higher dynamic range when `cint16` saturates. |
| `cfloat` | Floating-point precision. Highest range, highest cost. |
| `int16`, `int32`, `float` | Real-valued counterparts. |

## AIE-specific parameters

**Rounding modes** (`rnd_mode`). The mask is a popup taking the human-readable strings below, *not* the DSPLib macro names. Passing `rnd_mode_conv_even` is rejected — the underlying C++ enumerators are spelled `rnd_conv_even` and are not what the mask accepts either.

| Block group | Accepted `rnd_mode` values |
|---|---|
| FFT / IFFT (all variants) | `Round to positive infinity`, `Round to negative infinity`, `Round symmetrical to infinity`, `Round symmetrical to zero`, `Round convergent to even`, `Round convergent to odd` |
| All other AIE blocks | the six above, plus `Floor` and `Ceiling` |

Prefer `Round convergent to even` (round half to even) unless the algorithm requires otherwise. A freshly added Buffer IO FFT reads back `Round to positive infinity`. Note that **FFT and IFFT do not offer `Floor` or `Ceiling`** — `set_param` on either raises `Invalid setting in FFT block (mask) 'FFT' for parameter 'rnd_mode'`. The exact list is release- and AIE-variant-dependent, so read it off the mask (`Simulink.Mask.get`) rather than assuming.

**Saturation** (`sat_mode`): `0-None`, `1-Asymmetric`, `3-Symmetric`. **The mask default is `0-None`, which crops on the MSB side — that is, it wraps.** `shift_val` alone does not protect you: it scales the output but the final cast still wraps, so a request to avoid overflow needs `sat_mode` set as well as `shift_val`. Use `1-Asymmetric` to saturate across the full signed range, or `3-Symmetric` to clamp at `±(2^(n-1)-1)`. (The DSPLib graph template defaults `TP_SAT` to 1, so the VMC mask default is the more dangerous of the two.)

**`shift_val`** divides output by 2^shift_val to prevent fixed-point overflow. For an N-point FFT, `shift_val = floor(log2(N))` is the conservative starting point (FFT amplifies by ~N). Pair it with `sat_mode` above.

**`input_window_size` / `output_window_size`** define buffer sizes for Buffer IO blocks. Typically equal to the algorithm's natural block size and a multiple of the data type's element size.

## Common errors

**"Input window size must be set before point size"** — set `input_window_size` first; see the FFT set-order trap above.

**Port count mismatch after changing SSR** — changing `ssr` rewrites port counts; existing connections to the block break. Rebuild the splitting and merging subsystems by hand.

**Data type mismatch** — `data_type` parameter doesn't match the upstream signal. Probe with `model_query_params` or insert a converter.

## Next

When a parameter is not in this reference, query it with `vmc-query-block-library`. Configure the Hub with `vmc-hub-configuration` after the `DUT` subsystem exists (see Design structure). Session setup is `vmc-setup`. The HDL library is `vmc-hdl-block-library`. AI Engine simulation handoff is `vitis-aie-simulation`. AI Engine source authoring stays with `vitis-aie`.

## References

- [AI Engine DSP Library](https://docs.amd.com/r/en-US/Vitis_Libraries/dsp/index.html)
- [VMC User Guide (UG1483) — AIE Library](https://docs.amd.com/r/en-US/ug1483-model-composer-sys-gen-user-guide/AIE-Library)
- [Versal AI Engine Architecture (AM009)](https://docs.amd.com/r/en-US/am009-versal-ai-engine/AI-Engine-Architecture)
- VMC_Help block docs: https://github.com/Xilinx/VMC_Help/tree/2026.1/AIE
