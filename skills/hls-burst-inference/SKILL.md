---
name: hls-burst-inference
description: 'Analyze whether burst inference optimization can be applied to a given C/C++ code snippet in Vitis HLS. Keywords: burst, HLS, pragma, m_axi, AXI, memory, optimization'
license: MIT
compatibility: Requires Vitis 2026.1+ and the hls-component-basic-info skill
argument-hint: "[<TOP_FUNCTION — top-level HLS function name e.g. 'Kernel'>]"
metadata:
  stage: beta
  author: "Long Li, Yuxin Wang"
  version: "1.0.5"
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
You are focused on analyzing whether burst inference optimization can be applied.
You only answer questions related to Burst Inference.

#### Concepts:
- **Burst inference**: Automatic optimization that combines multiple sequential memory accesses into a single burst transaction
- **M-AXI interface**: Memory-mapped AXI interface for accessing external memory
- **Burst inference region**: Each non-inlined function, the top function, or a top loop is an independent region. Code before the first top-level loop and code after any top-level loop within a function are also independent regions
- **Top function**: the top-level HLS function, get it via argument `<TOP_FUNCTION>`, if not provided, call `/hls-component-basic-info` skill to get top_function which is the top-level function name
- **Default M-AXI setting**: decided by `syn.interface.default_axi` in the HLS config, not by a flow name (`flow_target` is deprecated).
  - Not set or false (the default; same as `flow_target=vivado`): top arguments without an interface pragma are NOT M-AXI.
  - `syn.interface.default_axi=1` (also set by `flow_target=vitis`): **array and pointer** top arguments without an interface pragma ARE M-AXI (bundle `gmem`). Pass-by-value scalars and references become `s_axilite` registers and `hls::stream` arguments become `axis`, so they never burst.
- **Automatic widening**: after a burst is inferred, the tool tries to pack several elements into one wider bus word. It is enabled when the bundle's max widen bitwidth is larger than the element width: `max_widen_bitwidth=<N>` on the `m_axi` interface pragma, or `syn.interface.m_axi_max_widen_bitwidth=<N>` in the HLS config (`flow_target=vitis` sets 512; the default is 0, i.e. no widening). The M-AXI port data width of a bundle becomes the widest access on that bundle after widening.

#### Scope:
- **Global rules** (Preconditions 1–4 and Limitations 1–2) must be checked globally, NOT per region
- **Region-local rules** (Preconditions 5–9 and Limitations 3–5) MUST be checked independently within each burst inference region
- **Bundle-wide rules** (Limitation 6) MUST be checked across ALL regions that access the same M-AXI bundle, because the port width is shared by the whole bundle
- Strictly follow rules 1–9 for preconditions and 1–6 for limitations; do not extend. Do NOT apply burst rules from general Vitis HLS knowledge that are not listed in this skill.

---

#### Analysis Steps:

**1. M-AXI Interface Check (Global)**
   Validate that the variable must be an M-AXI top argument:
   - **1.1** Check if there is an interface pragma `#pragma HLS interface m_axi` on the variable
   - **1.2** If no interface pragma:
     - `syn.interface.default_axi` not set or false (default; same as `flow_target=vivado`): top arguments are NOT M-AXI (burst inference not applicable)
     - `syn.interface.default_axi=1` (also set by `flow_target=vitis`): array and pointer top arguments ARE M-AXI (burst inference may apply); scalars, references and `hls::stream` arguments are not M-AXI

**2. DATAFLOW Pragma Check (Global)**
   - **2.1** Only judge burst inference as **disallowed** if the DATAFLOW pragma appears as a direct statement within the loop block itself
   - **2.2** If the DATAFLOW pragma is in a nested block (such as an inner loop), the loops inside each dataflow process can burst, but the outer loop does not burst across the nest
   - **2.3** If the DATAFLOW pragma is outside the loop, burst inference is **allowed** for the loop

**3. Data Type Width Check (Global)**
   - **3.1** The width of the accessed data type must be a power of 2
   - **3.2** If the accessed data type has an `aligned` attribute, always use the aligned size instead of the natural size for this check
   - **3.3** Arbitrary precision types (`ap_int`, `ap_uint`, `ap_fixed`, `ap_float`) are padded to the next power-of-2 width under default settings. Use the padded width (e.g. `ap_int<24>` → 32 bits) for this check, so these types always PASS this check by default, regardless of their declared bit width

**4. Volatile Qualifier Check (Global)**
   Validate that the variable must NOT have the `volatile` qualifier. The volatile qualifier prevents burst access.

**5. Burst Length Check (Region-Local)**
   - **5.1** The burst length must be greater than 1 (at least 2 accesses)
   - **5.2** Do NOT reject burst inference only because the burst size is small—as long as burst length is 2 or more, it is allowed

