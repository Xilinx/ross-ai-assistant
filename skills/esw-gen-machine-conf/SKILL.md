---
name: esw-gen-machine-conf
description: Generate and validate a Yocto machine configuration from an existing System Device Tree using gen-machine-conf parse-sdt, including machine naming, templates, output/config locations, Kconfig controls, PL overlays, domains, multiconfig, and local.conf updates. The SDT may be an unpacked directory, a local archive, or a URL, which is passed to --hw-description verbatim. Use when the user asks to run gen-machine-conf, convert an SDT directory, SDT tarball, or SDT download URL into Yocto machine metadata, inspect its global or parse-sdt options, customize generation, or validate generated output. Also use for creating or repairing EDF Yocto PL firmware application recipes, including existing PDI and device-tree overlay pairs, full PL firmware, and DFX Manager discovery of static and partial reconfigurable modules. Running Yocto tools requires a sourced environment; use $esw-yocto-source-setup when it is not active.
metadata:
  version: "1.0.2"
  stage: beta
allowed-tools: Read, Bash, Write
license: MIT
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

Consume an existing SDT and run `gen-machine-conf`, or package existing PL firmware
for an EDF Yocto image.

For firmware recipe requests, start with [Firmware recipes](references/firmware-recipes.md).
An existing PDI and overlay pair can go directly to the file-input workflow. For
DFX Manager discovery or recipe repair, inspect the existing recipes and installed
firmware paths against the DFX layout. If the prompt supplies no paths, ask for the
PDI and overlay paths and destination layer for a new recipe, or the affected recipe
paths and known partition-to-slot mapping for a repair. Give the relevant recipe or
layout guidance while waiting for those inputs. Source setup and machine generation
are only needed when the selected workflow calls for them.

## Instructions

1. Resolve the SDT source from the user. It may be an unpacked SDT directory, a local
   archive (`.tar.gz`, `.tar.xz`, `.zip`, ...), or a URL. For a shipped BSP template
   requested with its released hardware,
   use the template's effective `--hw-description` URL, including inherited YAML.
   Resolve the template from the active layers and ask which one to use if ambiguous.
   If the user supplies no SDT, ask for one unless they chose to use a template's
   released SDT and the template supplies its URL.
   **Pass archives and URLs to `--hw-description` verbatim. Never download or extract them
   first.** With BitBake available, `gen-machine-conf` uses its fetcher for SDT
   directories, archives, and URLs. It initially stages them in `${TOPDIR}/.hw-description`
   and, with the default output directory, moves the unpacked tree to
   `${TOPDIR}/hw-description/<output-name>`. It records
   the original URI plus its checksum as `SDT_URI`/`SDT_URI[sha256sum]` in the generated
   machine conf. Hand-extracting produces a `file://` `SDT_URI` pointing at a local scratch
   path, which is not reproducible for anyone else building the machine.
   Append `;S=<subdir>` to the archive/URL when it holds more than one SDT directory.
2. Validate the input for its form:
   - Directory: confirm `system-top.dts` is nonempty. Require nonempty `pcw.dtsi`
     and `pl.dtsi` when referenced by its `#include` directives. PL-only SDTs normally
     omit `pcw.dtsi`; its absence is informational when it is not referenced.
   - Archive or URL: do not pre-extract. At most confirm a URL is reachable with a HEAD
     request; the tool reports fetch failures clearly on its own.
   - `.xsa` in any form: the tool rejects it. Route to `$esw-xsa-to-sdt` to produce an SDT first.
