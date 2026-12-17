<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Connectivity / Link `.cfg` Reference

Contents:

- [Stream connections](#stream-connections)
- [Number of compute units](#number-of-compute-units)
- [VSS output (build_output_type='VSS')](#vss-output-build_output_typevss)
- [Consume a VSS](#consume-a-vss)
- [Debug / profiling (optional)](#debug--profiling-optional)
- [Save temps / advanced (optional)](#save-temps--advanced-optional)
- [Rules & gotchas](#rules--gotchas)
- [Minimal AIE + mm2s/s2mm example](#minimal-aie--mm2ss2mm-example)

The V++ link needs to know how the component ports connect. This is expressed in
a connectivity `.cfg` (a `[connectivity]` section, plus optional link/debug
sections). The integration project consumes one or more cfg files
(`container_options.cfg_files`).

## Stream connections

Wire an output port of one kernel to an input port of another (or to the AI
Engine graph PLIO):

```
[connectivity]
stream_connect=mm2s_1.s:ai_engine_0.mygraph_in
stream_connect=ai_engine_0.mygraph_out:s2mm_1.s
```

Format: `stream_connect=<src_inst>.<src_port>:<dst_inst>.<dst_port>`.
- `<inst>` is `<kernel>_<cu_index>` (e.g. `mm2s_1` = first CU of the `mm2s`
  kernel); the AI Engine appears as `ai_engine_0`.
- The AIE port is `ai_engine_0.<logical PLIO name>` — the `logical_name` field of the compiled PLIO
  metadata. A graph that names its PLIOs (`create("DataIn1", …)`) links as `ai_engine_0.DataIn1`.
- If the graph created its PLIOs **unnamed** (the 2-arg `create(plio_32_bits, "…")`, as the
  shipped `simple` example does), the compiler names them `mygraph.in` / `mygraph.out`, and the
  logical names are `mygraph_in` / `mygraph_out`: link `ai_engine_0.mygraph_in` and
  `ai_engine_0.mygraph_out`, not the dotted `mygraph.in` and not `DataIn1` / `DataOut1`. A
  *nonexistent port* error (CFGEN 83-2284) means a wrong port name. Names are case-sensitive.

Author the `stream_connect=` lines in the cfg file and pass it via `cfg_files=` / `add_cfg_files`.

## Number of compute units

```
[connectivity]
nk=mm2s:1:mm2s_1
nk=s2mm:1:s2mm_1
```
`nk=<kernel>:<count>[:<name1>,<name2>,...]` instantiates CUs (CU names comma-separated). Default is 1 CU per
kernel named `<kernel>_1`.

## Memory mapping (`sp=`)

`sp=<cu>.<port>:<tag>` maps a PL kernel `m_axi` port, or an AIE GMIO port (`ai_engine_0.<gmio_port>`), to a
platform memory. Same cfg-file rules as `stream_connect`: put it in the `[connectivity]` section.

**The tag must be one the platform lists.** Run `platforminfo -p <platform.xpfm>` and use a `Bus SP Tag` value
from its Memory Information section. Tags differ by platform (vck190_base: `DDR`, `LPDDR`, `LPDDR1`;
vek280_base: `LPDDR1`, `LPDDR2`, `LPDDR3`), so never assume `DDR`.

```
[connectivity]
sp=vadd_1.in1:LPDDR1
sp=vadd_1.in2:LPDDR1
sp=vadd_1.out:LPDDR1
```

A tag the platform doesn't list fails the link with CFGEN 83-2287 *"--connectivity.sp directive applied with an
invalid sp tag: <tag>"*, then SYSTEM_LINK 82-96; the build returns non-zero and no `.xsa` is written. Fix the tag
from `platforminfo`.

## VSS output (`build_output_type='VSS'`)

When the integration project links with **`build_output_type='VSS'`** (Mode B —
`create_integration_project`; Mode A template one-shot is **XSA only**), the link cfg must
declare the subsystem with a **`vss=`** line under `[connectivity]` **before** `proj.build()`.
The tool does not add this from the shipped `aie_sys_design` template cfg (that file only has
`stream_connect` lines). **Leave `hw_design` empty** in `create_container_options` for VSS (the
part comes from the AIE component).

```
[connectivity]
vss=<vendor>:<library>:<vss_name>:<version>:<inst1>,<inst2>,...
```

- Colon-separated **vendor : library : VSS component name : version**, then a **comma-separated**
  list of kernel/AIE **instance names** (same names as `nk` / default `<kernel>_1`, plus
  `ai_engine_0` for the AIE).
- Example (aie_sys_design-style graph with named PLIOs (`DataIn1`, `Data_clip_*`, `DataOut1`), plus
  mm2s + polar_clip + s2mm):

```
[connectivity]
nk=mm2s:1:mm2s_1
nk=polar_clip:1:polar_clip_1
nk=s2mm:1:s2mm_1
vss=amd.com:vitis:aie_sys_vss:1.0:ai_engine_0,mm2s_1,polar_clip_1,s2mm_1
stream_connect=mm2s_1.s:ai_engine_0.DataIn1
stream_connect=ai_engine_0.Data_clip_in0:polar_clip_1.input
stream_connect=polar_clip_1.output:ai_engine_0.Data_clip_out0
stream_connect=ai_engine_0.DataOut1:s2mm_1.s
```

Before build, put **`vss=`** (and any `nk` / `stream_connect` lines) in the link cfg the project reads:

- With `cfg_files=["system.cfg"]`, the project creates `<proj>/system.cfg` holding the build settings only: append
  `"\n[connectivity]\nvss=..."` to it (append, don't overwrite).
- Without `cfg_files`, append the same `[connectivity]` and `vss=` lines to the generated
  `<proj>/hw_link/<container>-link.cfg`, which has no `[connectivity]` section yet.

The VSS-output link accepts **`proj.build(target='hw')` only** —
not `hw_emu`. The build writes the `.vss` (JSON) to
`<workspace>/<name>/build/hw/hw_link/<container>_vss/<vss_name>.vss`. Nested / hierarchical VSS uses additional `vss=` and `sc=` lines — see UG1701 *Linking a
VSS Component*.

## Consume a VSS

A project that consumes a `.vss` is an ordinary `XSA` project (`hw_design` = the `.xpfm`) with HLS kernels,
and it builds for both `hw` and `hw_emu`. It takes **no** `vss=` line. Pass `user_vss_path` as a **list**: a
string is accepted, split into characters, and the build fails with
`No rule to make target '<workspace>/<name>/s'`.

```python
opts = client.create_container_options(
    container_name="binary_container_1", hw_design="<platform>/vck190_base.xpfm",
    kernels=["mm2s", "s2mm"], user_vss_path=[vss], cfg_files=["system.cfg"])   # vss: path of the .vss
```

After create, `<proj>/system.cfg` ends in `[advanced]` and has no `[connectivity]`; add the `nk=` (only for a
non-default CU count or name) and `sc=` lines under `[connectivity]` (see Rules & gotchas 2). It then reads:

```
[connectivity]
nk=mm2s:1:mm2s_1
nk=s2mm:1:s2mm_1
sc=mm2s_1.s:ai_engine_0.mygraph_in
sc=ai_engine_0.mygraph_out:s2mm_1.s
```

- CUs packed inside a VSS are renamed `<vss_name>_<inst>` (e.g. `aie_sys_vss_mm2s_1` for the VSS-output example
  above); kernel names, `ai_engine_0` and the consumer's own CUs (`mm2s_1` here) keep their names. XRT looks
  kernels up by kernel name, so `xrt::kernel(device, uuid, "mm2s")` is unaffected; `"mm2s:{aie_sys_vss_mm2s_1}"`
  selects that one instance.
- The `.vss` lists the port names (`mygraph_in`, `mygraph_out`) under `ports`. Connect every one with an `sc=` line: an unconnected
  or misspelled VSS port fails with CFGEN 83-2284 (see Rules & gotchas).
- The output is `<workspace>/<name>/build/hw/hw_link/<container>.xsa`. It contains no `libadf.a`; the AIE
  metadata travels in the `.xclbin` (`AIE_METADATA` section). To package it, see "Fixed-XSA platform from an AIE design" in [`../system/packaging.md`](../system/packaging.md).

## Debug / profiling (optional)

```
[connectivity]
# ...
[debug]
chipscope=mm2s_1
[profile]
data=all:all:all
```

## Save temps / advanced (optional)

```
save-temps=1

[advanced]
misc=solution_name=link
```

## Rules & gotchas

- **CFGEN 83-2284 has two texts.** *"No stream resources found that can accommodate compute unit
  `<port>`"* means that one port is unconnected (2026.1 spells it "accomodate"): connect it. It does not
  mean the link ran with no connectivity. *"applied to nonexistent port"* (2026.1 "nonexistant") means a wrong
  port name. If your `stream_connect` lines seem ignored, there are two causes to check:
  1. **Edits went to a file the link doesn't read.** A relative `system.cfg` is
     `<proj>/system.cfg`. An absolute `/foo/system.cfg` is **copied** at create to
     `<proj>/hw_link/system.cfg` (Vitis adds a header and the `nk` lines; `vitis-sys.json`
     `cfgFiles` shows `hw_link/system.cfg`), and the link reads that copy — later edits to
     `/foo/system.cfg` are ignored. Prefer a relative bare name (`cfg_files=["system.cfg"]`);
     with an absolute path, edit `hw_link/<name>`.
  2. **`stream_connect` missing at build time.** `create_integration_project` refuses an existing
     project folder (ALREADY_EXISTS), so the cfg cannot be written first: write it **after** create. The scaffold
     holds build settings and ends in `[advanced]`, with no final newline and no `[connectivity]`; bare appended
     lines fail with `unrecognised option 'advanced.stream_connect'` (or `'advanced.nk'`). Use
     `cfg.add_values(section='connectivity', key='stream_connect', values=[...])` (creates the section), or
     append `"\n[connectivity]\n"` + the lines from a shell; never overwrite the file. `nk` is needed only for a
     non-default CU count or name (default: one CU `<kernel>_1`). Build via `proj.build()`
     (never hand-run cmake/make), and **read the on-disk `system.cfg` right before building to confirm it has a
     `[connectivity]` section with the `stream_connect` lines (and any `nk` lines you added).**
- Every AIE PLIO and every HLS stream port must be reached by a `stream_connect`, or the link fails with
  CFGEN 83-2284 *"No stream resources found … compute unit `<port>`"*. A GMIO port cannot be a `stream_connect`
  endpoint (CFGEN 83-2285 / 83-2298). *"port should have one and only one valid connection"* (aiecompiler 77-940)
  is different: it is a kernel stream port left unconnected inside the graph. It is raised by the graph build, not
  the link, so fix the graph and rebuild the AIE component.
- `sp=` tags come from `platforminfo` `Bus SP Tag` (never assume `DDR`); an unlisted tag is CFGEN 83-2287 — see
  [Memory mapping](#memory-mapping-sp).
- Instance names must match the `nk` names (or the default `<kernel>_1`).
- AIE PLIO names are case-sensitive and must match the compiled graph (the logical names).
- Comments use `#`.
- One `[connectivity]` section can hold many `stream_connect`/`nk` lines; connectivity lines from
  several cfg files add up. A single-value option set more than once keeps the **first** value v++
  reads: command line, then cfg files left to right, then top to bottom (UG1702).

## Minimal AIE + mm2s/s2mm example

```
[connectivity]
nk=mm2s:1:mm2s_1
nk=s2mm:1:s2mm_1
stream_connect=mm2s_1.s:ai_engine_0.mygraph_in
stream_connect=ai_engine_0.mygraph_out:s2mm_1.s
```
This feeds `mm2s` → AIE graph input `mygraph_in`, and AIE output `mygraph_out` → `s2mm` (the `simple`
example's logical PLIO names).
The block is the final `[connectivity]` section. With `kernels=["mm2s","s2mm"]` the scaffolded
`<integration-project-dir>/system.cfg` ends in `[advanced]` and has no `[connectivity]`; the `nk=` lines are
optional (default CU `<kernel>_1`).
**After `create_integration_project`, add the `stream_connect=` lines under `[connectivity]`** with
`cfg.add_values(section='connectivity', ...)` (or `"\n[connectivity]\n"` + the lines from a shell; do not
overwrite), and pass `cfg_files=["system.cfg"]` (relative) at create, per the cfg path rule above.
