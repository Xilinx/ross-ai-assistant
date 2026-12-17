<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Customize the generated PL overlay

`CONFIG_SUBSYSTEM_PL_INPUT_DTSI` passes a DTSI fragment to the `xlnx_overlay_pl_dt`
Lopper invocation as a supplementary device-tree input with `-i`. Lopper incorporates
it during generation of `pl.dtso`. Use the hardware design
and domain assignment to decide which devices Linux should see. For a board port,
confirm those choices against the design and the board example documentation.

1. In the initialized EDF build shell, run `parse-sdt` without the fragment. Use a
   distinct baseline machine name and keep the generated `pl.dtso`. For the modified
   run, use the same SDT, template, and overlay mode. The Kconfig symbol depends on
   `SUBSYSTEM_FPGA_MANAGER` and `SUBSYSTEM_SDT_FLOW`. Confirm the selected template
   or supported `parse-sdt --gen-pl-overlay full|dfx` option enables the intended mode,
   and locate the generated overlay before writing the fragment.
2. In the baseline overlay, find each target by its parent and exact node name
   (including its unit address), or by its label where the fragment uses a label
   reference. Generator versions and hardware designs can change spelling and addresses.
   For example, a VEK385 reference fragment may use `mipi_csi2_rx_subsystem@b0020000`
   while another overlay uses `mipi-csi2-rx-subsystem@b0010000`. Check every deletion
   target against the baseline before running the tool. Use the actual parent label
   and child name from that overlay. For example, when the parent label is `amba_pl`:

   ```dts
   &amba_pl {
       /delete-node/ mipi-csi2-rx-subsystem@b0010000;
   };
   ```

   For a surviving graph port that points to a removed node, delete or update the
   affected endpoint according to the design. For example, if the port is labeled
   `capture_port` and its child is named `endpoint`, use
   `&capture_port { /delete-node/ endpoint; };`. Inspect references such as
   `remote-endpoint`, `csirx-connected`, and `rxphy-connected`. A receiver's
   `*_rx@0` and `*_phy@1000` can be siblings. Review each sibling's remaining
   consumers and domain ownership before deciding whether it should remain.
3. Confirm the installed Kconfig exposes `CONFIG_SUBSYSTEM_PL_INPUT_DTSI` and
   that the input file is readable. Run again with a fresh machine name and pass
   a whitespace-free absolute path as a quoted Kconfig string before `parse-sdt`.
   The tool splits the setting on whitespace before passing each file to Lopper.

   ```bash
   gen-machine-conf --hw-description "$sdt" --template "$template" \
     --machine-name "$modified_machine" \
     --add-config "CONFIG_SUBSYSTEM_PL_INPUT_DTSI=\"$pl_input_dtsi\"" parse-sdt
   ```

   Here `pl_input_dtsi` holds the absolute fragment path. Include the baseline's
   `parse-sdt` options as needed. Use `--force` for in-place regeneration only
   when the installed global help lists it.

## Verify the overlay

- Check that the modified output's Kconfig contains the requested path. Diff the
  baseline and modified `pl.dtso` by node path and review endpoint/property
  changes. Confirm each intended node was removed, related references were handled,
  and unrelated nodes remain. Treat an unmatched deletion target as a failed
  validation even when generation exits successfully.
- Preprocess the modified overlay with the same include paths and defines as its
  build, then compile it with symbols enabled. For an overlay with no extra includes
  or defines, run:

  ```bash
  cpp -nostdinc -undef -x assembler-with-cpp "$modified_overlay" pl.preprocessed.dts &&
    dtc -@ -I dts -O dtb -o pl.dtbo pl.preprocessed.dts
  ```

  Review compiler diagnostics and inspect external fixups against the intended base
  device tree. Overlay compilation can leave external references as fixups, so also
  verify affected links against the base tree and compiled overlay. If a base DTB
  with the required symbols is available, apply the overlay with `fdtoverlay` to a
  separate output DTB and inspect the resulting tree.

For implementation details, see the [gen-machine-conf source repository](https://github.com/Xilinx/gen-machine-conf)
and inspect the source corresponding to the installed tool.
