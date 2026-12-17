---
name: esw-runqemu
description: Boot AMD EDF images in QEMU when validating WIC userspace without hardware, pairing board boot artifacts with a common-machine rootfs, or troubleshooting runqemu startup, serial console, and networking failures. Supports Yocto build shells and the EDF SDK shipped with Vitis. Also use for OpenBMC QEMU boots with the machine’s deployed configuration and root filesystem.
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

Use QEMU to validate firmware handoff, kernel startup, rootfs, networking, and userspace. Do
not claim this validates physical board peripherals, electrical behavior, or on-board boot ROM
handling. Versal SD-boot QEMU loads partition 1's `boot.bin` from the WIC and requires it to
be byte-for-byte equal to the `BOOT-<machine>.bin` selected through `qemuboot.conf`.
For this boot mode, a common-machine WIC is usable only when this condition holds; see the
[SD boot repair procedure](references/troubleshooting.md#sd-bootbin-missing-or-mismatched).

## OpenBMC QEMU boot

In the synced manifest checkout, enter `<checkout>/sources/openbmc`. Use a
clean shell for the OpenBMC environment and run
`source ./setup <machine> <absolute-build-dir>` with the requested machine.
This selects the machine's OpenBMC layer template. Check that `BUILDDIR`
points to the selected build directory and that `runqemu` is on PATH.
Run QEMU in that same shell.
Find the image's deployed `*.qemuboot.conf` and matching rootfs under its
evaluated `DEPLOY_DIR_IMAGE`. Use the configuration to select the firmware
boot mode, companion files, and rootfs transport.

For example, the verified `k24-bmc` build deploys
`obmc-phosphor-image-k24-bmc.qemuboot.conf` and
`obmc-phosphor-image-k24-bmc.wic.qemu-sd`. Its configuration selects ZynqMP
QSPI firmware boot (`-boot arch=zynqmp -boot mode=2` with an MTD drive) and
attaches the WIC as an SD disk. The wrapper recognizes this boot configuration
from those options and checks the deploy dependencies, SD suffix, and image
geometry without requiring `wic` or `mdir`. Apply the partition-1 `boot.bin`
check below for Versal SD firmware boot.

## Vitis hardware emulation

The EDF `runqemu` wrapper boots the guest without a programmable logic (PL)
simulator. A Vitis `hw_emu` application that submits work to a PL kernel requires
the matching PL simulation, even when the guest boots and XRT reports the device
ready.

For these application runs, use the
[`vitis-hardware-emulation` skill](../vitis-hardware-emulation/SKILL.md)
before launching QEMU. Its EDF flow uses a matching Vitis `hw_emu` package
and EDF WIC, stages the host application and xclbin, and runs the application
in the guest through `launch_hw_emu.sh`. If the emulation package is missing,
report it as a prerequisite.

## Instructions

1. Source the checkout’s EDF initializer, the EDF SDK environment shipped with
   Vitis, or the native OpenBMC setup above. Confirm `runqemu` is on `PATH`; an SDK shell need not set `BUILDDIR`, and
   `XILINX_VITIS`/`XILINX_VIVADO` alone do not disqualify it. Versal SD boot needs `wic`
   and `mdir` (mtools) to inspect partition 1 and compare `boot.bin` with the kernel file.
   Use SDK-provided tools when available. If native tools need building, switch to a clean
   Yocto build shell, without Vitis/Vivado settings, and obtain approval for that build.
   If `wic` is missing from PATH, the wrapper looks in
   `qemu-helper-native`'s evaluated `RECIPE_SYSROOT_NATIVE/usr/bin`. In a
   Yocto build shell, build `qemu-helper-native` if that tool has yet to be staged.
   Before native-tool preparation, query `bitbake-getvar --value TMPDIR` (or the
   release's equivalent) and check `findmnt -T <path>` or its nearest existing parent.
   Do not infer it from the shell's `TMPDIR`; preserve valid local storage and keep
   sanity checks enabled. On query failure or `nfs`/`nfs4`, stop and read
   `${CLAUDE_SKILL_DIR}/references/troubleshooting.md#tmpdir-on-nfs`.
   Existing SDK/QEMU artifacts do not require BitBake, relocation, or rebuilding tools.
2. Obtain both artifacts explicitly:
   - a board-machine `*.qemuboot.conf` beside its `BOOT-<machine>.bin`, QEMU hardware DTBs,
     and QSPI/OSPI image when referenced;
   - an uncompressed rootfs image matching the configured transport. EDF may use
     a compatible common-machine WIC. For OpenBMC, use the matching image deployed for the requested machine.
     For Versal SD firmware boot, verify the partition-1 `boot.bin`. Decompress `.wic.xz` to a working copy;
     `runqemu` does not boot the compressed file directly.
   For a board configuration that selects OSPI and `qb_default_fstype = wic.ufs`,
   use an uncompressed `.wic.ufs` with the referenced OSPI image. Preserve the
   UFS suffix and use the geometry from the board configuration.
3. Read the qemuboot configuration. Record `machine`, `qb_system_name`, `qb_dtb`,
   `qb_default_kernel`, `qb_rootfs_opt`, serial settings, memory, boot mode, and flash-image
   references. Resolve relative paths against the qemuboot file's directory.
4. The wrapper dry run checks paths, transport suffix, and SD size; it does not compare
   the embedded `boot.bin`. Verify that file using the SD boot repair procedure above
   before launching in Versal SD firmware boot mode. Validate the pair with
   `${CLAUDE_SKILL_DIR}/scripts/run_edf_qemu.sh --qemuboot <board.qemuboot.conf> --rootfs <image> --dry-run`.
   A common rootfs machine name
   differing from the board machine is normal in EDF. Require compatible architecture/SoC
   family and release; report differing build IDs or timestamps.
   When `qb_default_fstype` is `wic.qemu-sd`, present an existing raw WIC through a
   `*.wic.qemu-sd` symlink if the deployed file lacks that suffix so `runqemu` attaches it as SD rather than inferring generic SCSI
   from `.wic`. Preserve this suffix during path normalization. See the [SD image sizing procedure](references/troubleshooting.md#invalid-sd-card-size).
5. Default to safe local execution:
   ```bash
   ${CLAUDE_SKILL_DIR}/scripts/run_edf_qemu.sh \
     --qemuboot <board.qemuboot.conf> \
     --rootfs <compatible-rootfs.wic.qemu-sd>
   ```
   The wrapper defaults to `nographic slirp snapshot`: terminal console, unprivileged user
   networking, and no persistent writes to the WIC. Pass `--writable` only when the user wants
   guest changes persisted. Pass `--tap` only when tap networking is already configured or the
   user authorizes privileged network setup.
6. **Always launch QEMU inside a detached `tmux` session, and always print the connection
   instructions afterwards.** An agent's own PTY cannot be attached to by the user, so a
   console started there is readable but not typeable — the user cannot log in, and the
   session dies with the caller. `tmux` gives the user a real TTY over their existing SSH
   connection, with no X display, VNC server, or extra port involved. Do not attempt to open
   a terminal window (`xterm`, `gnome-terminal`) instead: an inherited `DISPLAY` often has no
   usable auth cookie, and QEMU here runs `-nographic` with a serial-only console, so an X
   session would host nothing but a terminal emulator.

   The example below uses a Yocto build initializer. For an SDK run, replace its
   `source` command with the EDF SDK environment setup used in step 1; no build
   directory argument is needed by the wrapper. For OpenBMC, replace the EDF setup command with the initialization referenced
   in [OpenBMC QEMU boot](#openbmc-qemu-boot).

   ```bash
   tmux new-session -d -s edfqemu -x 200 -y 50 "bash -lc '\
     cd <workdir> && source <setup_yocto_env.sh> <init-build-env> <build-dir> && \
     ${CLAUDE_SKILL_DIR}/scripts/run_edf_qemu.sh --qemuboot <board.qemuboot.conf> --rootfs <common-machine.rootfs.wic.qemu-sd>; \
     exec bash'"
   tmux capture-pane -p -t edfqemu | tail        # poll boot progress without attaching
   tmux capture-pane -p -S -2000 -t edfqemu | grep -i "port forward:"
   ```

   Report to the user, every time an instance is started:
   - Outside tmux: `tmux attach -t <session>` (add `-d` to detach other clients).
     Inside tmux: `tmux switch-client -t <session>`.
     Use `ssh <user>@<host>` first if they are on another machine — the tmux socket under
     `/tmp/tmux-<uid>/` is local to that host and UID.
   - `Ctrl-b d` to detach with QEMU still running, `Ctrl-b [` to scroll the boot log,
     `Ctrl-a x` to quit QEMU. `Ctrl-c` may be delivered to the guest in nographic mode;
     it is not a reliable QEMU shutdown fallback. If QEMU remains, identify and terminate
     the exact host QEMU process, then inspect its helpers.
   - the host-forward ports read from the run's own `runqemu` output, and the login policy
     from step 7.

   Use `tmux list-clients -t <session>` to see whether the user is already attached, and do
   not type into the console while they are driving it.
7. Capture the exact command and console log. For firmware-only validation, check the
   requested firmware milestone, such as the U-Boot prompt. For Linux validation, check
   for a login prompt or the requested service. Report boot time, kernel identity,
   mounted root device, and network address when available.
   Some EDF images mark the initial account password expired. Complete the mandatory password
   change on the serial console before testing SSH; SSH authentication may reject the account
   until that first console login succeeds. Never guess credentials. In snapshot mode the
   password change disappears on shutdown, so repeat it after each boot or explicitly use
   writable mode when persistence is required.
   For EDF, check `EXTRA_USERS_PARAMS` in the active distro configuration. The EDF distro conf
   (`meta-amd-edf/.../conf/distro/amd-edf.conf`) declares the user, and a `useradd -p ''` plus
   `passwd-expire` pair means the login takes an empty password and then forces a change
   immediately. Confirm whether `local.conf` enables `empty-root-password`/`allow-root-login`
   before suggesting a root login. For OpenBMC, check the active image and
   distro account policy before suggesting credentials.
8. On failure, rerun with `--debug`, preserve the console output, and read
   `${CLAUDE_SKILL_DIR}/references/troubleshooting.md`.

## Serial and networking

- `nographic` uses the serial configuration emitted into `qemuboot.conf`; do not add arbitrary
  `-serial` arguments because Xilinx multiarch machines define several serial endpoints.
- If the expected console is unclear, inspect `serial_consoles` and
  `qb_opt_append`. Use `qemu-serial-port-tool <qemuboot.conf> --stdout`
  when provided by the checkout or SDK.
- Prefer `slirp` for non-root testing. It supplies outbound guest networking; `runqemu`
  also creates host forwards to guest SSH (22) and Telnet (23) by default. Ask the user
  before forwarding any additional guest ports unless they already authorized those forwards.
  A forwarded port does not guarantee that its guest service runs.
- Read the actual host-forward ports from `runqemu` output. If its preferred lock files are
  unavailable, it automatically selects different ports; do not assume SSH always uses 2222.
- Tap networking can use pre-created tap devices or have `runqemu` create them through
  its privileged helper. Device creation may require administrator privileges; obtain
  approval before allowing the helper or changing host networking.

## Artifact ownership

Keep the source WIC immutable unless writable mode is explicitly requested. Snapshot mode is
the default. Do not rebuild missing QEMU artifacts implicitly; identify the missing target
(`qemu-helper-native`, `qemu-devicetrees-native`, or the board boot target)
and obtain approval before starting a build. For a missing QEMU flash image,
report the filename from `qemuboot.conf` and resolve its deploy target for the
same board machine using the QEMU flash guidance in
`references/troubleshooting.md` before requesting build approval.

For a writable run, prefer a real copy of the image over the deployed artifact. The copy
may live outside `DEPLOY_DIR_IMAGE`: `runqemu` recognizes the basename, not directory
membership. Use a basename containing `-image-` or `.rootfs.` and preserve the transport
suffix, for example
`<image>-<machine>.rootfs.writable.wic.qemu-sd`. An arbitrary renamed file may produce
`Unknown path arg` even when it exists. Keep the board configuration and its companion
artifacts together; do not relocate those just to place a WIC copy elsewhere.

## Handoff

Report the initializer, board machine, qemuboot file, rootfs path, network mode, disk mode,
console command, and outcome. State clearly that QEMU validation does not replace a physical
board boot test.