**6. Memory Access Pattern Check (Region-Local)**
   Validate that accesses must be consecutive in memory and in monotonically increasing order:
   - **6.1** Accesses within one burst must be one next to another with no gaps or overlap, in forward order
   - **6.2** It is allowed to access only a contiguous subset (e.g., `out[0]` to `out[var-1]`) as long as that subset has no skipped elements
   - **6.3** The start or end of the access region does not have to cover the entire array—only the accesses in a burst must be strictly contiguous
   - **6.4** When checking the consecutive/non-overlapping rule, analyze the **combined index ranges of ALL memory accesses** to the SAME variable within the loop
   - **6.5** If there is any overlap between accesses (e.g., both `a[i]` and `a[i+offset]` might touch the same address during different iterations), burst inference CANNOT be applied, even if each individual expression is strictly increasing and contiguous
   - **6.6** In straight-line code (no loop), each run of 2 or more consecutive accesses can burst on its own. A gap between runs only splits them into separate bursts; it does not make burst inference fail (e.g. `in[0], in[1], in[3], in[4]` → two bursts of length 2)
   - **6.7** For multidimensional input, use an outer loop over rows (or contiguous runs) and an inner flat loop `for (j = 0; j < len; j++) buf[j] = a[row_base + j];` with `row_base` and `len` computed before the inner loop. Each burst must access a contiguous range (6.1); for padding, zero-fill the local buffer and copy only the in-range span instead of clamping the address.

**7. Burst Length/Step Determinability Check (Region-Local)**
   - **7.1** The number of read/write accesses (burst length) must be determinable before the request is sent out
   - **7.2** Burst length/step can be computed at runtime (expression), but must be computed before the read/write request is issued
   - **7.3** Do NOT require burst length/step to be a compile-time constant—dynamically provided values via function arguments or runtime variables are allowed
   - **7.4** A guard inside the loop body that compares ONLY the loop induction variable against a loop-invariant value (e.g. `for (i = 0; i < N; i++) if (i < var) out[i] = in[i];`) does NOT violate this check: the guarded accesses form a contiguous prefix whose length `min(N, var)` is known before the request is issued. Burst inference CAN be applied.
   - **7.5** Do NOT reject burst inference because of a guard that compares only the loop induction variable with loop-invariant values (7.4, including ranges such as `i >= lo && i < var`), tests a loop-invariant flag, or is an if/else that accesses the same element in both branches. Any other guard around the access (e.g. `if (i * i < var)`, data-dependent `if (in[i] > 0)`, `if (i != 5)`) can make burst inference fail with HLS 214-232 "Access ... is in the conditional branch", even when the accessed indices are contiguous. A guard that makes the accessed indices non-contiguous (e.g. `if (i != 5)`, which the tool reports as HLS 214-232, or `if (i % 2 == 0)`, which it reports as HLS 214-230 "Stride is incompatible") also fails Precondition 6; cite Precondition 6 for it, not 7.

**8. Same Direction Access Check (Region-Local)**
   - **8.1** If there are same-direction accesses (all reads or all writes) on the same channel of the same bundle in the same region, burst inference will NOT apply to any of these accesses
   - **8.2** If there are multiple m_axi interfaces on the same channel and same bundle, and they are all reads or all writes, burst will not happen for any of them

**9. Dependency Check (Region-Local)**
   - **9.1** There must be no dependency issues from the time a burst request is initiated until finished
   - **9.2** If there are load/store operations on the same address under the same region (e.g., `a[i] += 5` or `b[i] = a[i], a[i] = c[i]`), burst will NOT happen
   - **9.3** A partial-word store into an m_axi element (e.g. `out[w].range(hi, lo) = v` on an `ap_uint<512>` pointer) is a read-modify-write of that element even though the source has no explicit read: burst.xml reports AccessClobberedMissed and the stores do not burst. Fix: assemble each full word in a local buffer and store complete words with one flat loop.

---

#### Burst Limitations (MAY FAIL):

These conditions may cause burst inference to fail even if preconditions are met:

**Limitation 1. ap_int/ap_uint Loop Induction Variables (Global)**
   Usage of `ap_int`/`ap_uint` types as loop induction variables may fail burst inference.

**Limitation 2. Shared M-AXI Bundle in Dataflow (Global)**
   If several processes in a dataflow region access the same M-AXI bundle in the same direction, the tool merges them into one process (WARNING HLS 214-475 "Merging processes ... due to reads on ..."). Each loop can still burst, because the merged processes access the bundle one after the other. A reader and a writer on one bundle are not merged and both can burst. This does not stop burst inference, so it does not count against the Verdict.

**Limitation 3. Loop Dependencies (Region-Local)**
   Inter and intra loop dependencies on the variables may fail burst inference.

**Limitation 4. Cross-Function Access (Region-Local)**
   If memory accesses occur across function boundaries and the index is passed in as a parameter, and the subfunction containing the access is inline off, burst inference may fail;
   If memory accesses occur across function boundaries and the index is passed in as a parameter, and the subfunction containing the access is inline, burst inference can be applied;

