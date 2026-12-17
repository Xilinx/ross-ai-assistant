---
name: vitis-create-aie-kernel
description: >-
  Write a new AI Engine (AIE) kernel, ADF graph or project from a plain-English description. Use when
  asked to author or create an AIE kernel, a graph, an AIE or AIE-ML design, or the kernel files
  (header, source, aie.cfg, floorplan constraints, graph, PLIO/GMIO test application, Makefile) for custom
  functionality such as a moving average, FIR, vector add or matrix multiply. Writes a vectorized AIE API
  implementation, builds it, checks it in x86sim against a golden model and self-reviews against UG1079.
  Covers single- and multi-kernel graphs (pipelines, cascade, tiled matrix multiply, widget chains) for AIE
  (VCK190) and AIE-ML (VEK280) only; other parts, such as VEK385, are refused. Also creates or updates any one of those files on its own. Before writing a
  kernel, checks whether the DSP or Solver Library already has the function (FIR, FFT, GEMM, QRD, ...) and asks
  whether to use it (vitis-aie-create-dsplib) or write a custom kernel. Not for building or simulating an
  existing project.
license: MIT
compatibility: Requires Vitis 2026.1+ (v++, x86simulator, aiesimulator) and Python 3.8+. AIE and AIE-ML devices.
metadata:
  author: Mark Rollins, Michal Lechtanski
  version: "1.1.0"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Create an AI Engine Kernel

Turns a design description into a complete, buildable AI Engine project and proves that it works.
Each file type has a reference in `references/` with the exact template and naming rules. Follow the
reference for every file you write.

## Choose the mode first

| Request | Mode | Steps |
|---|---|---|
| Describes an algorithm or computation ("a kernel that…", "moving average", "FIR", "matrix multiply") | **Full** | 0 → 12 |
| Asks for all the kernel files but gives no computation (ports, sizes, LUTs only) | **Scaffold** | 1–4, 6–9, with an empty `run()` body. No build |
| Asks for one file or one change ("write the aie.cfg", "add a port to the header", "create the app file") | **Single file** | Only the matching reference. Do not build unless asked |
| Another skill sends you here for one step (e.g. "application step", "graph pattern") | **Delegated** | Only the named reference, with the caller's names. Do not run the rest of the workflow |

If the request says not to build or simulate, skip step 10 and say so in your summary (still run the step 11 self-review and write the README, step 12, and mark the results as not run).

## DO

- Check device legality (step 2) **before** writing any file.
- Use the AIE API (`aie::vector`, `aie::mul/mac`, iterators) for the main computation, and keep the hot loop free of scalar per-sample arithmetic.
- Pin the numeric contract (types, shift, rounding, saturation, state across iterations) before you write code. Implement the golden model from the same contract.
- Keep names consistent across files: kernel class `KERNEL`, `NSAMP_<PORT>` sizes, graph port names = app port names, plio files `data/<port>.txt`.
- Build and run x86sim, and fix the errors yourself (see `references/troubleshooting.md`) before you report success.

## DON'T

- Don't generate code for a data type or operation that the target device doesn't support. Refuse and propose the nearest legal alternative.
- Don't claim a build or simulation passed unless you ran it and read the log.
- Don't report success, or end the task, before step 11 is done and its checklist line is in the summary.
- Don't edit the compiler config or Makefile templates beyond what the references allow.
- Don't use dynamic allocation, `std::` containers, or division in kernel hot loops.
- Don't include the AIE API in the `.hpp` or call its functions there (for example `aie::set_rounding`). The graph also compiles the header, and the AIE API types clash with the ADF ones in that compile on newer toolchains. They belong in the `.cpp` (rounding and saturation at the top of `run()`).

## Architecture gotchas (verified with Vitis 2026.2)

