<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# esw-runqemu quick-start prompts

## Boot an EDF image in QEMU

```
Use /esw-runqemu for this request.
Validate ./deploy/BOOT-versal.qemuboot.conf against ./deploy/edf-image.rootfs.wic, then boot it in QEMU with a serial console and snapshot mode. If the config selects Versal SD boot, check the boot.bin in partition 1 first. Show the console evidence that Linux reached a login prompt.
```

## Check Versal SD-boot artifacts before launching QEMU

```
Use /esw-runqemu for this request.
Dry-run the Versal SD boot using <QEMUBOOT_CONF> and <ROOTFS_WIC>. Check that the WIC's partition 1 boot.bin matches the BOOT image selected by the config, and report the effective QEMU command. Do not launch the guest.
```