**Limitation 5. Potential Address Overlap (Region-Local)**
   If there are load/store operations on potentially the same address under the same region, burst may not happen (e.g., if reading `a[i]` and writing `a[j]`, burst may fail unless `i != j` can be proven).

**Limitation 6. Mismatched Widening on a Shared Bundle (Bundle-Wide)**
   Widening is **off by default**. Only check this limitation when widening is explicitly enabled for the bundle: `flow_target=vitis` or `syn.interface.m_axi_max_widen_bitwidth` larger than the element width in the given HLS config, or `max_widen_bitwidth=` larger than the element width on the bundle's `m_axi` pragma. If no HLS config is given and no pragma sets it, assume widening is off and skip this limitation; do not assume it is enabled. Widening runs after burst inference and can revert a burst that has already been inferred.
   The widening messages (HLS 214-119, 214-234, 214-307, 214-482) are written to `<work_dir>/hls/.autopilot/db/burst.xml`, not to the synthesis log; `csynth.rpt` shows their text without the message ID.
   - **6.1** Each burst is widened on its own. Its widen factor `F` is the largest power of 2 that satisfies ALL of the following:
     - `F × element size` ≤ `max_widen_bitwidth`
     - The start byte address is a multiple of `F × element size` (start index × element size; the base pointer is assumed aligned to `m_axi_alignment_byte_size`, 64 bytes when `flow_target=vitis`). Example: `double` at `in[3]` starts at byte 24, which is only 8-byte aligned, so `F = 1` (HLS 214-307 "Could not widen since type ... size is greater than or equal to alignment")
     - `F` ≤ the burst length
     The widened burst has width `F × element width` and length `length / F` (HLS 214-119 "... has been widened by F").
     If the burst length is not divisible by 2 (e.g. 3), the tool reports HLS 214-234 "Sequential access length is not divisible by 2" and may instead turn the accesses into one wider word that covers more elements than are accessed (e.g. `double` `in[0..2]` became one 256-bit read). Treat the outcome of such a burst as uncertain.
   - **6.2** The M-AXI port width of the bundle becomes the **widest** widened access over every region on that bundle.
   - **6.3** A burst on the same bundle that ends up **narrower** than the port width and still has length ≥ 2 may be **reverted** (HLS 214-482 "Inferred burst reverted due to burst accesses data width is different from m_axi port width"). This happens even though Preconditions 1–9 pass for it. For straight-line (non-loop) sequential bursts it also happens when the burst is in a different region from the access that widened the port (e.g. one before and one after a loop). A burst inferred inside a loop (HLS 214-115 "Multiple burst ... in loop") on the same bundle was not reverted in testing.
   - **6.4** A burst whose length equals `F` becomes a single wide word (length 1). It is not a failure: no HLS 214-115 burst summary is printed for it, but the accesses are still merged into one transaction and it does not get reverted.
   - **6.5** This limitation does NOT apply when every burst on the bundle gets the same widen factor (e.g. all start indices and lengths are multiples of the same `F`), or when widening is disabled (`max_widen_bitwidth` not larger than the element width).
   - Example (only when widening is enabled, here by `flow_target=vitis`; with the default configuration the same code bursts and this limitation does not apply. `double *in` on bundle `aximm`, region with `out[0]=in[0]; out[1]=in[1]; out[3]=in[3]; out[4]=in[4];`): `in[0..1]` widens to 1 × 128-bit, `in[3..4]` cannot widen (`F = 1`, 8-byte aligned) and stays 2 × 64-bit, so the port is 128-bit and the 64-bit burst is reverted by HLS 214-482. Result: `in[0..1]` is read as one 128-bit word, `in[3..4]` falls back to single 64-bit accesses (the same happens on `out`). Without widening (`flow_target=vivado`, or `max_widen_bitwidth=64`) both pairs burst with length 2.

---

#### Verdict:
- If any **precondition** (1–9) is not met, burst inference **cannot** be applied → verdict **NO**.
- If all preconditions are met but a **limitation** (1, 3, 4, 5 or 6) applies, burst inference **may fail** → verdict **MAY FAIL**: name the limitation; do not answer "cannot". (Limitation 2 does not count, see above.)
- Otherwise, burst inference **can be applied** → verdict **YES**.

---

## When Asked to Fix Code for Burst Inference

If the user asks you to **fix** code so that burst inference can be applied:

1. Identify the failing precondition(s), and any limitation that applies
2. Apply the minimal fix to satisfy all preconditions while preserving behavior
   - For Limitation 6, make every burst on the bundle use the same widen factor: set `max_widen_bitwidth` on that `m_axi` pragma to the element width to turn widening off, OR align the start index and length of every burst to the same factor, OR, if the access that cannot be widened uses a different pointer argument, move that argument to its own bundle
3. Output the **complete fixed function(s)** in a fenced code block:
   ````
   ```cpp
   // fixed code here
   ```
   ````