| Gotcha | What to do |
|---|---|
| Rounding/saturation at power-up is floor, no saturation | For fixed-point (integer) outputs, always set `conv_even`/`saturate` at the top of `run()`, not in the constructor: they are tile state (`references/cpp.md`). Float kernels do not need them: the float path has no shift-round-saturate stage |
| AIE-ML: `acc32` → `to_vector<int32>(shift)` is a bit-cast (no shift, round or saturate) | Shift into a narrower type, or use a wider accumulator (`acc48`/`acc64`) when a shifted 32-bit result is needed |
| AIE-ML: `aie::abs_square<int32>(v, shift)` gives wrong results | For a cint16 vector use real/imag `mac`s (`references/algorithm.md`), or `aie::mul<cacc48>(v, aie::conj(v))` (complex tag, result in the real part). A real tag (`acc48`) does not compile for complex operands |
| AIE-ML: `aie::mul(int16, int16)` returns `acc32`. An `acc48` mmul is held as `acc64` | Write `aie::mul<acc48>` explicitly. Declare cascade ports `output_cascade<acc64>` on AIE-ML and `<acc48>` on AIE |
| `sliding_mul_sym` and `aie::sincos` exist on AIE only. `aie::add(acc, acc)` exists on AIE-ML only | Use the generic forms in `references/aie-api-cheatsheet.md` |
| "UDM Placer Did NOT Finish" | A buffer is larger than half a memory module: reduce samples per iteration |
| AIE-ML: at most 1 input and 1 output stream per kernel | Use buffer ports, or split across kernels |
| AIE: tile-DMA `tiling_parameters` for matrix tiles fail the hw compile ("DMA S2MM requires BD 32 : Limit 16"), and x86sim does not catch it | Tile inside the kernel on AIE (`references/multi-kernel-graph.md`) |
| AIE: bfloat16 is not supported | Refuse at step 2 |
| AIE-ML: float16 (IEEE half) and the int8 `mul8`/`mul16` intrinsics are not supported. cfloat is supported (multiplies emulated) | Refuse at step 2, or use bfloat16/cint16 |
| `x86simulator` exits 0 on a deadlock and truncates outputs | The Makefile `x86sim` target checks the log; always compare output lengths |

## Mandatory Workflow (Full mode)

### 0. Check the DSP and Solver Library first (`references/library-overlap.md`)
If the algorithm matches a function the DSP or Solver Library provides (FIR, FFT, GEMM, QRD, ...), ask the user,
once, whether to use the library (hand off to `vitis-aie-create-dsplib`) or write a custom kernel anyway, and wait.
Skip this step when the user already asked for a custom kernel, or in Scaffold, Single file and Delegated modes.
If the user already asked for a library block ("add an FFT using the DSP library"), do not ask: hand off to
`vitis-aie-create-dsplib`. If that skill is not installed, say so, ask once for the library location, and build nothing
hand-made unless the user asks for it.
The answer decides whether the Makefile carries `DSPLIB_ROOT` (step 9).

### 1. Capture the specification
Record the following, and ask only for what is missing and cannot be defaulted:
- kernel (or design) name
- target part
- every port: direction, stream/buffer, data type, samples per iteration, top-level plio/gmio
- LUTs
- number of graph iterations
- the algorithm, with its numeric contract

Defaults: buffer ports, `plio_64_bits`, round to nearest with ties to even (`conv_even`), saturate, one graph iteration.

| Part | Board | Architecture |
|---|---|---|
| `xcvc1902-vsva2197-2MP-e-S` | VCK190 | AIE |
| `xcve2802-vsvh1760-2MP-e-S` | VEK280 | AIE-ML |

### 2. Check legality, before any code (`references/device-rules.md`)
Check the data types, accumulator needs, intrinsics, memory per tile and buffer sizes against the
target architecture. If the request can't be built as stated, **stop**. Write no files, explain the
rule that blocks it, and propose a legal alternative (another type, another device, a tiled or
multi-kernel split). Open the reply with one sentence "`<item>` is not supported on `<device>`"
(`references/device-rules.md` §Refusal procedure). Requests for int8 MAC intrinsic tuning on AIE belong to the `vitis-aie-int8-mac` skill.
**Only VCK190 (AIE) and VEK280 (AIE-ML) are supported.** For VEK385 (AIE-MLv2) or any other part, or an architecture
you cannot identify from `references/device-rules.md` §1: write no files and do not guess the rules from a datasheet or a
platform file. Open with "`<part>` is not supported by this skill", offer VCK190 or VEK280, or point to `vitis-aie` for a
hand-built project on that part, and wait.

### 3. Kernel header (`references/hpp.md`)
Write the class, `run()` signature, `NSAMP_*` sizes, LUT members and registration. For multi-kernel
designs, write one header per kernel class.

### 4. Kernel source scaffold (`references/cpp.md`)
Write the includes, the `run()` signature with rounding/saturation set at its top (fixed-point outputs only; not needed for float), and the constructor with LUT
initialization.

### 5. Implement the algorithm (`references/algorithm.md`, `references/aie-api-cheatsheet.md`)
Fill `run()` with a vectorized implementation:
1. Choose the lanes and accumulator for the type pair and architecture.
2. Choose the I/O access (buffer iterators or stream reads).
3. Handle state across iterations (margin or internal delay line).
4. Write the main loop with pipelining pragmas.
5. Apply shift/round/saturate exactly as the contract says.

### 6. Compiler config (`references/cfg.md`)
Write `aie.cfg` from the template.

### 7. Floorplan constraints (`references/aiecst.md`)
Write `KERNEL_app.aiecst` from the template. Leave it empty unless the user asks for a placement (or a cascade needs one). Then pin the kernel with the `NodeConstraints` tile example in the reference.

