---
name: hwemu-edf-copy-wic
description: >
  EDF flow STEP 4 — wic cp the user's runner script and the run artifacts into
  the rootfs .wic. Consumes YOCTO_ENV, RUN_SCRIPT,
  HOST_EXE, XCLBIN, DTBO, PDI, EXTRA_FILES.
metadata:
  version: "2.1.1"
---

# HW Emulation (EDF flow) — Copy files into the rootfs .wic

Uses: `YOCTO_ENV`, `RUN_SCRIPT`, `HOST_EXE`, `XCLBIN`, `DTBO`, `PDI`, `EXTRA_FILES`.

The user supplies the in-guest runner script as `RUN_SCRIPT`. The skill does not edit it: it
sources the SDK env (for the `wic` tool) and `wic cp`s the script and the run artifacts into
the rootfs `.wic` partition, and the launch runs the script by its file name. The script must be
executable (check with `[ -x "<RUN_SCRIPT>" ]`; if it is not, tell the user to `chmod +x` it and stop).

The reference runner the user was given at STEP 0 is in [runner-reference.md](runner-reference.md);
it is not staged.

**Three bits vary by `PLATFORM`** — select per the table:

| `PLATFORM` | Runner `fpgautil` | `wic cp` sector size | Also copy `<PDI>` + `<DTBO>` to wic |
|---|---|---|---|
| **VEK385** | `fpgautil -b <PDI> -o <DTBO>` | `--sector-size=4096` (UFS rootfs `*.wic.ufs`) | yes |
| **VRK160** | `fpgautil -b <PDI> -o <DTBO>` | plain `wic cp` (default) | yes |
| **vck190**, **vek280** | **none — no `fpgautil`** | plain `wic cp` (default) | no |

`RUN_SCRIPT` must keep what [runner-reference.md](runner-reference.md) lists (the end lines, the device wait, the `xrt-smi examine` check, `XCL_EMULATION_MODE`, no power-off), and call the host, the `.xclbin` and (VRK160/VEK385) the PDI and DTBO by their source file names, because `wic cp` keeps them.

**`fpgautil` runs only on the OSPI platforms** (VRK160/VEK385) to load the PDI +
DT overlay at runtime. On **vck190/vek280 the runner does NOT call `fpgautil`** —
the PDI is already in `BOOT.bin`, so those platforms neither run it nor copy the
`<PDI>`/`<DTBO>` into the rootfs.

Run from `COMPILED_OUT_DIRECTORY`:

```bash
cd <COMPILED_OUT_DIRECTORY>
[ -x "<RUN_SCRIPT>" ] || { echo "RUN_SCRIPT is not executable: <RUN_SCRIPT>"; exit 1; }

# unset required — YOCTO_ENV aborts if LD_LIBRARY_PATH is set; see rules.md "Toolchain env"
unset LD_LIBRARY_PATH
source <YOCTO_ENV>

# wic cp flags: select from PLATFORM. VEK385's rootfs is a UFS image (*.wic.ufs)
# and needs --sector-size=4096; other platforms use *.wic.qemu-sd, default size.
WIC_CP="wic cp"                              # VEK385: WIC_CP="wic cp --sector-size=4096"
ROOTFS_WIC=$(readlink -f base_camp_images/*.rootfs.wic.*)   # the dated rootfs image the undated link points to
WIC="$ROOTFS_WIC":2                          # partition 2
$WIC_CP <RUN_SCRIPT>        $WIC
$WIC_CP <HOST_EXE>          $WIC
$WIC_CP <XCLBIN>            $WIC
# EXTRA_FILES (skip when blank): one line per entry, a file or a directory
# $WIC_CP <each path in EXTRA_FILES> $WIC
# OSPI (VRK160 / VEK385) ONLY — the runtime fpgautil needs these in the rootfs;
# vck190 / vek280 skip them (the PDI is already in BOOT.bin):
# $WIC_CP <PDI>             $WIC
# $WIC_CP <DTBO>            $WIC
```

**`EXTRA_FILES`** (skip when blank): copy each entry, a file or a directory, with the same `WIC_CP` and
`WIC`. It lands in the root of the partition, next to the host, under its own name (a name that matches a staged file would replace it, which DRC-15 prevents), so a host that
opens `data/x.txt` needs the directory `data`.

**Select `WIC_CP` from `PLATFORM`**: on **VEK385** every `wic cp` must pass `--sector-size=4096`; without it `wic cp` fails (`unrecognised disk label`) and the image is not changed. Other platforms use plain `wic cp`. `ROOTFS_WIC` is the **dated** rootfs image that the undated `*.rootfs.wic.*` link points to (the same file `update-bootbin` writes to). If any source file is missing the copy fails — confirm the product was built and packaged (this skill does not build it).
