<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Bootgen Reference (boot-image creation)

**Contents**

- [Bootgen CLI (per arch)](#bootgen-cli-per-arch)
- [BIF formats (summary)](#bif-formats-summary)
- [BIF source per case](#bif-source-per-case)
- [Where boot components come from](#where-boot-components-come-from)
- [Validation of the produced image](#validation-of-the-produced-image)

Ground truth for running Bootgen to produce a boot image. BIF *content* lives in
[platform-rules.md](platform-rules.md) (valid values per platform) and
[canonical-bifs.md](canonical-bifs.md) (29 examples); this file covers the Bootgen
CLI and image validation.

## Bootgen CLI (per arch)

`-arch` selects the parser/encoder; each Versal-family arch value is distinct.

On Linux:

```bash
bootgen -arch <arch> -image <design.bif> -o <output> -w on -log error
```

On Windows, in cmd or PowerShell:

```bat
bootgen.bat -arch <arch> -image <design.bif> -o <output> -w on -log error
```

Both launchers are in `<install>/bin` (`<install>`: see [`headless.md`](../headless.md)) and set up their own
environment when called by full path; otherwise put that folder on `PATH`. The arguments are the same on both systems, so the `bootgen ...` examples in the table
and below apply to `bootgen.bat` unchanged.

| Arch | Output | Example |
|------|--------|---------|
| `zynqmp` | BOOT.BIN | `bootgen -arch zynqmp -image boot.bif -o BOOT.BIN -w on` |
| `zynq` | BOOT.BIN | `bootgen -arch zynq -image boot.bif -o BOOT.BIN -w on` |
| `versal` | .pdi | `bootgen -arch versal -image design.bif -o design.pdi -w on` |
| `versalnet` | .pdi | `bootgen -arch versalnet -image design.bif -o design.pdi -w on` (alias `psx`) |
| `versal_2ve_2vm` | .pdi | `bootgen -arch versal_2ve_2vm -image design.bif -o design.pdi -w on` (alias `telluride`, deprecated) |
| `spartanup` | .pdi | `bootgen -arch spartanup -image design.bif -o design.pdi -w on` (aliases: `spartanuplus`, `lassen_dl9`, `kintexupg2`; SU10/25/35P parts: `-arch lassen`, deprecated — prefer `-arch spartanup` with a small-part `id_code`) |

- `-w on` overwrites an existing output.
- `-log error` keeps output quiet (use `-log info`/`-log trace` to debug).
- **BIF comments must be `//` or `/* */`.** A `#` comment (a whole line or trailing a
  statement) makes bootgen fail with `BIF parsing error : Invalid character (0x23)`, on every
  arch. A `#` inside a `//` or `/* */` comment or inside a quoted file path is accepted; an
  unquoted path containing `#` is a `syntax error`. The examples in canonical-bifs.md already use `//`.
  The driver removes `#` comments (a whole line or trailing a statement) but leaves a `#` inside a
  quoted path or a `//` or `/* */` comment alone.
- **Always pass `-o`.** Without it Bootgen exits 0 with "Bootimage generated
  successfully" but writes no file. The output extension does not change the format, except
  `.mcs`, which writes Intel-HEX; `.hex` is rejected ("File extension (type 4) not supported").
- **Error classes:** `Unable to open file - <path>` / `Cannot read file` /
  `Cannot open key` = the BIF parsed and an input is missing; `syntax error` or
  `BIF parsing error` = the BIF itself is malformed.
- **`syntax error` on a `type =`/attribute → version drift.** If bootgen rejects a token (e.g.
  `type = imagestore` is invalid in 2026.2 — `imagestore` is the attribute `imagestore = <id>`), the
  reference may predate this Bootgen: run `bootgen -bif_help <attribute>` once, fix the BIF, and
  report the drift. Don't try alternative spellings or grep the binary.
- Inspect a built image: `bootgen -arch <arch> -read <image>` (boot header /
  partition table) or `-dump`/`-dump_dir` to extract partitions.

## BIF formats (summary)

Full rules in [platform-rules.md](platform-rules.md), examples in [canonical-bifs.md](canonical-bifs.md). Quick reference:

### ZynqMP / Zynq — bracket format (`the_ROM_image:`)

```
the_ROM_image:
{
  [bootloader, destination_cpu=a53-0] fsbl.elf
  [destination_cpu=pmu] pmufw.elf          // ZynqMP only
  [destination_device=pl] design.bit       // optional bitstream
  [destination_cpu=a53-0] application.elf
}
```
Zynq: no `destination_cpu` (e.g. `[bootloader] fsbl.elf`, then `system.bit`, then `app.elf`).

### Versal-family — `new_bif:` format

```
new_bif:
{
  id_code = 0x14CA8093        // example value: use the target device's IDCODE from the platform BIF
  extended_id_code = 0x01
  id = 0x2
  image { name = pmc_subsys, id = 0x1c000001
          { type = bootloader, file = plm.elf }
          { type = pmcdata, file = pmc_data.cdo } }
  ... lpd_subsys / fpd_subsys / apu_subsys ...
}
```
The `id_code` differs per device and the PLM rejects an image that does not match it, so take it from
the platform/XSA BIF; the driver's Versal-family simple mode takes it from `--id-code` and has no default.
Versal PDIs usually need PMC data + subsystem CDOs — author per
[canonical-bifs.md](canonical-bifs.md) (Ex.1/3/5) rather than the driver's simple mode.

## BIF source per case

| Case | BIF source | This skill |
|------|-----------|------------|
| Non-secure ZynqMP/Zynq BOOT.BIN | Auto shortcut: driver simple-mode (`--bootloader/--pmufw/--app/--bitstream/--bl31/--dtb/--u-boot`) | assemble BIF + run Bootgen + validate |
| Secure (RSA/ECDSA/AES/LMS/HSS), HSM | Authored: canonical-bifs.md Ex.2/10/13/15/24 -> `--bif <file>` | run Bootgen + validate |
| Versal/VersalNet/2VE-2VM/SpartanUP PDI | Authored: canonical-bifs.md Ex.1/3/5/7 -> `--bif <file>` | run Bootgen + validate |
| SSIT / imagestore / register-init | Authored: canonical-bifs.md Ex.14/17/18 -> `--bif <file>` | run Bootgen + validate |

[platform-rules.md](platform-rules.md) + [canonical-bifs.md](canonical-bifs.md)
encode the auth/key/core/subsystem rules (cross-checked against Bootgen source +
UG1283). With `--bif` the driver never edits the BIF content beyond removing `#` comments
(see the comment rule above); it then runs Bootgen and validates the image.
Simple mode writes security attributes only for the flags you pass:
`--authenticate rsa` (`[pskfile]`/`[sskfile]`, `authentication=rsa` per partition, plus
`[fsbl_config] bh_auth_enable` and `[auth_params]` on ZynqMP) and, ZynqMP only, `--encrypt aes`
(one `[keysrc_encryption]` from `--key-src` plus `[bh_keyfile]`/`[bh_key_iv]` where that source needs
them, `encryption=aes` and `aeskeyfile` per partition). Without
those flags the BIF has no security lines.

## Where boot components come from

- **FSBL / PLM, PMUFW** — built in the platform's boot domains (PMUFW only when the ZynqMP platform
  is created with `is_pmufw_req=True`; it is then `export/<plat>/sw/boot/pmufw.elf`), or from the app
  templates `zynqmp_fsbl`, `zynqmp_pmufw`, `versal_plm`.
- **Application ELFs** — built by the app step.
- **Bitstream / design PDI** — from Vivado / the platform XSA.
- **Linux boot artifacts** (`u-boot.elf`, `bl31.elf`, `Image`, `boot.scr`,
  `system.dtb`) — from a PetaLinux build or the AMD Common Image.

## Validation of the produced image

- Bootgen returns 0 and a non-trivial output file is written.
- Optional deeper check: `bootgen -arch <arch> -read <image>` lists the boot
  header / partitions; confirm the expected partitions are present.
