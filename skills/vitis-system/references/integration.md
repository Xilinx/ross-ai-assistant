<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create Integration Project

Contents:

- [Preconditions](#preconditions)
- [Long builds: full hw runs detached](#long-builds-full-hw-runs-detached)
- [Pick the design path FIRST — Mode A (template one-shot) vs Mode B (hand-compose)](#pick-the-design-path-first--mode-a-template-one-shot-vs-mode-b-hand-compose)
- [Workflow (create/compose; link when prompted)](#workflow-createcompose-link-when-prompted)
- [The recipe (compose; link when prompted)](#the-recipe-compose-link-when-prompted)
- [Gotchas (check these before you link)](#gotchas-check-these-before-you-link)
- [Match the design to the request (determinism + fidelity)](#match-the-design-to-the-request-determinism--fidelity)
- [Chaining](#chaining)
- [Reporting to the user (keep it brief)](#reporting-to-the-user-keep-it-brief)

This is the **link step only**: it runs the **V++ link** to a
**fixed XSA / VMA / VSS**. Packaging into deployable images is the system step
([`system.md`](system.md)). Do not claim to produce a bootable image here.

The scripts below run headless with `vitis -s` (the default). The script frame, the optional IDE mode and
the platform-resolution rule are in [`../SKILL.md`](../SKILL.md); running a script, workspaces, logs and
exit codes are in [`headless.md`](headless.md). A full `hw` link is long: see *Long builds* below.

## Preconditions

- An **extensible platform** (or hardware `.xsa`) that exposes the AI Engine / PL. Use a
  shipped base platform from `$XILINX_VITIS/base_platforms` — embedded platforms (from the standalone/embedded boot flow) are not AIE-extensible. Resolve one live:
  `client.add_platform_repos(<base_platforms dir>)` then an **anchored, exact-name** match (see
  [Resolve the platform by exact name](../SKILL.md#resolve-the-platform-by-exact-name-never-a-bare-substring) in `SKILL.md`).
- The **components to link**: built AIE component(s) and/or
  HLS kernel(s), referenced **by name** in the workspace, or prebuilt `.xo` / `libadf.a`.
  A component that is only created-but-unbuilt has no `.xo`/`libadf.a` to link — **offer to build
  it (ask + approve) before linking** (see *Chaining*).

## Long builds: full `hw` runs detached

A full **`hw`** link is Vivado synth + place-and-route + PDI (**tens of minutes → hours**). A shell tool's
time limit can kill it, so:

- **`hw_emu`** (default for non-VSS output) → runs after the compose as the next script (`link_integration.py`),
  which re-fetches the project by name; add the build lines to the compose script only when the user asks to
  compose and link in one go. **Not valid for `build_output_type='VSS'`** — a VSS-output project lists only `hw`
  in `supported_targets`.
- **`hw`** (deployable impl; **the only target for VSS output**) → run it as its own `vitis -s` script,
  started detached with its output in a log, then poll the log and check for the XSA / VMA / VSS (see
  [`headless.md`](headless.md#long-builds-full-hw-runs-detached)). Compose in an earlier script and re-fetch the
  project by name.

## Pick the design path FIRST — Mode A (template one-shot) vs Mode B (hand-compose)

Before you create *anything*, decide which path fits the request — getting this wrong makes you
hand-build a stack a single call already produces:

- **Mode A — template one-shot (PREFER when a shipped template matches).** If the user asks for a
  **complete AIE(-ML) + PL + PS system design** (or names a design that maps to a shipped
  `ACCL_APP` template — `installed_examples/aie_system_examples/aie_sys_design`, `aie-ml_sys_design`, `installed_examples/vadd`, …), use **one call**:
  `client.create_system_and_integration_project(name, platform=xpfm, template=tmpl,
  [embedded_component_paths={'sysroot': ...},] packaging_mode='EDF'|'PetaLinux')` (sysroot only when building/packaging). Set **`packaging_mode`** to match
  the resolved `.xpfm` flow (same rules as [`system/packaging.md`](system/packaging.md) — the vck190 table plus
  "ask" for a custom `*_e2e`-style name); the API default `'EDF'` is wrong for a PetaLinux platform if the
  user never stated the flow. On 2026.1 `create_system_and_integration_project` has no `packaging_mode` (the project is PetaLinux). It creates the AIE + HLS kernels + host app + integration
  project + per-target system projects together, correctly wired — no hand-authoring, no
  scavenging. **Discover templates first:** `client.get_templates(type="ACCL_APP", platforms=[xpfm])`
  returns the valid template ids for the platform; pass the id it returns as `template=` — a short name such as `vadd` passed as `template=` fails with NOT_FOUND. Pick the template by
  board: `aie_sys_design` is vck190 only; `aie-ml_sys_design` is vek280 / vek385 (vek386 is listed on 2026.2 only).
  Creating/composing needs **no sysroot** (nor does the integration link → XSA): on a create/compose request create without it
  (the host component is flagged "Sysroot is missing") and report that the host app needs one to build/package. When the user asks to
  build or package and has not given one, **ask the user for it; see
  [Linux package inputs](system/packaging.md#linux-package-inputs-sysroot-optional-rootfs-and-kernel-image)**.
- **Mode B — hand-compose (only when no template matches).** Manually create each component and wire
  them with `create_container_options` + `create_integration_project`. Use this only for a **custom**
  component set the templates don't cover, or when the user supplies their own sources.

> **Red flag — STOP:** about to `create_aie_component` + `create_hls_component` + host one-by-one for
> a standard "AIE-ML + PL + PS system design" **without** first running
> `client.get_templates(type="ACCL_APP", platforms=[xpfm])` to check for a matching one-shot template. Check Mode A first.

## Workflow (create/compose; link when prompted)

```
- [ ] 1. Parse request -> name, platform, components, output type, connectivity, target; note whether the user asked to BUILD/LINK
- [ ] 1a. If the request is a full AIE(-ML)+PL+PS system design: get_templates(type="ACCL_APP", platforms=[xpfm]) and PREFER Mode A one-shot if a template matches (see "Pick the design path FIRST")
- [ ] 2. Resolve the extensible platform (.xpfm from base_platforms if none given; board-only name: see the default rule in SKILL.md)
- [ ] 3. Ensure components exist + BUILT (see "Match the design to the request"): missing AIE -> create it from the shipped `simple` example, `client.create_aie_component(name="aie_test", platform=xpfm, template="installed_aie_examples/simple")` (approval-gated); if a component is created-but-unbuilt, offer to build it (ask + approve)
- [ ] 4. CREATE + compose: create_integration_project(...) with container_options (or the template one-shot). Report it (composed, unlinked).
- [ ] 5. LINK only when asked: proj.build(target hw_emu; hw as a detached run, see [headless.md, Long builds](headless.md#long-builds-full-hw-runs-detached); VSS output -> target hw ONLY) -> VERIFY the fixed XSA/VMA/VSS -> report.
```

**Create/compose only unless asked to link.** On a "create"/"compose" request, compose the project
and **stop — do not link**. Run `proj.build(target="hw_emu")` (the V++ link) only when the user
asks to build/link (a separate follow-up) or asks to create *and* link in one go. **Exception:
`build_output_type='VSS'` → `proj.build(target="hw")` only** (`hw_emu` raises `ValueError`). A project that
**consumes** a `.vss` (`user_vss_path`) builds `hw_emu` too: see
[Consume a VSS](integration/connectivity-cfg.md#consume-a-vss).
"Then hand it off to be packaged" (no "build/package now") is still a create request: compose, stop, and offer
the next steps (link, then package). Don't ask for the sysroot, link or package until the user asks.

> **Downstream needs the LINKED output.** A composed-but-unlinked project has no fixed `.xsa`;
> the system (packaging) step (the consumer) will **offer to link it (ask + approve) before
> packaging** — never silently.

**If the name already exists:** work in the existing workspace, **no `--clean`** — do not delete an existing
project. Pick a new `name`, rebuild the existing one
(`client.get_sys_project(name=...)` → `.build(...)`), or ask the user whether to remove it.

### Inputs

| Parameter | Required | Notes |
|-----------|----------|-------|
| `name` | Y | project name |
| `platform` / `hw_design` | Y for XSA/VMA (one) | full extensible `.xpfm` path (base_platforms); `hw_design` may also be a full `.xsa` path. A bare name is stored under the project dir and the build fails with "No platform found". **VSS output: omit / leave `hw_design` empty** (the part comes from the AIE component) |
| `template` (Mode A) | N | full id from `get_templates(type="ACCL_APP", platforms=[xpfm])` (`installed_examples/aie_system_examples/aie_sys_design`, `installed_examples/vadd`, …); a short name passed as `template=` fails with NOT_FOUND (one-shot) |
| `packaging_mode` (Mode A) | Y (implicit) | `'EDF'` / `'PetaLinux'` on `create_system_and_integration_project` — match the platform flow; see [`system/packaging.md`](system/packaging.md) |
| `aie_component` / `hls_kernel` (Mode B) | N | existing component names / `name:top:src.cpp` |
| `output_type` | N (`XSA`) | `XSA` / `VMA` / `VSS` — **VMA:** the Vitis Export to Vivado archive (`v++ --link --export_archive`): the link stops before synthesis and you finish implementation in Vivado; needs a custom Versal platform that supports it, not `hw_emu` (UG1701). **VSS:** Mode B only; add **`vss=`** in the link cfg before build ([`connectivity-cfg.md`](integration/connectivity-cfg.md)); `proj.build(target='hw')` only |
| `connectivity` | N | stream specs (`mm2s_1.s:ai_engine_0.mygraph_in`) → a cfg |
| `target` | N (`hw_emu`) | `hw_emu` in the script; `hw` runs detached (*Long builds* above). **VSS output: `hw` only** — `hw_emu` raises `ValueError: ... Valid targets - hw` |

See [`integration/integration_api.md`](integration/integration_api.md)
(full `create_integration_project` / `create_container_options` signatures, component
helpers, targets, output artifact) and
[`integration/connectivity-cfg.md`](integration/connectivity-cfg.md)
(connectivity cfg format).

## The recipe (compose; link when prompted)

Two scripts: compose (the default) and link (only when asked). To compose and link in one go, put the link
lines after the compose lines in one script, between the same setup and teardown.

`create_integration.py`:

```python
import os
import vitis

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # new or empty folder, or an existing workspace (headless.md)

# RESOLVE the extensible platform by its EXACT name (see "Resolve the platform by exact name" in SKILL.md).
# find_platform_in_repos(name) is a REGEX with firstMatch=True -> a bare substring grabs a sibling on a different flow.
client.add_platform_repos("/path/to/base_platforms")
plat = "vck190_base"                                   # the platform the user named, verbatim
repo = os.path.realpath("/path/to/base_platforms")     # the repo the user named
try:
    found = client.find_platforms_in_repos(rf"(^|/){plat}(\.xpfm)?$")
except Exception as e:                                 # zero matches raises "No platforms found matching ..."
    raise SystemExit(f"Platform '{plat}' not found: {e}")
hits = sorted({os.path.realpath(h) for h in found if os.path.realpath(h).startswith(repo + os.sep)})
if len(hits) != 1:                                     # not exactly 1 after realpath dedupe + repo filter -> STOP, list, ask
    raise SystemExit(f"Platform '{plat}' not uniquely resolved: {hits}")
xpfm = hits[0]
print("PLATFORM", xpfm)

# COMPOSE (default): container options wire AIE + HLS (+ optional user .xo / cfg) into a container.
# cfg_files is a RELATIVE bare filename that lives in the project dir (see Gotchas).
# Always pass container_name (the first argument): it is required on 2026.1 and optional (default `None`) on 2026.2.
container_options = client.create_container_options(
    container_name="binary_container_1", hw_design=xpfm,
    aie_component=["aie_test"],            # existing AIE component name(s)
    kernels=["mm2s", "s2mm"],              # existing HLS component name(s)
    cfg_files=["system.cfg"])              # RELATIVE cfg name (lives in the project dir)
proj = client.create_integration_project(
    name="aie_hls_int", build_output_type="XSA", container_options=container_options)
print("INT_COMPOSED (unlinked)", proj)

# WRITE connectivity AFTER create: create refuses an existing project folder (ALREADY_EXISTS), so the cfg
# cannot be written first. The scaffold holds build settings and ends in `[advanced]` with no final newline
# and no `[connectivity]`: add the lines under `[connectivity]` (add_values creates the section); never overwrite
# it or append bare lines (v++ fails with "unrecognised option 'advanced.stream_connect'").
# (mygraph_in / mygraph_out are the logical PLIO names of the shipped simple example.)
cfg_path = os.path.join(client.get_workspace(), "aie_hls_int", "system.cfg")
cfg = client.get_config_file(cfg_path)
cfg.add_values(section="connectivity", key="stream_connect",
               values=["mm2s_1.s:ai_engine_0.mygraph_in", "ai_engine_0.mygraph_out:s2mm_1.s"])
# `nk` lines only for a non-default CU count or name (default: one CU `<kernel>_1`), same call with key="nk".
# Shell fallback: printf '\n[connectivity]\nstream_connect=...\n' >> system.cfg
print(open(cfg_path).read())             # confirm the [connectivity] section is on disk

vitis.dispose()                            # for the server this script spawned
```

`link_integration.py`:

```python
import glob, os, sys
import vitis

client = vitis.create_client()
client.set_workspace("/path/to/workspace")   # the workspace the compose script used

# LINK — only when the user asks to build/link (a separate follow-up). Do NOT hand-run cmake/make:
# build through proj.build() so the project's own settings are used. hw_emu here; hw as a detached run.
# XSA example. For build_output_type='VSS' use proj.build(target="hw") ONLY (hw_emu is rejected).
proj = client.get_sys_project(name="aie_hls_int")      # re-fetch by name (each run is a fresh process)
rc = proj.build(target="hw_emu")

# VERIFY: build rc plus the fixed XSA (or VMA/VSS) under the project tree.
ws = client.get_workspace()
xsa = glob.glob(os.path.join(ws, "aie_hls_int", "**", "*.xsa"), recursive=True)
ok = rc == 0 and bool(xsa)
print("BUILD_RC", rc, "XSA", xsa[0] if xsa else None, "OK", ok)

vitis.dispose()
sys.exit(0 if ok else 1)                               # exit non-zero on a failed link
```

For the **template one-shot** (Mode A), use
`client.create_system_and_integration_project(name, platform=xpfm, template=tmpl, ...)` then
`proj = client.get_sys_project(name)` (see the API reference). Report resource utilization
only from the real v++ link report — never invent numbers.

## Gotchas (check these before you link)

1. **"No stream resources found …" (CFGEN 83-2284) names ONE unconnected port.** *"No stream resources found
   that can accommodate compute unit `<port>`"* means that one port is unconnected (2026.1 spells it
   "accomodate"). *"applied to nonexistent port"* (2026.1 "nonexistant") means a wrong port
   name (for the `simple` example, `ai_engine_0.mygraph_in` / `ai_engine_0.mygraph_out`, not `DataIn1`). If
   `stream_connect` seems ignored, see [`connectivity-cfg.md`](integration/connectivity-cfg.md#rules--gotchas)
   "Rules & gotchas" for the causes.
2. **Never re-add `flow_target=vitis` to an HLS component's `hls_config.cfg`.**
   `create_hls_component(...)` **already writes** `flow_target=vitis`. Adding it again (as some
   API examples show) creates a **duplicate ini entry** that HLS rejects and the kernel build
   fails. Only add the lines that aren't already there (`syn.file`, `syn.top`).
3. **Set the HLS `part` to match the extensible platform's silicon.** A wrong or stand-in part
   makes the HLS build fail or produces a kernel that won't link against the platform. Use the
   platform's device part (e.g. `xilinx_vck190_base_202620_1` → `xcvc1902-vsva2197-2MP-e-S`).

**Before calling `proj.build(...)`, verify:** (a) you know the on-disk cfg the link reads (the
`cfgFiles` entry in `vitis-sys.json`: `system.cfg` or `hw_link/<name>`); (b) that file actually
has a `[connectivity]` section with the expected `stream_connect=` lines (plus `nk` lines only for a non-default CU count or name) and that the AIE port names (the logical PLIO names, e.g. `mygraph_in`, `mygraph_out`)
match the compiled graph (case-sensitive). See
[`integration/connectivity-cfg.md`](integration/connectivity-cfg.md) for the cfg path detail.

## Match the design to the request (determinism + fidelity)

The **same prompt must produce the same design regardless of what already sits in the
workspace.**

- **Missing AIE component → create it from the shipped example; don't improvise.** The AIE
  component is expected to exist and be built; if it is missing, create it (ask + approve) from
  the shipped `installed_aie_examples/simple` example — `client.create_aie_component(name="aie_test", platform=xpfm, template="installed_aie_examples/simple")` (on 2026.1 `get_template(type="AIE", name="simple")` returns `installed_aie_examples/simple_64_bit_interface`, so use the full id). Its PLIOs are unnamed (`input_plio::create(plio_32_bits, "data/input.txt")`); the compiler names them `mygraph.in` / `mygraph.out` (logical `mygraph_in` / `mygraph_out`); `DataIn1` / `DataOut1` exist only if the graph names them. Do
  **not** author a graph from your own knowledge, and do **not** copy
  sources you found in the workspace or the shipped examples to hand-roll one. Reading example `.cpp`/`.h` files to write your own graph **is** the
  improvisation this forbids — it silently changes the design.
- **Match PLIO topology to the requested kernels.** Link exactly the kernels asked for. If the
  AIE graph exposes **more** PLIOs than those kernels can connect (e.g. a 4-PLIO graph for a
  `mm2s`+`s2mm` request), **STOP and ask** — do not invent extra kernels (like `polar_clip`) to
  fill them and do not leave PLIO ports unconnected (an unconnected PLIO fails the link with CFGEN 83-2284, which names only one unconnected port; see Gotcha 1). `mm2s`+`s2mm` wants a 1-input/1-output graph.
- **Report the design you actually built — never relabel a substitute.** State the graph's real
  PLIO count, the actual kernels linked, and **whether it matches the request**. If you created a
  component, added a kernel, or used a different graph than asked, say so in the report. A build
  that succeeds but does not match the request is a **deviation, not a success** — report it as
  such, with the reason.

**Red flags — STOP:**
- About to author an AIE graph (or read example graph sources to write one) instead of creating
  the component from the shipped `simple` example (`template="installed_aie_examples/simple"`).
- About to import AIE sources from an unrelated workspace component to stand in for a requested one.
- About to add a kernel the user didn't ask for, just to satisfy extra PLIOs.
- About to report ✅ for a graph/kernel set that differs from the request without disclosing it.

## Chaining

One hop in `AIE → integration → system → target`. Full contract:
[`chaining.md`](chaining.md).
This skill's edges:

- **Upstream:** built AIE and HLS components → consumes components **by name**. If an AIE
  component is missing, offer to create it first from the shipped `simple` example (`client.create_aie_component(name="aie_test", platform=xpfm, template="installed_aie_examples/simple")`; ask +
  approve; see "Match the design to the request"); if it exists but is only created-but-unbuilt,
  **offer to build it (ask + approve) before linking** — don't scavenge.
- **Produces:** a fixed **`.xsa`** (or VMA/VSS) under `<workspace>/<name>/` — **only after the link
  (`proj.build()`) runs**; a composed-but-unlinked project has none yet. The kernel `.xo` is a link
  **input** (built by the HLS component), not an output of this step.
- **Downstream:** the system flow (`references/system.md`) packages the linked output; if this project is only
  composed-but-unlinked, it will offer to link it first. Hand off the kernel **by name** or by
  the `.xo` **path**. Don't package here — this link step stops at the fixed XSA.

## Reporting to the user (keep it brief)

One-line status + a compact table; no narration of tool steps, no log echoes.

```
✅ Integration project <name> composed (not linked)   # after CREATE/compose only
✅ Integration project <name> linked successfully     # after the V++ link

| Property | Value |
|----------|-------|
| Name | <name> |
| Mode | <template / compose> |
| Platform | <platform> |
| Output type | <XSA / VMA / VSS> |
| Target | <hw_emu / hw — VSS output: hw only> |
| Artifact | <path — only after the link> |
| Build status | Not linked  /  SUCCESS ✅ |
```

Follow-up: after compose, "Run the V++ link now?"; after link, "Package it into a system
project?". On failure: one line + `rc` (the int `proj.build()` returns) + the log path (link log `<workspace>/<name>/build/<target>/build.log`; v++ logs in `<workspace>/<name>/build/<target>/hw_link/<container>/logs/`).