### 8. Graph (`references/graph.md`, `references/multi-kernel-graph.md`)
- **One kernel:** graph ports, connections, buffer `dimensions`, LUT vectors.
- **Several kernels:** kernel-to-kernel buffer/stream connections with matching types and sizes, FIFO depths, cascade chains, DMA tiling for matrix data, widget stages (stream↔buffer, real→complex).

### 9. Application and Makefile (`references/app.md`, `references/makefile.md`)
Write the dummy top graph with plio/gmio ports, `run(<iterations>)`, and the Makefile for the user's part. Add the `DSPLIB_ROOT` include paths only if the user chose to reuse library headers in step 0. Otherwise leave them out.

### 10. Verify (`references/verify.md`, `scripts/plio.py`)
1. Write a golden model from the numeric contract.
2. Generate the input stimulus and the golden output into `data/<port>.txt` (the app points the PLIO ports at these files, and no other step creates them).
3. Run `make x86com x86sim`, and compare `x86simulator_output/data/<port>.txt` against the golden with the contract's tolerance.
4. On a failure, read the log, fix and rerun, at most 5 attempts. If it still fails, report the remaining failure.
5. Run `make` (hw target) once to confirm the design compiles for the device.

### 11. Self-review (`references/coding-checklist.md`) - mandatory, do it before the final answer
A passing build and compare does not finish the task. Open `references/coding-checklist.md`, go through every item on your
own files, and fix every mandatory item (or list it as a deviation). Then rebuild if you changed code. The summary must
contain all of these, and the task is not complete without the checklist line:
- the files written
- the build and x86sim results, with the max error
- `Checklist: <N>/<N> mandatory items passed, <n> fixed, deviations: <list or none>`
- any deviation from the request

### 12. README (`references/readme.md`)
Write `README.md` in the project directory from the template: what the kernel computes, ports and sizes, the numeric contract, how to build and run, and the results of step 10.

## Failure handling

| Situation | Action |
|---|---|
| Illegal type/operation for the device | Stop at step 2: refuse with the reason and an alternative |
| Compile error | `references/troubleshooting.md`. Fix and rebuild |
| x86sim mismatch | Check the numeric contract (shift, rounding, saturation, iteration state), then the data format (`scripts/plio.py`) |
| Buffer does not fit tile memory | Reduce samples per iteration, or split across kernels (`references/multi-kernel-graph.md`) |
| Tools not found | Report that Vitis is not set up. Do not fabricate results |

## Related skills

Hand off only when the condition holds and the skill is installed. Details in `references/library-overlap.md`.

| Skill | Use when |
|---|---|
| `vitis-aie-create-dsplib` | The function exists in the DSP or Solver Library, or the user asks for a library block (FFT, FIR, ...) |
| `vitis-aie` | The user wants an IDE, platform or full-system build, or a part this skill does not support |
| `vitis-aie-simulation` | The user wants `aiesimulator` run on a compiled design, hardware-accurate results, or a golden comparison beyond step 10 |
| `extract-aie-loop-ii` | The user asks for loop initiation interval (II) or cycles per iteration from the compiler log |

## References

| File | Use for |
|---|---|
| `references/library-overlap.md` | Step 0: library functions, the question to ask, what each answer does, related skills |
| `references/device-rules.md` | AIE vs AIE-ML types, accumulators, lanes, memory limits, refusal procedure |
| `references/hpp.md` | Kernel class header template, ports, sizes, LUTs |
| `references/cpp.md` | Kernel source template, constructor, `run()` signature |
| `references/algorithm.md` | Turning an algorithm into vectorized AIE API code (UG1079 practice) |
| `references/aie-api-cheatsheet.md` | AIE API calls with per-architecture notes |
| `references/cfg.md` | `aie.cfg` template |
| `references/aiecst.md` | Floorplan constraints template |
| `references/graph.md` | Single-kernel graph template |
| `references/multi-kernel-graph.md` | Pipelines, cascade, tiled GEMM, widget chains |
| `references/app.md` | Top-level application with plio/gmio ports |
| `references/makefile.md` | Makefile template |
| `references/verify.md` | Golden model, PLIO file formats, x86sim, comparison |
| `references/coding-checklist.md` | UG1079 self-review checklist |
| `references/readme.md` | Project README template |
| `references/troubleshooting.md` | Compile and simulation errors → fixes |
| `scripts/plio.py` | Write/read/compare PLIO text files |

Further reading: AI Engine Kernel and Graph Programming Guide (UG1079), AI Engine Tools and Flows (UG1076),
the AIE API reference, and the open-source Vitis DSP Library (github.com/Xilinx/Vitis_Libraries, `dsp/`).