3. Confirm the current shell is initialized:
   ```bash
   test -n "$BUILDDIR"
   command -v gen-machine-conf
   ```
   If either check fails, stop and invoke or recommend `$esw-yocto-source-setup`. The setup and
   parse commands must run in the same shell/session.
   Use a fresh shell that only sources the Yocto initializer. If either
   `XILINX_VITIS` or `XILINX_VIVADO` is set, or Vitis/Vivado settings were sourced,
   restart in a clean Yocto shell to avoid host-tool and Python path conflicts.
   Before metadata queries or native-tool preparation, query the effective `TMPDIR`
   with `bitbake-getvar --value TMPDIR` (or the release's equivalent), then check
   `findmnt -T <path>` on it or its nearest existing parent. Do not infer it from
   the shell's `TMPDIR`. Preserve valid local storage and keep sanity checks enabled.
   On query failure or `nfs`/`nfs4`, stop and follow this skill's recovery steps in
   `${CLAUDE_SKILL_DIR}/references/troubleshooting.md#tmpdir-on-nfs`.
4. Discover both levels of the installed interface. Tool releases differ; do not rely on a
   remembered option list:
   ```bash
   gen-machine-conf --help
   gen-machine-conf parse-sdt --help
   ```
   The first command shows global options and the second shows subcommand options. If the
   command's shebang interpreter lacks PyYAML, perform step 7 first and invoke both help
   commands with the selected interpreter.
5. Resolve a machine YAML template from the active layers when the user did not supply
   `--template`:
   - Resolve the SDT before asking about a template, except when the template
     supplies the released SDT. If `$esw-xsa-to-sdt` is still generating the
     SDT, handle its board DTS selection first.
   - Get the configured layer paths from `bitbake-layers show-layers`; search only their
     `conf/machineyaml/*.yaml` files for names matching the target board/device.
   - Inspect each matching YAML's `args` (including `-d` or `--domain-file`),
     `inherit`, `kconfig`, and `machine.description` to explain its software-domain scope. Do not classify
     `*-multidomain.yaml` as non-segmented: both `*-sdt-seg.yaml` and
     `*-multidomain.yaml` may be Segmented Configuration templates; the usual distinction
     is Linux-only versus multiple domains.
   - If matching templates exist and the user has yet to select one, show their
     exact paths and effective domain files, overlay mode, Kconfig, and `post`
     settings. Ask which to use and include the option to proceed without a
     template. If none match, proceed without one unless the user required it.
   - For `args`, `kconfig`, and `machine`, inheriting template values override
     inherited values for matching keys. Explicit prepend/append entries apply
     after the merge. Template `args` supply parser defaults. A single-value CLI
     option such as `--machine-name` replaces its default. Each CLI `--domain-file`
     appends in order to the template's domain files. To select a different set of
     files, use a template without domain files or omit the template.
   - If the effective template `args` sets `--add-config` as a string, use a
     template without that argument before passing CLI `--add-config`. The
     parser's append action fails on a string default. Template `kconfig` entries
     can still be overridden with CLI `--add-config`.
   - **AMD BSP machine YAMLs commonly hard-code `--hw-description <url-to-released-sdt.tar.gz>`.**
     Using such a template without an explicit `--hw-description` silently builds the machine from
     AMD's released SDT. Pass a user-supplied SDT directory, archive, or URL explicitly
     with `--template`. For released hardware, pass the template's effective URL
     explicitly. Verify the generated artifact references in step 10.
   - A template usually supplies `--machine-name` too. When that name matches a machine already
     shipped by a layer, the tool warns about the conflict; the copy in `${BUILDDIR}/conf/machine`
     wins because the build conf directory precedes layers in `BBPATH`. Report the shadowing and
     offer a distinct name rather than leaving it ambiguous.
   - **A distinct `--machine-name` can disable BSP machine-gated recipes.**
     Before recommending `--machine-overrides`, search the active EDF layers
     for the BSP machine's compatibility assignments. Set `bsp_machine` to the
     template's BSP machine name and pass the active layer directories:
     ```bash
     rg -n -F -g '*.bb' -g '*.bbappend' -g '*.inc' -g '*.bbclass' -g '*.conf' \
       "COMPATIBLE_MACHINE:${bsp_machine}" <active-layer-dirs>
     ```
     Inspect the matching metadata and report the gated recipes and their source
     paths. Warn that any gated BSP PL firmware belongs to AMD's reference design
     and must never be built or deployed for a custom XSA. For example,
     `versal-vck190-sdt-seg` can gate `vck190-pl-bram-gpio-fw`.
   - Recommend `--machine-overrides` only when the custom machine needs a
     compatible BSP-gated target and its dependency chain excludes
     reference-design PL firmware. Keep the distinct machine name and omit the
     override when no suitable gated target is needed.
     ```bash
     gen-machine-conf ... --machine-name <custom-name> \
       --machine-overrides <bsp-machine-name> ...
     ```
     Verify that the effective `MACHINEOVERRIDES` includes the BSP name. Run
     `MACHINE=<custom-name> bitbake -n <target>` to confirm the requested target
     resolves. For a custom XSA, inspect the target's recipe dependencies with
     `MACHINE=<custom-name> bitbake -g <target>` and check `pn-buildlist` for the
     gated reference-design firmware before starting the build. Also check
     `task-depends.dot` for firmware tasks in enabled multiconfigs.
6. Select only user-relevant options that the installed help reports:
   - **Segmented PL overlay selection without a template.** For an unpacked SDT,
     inspect its PDI, BIF, and PL device-tree artifacts. If it has `*_pld.pdi`
     and the user has yet to choose a mode, show the PDI paths and ask how PL
     will load. Offer `full` for full PL configuration and `dfx` for dynamic
     function exchange. If the user asks to skip questions, proceed with
     `--gen-pl-overlay` unset and report that no overlay mode was selected.
     Multiple PDIs alone do not identify a DFX design.
     - For segmented Versal, leave `--pl` unset so the tool can select
       `*_boot.pdi`. An explicit `--pl` should name the `*_boot.pdi` in the SDT.
       Use `*_pld.pdi` with `create-fw-recipe --fpga`.
       For full PL or DFX firmware applications, follow
       [Firmware recipes](references/firmware-recipes.md).
     - Apply the archive and URL handling in steps 1–2 without pre-extracting
       inputs for this check.
   - Global controls commonly include `--template`, `--machine-name`, `--config-dir`,
     `--require-machine`, `--machine-overrides`, `--output`, `--native-sysroot`,
     `--menuconfig`, `--add-config`, `--debug`, and `--force`.
   - `parse-sdt` controls commonly include `--gen-pl-overlay`, `--domain-file`,
     `--psu-init-path`, `--pl`, `--localconf`, `--multiconfigfull`, and `--dts-path`.
   - For a Vitis ZOCL SDT, pass the same `v++ package` domain YAML used by
     `esw-xsa-to-sdt` as `parse-sdt --domain-file <yaml>`. For a direct call,
     place `--hw-description <sdt-dir>` before `parse-sdt`.
     This carries the reserved-memory definitions into the Linux domain for the
     ZOCL node's `memory-region` references. Compile the merged Linux DTS and
     verify that the final DTB's ZOCL `memory-region` phandles match the expected
     reserved-memory region nodes.
   - Pass `--gen-pl-overlay <mode>`, `--pl`, or `--multiconfigfull` only when
     the user requests or selects the corresponding option.
   - **Never default `--output` or `--config-dir`.** Only pass either when the user explicitly
     specifies the corresponding directory; otherwise omit them and let the tool auto-set up its
     own output and config locations. Kconfig state is written to `<output>/config`.
     With no `--output`, check `./output/<machine>/config` relative to the invocation
     directory when a machine name is set. Otherwise, for `system-top.dts`, check
     `./output/system-top-<hash>/config`, where `<hash>` is the first 10 hex digits
     of the DTS SHA-256.
   - Let the tool auto-detect SoC family and variant. Do not ask about or pass
     `--soc-family` or `--soc-variant` unless the user explicitly requests an override to
     correct failed detection.
   - Validate supplied template, domain, PL/PDI, init, config, and sysroot paths before use.
     Do not infer a domain file, custom template, required base machine, machine overrides,
     or Kconfig settings.
   - To customize the generated PL overlay with `CONFIG_SUBSYSTEM_PL_INPUT_DTSI`, follow
     [PL input DTSI](references/pl-input-dtsi.md).
   - Treat `--localconf` as a write to that file, `--menuconfig` as interactive, and
     `--force` as replacement of cached/generated output. Obtain approval when the user's
     request did not already authorize the corresponding mutation.
   - Apply Kconfig overrides non-interactively with `--add-config CONFIG_<macro>=y`; they take
     priority over the template's `kconfig` block. Read the generated `configs/Kconfig.*` to
     confirm the exact symbol before using it, and note that symbols in a `choice` deselect
     their siblings automatically, so one macro is enough.
     Regenerate after any Kconfig selection change. Pass the intended symbol through `--add-config`.
     For an in-place rerun, add `--force` only when the installed global help lists it. The
     generator can reuse cached output when the SDT is unchanged. When the flag is unavailable,
     use a fresh machine name and verify the new artifacts. Make changes through generator inputs and validate the
     regenerated values.
7. **Choose the Python interpreter** — `gen-machine-conf` needs the `PyYAML` (`yaml`)
   module. Probe the environment interpreter and fall back only if it is missing it:
   ```bash
   python3 -c 'import yaml'            # environment python3
   /usr/bin/python3 -c 'import yaml'   # fallback, only if the above fails
   ```
   - If the environment `python3` imports `yaml`, use it (leave `GEN_MACHINE_CONF_PYTHON` unset).
   - If it fails but `/usr/bin/python3` imports `yaml`, export
     `GEN_MACHINE_CONF_PYTHON=/usr/bin/python3` before running the wrapper. For direct
     invocation, use `/usr/bin/python3 "$(command -v gen-machine-conf)"` with the
     same arguments, including when checking help.
   - If neither imports `yaml`, stop and report the missing dependency. Never install
     packages or create a virtual environment to satisfy it.
8. Run the tool. The checked wrapper accepts **only an SDT directory**; put global options
   before `--` and `parse-sdt` options after it, and it places them on the correct sides of
   the subcommand:
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_gen_machine_conf.sh <sdt-dir> [global options...] -- [parse-sdt options...]
   ```
   Example (the `parse-sdt` overlay options below are illustrative — include them only when
   the user asks for a PL overlay):
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_gen_machine_conf.sh ./sdt \
     --machine-name my-machine -- \
     --gen-pl-overlay full
   ```
   For backward compatibility, arguments supplied without `--` are treated as `parse-sdt`
   options. Do not use that form for global options.
   The wrapper honors `GEN_MACHINE_CONF_PYTHON` when set; otherwise it runs
   `gen-machine-conf` with its own interpreter.
   For an archive or URL the wrapper's directory check rejects the input, so bypass it and
   invoke the tool directly with the same argument order, using the interpreter chosen in
   step 7:
   ```bash
   gen-machine-conf --hw-description "<archive-or-url>" [global options...] parse-sdt [options...]

   # When only /usr/bin/python3 imports PyYAML:
   /usr/bin/python3 "$(command -v gen-machine-conf)" \
     --hw-description "<archive-or-url>" [global options...] parse-sdt [options...]
   ```
   Report that the wrapper was bypassed and why.
9. Capture the command, tool path/version output, and generated paths. Do not overwrite an
   existing machine configuration unless the user approves or the installed command offers
   a clearly safe update mode selected by the user.
10. Validate that the output reported by the tool exists and inspect generated `.conf`,
    `.inc`, and device-tree artifacts for empty files and unresolved template markers.
    For a Kconfig/config customization, verify both the selected symbol in `<output>/config` and
    every affected emitted value in the machine `.conf` and final domain DTS. The successful
    generator exit and regenerated artifacts—not a manual edit—are the completion criterion.
    For a PL input DTSI, [compare and compile the generated overlay](references/pl-input-dtsi.md#verify-the-overlay).
   With `--template`, additionally prove the template applied to the intended hardware: check
   `SDT_URI` for the selected SDT source. On PDI-based devices, check that
   `PDI_PATH` names the intended PDI as `${PDI_PATH_DIR}/<basename>` in the
   SDT staged by `sdt-artifacts`. Also check `DEFAULT_HW_BOOT_MODE` (reflects
   the template's Kconfig boot mode), and the `post` settings the YAML declared. When the input
   was a URL, confirm `SDT_URI` is that exact URL and that `SDT_URI[sha256sum]` matches the
   downloaded archive's checksum. A
   `conf/dts/<machine>/*-linux.dts` that differs from an untemplated run confirms the domain
   files took effect.
   After a peripheral or console Kconfig override, verify that the target node
   is enabled and its alias is present in the final Linux DTS. If the node or
   alias is missing, see [console diagnostics](references/troubleshooting.md#common-failures).

Read `${CLAUDE_SKILL_DIR}/references/troubleshooting.md` when parsing fails.

## Handoff

After success, report the exact `MACHINE` value and machine configuration path.
The default build configuration is visible through `BBPATH`. If machine files
were generated into a layer, verify that the layer is configured in `BBLAYERS`. Do not start a BitBake build unless the user separately requests it;
when they do, hand off to `$esw-yocto-build` in the same initialized shell rather than invoking
`bitbake` here. Note that the generated `MACHINE` is a board machine, so it builds boot
artifacts. Build the portable EDF Linux root filesystem separately against the
matching common machine.
