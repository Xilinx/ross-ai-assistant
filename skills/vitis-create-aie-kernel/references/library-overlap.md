<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Check the DSP and Solver Library first (Step 0)

Used in **Full** mode, before step 1. The Vitis DSP Library and Solver Library already provide tested,
tuned AIE graphs for the functions below. A hand-written kernel is the point of this skill, so this step is a
question, not a change of default.

## When it applies

Run it when the request describes an algorithm that matches a row below (by function, not by the word the user
used). Skip it, and say nothing about the library, when:
- the mode is Scaffold, Single file or Delegated (see "Choose the mode first")
- the user already said "custom", "from scratch", "hand-written", or named a numeric contract the library cannot meet
- the function is not in the tables

## DSP Library (`Vitis_Libraries/dsp`, AIE)

| Function the user asks for | Library graph |
|---|---|
| FIR, single rate (asymmetric, symmetric) | `fir_sr_asym`, `fir_sr_sym` |
| FIR, decimating, interpolating, halfband, fractional resampling | `fir_decimate_asym/sym/hb`, `fir_interpolate_asym/hb`, `fir_resampler` |
| FIR, multi-channel time-division | `fir_tdm` |
| FFT / IFFT (1 channel, 2 real channels, mixed radix, 2-D, large decomposed), DFT | `fft_ifft_dit_1ch`, `fft_dit_2ch_real`, `mixed_radix_fft`, `fft_ifft_2d`, `vss_fft_ifft_1d`, `dft` |
| FFT window (Hamming, Hann, Blackman, Kaiser) | `fft_window` |
| GEMM, GEMV | `matrix_mult`, `matrix_vector_mul` |
| Transpose, Hadamard product, Kronecker product, outer product | `transpose`, `hadamard`, `kronecker`, `outer_tensor` |
| Sort | `bitonic_sort` |
| Convolution, correlation | `conv_corr` |
| Cumulative sum | `cumsum` |
| Euclidean distance | `euclidean_distance` |
| Function approximation (sin, cos, log, ...) | `func_approx` |
| Mixer, NCO | `dds_mixer`, `dds_mixer_lut` |
| Sample delay | `sample_delay` |
| Stream/buffer interface change, real to complex | `widget_api_cast`, `widget_real2complex` |

## Solver Library (`Vitis_Libraries/solver`, AIE)

| Function the user asks for | Library graph |
|---|---|
| Cholesky | `cholesky` |
| QR decomposition | `qrd`, `qrd_hh` |
| Forward/backward substitution | `substitution` |
| SVD | `svd` |
| Eigenvalues | `eigenvalue` |
| Least squares via Cholesky | `ls_cholesky_solver` |
| Pseudoinverse | `mp_pseudoinverse_svd` |

The solver's PL (HLS) functions (`getrf`, `potrf`, `gelinearsolver`, ...) are not AIE kernels. Do not offer them.

The list follows `dsp/L2/meta/api.json` and `solver/L2/meta/api.json` in the library. If the user names a library
function that is not here, check those files before you say it does not exist.

## The question

Ask once, in one message, and wait for the answer:

> The Vitis `<DSP|Solver>` Library already provides `<graph>` for this. Do you want to
> 1. **use the library**: I hand off to `vitis-aie-create-dsplib` and it instantiates `<graph>` for you, or
> 2. **write a custom kernel** anyway (hand-written AIE API code; the library is not used), or
> 3. **write a custom kernel that reuses library headers** (you give me the library location).

Name only the skill that is installed. If `vitis-aie-create-dsplib` is not installed, say
that, and offer options 2 and 3 only.

## What each answer does

| Answer | Do |
|---|---|
| 1. Use the library | Stop this skill. Load `vitis-aie-create-dsplib` with the user's request (function, data type, sizes, part). Write no kernel files |
| 2. Custom, no library | Continue at step 1. The Makefile has **no** `DSPLIB_ROOT` and no `DSPLIB_OPTS` (`references/makefile.md`) |
| 3. Custom, reuses library headers | Continue at step 1. Get the library root from the user (or the `get-vitis-library` skill). Use the Makefile variant **with** `DSPLIB_ROOT`; the build stops with an error if it is unset |
| No answer, or the user says "just do it" | Treat as 2 and say so in the summary |

State the answer in the final summary: `library not used`, or the library path.

## Related skills

Hand off only when the condition holds and the skill is installed. Otherwise, continue with the inline steps.

| Skill | Hand off when |
|---|---|
| `vitis-aie-create-dsplib` | The user picked option 1 above, or later asks to add a library block (FFT, FIR, ...) to this project |
| `vitis-aie` | The user asks for an IDE, platform or full-system build, or a part other than VCK190/VEK280 |
| `vitis-aie-simulation` | The user asks for `aiesimulator`, hardware-accurate results, or a golden comparison beyond step 10 |
| `extract-aie-loop-ii` (internal) | The user asks for loop II, or for cycles per iteration from the compiler log |
| `vitis-aie-int8-mac` | AIE int8 MAC tuning (already in step 2) |
