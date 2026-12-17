<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# XSA export handoff

The export stage starts from the validated, annotated block design. Pass the
project and BD, PFM identity, target flow, and requested output path to the
export stage.

Resolve the output path and check `file exists` before doing any build work.
If it exists, stop for a new path or explicit approval to replace that file.
Run `write_hw_platform -file <path>` without `-force` for a new path so
Vivado also catches a collision at write time. Use `-force` only for the
specific path the user approved replacing. Apply the same check if the user
also requested a `write_bd_tcl` output.

Generate output products and make an HDL wrapper the project top before
exporting. A flat extensible design uses `write_hw_platform` without
`-fixed`. A flat pre-synthesis XSA can serve both hardware and hardware
emulation. If Vivado reports `[Project 1-1878]` during export, review the
listed IP's `SELECTED_SIM_MODEL` for hardware emulation. Get approval before
changing the IP configuration to TLM.

For Segmented Configuration, look up UG1701's “Platform Support for Segmented
Configuration Flow” for the running release using `vivado_doc_search`.

- **Deferred load.** Set `platform.platform_state pre_synth` and export
  before synthesis.
- **Dynamic reload.** Run implementation through `write_device_image`.
  Wait for the run to finish, then read `STATUS`, `PROGRESS`, and `DIRECTORY`
  from `get_runs impl_1`. Require successful completion of
  `write_device_image`, 100% progress, and nonempty boot and PL PDI files
  in the run directory. If device image generation fails, report that
  stage's error and stop before opening the run or exporting. A routed
  checkpoint can exist after a failed image build. After these checks pass,
  open the implemented run and use `write_hw_platform -hw -file <path>`.
  Verify that the archive contains the routed checkpoint and NoC solution.

For a platform packaged with EDF (Yocto) software, check the exported XSA for a
boot metadata archive:

```sh
unzip -l <path>.xsa | grep metadata.bma
```

If nothing prints, the XSA has no `metadata.bma`, and EDF packaging writes no
`BOOT.bin`. On 2026.1, Vivado has no file type for a boot metadata archive, so a
project cannot tag one for `write_hw_platform`. Take the archive from the base
platform XSA or from the platform export tree of the EDF build. If neither has
it, ask the user for the file. Pass it at packaging with `--package.bma` or the
`[package] bma=` entry. The `vitis-system` packaging reference states which
release supports each.

Never write the archive over an existing file. Check `file exists` for
`metadata.bma` in the output directory first. If it exists, stop for a new path
or explicit approval to replace it, as for the XSA. Then extract into a new
temporary directory in the output directory, and move the archive into place
only if the member was found and the result is nonempty. Remove the directory
afterward:

```sh
tmp=$(mktemp -d -p .) && test ! -e metadata.bma && unzip -j <base>.xsa metadata.bma -d "$tmp" && test -s "$tmp/metadata.bma" && mv "$tmp/metadata.bma" metadata.bma; st=$?; rm -rf "$tmp"; test $st -eq 0
```

Apply the same checks when copying the archive from the export tree.

Report an export as complete after the requested XSA passes its flow-specific
checks. For designs that also use AI Engines, see `segcfg-aie`.
