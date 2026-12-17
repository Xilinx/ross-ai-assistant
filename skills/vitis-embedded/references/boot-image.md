<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Create Boot Image

**Contents**

- [Prerequisites](#prerequisites)
- [How it works: author a BIF (create), then run Bootgen (build)](#how-it-works-author-a-bif-create-then-run-bootgen-build)
- [Workflow (create = steps 1–4; build = steps 5–6, only when asked)](#workflow-create--steps-14-build--steps-56-only-when-asked)
- [Boot-image basics by family](#boot-image-basics-by-family)
- [Edge cases / notes (all authored, then `--bif`)](#edge-cases--notes-all-authored-then---bif)
- [Common issues](#common-issues)

Turn a natural-language request into a bootable image (`BOOT.BIN` / `.pdi`) by
(1) **authoring a BIF** (the *create* step) and (2) **running Bootgen** to emit + validate the
image (the *build* step, run only when asked). By default author the BIF and stop; run Bootgen
when the user asks to build/generate the image (or asks to create *and* build in one go).

> **Shell step by default.** This step runs `bootgen` and a Python helper from any terminal,
> on Linux or Windows, with `bootgen` on `PATH` (below); no `vitis -s` wrapper is needed, and it works on
> every release. You *may* use the API for component discovery (below), but the image is built by the
> shell `bootgen` from on-disk paths. **Optional on 2026.2 (absent on 2026.1):** the app component's API
> method `app.create_boot_image()` (not the helper `create_boot_image.py`) runs Bootgen through the
> backend and writes `<app>/boot.bin` from an auto-filled `<app>/<app>.bif`. An existing
> `<app>/<app>.bif` is reused as-is, edits included; delete it to regenerate it. To run the platform and
> app steps, and the discovery script, see [`headless.md`](headless.md).

## Prerequisites

- `bootgen` on `PATH` (the helper looks it up there; `<install>`: see [`headless.md`](headless.md)). Source
  the Vitis settings script: `source <install>/settings64.sh` (Linux) or, in cmd,
  `<install>\settings64.bat` (Windows). In PowerShell the `.bat` changes nothing: use
  `$env:PATH = "<install>\bin;$env:PATH"`. Or add `<install>/bin` to `PATH` yourself. For a manual Bootgen
  run, calling `bootgen` (Linux) or `bootgen.bat` (Windows) by its full path
  also works, because both set up their own environment. The helper needs `<install>/bin` on `PATH`.
- A Python 3.6+ interpreter for the `create_boot_image.py` helper (standard library only): `python3` on
  Linux, `py` or `python` on Windows. If the system Python is older/unavailable, run the helper with Vitis's
  bundled Python (`<install>/tps/lnx64/python-3.x/bin/python3`; Windows
  `<install>\tps\win64\python-3.x\python.exe`).
- The boot components the image needs (FSBL/PLM, optional PMUFW, app ELFs,
  bitstream/PDI). These come from the platform and app steps of this skill
  ([`platform.md`](platform.md), [`app.md`](app.md)), or from the user. A prerequisite that is only
  **created-but-unbuilt** has no ELF/PDI to package — **offer to build it (ask + approve) before
  running Bootgen** (see step 3 / *Resolve*). See the shared chaining contract
  ([`chaining.md`](chaining.md)): this step **consumes verified artifact PATHs**.

## How it works: author a BIF (create), then run Bootgen (build)

A **BIF** (boot image format file) describes what goes into the image. The flow
is always the same — but it splits into a **create** step and a **build** step:

```
CREATE (default):   author a BIF   →   report it (image not built yet)
BUILD (when asked): run Bootgen on it (--bif)  →  validate the image
```

On a "create"/"author" request, author + save the BIF and **stop**; then offer to run Bootgen.
Run Bootgen only when the user asks to build/generate the image (or to create *and* build at once).

**Authoring the BIF (the normal way):** write it using the self-contained,
source-cited references —
**[boot-image/canonical-bifs.md](boot-image/canonical-bifs.md)** (29 golden BIFs;
start from the closest example, adapt paths, **pick the core for the silicon**)
and **[boot-image/platform-rules.md](boot-image/platform-rules.md)** (valid
auth/keys/cores/types per platform). Save it, then pass it to the driver with
`--bif`. This covers all **bootgen-authored** images — non-secure or secure
(RSA/ECDSA/AES/LMS/HSS), all Versal-family PDIs, HSM, SSIT, and Image Store (Ex.17).

**Boundary — what bootgen does NOT generate.** *Segmented Configuration*
(`boot.pdi` + `pl.pdi`) and *DFX partial* PDIs are produced by the **Vivado / v++
hardware flow** (`write_device_image` segmented / the DFX flow), **not** bootgen.
This skill's job for those is to **package or extend** a *pre-built* PDI into a boot
image; the *runtime* load of `pl_aie.pdi` (+ dtbo) happens on the target and is outside Bootgen. Don't expect bootgen to split/create the segments — feed
it the PDI the hardware flow already produced (as a partition, or via `bootgen
-image <bif> ... ` to extend an existing PDI).

**Auto shortcut (optional convenience):** for the **ZynqMP/Zynq** case ("package
these ELFs into a BOOT.BIN"), the driver writes the BIF *for* you from flags
(`--bootloader/--pmufw/--app/--bitstream`, plus `--bl31/--dtb/--u-boot` for ZynqMP Linux; the
DTB is written as a partition at load address `0x00100000`, between `bl31` and `u-boot`). It adds no
security attributes unless you ask. You can make it **secure**: `--authenticate rsa --psk <psk.pem>
--ssk <ssk.pem>` writes the RSA attributes (models canonical Ex.10/12), and ZynqMP `--encrypt aes
--aes-key <key.nky> --key-src <source>` writes one top-level `[keysrc_encryption]` plus
`encryption=aes` and an `aeskeyfile` on every partition (Ex.19). The bootloader uses the
`--aes-key` file as given; each later partition uses `<key>_<partition>.nky` next to it (the driver's
naming), which Bootgen derives from the bootloader key when missing. `-p <part>` is needed only when
the bootloader `.nky` itself has to be generated. `--key-src` has no default: pass `efuse_red_key`,
`bbram_red_key` or `kup_key`; `efuse_gry_key`/`efuse_blk_key` with `--bh-key-iv`; or
`bh_gry_key`/`bh_blk_key` with both `--bh-keyfile` and `--bh-key-iv` (an IV without the key file
writes no key). Zynq-7000 AES is not simple mode: write a BIF with `[keysrc_encryption]` and
`encryption=aes` on the partitions (Ex.23) and pass `--bif`; `-encrypt efuse|bbram` through
`--bootgen-args` works only alongside such a BIF. With `--bif` the security flags are ignored.
**Versal-family and advanced secure layouts are still authored via `--bif`.**

## Workflow (create = steps 1–4; build = steps 5–6, only when asked)

```
# CREATE (default)
- [ ] 1. Parse request -> device_family, boot components, Linux vs baremetal, security; note whether the user asked to BUILD/generate the image
- [ ] 2. Determine BIF template + the required-components manifest (which files the BIF needs)
- [ ] 3. Resolve components from the workspace: scan, fill found real paths, ask the user for any missing; a created-but-unbuilt prerequisite (app/FSBL/bitstream) has no artifact yet -> offer to build it (ask + approve)
- [ ] 4. Get the BIF: author from references (pick core for the silicon; required for Versal-family/advanced secure), or use the auto shortcut for Zynq/ZynqMP with `--bif-only` (writes the BIF, no Bootgen). Save it and report it (image not built).
# BUILD (only when asked)
- [ ] 5. Run the driver (bootgen) to produce BOOT.BIN / .pdi
- [ ] 6. Validate the image and report its path + any warnings
```

> **Syntax-check tip:** even with stand-in paths you can validate BIF
> *structure* before delivery — `bootgen -arch <arch> -image x.bif -o x.out -w on` (Windows: `bootgen.bat`).
> An `Unable to open file` / `Cannot read file` error means the BIF parsed OK; a
> `syntax error` or `BIF parsing error` means it is malformed and must be fixed.

### 1. Parse the request (spec inputs)

| Input | Required | Source | Example |
|-------|----------|--------|---------|
| `device_family` / `arch` | Y | Inferred from XSA or prompt | `versal`, `zynqmp`, `zynq` |
| `pdi_or_xsa` | Y (Versal) | Base PDI/XSA path | `/path/design.xsa` |
| `bootloader` (FSBL/PLM) | Y (auto for Zynq/ZynqMP) | Platform or path | `fsbl.elf` / `plm.elf` |
| `pmufw` / PSM | N | Platform | `pmufw.elf` |
| `app` (app_elfs) | N | app step / user | `hello.elf` |
| `atf` / `bl31` | N (Linux) | Path | `bl31.elf` |
| `u_boot` | N (Linux) | Path | `u-boot.elf` |
| `dtb` | N | Path | `system.dtb` (ZynqMP Linux: `--dtb` puts it in BOOT.BIN at `0x00100000`) |
| `security` | N | Parsed from prompt ("encrypted", "authenticated") | ZynqMP/Zynq: `--authenticate rsa` (+`--psk/--ssk`); ZynqMP only: `--encrypt aes` (+`--aes-key --key-src`) in simple mode; Zynq-7000 AES, Versal-family and advanced → author the BIF |

Output default: `BOOT.BIN` for every family (SD/eMMC boot — the common case). For
Versal-family the PDI extension is cosmetic, so use `design.pdi` or another name only when the
user targets QSPI/OSPI or JTAG (see below).

> **Versal — a PDI regardless of extension; name it for the boot medium.** Bootgen with a Versal
> `-arch` always emits a **PDI**; the file extension is cosmetic (renaming does not change the format).
> The `-arch` depends on the platform: `versal` for Versal (VCK190, VMK180, ...), `versal_2ve_2vm` for
> Versal Gen2 such as VEK385 (per-arch table in [`bootgen.md`](boot-image/bootgen.md#bootgen-cli-per-arch)).
> **SD/eMMC boot → name it `BOOT.BIN`** — the BootROM searches the FAT partition for `boot.bin`
> (`boot0001.bin`, `boot0002.bin`, … for MultiBoot/fallback), per UG1304. **QSPI/OSPI / JTAG →
> `.pdi`** is fine — it's passed to `program_flash` / `device_program` by path, so the name is
> arbitrary. Don't rename a PDI to `.pdi` assuming the BootROM requires it: for SD boot it wants
> `BOOT.BIN`.

### 2. Template + required-components manifest

Select the per-family BIF template (closest [canonical example](boot-image/canonical-bifs.md)).
Its partitions define the **required-components manifest** — the files this BIF
needs (e.g. ZynqMP non-secure → `fsbl.elf` + optional `pmufw.elf`/`app.elf`/`.bit`;
Versal PDI → `plm.elf` + `pmc_data.cdo` + `psm_fw.elf` (Gen 1; 2VE/2VM use `asufw.elf` + `asu_data.cdo` instead, no PSM) + `lpd/fpd .cdo` + PL/NoC
`<design>.rcdo`/`<design>.rnpi` (`pl_cfi`) + `ai_engine_data.cdo` (if the design has AIE) + app;
Linux adds `bl31.elf`/`u-boot.elf`; secure adds key files/`.nky`).

> **Versal-family: base the BIF on the XSA's own BIF.** A platform built from an XSA ships the
> design's BIF at `<plat>/export/<plat>/hw/sdt/extracted/<wrapper>_N/pdi_files/<board>.bif` (the
> `_N` suffix varies; locate it with `find <plat>/export -name '*.bif'`, in PowerShell
> `Get-ChildItem <plat>/export -Recurse -Filter *.bif`). Once an app has been
> created on the platform, a second, byte-identical copy appears under the older
> `hw/extracted/<wrapper>_0/pdi_files/`. Vivado 2026.1 writes the same file in the project as
> `<proj>.runs/impl_1/<top>_wrapper.bif`; locate it with
> `find <proj>.runs/impl_1 -name '*.bif'` (PowerShell: `Get-ChildItem <proj>.runs/impl_1 -Recurse -Filter *.bif`;
> it is also at the XSA root as `<proj>.bif`). The platform's
> `<board>.bif` lists every partition the hardware needs (PMC, LPD/PSM, FPD, `pl_cfi`, AIE) with the
> correct file names and ids. On Versal Gen 1 it lists PSM firmware; on 2VE/2VM-class parts it lists
> `asufw.elf` + `asu_data.cdo` and there is no PSM. Use it as the base (rewrite its relative `file =`
> paths to absolute), then append the `apu_subsys` (and any R5) application partitions. Exceptions:
> the presynth BIF (`hw_presynth.bif`) lists only the pmc/lpd/fpd partitions, and a segmented
> `<xsa>_boot.bif` holds only the boot markers (PL goes in `<xsa>_pld.bif`). **Any app that runs from DDR requires the `pl_cfi`
> (`.rcdo`/`.rnpi`) partitions** — without them the PDI builds but cannot bring up DDR, so the app
> never loads.

### 3. Resolve components from the workspace (YOU do this — not the driver)

The driver is a deterministic executor; **component discovery is your job** (you
handle fuzzy names/layouts and asking far better than a script).

#### List components and find the app ELF

> **One script gives you the component names and their on-disk locations.** `client.list_components()` is
> the way to get them, and the export walk in the same script finds the deep boot artifacts under a platform's
> export folder. That walk is plain `os.walk` and needs no Vitis.

Save it as `find_components.py` and run `<install>/bin/vitis -s find_components.py` (Windows
`<install>\bin\vitis.bat -s find_components.py`):

```python
import vitis, os, fnmatch

client = vitis.create_client()
client.set_workspace("/path/to/workspace")

# names + locations of everything in the workspace (list_components() returns dicts)
for c in client.list_components():
    print(c["name"], "->", c["location"])
# the app ELF is <location>/build/<app>.elf (report() prints no .elf path)

# PLM / CDO / PSM / PDI, the PL/NoC partitions and the XSA's BIF under the platform's export folder
export_root = os.path.join(client.get_workspace(), "vek385_plat", "export")   # example platform name
wanted = ["plm.elf", "*.cdo", "psm_fw.elf", "*.pdi", "*.rcdo", "*.rnpi", "*.bif"]
for root, _dirs, files in os.walk(export_root):
    for name in files:
        if any(fnmatch.fnmatch(name, pattern) for pattern in wanted):
            print(os.path.join(root, name))

vitis.dispose()
```

In the IDE, the same body runs without the setup and teardown lines. There, don't crawl the workspace with
repeated `getWorkspaceFileList` calls or hunt for boot files with `findFilesByPattern`: the pattern search is
slow and a per-directory crawl wastes many round-trips. In the IDE, `getWorkspaceDirectoryStructure` gives the
tree in one call.

Components come from three sources (often mixed):
- **(1) Workspace** — auto-discover from a built platform/app (scan, below).
- **(2) User-provided paths** — if the user gives file paths directly, use them in
  the BIF immediately (no scan needed for those).
- **(3) Neither found nor given** — leave a `path/to/your/…` stand-in for that
  required file, list it for the user, and fill + build once they supply it.

For each manifest entry:

1. **Scan the workspace.** Use the script above. To find boot artifacts without a Vitis server, use a plain
   file search (`find` on Linux, `Get-ChildItem -Recurse` in PowerShell, or `os.walk`). To locate a platform
   `.xpfm`, use `<ws>/<plat>/export/<plat>/<plat>.xpfm` for a workspace platform, else
   `client.find_platform_in_repos(r'(^|/)<plat>(\.xpfm)?$')` — it returns **one** path even when several platforms
   match (the winner differs by release) and raises when none matches, so match the whole name. Either way,
   match by **role + conventional location** — this works whether the components came from the
   platform and app steps here, the Vitis GUI, Vivado, or PetaLinux (the Vitis component layout is
   the same):
   - bootloader → `…/<plat>/export/<plat>/sw/boot/fsbl.elf` (ZynqMP) or the PLM (Versal)
   - PMUFW (ZynqMP) → `…/<plat>/export/<plat>/sw/boot/pmufw.elf`, present only when the platform was created with
     `is_pmufw_req=True`. If only `…/sw/qemu/pmufw.elf` exists, it is the generic prebuilt QEMU binary, not built for the
     design: say so and recreate the platform with `is_pmufw_req=True` instead of packaging it. PSM (Versal) →
     `psm_fw.elf` (see the Versal-family line below)
   - app ELF → `…/<app>/build/<app>.elf`
   - **Versal-family** (under `<plat>/export/<plat>/hw/sdt/extracted/<wrapper>_N/pdi_files/`; see the
     XSA-BIF note above): PLM + PMC/LPD/FPD/AIE CDOs in `gen_files/`, PSM `static_files/psm_fw.elf`
     (Gen 1) or `asufw.elf` + `asu_data.cdo` (2VE/2VM), PL/NoC `<design>.rcdo`/`<design>.rnpi`, and
     the design's base BIF `<board>.bif` (`<board>_boot.bif` + `<board>_pld.bif` when segmented)
   - CDOs / bitstream / PDI → XSA `gen_files` / Vivado export
2. **Fill found real paths** into the BIF (replace the `path/to/your/…` stand-ins). A bare file name that equals a
   BIF attribute name (for example a kernel file called `Image` or `image`) is read as the attribute, not as a file:
   write it with a path, e.g. `file=./Image` (UG1283, BIF Attribute Reference). Bootgen reports this as
   `ERROR:BootGen - syntax error`, not as a missing file.
3. **Auto-fill structural defaults** (no need to ask) and report them:
   `extended_id_code = 0x01`, APU core (**a72** Versal · **a78**
   VersalNet/2VE-2VM · **a53** ZynqMP), `pmcdata load = 0xF2000000`, canonical
   partition ids, output name (`BOOT.BIN`/`.pdi`). **`id_code` is not a default:** it is the IDCODE of
   the target device, and the PLM rejects an image whose `id_code` differs. Copy it from the
   platform/XSA BIF (the `id_code` line of `<plat>/export/<plat>/hw/sdt/extracted/<wrapper>_N/pdi_files/<board>.bif`,
   or of the Vivado `<proj>.runs/impl_1/<top>_wrapper.bif`; `find <proj>.runs/impl_1 -name '*.bif'` or the
   PowerShell form above) and
   pass it to the driver as `--id-code` in Versal-family simple mode; if there is no platform BIF, ask
   the user for it.
4. **Report found vs missing and ask for the rest.** Say which files you found and
   added, then list the missing ones and ask the user to provide paths — do **not**
   tell them to "go build a platform." Keys/`.nky`/Vivado outputs are usually not in
   the workspace → ask for those. **Never generate, derive, or substitute keys or other
   security material yourself** — if a secure image is requested but no keys are supplied, leave
   the key paths as `path/to/your/…` stand-ins and stop at the BIF; generate keys only when the
   user explicitly asks for *development* keys (the ZynqMP simple-mode `.nky` auto-generation
   shortcut below is the one documented exception). Example:
   > Found and added: `plm.elf`, `pmc_data.cdo`, `psm_fw.elf`. Defaults applied:
   > core `a72-0`, output `design.pdi`; `id_code` taken from the platform BIF. **Missing — please
   > provide paths:** `lpd_data.cdo`, `fpd_data.cdo`, app `.elf`.
5. **BIF ready when resolved.** Once every required file is real, the BIF is complete — save it
   and report it. **Run the driver (Bootgen) only when the user asks to build/generate the
   image**; otherwise offer to ("Run Bootgen to build the image now?"). If some files are still
   missing, hand back the partially-filled BIF + the missing list (never hard-fail) so the user
   can supply them and re-run.

**If a prerequisite is missing, or only created-but-unbuilt** (and the user gave no ready path),
don't dead-end: **offer to build the platform / app first** (ask + approve), using the platform and
app steps of this skill ([`platform.md`](platform.md), [`app.md`](app.md)) rather than hand-authoring
FSBL/PLM/app sources from memory, then take the produced `.xpfm`/`.elf` **path**. The chain runs only
with the user's approval. This step itself runs the standalone `bootgen` CLI — no Vitis server, no
workspace lock.

For **Linux** add ATF (`bl31`), the DTB and `u-boot` (ZynqMP). The DTB goes into BOOT.BIN as a
partition at `0x00100000` (`--dtb`); the kernel `Image`, `boot.scr` and rootfs stay on the SD card.
`system.dtb` comes from the platform export
(`<plat>/export/<plat>/sw/boot/system.dtb`, created with `generate_dtb=True`) or from a
PetaLinux/Yocto build.

### 4. Get the BIF (the CREATE step)

This is the **create** step — produce the BIF and stop; run Bootgen (step 5) only when the user
asks to build the image.

- **Authored (normal):** write the BIF from
  [canonical-bifs.md](boot-image/canonical-bifs.md) (closest example) +
  [platform-rules.md](boot-image/platform-rules.md) (valid values); save it and
  pass `--bif <file>` at build time. Pick the core for the actual silicon (**a72** Versal ·
  **a78** VersalNet/2VE/2VM · **a53** ZynqMP). Required for secure + Versal-family.
- **Auto shortcut (Zynq/ZynqMP):** pass components as flags with **`--bif-only`** and the driver
  writes the BIF **without running Bootgen**. ZynqMP Linux: add `--atf/--bl31`, `--dtb` and `--u-boot`.
  Secure (optional): `--authenticate rsa --psk --ssk` and/or, ZynqMP only, `--encrypt aes --aes-key
  --key-src <source>` (no default source; see the shortcut paragraph above).

### 5. Run the driver (the BUILD step — only when the user asks to build/generate the image)

Run Bootgen when the user asks to build/generate the image (or asked to create *and* build at
once); otherwise stop after the BIF and offer to run it.

Run the driver from the skill folder. Linux and Windows differ only in the interpreter and the path style.
On Linux:

```bash
python3 references/boot-image/scripts/create_boot_image.py <options>
```

On Windows, in PowerShell or cmd (`python` also works instead of `py`):

```bat
py references\boot-image\scripts\create_boot_image.py <options>
```

The examples below are written for Linux. On Windows, use `py` (or `python`) instead of `python3`, and put
each command on one line (or end each line with a backtick in PowerShell, `^` in cmd). To **author the BIF
only** (create, no Bootgen), add `--bif-only` (see the first example below).

```bash
# CREATE only — author the BIF (auto shortcut), do NOT run Bootgen:
python3 references/boot-image/scripts/create_boot_image.py --arch zynqmp \
  --bootloader path/to/fsbl.elf --pmufw path/to/pmufw.elf \
  --app path/to/app.elf --bif-only --output-dir /path/to/out

# Authored BIF (the normal way — any platform, secure or non-secure; `--arch versal_2ve_2vm` for Gen2):
python3 references/boot-image/scripts/create_boot_image.py --arch versal \
  --bif path/to/design.bif --output design.pdi --output-dir /path/to/out

# Zynq-7000 with AES encryption — key source on the bootgen CLI (or in the BIF; the BIF wins):
python3 references/boot-image/scripts/create_boot_image.py --arch zynq \
  --bif zynq_secure.bif --output BOOT.BIN --bootgen-args "-encrypt efuse"

# Auto shortcut — non-secure ZynqMP BOOT.BIN, baremetal app:
python3 references/boot-image/scripts/create_boot_image.py --arch zynqmp \
  --bootloader path/to/fsbl.elf --pmufw path/to/pmufw.elf \
  --app path/to/app.elf --output-dir /path/to/out --output BOOT.BIN

# Auto shortcut — ZynqMP Linux BOOT.BIN (fsbl + pmufw + bitstream + ATF + u-boot):
python3 references/boot-image/scripts/create_boot_image.py --arch zynqmp \
  --bootloader fsbl.elf --pmufw pmufw.elf --bitstream design.bit \
  --bl31 bl31.elf --u-boot u-boot.elf --output-dir /path/to/out

# Auto shortcut — SECURE ZynqMP BOOT.BIN (RSA auth + AES encryption, models Ex.10/19):
python3 references/boot-image/scripts/create_boot_image.py --arch zynqmp \
  --bootloader fsbl.elf --pmufw pmufw.elf --app app.elf \
  --authenticate rsa --psk rsa4096_psk.pem --ssk rsa4096_ssk.pem \
  --encrypt aes --aes-key fsbl_key.nky --key-src efuse_red_key \
  --bootgen-args "-p xczu9eg" --output-dir /path/to/out
```

When Bootgen generates the `.nky` key file (no existing `.nky`), it needs the part name: pass
`--bootgen-args "-p <part>"` (for example `xczu9eg` on ZCU102). Without it Bootgen stops with
`Partname must be specified with -p <partname> option in command line for generating a key file`.

It looks up `bootgen` on `PATH`, runs `bootgen -arch <arch> -image <bif> -o <output> -w on -log error` and
prints `BOOT_RESULT {json}` with `bif` (the BIF Bootgen ran), `output`, `size`, `bootgen_rc`,
`succeeded`, plus `bif_original` when `#` lines were stripped from the BIF and `split_outputs` for a
dual QSPI split build (where `size` is 0 because the `--output` file is not written).

### 6. Validate and report

**After CREATE (BIF only, e.g. `--bif-only`):** report the saved BIF path (`BIF_RESULT.bif`) and the
resolved/missing components, and offer to build ("Run Bootgen to build the image now?") — do not
claim an image exists.
**After BUILD:** trust `BOOT_RESULT.succeeded` (Bootgen returned 0 and a non-trivial image was
written). Report the image path; on failure, show the Bootgen error.

## Boot-image basics by family

| Family | Image | BIF root | Minimal non-secure contents |
|--------|-------|----------|------------------------------|
| ZynqMP | `BOOT.BIN` | `the_ROM_image:` | `[bootloader] fsbl.elf` (+ `[destination_cpu=pmu] pmufw.elf`, apps, `[destination_device=pl] .bit`) |
| Zynq | `BOOT.BIN` | `the_ROM_image:` | `[bootloader] fsbl.elf` (+ bitstream, app) |
| Versal / VersalNet / 2VE-2VM / SpartanUP | `.pdi` | `new_bif:` | PLM bootloader + PMC data + subsystem CDOs (see canonical-bifs.md Ex.1/3/5) |

For the Bootgen CLI and image validation, see [boot-image/bootgen.md](boot-image/bootgen.md).

## Edge cases / notes (all authored, then `--bif`)

Author the BIF from the closest [canonical example](boot-image/canonical-bifs.md), pass it via
`--bif`, and this step runs Bootgen on it:

- **Secure boot** (RSA/ECDSA/AES/LMS/HSS, red/black/grey keys, HSM): canonical-bifs.md
  Ex.2 (Versal RSA+AES), Ex.10 (ZynqMP RSA), Ex.13/15 (HSM), Ex.24 (VersalNet RSA);
  per-platform allowlists in platform-rules.md.
- **SSIT (multi-SLR)**: Ex.14 (Versal Gen1 only).
- **imagestore / DFX runtime PDI swap**: Ex.17.
- **Register-init / user boot-header**: Ex.18 (ZynqMP `[init]`/`[udf_bh]`).
- **Replace the PLM / PMC CDO / PSM in an existing PDI** (Versal, no rebuild of the rest): give Bootgen the PDI
  as `type = bootimage` and only the partitions to swap. The PLM must match the PDI's design.
  ```
  new_bif:
  {
   image
   {
    { type = bootimage, file = path/to/your/base.pdi }
    { type = bootloader, file = path/to/your/plm.elf }
    { type = pmcdata, load = 0xf2000000, file = path/to/your/pmc_data.cdo }   // optional
   }
  }
  ```
  `bootgen -arch <arch> -image new.bif -w -o boot.pdi` (`versal`, or `versal_2ve_2vm` for Gen2
  such as VEK385). In a Vitis platform the base PDI is
  `<plat>/export/<plat>/hw/sdt/<board>.pdi` and the PLM/CDOs are under
  `…/hw/sdt/extracted/<design>/pdi_files/gen_files/`. SSI (multi-SLR) devices use the `replace_image`
  form in UG1283 ("Replace PLM and PMC CDO in SSI Technology PDIs").

**Extra bootgen CLI flags (`--bootgen-args`):** some flows need a bootgen flag
that is *not* in the BIF. Pass them verbatim via `--bootgen-args "<flags>"`:
- **Zynq-7000 AES encryption:** the BIF's partitions must carry `encryption=aes`. The key source goes
  either in that BIF (`[keysrc_encryption]` with `efuse`, `efuse_red_key`, `bbram` or `bbram_red_key`, Ex.23)
  or on the command line next to it (`--bif <that BIF> --bootgen-args "-encrypt efuse"`);
  when both are given the BIF wins, and with neither Bootgen stops and asks for one. `-encrypt` without
  `encryption=aes` partitions makes Bootgen stop with
  `Key Source can be enabled only if bootloader is encrypted`. ZynqMP and Versal put the key source in
  the BIF, so they don't need this.
- **Part name when Bootgen generates keys (Zynq, ZynqMP, Versal):** `--bootgen-args "-p <part>"` (e.g. `xczu9eg`,
  `xcvc1902`) whenever the `.nky` files do not exist yet; Bootgen writes them to the current directory.
- **Zynq/ZynqMP only (optional):** `-nonbooting` (HSM staging) and `-process_bitstream`; the driver
  refuses them for Versal-family `--arch` values.
- **Dual QSPI (Zynq, ZynqMP, Versal):** `-dual_qspi_mode parallel` makes Bootgen write `<base>_1.bin` and
  `<base>_2.bin` instead of the `--output` file. `-dual_qspi_mode stacked <MB>` (16, 32, 64 or 128) writes
  the `--output` file when the image fits in one flash, and `<base>_1.bin` (flash-size) plus `<base>_2.bin`
  when it does not. The driver reports whichever files Bootgen wrote.

## Common issues

- **`bootgen` not found**: put `<install>/bin` on `PATH`, or source `<install>/settings64.sh` (Linux) / run
  `<install>\settings64.bat` in cmd (Windows; in PowerShell set `$env:PATH` instead).
- **Bootgen hangs with no output**: a zero-byte input file named in a BIF makes it hang. The driver
  refuses empty files only in simple mode, so with `--bif` check that the BIF's files are non-empty.
- **Bootgen error on a component**: usually a missing/incorrect file path or an
  arch/auth mismatch — re-check against platform-rules.md (auth/cores/keys) and
  the matching canonical example.
- **`Total PLM size ... > maximum allowable size (384KB)`**: a Versal Gen2 (VEK385) BIF was built with
  `-arch versal`. Use `-arch versal_2ve_2vm`.
- **Wrong APU core** (e.g. `a72` on VersalNet): use a78 for VersalNet/2VE/2VM,
  a72 for Versal Gen1, a53 for ZynqMP (platform-rules.md §Valid Core Values).
- **`Invalid character (0x23)`**: the BIF contains a `#` comment — bootgen only
  accepts `//` and `/* */`. The canonical examples already use `//` comments, so
  they can be run as written. (The driver runs a sanitized copy with the `#` comments removed;
  a `#` inside a quoted path or a `//` or `/* */` comment is kept.)
