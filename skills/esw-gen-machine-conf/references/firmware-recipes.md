<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# EDF firmware application recipes

Use this workflow to package full PL firmware or the static and partial
firmware for a segmented DFX design into a Yocto image.

## Generate and identify the inputs

1. For DFX, generate the SDT from the static XSA and supply each RM XSA with
   the repeatable `--rm-xsa` option of `esw-xsa-to-sdt`'s `gen_sdt.sh`.
2. Use `gen-machine-conf parse-sdt --gen-pl-overlay full` or
   `--gen-pl-overlay dfx` for the selected design mode. Supply the SDT through
   the global `--hw-description` option before `parse-sdt`.
3. For segmented Versal, pair the static PL overlay with `*_pld.pdi`.
   Keep `*_boot.pdi` for the machine boot configuration. For each RM, identify
   its matching partial PDI and overlay, reconfigurable partition (RP), and
   slot from the design or supplied manifest. Ask for any missing mapping
   before assigning slot-based paths. Filename order alone cannot determine slots.

## Create the recipes

In the initialized EDF build environment, check `create-fw-recipe --help`
for the options supported by the installed release. When supported, use the
SDT directory as input to generate full PL or DFX recipes.

```bash
create-fw-recipe --hw-description <sdt-dir> -g full
create-fw-recipe --hw-description <sdt-dir> -g dfx --recipe-name <static-recipe>
```

For an explicit PDI and overlay pair, use the helper's file inputs and the
destination BSP or distro layer. Repeat for each RM that needs its own recipe.

```bash
create-fw-recipe --dtso <overlay-file> --fpga <pl-or-partial.pdi> \
    --recipe-name <firmware-recipe> --layer-path <meta-layer>
```

If the helper is unavailable, use the Yocto workflow documented below. Put
each app's inputs under `recipes-firmware/<recipe>/files/` in an active layer.
Run `recipetool create -o <recipe-path>.bb file:///<absolute-files-path>`
and edit the result to inherit `dfx_user_dts`. Check the generated recipes
for the same properties regardless of how they were created.

- Set `SRC_URI` to the matching PDI and overlay source or prebuilt DTBO.
  Include `shell.json` for the static design or `accel.json` for an RM when
  the runtime flow uses that metadata. Include a matching xclbin when required.
  Review generated JSON placeholders and slot metadata against the design.
- Set `COMPATIBLE_MACHINE` for the machine or override that builds the
  firmware package. In a common-machine EDF rootfs build, check compatibility
  with that rootfs machine as well as any intended board-machine build.
- Set `FW_INSTALL_DIR` per recipe. The class installs under
  `/lib/firmware/xilinx/` and defaults to the recipe name.

## Set and verify the DFX layout

Resolve the target daemon's discovery layout before running BitBake. With local
firmware inputs, set `FW_INSTALL_DIR` for the destination under
`/lib/firmware/xilinx/`. For remote sources, `FW_DIR` selects the input
subdirectory.

For PDI-based DFX Manager discovery, install the static pair under
`<board>/dfx/static/` and each RM pair under
`<board>/dfx/static/<accelerator>/<accelerator>_slot<N>/`. The slot
directory prefix must match its immediate parent. The daemon derives the
base type and slot count from matching directories containing PDIs.
Use the design's partition mapping to select the slot for each RM.
Package the discovery paths in the recipes before building.

Add the firmware packages to the image. Enable the `fpga-overlay` machine
feature and include `dfx-mgr` when the runtime flow requires them.

Check the resolved `FW_INSTALL_DIR` and `COMPATIBLE_MACHINE` with
`bitbake -e <recipe>`. Inspect the built rootfs to confirm both the PDI and
DTBO are in each expected directory and each DTBO references its installed
PDI basename. On the target, run `dfx-mgr-client -listPackage -all` to verify
RM discovery, parent PDI IDs and the PL slot count. Confirm actual loads
using the client result and load handle.

## Yocto references

Use the corresponding files in the checkout for the selected EDF release.

- [meta-xilinx firmware recipe instructions and segmented DFX examples](https://github.com/Xilinx/meta-xilinx/blob/master/docs/README.dfx.user.dts.md#how-to-create-a-firmware-recipe-app)
- [meta-xilinx SDT build instructions](https://github.com/Xilinx/meta-xilinx/blob/master/meta-xilinx-standalone-sdt/README.sdt.bsp.md)
- [meta-xilinx dfx_user_dts class and install behavior](https://github.com/Xilinx/meta-xilinx/blob/master/meta-xilinx-core/classes-recipe/dfx_user_dts.bbclass)
