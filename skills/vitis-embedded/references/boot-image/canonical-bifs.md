<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Canonical BIF Examples

**Contents**

- [Example 1: Versal — non-secure](#example-1-versal--non-secure)
- [Example 2: Versal — RSA + AES encryption](#example-2-versal--rsa--aes-encryption)
- [Example 3: VersalNet — non-secure](#example-3-versalnet--non-secure)
- [Example 4: VersalNet — ECDSA-P384](#example-4-versalnet--ecdsa-p384)
- [Example 5: Versal 2VE/2VM — non-secure](#example-5-versal-2ve2vm--non-secure)
- [Example 5b: Versal 2VE/2VM — RSA + AES encryption (full secure structure)](#example-5b-versal-2ve2vm--rsa--aes-encryption-full-secure-structure)
- [Example 6: Versal 2VE/2VM — HSS-SHAKE256 (full secure structure)](#example-6-versal-2ve2vm--hss-shake256-full-secure-structure)
- [Example 7: SpartanUP — non-secure](#example-7-spartanup--non-secure)
- [Example 8: SpartanUP — ECDSA-P384](#example-8-spartanup--ecdsa-p384)
- [Example 9: ZynqMP — non-secure](#example-9-zynqmp--non-secure)
- [Example 10: ZynqMP — RSA](#example-10-zynqmp--rsa)
- [Example 11: Zynq — non-secure](#example-11-zynq--non-secure)
- [Example 12: Zynq — RSA](#example-12-zynq--rsa)
- [Example 13: Versal — HSM (RSA, pre-signed)](#example-13-versal--hsm-rsa-pre-signed)
- [Example 14: Versal — SSIT (multi-SLR, RSA authenticated)](#example-14-versal--ssit-multi-slr-rsa-authenticated)
- [Example 15: ZynqMP — HSM (RSA, pre-signed)](#example-15-zynqmp--hsm-rsa-pre-signed)
- [Example 16: SpartanUP — HSM (HSS-SHAKE256, pre-signed)](#example-16-spartanup--hsm-hss-shake256-pre-signed)
- [Example 17: Versal — Image Store PDI (runtime PDI swap)](#example-17-versal--image-store-pdi-runtime-pdi-swap)
- [Example 18: ZynqMP — `[init]` register-init partition + `[udf_bh]` user-defined boot header](#example-18-zynqmp--init-register-init-partition--udf_bh-user-defined-boot-header)
- [Example 19: ZynqMP — AES key source (`[keysrc_encryption]`)](#example-19-zynqmp--aes-key-source-keysrc_encryption)
- [Example 20: ZynqMP — `[fsbl_config]` multi-flag list](#example-20-zynqmp--fsbl_config-multi-flag-list)
- [Example 21: ZynqMP — `trustzone` per-partition bracket attribute](#example-21-zynqmp--trustzone-per-partition-bracket-attribute)
- [Example 22: Zynq — HSM (RSA-2048, pre-signed)](#example-22-zynq--hsm-rsa-2048-pre-signed)
- [Example 23: Zynq — AES encryption](#example-23-zynq--aes-encryption)
- [Example 24: VersalNet — RSA](#example-24-versalnet--rsa)
- [Example 25: Versal — ECDSA-P384](#example-25-versal--ecdsa-p384)
- [Example 26: Versal 2VE/2VM — ECDSA-P384](#example-26-versal-2ve2vm--ecdsa-p384)
- [Example 27: SpartanUP — LMS-SHAKE256](#example-27-spartanup--lms-shake256)
- [Example 28: Versal 2VE/2VM — LMS-SHAKE256](#example-28-versal-2ve2vm--lms-shake256)

29 golden examples covering all platforms and security modes (Examples 1–16
+ Example 5b for Versal 2VE/2VM RSA + AES + Examples 17–21 for advanced
features + Examples 22–23 for Zynq 7000 HSM and AES encryption
+ Examples 24–28 filling remaining platform × auth-type gaps: VersalNet
RSA, Versal ECDSA-P384, 2VE/2VM ECDSA-P384, SpartanUP LMS, 2VE/2VM LMS).
The BIFs follow UG1283 and Bootgen's documented attributes, including the
Versal-family subsystem layout (lpd_subsys, fpd_subsys; PSM firmware on Versal
Gen 1, ASUFW instead of PSM on 2VE/2VM).

They are templates: replace every `path/to/your/...` placeholder with a real file and
set `id_code` (and `-p <part>` where a key file must be generated) for the target
device. The HSM examples (13, 15, 16, 22) additionally need the pre-signed `.sig`
files named in the BIF. Comments in a BIF must be `//` or `/* */`; a `#` comment makes
Bootgen stop with `Invalid character (0x23)`.

---

## Example 1: Versal — non-secure

Platform: Versal | Security: none | Cores: a72-0, psm | Includes: PL/NoC (`pl_cfi`), optional AIE

> **`pl_cfi` is required for any app that runs from DDR.** On Versal the NoC and DDR memory
> controllers are configured by the design's `.rnpi` partition, and the PL by its `.rcdo`.
> Standalone apps link into the design's DDR region(s) by default (the memory names follow the NoC
> instance and vary by release, e.g. `axi_noc_0_*`, `noc_ddr_*`, `noc_lpddr0_*`, `NoC_C0_C1_*`), so
> omitting `pl_cfi` yields a PDI that Bootgen accepts but that **cannot load the app** (the A72
> can't reach DDR). Take the file
> names and partition ids from the XSA's own BIF
> (`<plat>/export/<plat>/hw/sdt/extracted/<wrapper>_N/pdi_files/<board>.bif`; Vivado 2026.1 writes the
> same file as `<proj>.runs/impl_1/<top>_wrapper.bif`;
> locate it with `find <proj>.runs/impl_1 -name '*.bif'`); include the AIE image only
> if that BIF has one, and copy its image name and id exactly as written there (VCK190:
> `aie_subsys` / `0x421c005`; VEK280 and VEK385: `aie2_subsys` / `0x421c028`). Bootgen does not
> validate image names or ids against the platform.

```
new_bif:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       file = path/to/your/lpd_data.cdo
   }
   partition
   {
       id = 0x0B
       core = psm
       file = path/to/your/psm_fw.elf
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = pl_cfi
  id = 0x18700000
   partition
   {
       id = 0x03
       type = cdo
       file = path/to/your/design.rcdo
   }
   partition
   {
       id = 0x05
       type = cdo
       file = path/to/your/design.rnpi
   }
 }
 image
 {
  name = aie_subsys
  id = 0x421c005
   partition
   {
       id = 0x07
       type = cdo
       file = path/to/your/ai_engine_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a72-0
       file = path/to/your/apu_application.elf
   }
 }
}
```

---

## Example 2: Versal — RSA + AES encryption

Platform: Versal | Security: RSA, AES (efuse_blk_key) | Features: bh_auth_enable, metaheader

```
new_bif:
{
 boot_config
 {
  bh_auth_enable
 }
 efuse_kek_iv = path/to/your/kek_iv.txt
 pskfile = path/to/your/rsa_psk.pem
 sskfile = path/to/your/rsa_ssk.pem
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = rsa
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/plm_key.nky
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = rsa
       load = 0xF2000000
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/pmc_data_key.nky
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = rsa
  pskfile = path/to/your/rsa_psk.pem
  sskfile = path/to/your/rsa_ssk.pem
  encryption = aes
  keysrc = efuse_blk_key
  aeskeyfile = path/to/your/metaheader_key.nky
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = rsa
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/lpd_cdo_key.nky
       file = path/to/your/lpd_data.cdo
   }
   partition
   {
       id = 0x0B
       core = psm
       authentication = rsa
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/psm_key.nky
       file = path/to/your/psm_fw.elf
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = rsa
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/fpd_cdo_key.nky
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a72-0
       authentication = rsa
       encryption = aes
       keysrc = efuse_blk_key
       aeskeyfile = path/to/your/apu_key.nky
       file = path/to/your/apu_application.elf
   }
 }
}
```

> `efuse_kek_iv` is mandatory with `keysrc = efuse_blk_key` (Bootgen: `'efuse_kek_iv' is mandatory with
> 'keysrc=efuse_blk_key'`); the file holds the 96-bit IV as 24 hex characters. If the `.nky` files do not exist yet,
> Bootgen generates them and then needs the part name: `bootgen -arch versal -image <bif> -p <part> -w -o boot.pdi`
> (for example `-p xcvc1902` on VCK190).
>
> `lpd_subsys` carries the PSM firmware partition (`core = psm`, id `0x0B`); the platform's own BIF names
> that image `lpd`. Copy the full subsystem list (and ids) from that BIF.

---

## Example 3: VersalNet — non-secure

Platform: VersalNet | Security: none | Cores: a78-0

```
new_bif:
{
 id_code = 0x14D80093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       file = path/to/your/lpd_data.cdo
   }
   partition
   {
       id = 0x0B
       core = psm
       file = path/to/your/psm_fw.elf
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       file = path/to/your/apu_application.elf
   }
 }
}
```

---

## Example 4: VersalNet — ECDSA-P384

Platform: VersalNet | Security: ECDSA-P384 | Features: metaheader (no bh_auth_enable)

```
new_bif:
{
 pskfile = path/to/your/ecdsa-p384_psk.pem
 sskfile = path/to/your/ecdsa-p384_ssk.pem
 id_code = 0x14D80093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = ecdsa-p384
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = ecdsa-p384
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = ecdsa-p384
  pskfile = path/to/your/ecdsa-p384_psk.pem
  sskfile = path/to/your/ecdsa-p384_ssk.pem
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = ecdsa-p384
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = ecdsa-p384
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = ecdsa-p384
       file = path/to/your/apu_application.elf
   }
 }
}
```

---

## Example 5: Versal 2VE/2VM — non-secure

Platform: Versal 2VE/2VM | Security: none | Features: ASUFW, a78-0

```
new_bif:
{
 id_code = 0x04DB0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       file = path/to/your/apu_application.elf
   }
 }
 image
 {
  name = asufw
  id = 0x1c000002
   partition
   {
       id = 0x0F
       type = cdo
       file = path/to/your/asu_data.cdo
   }
   partition
   {
       id = 0x0B
       core = asu
       file = path/to/your/asufw.elf
   }
 }
}
```

> Non-secure 2VE/2VM may omit `lpd_subsys`/`fpd_subsys` in a minimal
> demo. The secure variant in Example 5b below adds `lpd_subsys` and
> `fpd_subsys`.
>
> **No `core = psm` partition on 2VE/2VM.** The ASU firmware takes the partition
> slot that PSM uses on Versal Gen 1, so the ASUFW ELF stays at `id = 0x0B`. If a
> `core = psm` partition is also present, Bootgen exits 0 without a message but drops the
> ASU data CDO and `asufw.elf` from the image (the image then has no `asufw`
> entry).

---

## Example 5b: Versal 2VE/2VM — RSA + AES encryption (full secure structure)

Platform: Versal 2VE/2VM | Security: RSA, AES (`bbram_red_key`) | Features: metaheader, lpd_subsys (lpd_data.cdo), fpd_subsys, asufw (ELF id=0x0B; no PSM partition on 2VE/2VM). 2VE/2VM does **not** use `boot_config { bh_auth_enable }` — that is Versal Gen 1 only.

```
new_bif:
{
 pskfile = path/to/your/rsa_psk.pem
 sskfile = path/to/your/rsa_ssk.pem
 id_code = 0x04DB0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/plm_key.nky
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = rsa
       load = 0xF2000000
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/pmc_data_key.nky
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = rsa
  pskfile = path/to/your/rsa_psk.pem
  sskfile = path/to/your/rsa_ssk.pem
  encryption = aes
  keysrc = bbram_red_key
  aeskeyfile = path/to/your/metaheader_key.nky
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/lpd_cdo_key.nky
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/fpd_cdo_key.nky
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/apu_key.nky
       file = path/to/your/apu_application.elf
   }
 }
 image
 {
  name = asufw
  id = 0x1c000002
   partition
   {
       id = 0x0F
       type = cdo
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/asu_data_key.nky
       file = path/to/your/asu_data.cdo
   }
   partition
   {
       id = 0x0B
       core = asu
       authentication = rsa
       encryption = aes
       keysrc = bbram_red_key
       aeskeyfile = path/to/your/asufw_key.nky
       file = path/to/your/asufw.elf
   }
 }
}
```

---

## Example 6: Versal 2VE/2VM — HSS-SHAKE256 (full secure structure)

Platform: Versal 2VE/2VM | Security: HSS-SHAKE256 (post-quantum) | Features: ppkfile/pskfile/spkfile/sskfile, metaheader, lpd_subsys (lpd_data.cdo), fpd_subsys, asufw (ELF id=0x0B; no PSM partition on 2VE/2VM).

```
new_bif:
{
 ppkfile = path/to/your/primary.hss.pub
 pskfile = path/to/your/primary.hss.prv
 spkfile = path/to/your/secondary.hss.pub
 sskfile = path/to/your/secondary.hss.prv
 id_code = 0x04DB0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = hss-shake256
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = hss-shake256
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = hss-shake256
  ppkfile = path/to/your/primary.hss.pub
  pskfile = path/to/your/primary.hss.prv
  spkfile = path/to/your/secondary.hss.pub
  sskfile = path/to/your/secondary.hss.prv
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = hss-shake256
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = hss-shake256
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = hss-shake256
       file = path/to/your/apu_application.elf
   }
 }
 image
 {
  name = asufw
  id = 0x1c000002
   partition
   {
       id = 0x0F
       type = cdo
       authentication = hss-shake256
       file = path/to/your/asu_data.cdo
   }
   partition
   {
       id = 0x0B
       core = asu
       authentication = hss-shake256
       file = path/to/your/asufw.elf
   }
 }
}
```

> **No PSM on 2VE/2VM.** Do not add a `core = psm` partition: Bootgen would silently drop
> the ASU data CDO and `asufw.elf`. The ASUFW ELF keeps `id = 0x0B`, as in Example 5.

---

## Example 7: SpartanUP — non-secure

Platform: SpartanUP | Security: none | Partitions: PLM, bitstream

```
new_bif:
{
 id_code = 0x04EA0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       file = path/to/your/spartanup_fw.elf
   }
   partition
   {
       id = 0x02
       type = pldata
       file = path/to/your/bitstream.rcdo
   }
 }
}
```

---

## Example 8: SpartanUP — ECDSA-P384

Platform: SpartanUP (SU45+) | Security: ECDSA-P384 | Features: no
metaheader, no `bh_auth_enable` (SpartanUP determines BH vs eFuse auth
from eFuse bits at runtime — `bifoptions.cpp:2784` emits `LOG_ERROR` if
`bh_auth_enable` is present in BIF).

```
// src:bifoptions.cpp:2784 (bh_auth_enable → LOG_ERROR on SpartanUP)
new_bif:
{
 pskfile = path/to/your/ecdsa-p384_psk.pem
 sskfile = path/to/your/ecdsa-p384_ssk.pem
 id_code = 0x04EA0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = ecdsa-p384
       file = path/to/your/spartanup_fw.elf
   }
   partition
   {
       id = 0x02
       type = pldata
       authentication = ecdsa-p384
       file = path/to/your/bitstream.rcdo
   }
 }
}

/* Bootgen CLI: bootgen -arch spartanup -image this.bif -o boot.bin */
```

---

## Example 9: ZynqMP — non-secure

Platform: ZynqMP | Security: none | Cores: a53-0

```
the_ROM_image:
{
  [bootloader, destination_cpu=a53-0] path/to/your/fsbl.elf
  [destination_cpu=pmu] path/to/your/pmufw.elf
  [destination_device=pl] path/to/your/design.bit
  [destination_cpu=a53-0] path/to/your/application.elf
}
```

---

## Example 10: ZynqMP — RSA

Platform: ZynqMP | Security: RSA-4096 | Features: [fsbl_config] bh_auth_enable

```
the_ROM_image:
{
  [fsbl_config] bh_auth_enable
  [auth_params] ppk_select=0
  [pskfile] path/to/your/rsa4096_psk.pem
  [sskfile] path/to/your/rsa4096_ssk.pem
  [bootloader, destination_cpu=a53-0, authentication=rsa] path/to/your/fsbl.elf
  [destination_cpu=pmu, authentication=rsa] path/to/your/pmufw.elf
  [destination_device=pl, authentication=rsa] path/to/your/design.bit
  [destination_cpu=a53-0, authentication=rsa] path/to/your/application.elf
}
```

---

## Example 11: Zynq — non-secure

Platform: Zynq | Security: none

```
the_ROM_image:
{
  [bootloader] path/to/your/fsbl.elf
  path/to/your/system.bit
  path/to/your/application.elf
}
```

---

## Example 12: Zynq — RSA

Platform: Zynq | Security: RSA-2048

```
// src:bif.y:764 ([auth_params] is ZYNQMP-only — forbidden on Zynq)
// src:authentication-zynq.cpp (RSA_2048_KEY_LENGTH)
// ug:UG1283 §Encrypting-Zynq-7000-Device-Partitions (standard RSA flow)
the_ROM_image:
{
  [pskfile] path/to/your/rsa2048_psk.pem
  [sskfile] path/to/your/rsa2048_ssk.pem
  [bootloader, authentication=rsa] path/to/your/fsbl.elf
  [authentication=rsa] path/to/your/system.bit
}

/* Bootgen CLI: bootgen -arch zynq -image this.bif -o boot.bin */
```

---

## Example 13: Versal — HSM (RSA, pre-signed)

Platform: Versal | Security: RSA HSM | Features: pre-signed, no private keys, bh_auth_enable, metaheader, bhsignature + headersignature

```
new_bif:
{
 boot_config
 {
  bh_auth_enable
 }
 bhsignature = path/to/your/bh.sig
 headersignature = path/to/your/iht.sig
 ppkfile = path/to/your/rsa_ppk.pub
 spkfile = path/to/your/rsa_spk.pub
 spksignature = path/to/your/spk.sig
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
  partition
  {
   id = 0x02
   type = bootimage
   authentication = rsa
   presign = path/to/your/bootimage.sig
   file = path/to/your/design.pdi
  }
  partition
  {
   id = 0x01
   type = bootloader
   authentication = rsa
   presign = path/to/your/plm.sig
   file = path/to/your/plm.elf
  }
  partition
  {
   id = 0x04
   core = psm
   authentication = rsa
   presign = path/to/your/psm.sig
   file = path/to/your/psm_fw.elf
  }
 }
 metaheader
 {
  authentication = rsa
  ppkfile = path/to/your/rsa_ppk.pub
  spkfile = path/to/your/rsa_spk.pub
  spksignature = path/to/your/spk.sig
  presign = path/to/your/metaheader.sig
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
  partition
  {
   id = 0x05
   core = a72-0
   authentication = rsa
   presign = path/to/your/apu.0.sig
   file = path/to/your/apu_app.elf
  }
 }
}
```

> **All four signature entries are required**: top-level `bhsignature` and `headersignature`,
> and `spksignature` + `presign` inside `metaheader`. Without them Bootgen stops with
> `SSK or partition must have [presign=xxx] attribute ... MetaHeader`, then
> `Either Secret Key Pair or BH signature file must be specified`. Do not put `headersignature`
> inside `metaheader` (Bootgen: `parsing failed with code 1`). Produce the hashes with
> `-generate_hashes` and sign them outside Bootgen.
>
> **Presign naming for ELFs with several loadable segments:** a non-bootloader ELF needs one
> `<name>.<n>.sig` per LOAD segment (`apu.0.sig`, `apu.1.sig`, ...); name segment 0 in the BIF and
> Bootgen reads the others from the same directory. An unindexed `apu.sig` only works for a
> single-segment ELF (otherwise: `Presign file apu.sig does not have partition index (*.0.*)`);
> bootloader ELFs are exempt. The same applies to Example 15.

---

## Example 14: Versal — SSIT (multi-SLR, RSA authenticated)

Platform: Versal Gen 1 | Security: RSA | Features: SSIT (3 SLRs: master SLR0 + slave SLRs 1 and 2), image-level slr-boot/slr-config with per-slave sections

```
// Slave SLR 1: boot PDI contents, then configuration PDI contents
bitstream_boot_1:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0xb
 boot_config { smap_width = 0 }
 image
 {
  name = pmc_subsys
  id = 0x1c000001
  partition { id = 0xb01 type = bootloader file = path/to/your/plm.elf }
  partition { id = 0xb0a type = pmcdata load = 0xF2000000 file = path/to/your/slr1_pmc_data.cdo }
 }
}
bitstream_1:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0xc
 boot_config { smap_width = 0 }
 image
 {
  name = pl_cfi
  id = 0x18700000
  partition { id = 0xc03 type = cdo file = path/to/your/slr1_config.cdo }
 }
}
// Slave SLR 2 (same shape, its own files and ids)
bitstream_boot_2:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0xd
 boot_config { smap_width = 0 }
 image
 {
  name = pmc_subsys
  id = 0x1c000001
  partition { id = 0xd01 type = bootloader file = path/to/your/plm.elf }
  partition { id = 0xd0a type = pmcdata load = 0xF2000000 file = path/to/your/slr2_pmc_data.cdo }
 }
}
bitstream_2:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0xe
 boot_config { smap_width = 0 }
 image
 {
  name = pl_cfi
  id = 0x18700000
  partition { id = 0xe03 type = cdo file = path/to/your/slr2_config.cdo }
 }
}
// Master SLR (use the IDCODE of your SSIT part in every id_code line; 0x14CA8093 is only a placeholder)
new_bif:
{
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0x1
 boot_config
 {
  bh_auth_enable
 }
 pskfile = path/to/your/rsa_psk.pem
 sskfile = path/to/your/rsa_ssk.pem
 image
 {
  name = pmc_subsys
  id = 0x1c000001
  partition
  {
   id = 0x01
   type = bootloader
   authentication = rsa
   file = path/to/your/plm.elf
  }
  partition
  {
   id = 0x09
   type = pmcdata
   load = 0xF2000000
   authentication = rsa
   file = path/to/your/master_pmc_data.cdo
  }
  partition
  {
   id = 0x04
   core = psm
   authentication = rsa
   file = path/to/your/psm_fw.elf
  }
 }
 metaheader
 {
  authentication = rsa
  pskfile = path/to/your/rsa_psk.pem
  sskfile = path/to/your/rsa_ssk.pem
 }
 image
 {
  name = slr_boot
  id = 0x18700000
  type = slr-boot
  partition { id = 0xb15 slr = 1 section = bitstream_boot_1 authentication = rsa }
  partition { id = 0xd15 slr = 2 section = bitstream_boot_2 authentication = rsa }
 }
 image
 {
  name = slr_config
  id = 0x18700000
  type = slr-config
  partition { id = 0xc16 slr = 1 section = bitstream_1 authentication = rsa }
  partition { id = 0xe16 slr = 2 section = bitstream_2 authentication = rsa }
  partition { id = 0x13 type = cdo slr = 0 authentication = rsa file = path/to/your/master_config.cdo }
 }
}
```

> **SSIT layout:** the master BIF has one image with `type = slr-boot` and one with
> `type = slr-config`. Each slave SLR `N` is a `partition { slr = N section = <block> }` in both; the
> slave blocks are defined in the same BIF. The master's own PL configuration is an `slr = 0` partition
> in the `slr-config` image, and its PMC data goes in the master `pmc_subsys` as `pmcdata`. Bootgen does
> not check `slr` against the part and does not reject indexes above 3 cleanly: depending on the form it
> crashes or builds (rc 0) a PDI with slave or master data silently missing. Use only `slr = 1` to
> SLR count − 1 (`slr = 1` to `slr = 3` are accepted for any `id_code`; the PDI is only usable on a device
> that has that SLR). Putting `type = slr-boot` / `slr-config` on individual
> partitions with `slr = 1` is accepted, but the slave data is silently left out of the PDI (no
> warning). Use the image-level form for every slave SLR. The `slr-slave-boot` / `slr-slave-config`
> types are used by the HSM flow; ordinary SSIT BIFs use `slr-boot` / `slr-config` with `slr = N`.
> `bootgen -bif_help slr` prints a sample.

---

## Example 15: ZynqMP — HSM (RSA, pre-signed)

Platform: ZynqMP | Security: RSA HSM | Features: pre-signed, no private keys, bracket-style, bhsignature + headersignature

```
the_ROM_image:
{
  [fsbl_config] bh_auth_enable
  [bhsignature] path/to/your/bh.sig
  [headersignature] path/to/your/iht.sig
  [auth_params] ppk_select=0; spk_id=0x00000000
  [ppkfile] path/to/your/rsa_ppk.pub
  [spkfile] path/to/your/rsa_spk.pub
  [spksignature] path/to/your/spk.sig
  [bootloader, authentication=rsa, presign=path/to/your/fsbl.sig] path/to/your/fsbl.elf
  [destination_cpu=a53-0, authentication=rsa, presign=path/to/your/app.0.sig] path/to/your/app.elf
}

/* Bootgen CLI: bootgen -arch zynqmp -image this.bif -o boot.bin */
```

> **Both `[bhsignature]` and `[headersignature]` are required** alongside `[spksignature]` and the
> per-partition `presign`; without them Bootgen stops with `SSK or partition must have [presign=xxx]
> attribute ... ImageHeaderTable`, then `Either SSK or BH signature file must be specified`.
> `presign` for a non-bootloader ELF with several LOAD segments is one `<name>.<n>.sig` per segment
> (see the note under Example 13).

---

## Example 16: SpartanUP — HSM (HSS-SHAKE256, pre-signed)

Platform: SpartanUP (SU45+) | Security: HSS-SHAKE256 HSM | Features:
pre-signed, no private keys, no metaheader, no `bh_auth_enable`.

```
// src:bifoptions.cpp:2784 (bh_auth_enable → LOG_ERROR on SpartanUP)
new_bif:
{
 id_code = 0x04EB1093   // SU45P; use your part's IDCODE (SU200P is 0x04EA0093)
 extended_id_code = 0x01
 id = 0x1
 ppkfile = path/to/your/primary.hss.pub
 spkfile = path/to/your/secondary.hss.pub
 spksignature = path/to/your/spk.sig
 image
 {
  name = pmc_subsys
  id = 0x1c000001
  partition
  {
   id = 0x01
   type = bootloader
   authentication = hss-shake256
   presign = path/to/your/plm.sig
   file = path/to/your/plm.elf
  }
  partition
  {
   id = 0x02
   type = pldata
   authentication = hss-shake256
   presign = path/to/your/bitstream.sig
   file = path/to/your/bitstream.rcdo
  }
 }
}

/* Bootgen CLI: bootgen -arch spartanup -image this.bif -o boot.bin */
```

---

## Example 17: Versal — Image Store PDI (runtime PDI swap)

Platform: Versal | Security: none | Feature: `imagestore = <id>` **attribute**
(Versal-family) for runtime image-store PDI loading.

> **`imagestore` is a partition ATTRIBUTE, not a `type`.** `imagestore = <id>`
> auto-sets the partition type to IMAGE_STORE_PDI (`bif.y:529-530`), so
> `type = imagestore` is a syntax error. The image-store partition references a
> **separate `write_imagestore_pdi:` block via `section = <label>`** (UG1283 §imagestore,
> p.270; `bif.y:533-534`). `file = <prebuilt PDI>` also works and gives the same image;
> `section =` builds the stored PDI in the same BIF. `<id>` is a 32-bit numeric
> expression (hex or decimal), unique per stored PDI.

```
// Image Store PDI — UG1283 §imagestore (p.270). Two blocks:
//   write_imagestore_pdi: builds the stored PDI; master: references it via section=.
write_imagestore_pdi:
{
    id_code = 0x14CA8093
    extended_id_code = 0x01
    id = 0xb
    image
    {
        name = pl_noc, id = 0x18700000
        partition
        {
            id = 0xb05
            type = cdo
            file = path/to/your/imagestore.rnpi
        }
    }
}
master:
{
    id_code = 0x14CA8093
    extended_id_code = 0x01
    id = 0x2
    image
    {
        name = IMAGE_STORE, id = 0x18700000
        partition
        {
            id = 0xb15
            imagestore = 0x1
            section = write_imagestore_pdi
        }
    }
}
```

> The PLM stores the PDI (DDR) for runtime use (partial reconfiguration, subsystem
> restart) without an external boot device. `imagestore = <id>` tags the stored PDI
> (unique 32-bit id); `section = <block>` names the `write_imagestore_pdi:` block
> whose output becomes this partition. A complete boot image's `master:` block also
> carries the normal boot subsystems (pmc/lpd/fpd/apu); add them alongside the
> IMAGE_STORE image. Run with all `-image` blocks: `bootgen -arch versal -image this.bif -o design.pdi -w on`.

---

## Example 18: ZynqMP — `[init]` register-init partition + `[udf_bh]` user-defined boot header

Platform: ZynqMP | Security: none | Features: register initialisation +
user-defined boot-header field (advanced layout).

```
// src:bif.l:196-197 | ug:UG1283 §register-init §user-defined-BH
the_ROM_image:
{
  [init] path/to/your/regs.init
  [udf_bh] path/to/your/udf_bh.txt
  [bootloader, destination_cpu=a53-0] path/to/your/fsbl.elf
  [destination_cpu=pmu] path/to/your/pmufw.elf
  [destination_device=pl] path/to/your/design.bit
  [destination_cpu=a53-0] path/to/your/application.elf
}
```

> `[init]` injects up to 256 register writes into the boot header that
> the BootROM executes before the FSBL runs (used to override default
> peripheral / clocking settings).
> `[udf_bh]` fills the user-defined area of the boot header from a **text file of hex digits**
> (at most 40 bytes on ZynqMP, 76 on Zynq-7000; a longer file stops Bootgen with
> `More than 40 bytes in the Boot Header UDF Data file`, and a raw binary file with
> `Error reading hex characters from file`).
> Their position in the BIF does not matter. `[init]` is also accepted on Versal and 2VE/2VM, as
> `init = <file>` (or `[init] <file>`) with PMC `.set.` register addresses. `[udf_bh]` is
> Zynq / ZynqMP only: Versal-family arches accept it but silently ignore it.

---

## Example 19: ZynqMP — AES key source (`[keysrc_encryption]`)

Platform: ZynqMP | Security: RSA + AES | Feature: one AES key source per
image, set with the top-level `[keysrc_encryption]`.

```
// src:bif.l (keysrc_encryption) | ug:UG1283 §encryption-key-sources
the_ROM_image:
{
  [fsbl_config] bh_auth_enable
  [auth_params] ppk_select=0
  [keysrc_encryption] efuse_red_key
  [pskfile] path/to/your/rsa4096_psk.pem
  [sskfile] path/to/your/rsa4096_ssk.pem
  [bootloader, destination_cpu=a53-0, authentication=rsa, encryption=aes,
     aeskeyfile=path/to/your/fsbl_key.nky]                  path/to/your/fsbl.elf
  [destination_cpu=pmu, authentication=rsa, encryption=aes,
     aeskeyfile=path/to/your/pmufw_key.nky]                 path/to/your/pmufw.elf
  [destination_cpu=a53-0, authentication=rsa, encryption=aes,
     aeskeyfile=path/to/your/app_key.nky]                   path/to/your/application.elf
}
```

> ZynqMP has **one AES key source per image**: the top-level `[keysrc_encryption]` applies to
> every encrypted partition. Writing `keysrc_encryption=<value>` inside a partition's bracket
> list is not an override; it has no effect on the image (the key-source field of the
> header comes from the top-level token alone, and a per-partition token without a top-level
> one leaves it unset). Use a key source valid for the platform (`platform-rules.md` §Key
> Sources Per Platform). Bootgen prints `[keysrc_encryption] not supported for the
> specified architecture` as a warning even though the top-level value takes effect.
> Each partition still has its own `aeskeyfile`.

---

## Example 20: ZynqMP — `[fsbl_config]` multi-flag list

Platform: ZynqMP | Security: RSA-4096 authentication | Feature:
multiple FSBL-behavior flags in one `[fsbl_config]` clause.

```
// src:bif.l (fsbl_config flag list) | ug:UG1283 §fsbl_config
the_ROM_image:
{
  [fsbl_config] bh_auth_enable, puf4kmode
  [auth_params] ppk_select=0
  [pskfile] path/to/your/rsa4096_psk.pem
  [sskfile] path/to/your/rsa4096_ssk.pem
  [bootloader, destination_cpu=a53-0, authentication=rsa] path/to/your/fsbl.elf
  [destination_cpu=pmu,    authentication=rsa]            path/to/your/pmufw.elf
  [destination_cpu=a53-0, authentication=rsa]             path/to/your/application.elf
}
```

> `[fsbl_config]` takes a **comma-separated list** of FSBL-behavior
> flags (`bootgen -bif_help fsbl_config`): `bh_auth_enable`, `auth_only`, `opt_key`, `pufhd_bh`,
> `puf4kmode`, `shutter=<value>`. Shown above:
> - `bh_auth_enable` — sets the boot-header authentication attribute: RSA
>   authentication of the boot image is done without verifying the PPK hash and
>   SPK ID (`bootgen -bif_help fsbl_config`);
> - `puf4kmode` — PUF 4K mode.
>
> `opt_key` (optional key used for block-0 decryption; the secure header holds it) is valid only
> when the bootloader is encrypted; on an unencrypted bootloader Bootgen stops with
> `Optional key cannot be used, if bootloader is not encrypted`. `pufhd_bh` stores the PUF helper
> data in the boot header. None of these flags is a keysrc.
> The `[fsbl_config]` flags are recorded as boot-header attributes. `[fsbl_config]` is
> ZynqMP-only; Versal Gen 1 uses `boot_config { bh_auth_enable }` (block form), and
> VersalNet, 2VE/2VM and SpartanUP reject `bh_auth_enable` altogether.

---

## Example 21: ZynqMP — `trustzone` per-partition bracket attribute

Platform: ZynqMP | Security: none (illustrates attribute placement
only) | Feature: TrustZone secure / non-secure marking on individual
partitions.

```
// src:bif.l (trustzone per-partition attr) | ug:UG1283 §TrustZone
the_ROM_image:
{
  [bootloader, destination_cpu=a53-0]                       path/to/your/fsbl.elf
  [destination_cpu=a53-0, trustzone=secure]                 path/to/your/secure_world.elf
  [destination_cpu=a53-1, trustzone=nonsecure]              path/to/your/nonsecure_world.elf
}
```

> `trustzone` is one of the documented per-partition optional attributes
> (`platform-rules.md` §Optional Per-Partition Attributes). It accepts
> `secure` or `nonsecure` and goes inside the partition's bracket list
> just like `destination_cpu` or `authentication`. The ZynqMP FSBL passes the
> `trustzone` bit to ATF in the handoff parameters and ATF applies it; the FSBL
> does not programme TrustZone from this attribute itself.
>
> Other optional attributes with a bracket form on ZynqMP (e.g. `core`, `partition_owner`)
> are added to the bracket list the same way, separated by commas. Not every
> attribute is a bracket attribute: `boot_device` is a top-level entry on ZynqMP
> (`[boot_device] sd0`; inside a partition bracket it is a syntax error), and
> `cluster` is VersalNet / 2VE/2VM only (rejected on ZynqMP).

---

## Example 22: Zynq — HSM (RSA-2048, pre-signed)

Platform: Zynq | Security: RSA-2048 HSM | Features: pre-signed, no
private keys, bracket-style. Based on UG1283 §"Creating a Zynq-7000
SoC Device Boot Image using HSM Mode".

```
// src:authentication-zynq.cpp (RSA_2048_KEY_LENGTH, AuthHash::Sha2)
// src:bif.y:764 ([auth_params] is ZYNQMP-only)
// ug:UG1283 §Creating-a-Zynq-7000-SoC-Device-Boot-Image-using-HSM-Mode
the_ROM_image:
{
  [ppkfile] path/to/your/rsa2048_ppk.pub
  [spkfile] path/to/your/rsa2048_spk.pub
  [spksignature] path/to/your/spk.sha256.sig
  [headersignature] path/to/your/iht.sha256.sig
  [bootloader, authentication=rsa, presign=path/to/your/fsbl.sha256.sig] path/to/your/fsbl.elf
  [authentication=rsa, presign=path/to/your/system.bit.sha256.sig] path/to/your/system.bit
}

/* Bootgen CLI: bootgen -arch zynq -image this.bif -o boot.bin */
```

> **Key differences from ZynqMP HSM (Example 15):**
>
> - **RSA-2048** keys (not 4096) — Zynq only supports RSA-2048
>   (`authentication-zynq.cpp:116`: `RSA_2048_KEY_LENGTH`)
> - **SHA-256** hashes (not SHA-384) — Zynq uses SHA-2
>   (`authentication-zynq.cpp:117`: `hashType = AuthHash::Sha2`)
> - **No `[auth_params]`** — `bif.y:764` emits `LOG_ERROR` if
>   `[auth_params]` (ppk_select, spk_select, spk_id) is used on
>   anything other than ZYNQMP
> - **No `[fsbl_config] bh_auth_enable`** — Zynq does not support
>   `bh_auth_enable` (Feature Guards table: `bh_auth_enable = no`)
> - **No `destination_cpu`** — Zynq does not support CPU targeting
>   (`bifoptions.cpp`: Bootgen emits `LOG_ERROR` if used on Zynq)
> - **No `bhsignature`** — boot-header authentication is Zynq
>   UltraScale+ only; Zynq 7000 has no BH signature field
> - Signature file extension convention: `.sha256.sig` (not `.sha384.sig`)
> - **`[headersignature]` is required**: without it Bootgen stops with
>   `SSK or partition must have [presign=xxx] attribute ... ImageHeaderTable`, unless you add
>   `-nonbooting`, which builds a non-bootable image. The `-nonbooting` flag belongs to
>   the intermediate HSM passes (UG1283 Stage 5, "Insert Partition Signatures"), not to the final build
>   with all signatures.

---

## Example 23: Zynq — AES encryption

Platform: Zynq | Security: AES-CBC encryption (no authentication) |
Features: global aeskeyfile, eFUSE key source.

```
// src:bifoptions.cpp:1126-1132 (keysrc: efuse|efuse_red_key|bbram|bbram_red_key on Zynq)
// src:bootimage-zynq.cpp:360 (per-partition aeskeyfile NOT supported)
// ug:UG1283 §Encrypting-Zynq-7000-Device-Partitions
the_ROM_image:
{
  [aeskeyfile] path/to/your/aes_key.nky
  [keysrc_encryption] efuse
  [bootloader, encryption=aes] path/to/your/fsbl.elf
  [encryption=aes] path/to/your/application.elf
}

/* Bootgen CLI: bootgen -arch zynq -image this.bif -o boot.bin -p xc7z020clg484 */
```

> **Key differences from ZynqMP / Versal AES encryption:**
>
> - **Global `[aeskeyfile]` only** — per-partition `aeskeyfile=` inside
>   bracket lists is not supported on Zynq
>   (`bootimage-zynq.cpp:360-362`: Bootgen emits `LOG_ERROR`)
> - **`[keysrc_encryption]` accepts `efuse`, `efuse_red_key`, `bbram` or `bbram_red_key`** — not
>   `efuse_gry_key`, `efuse_blk_key`, `bh_gry_key`, `kup_key` (`BIF attribute error`)
>   (Bootgen also prints `[keysrc_encryption] not supported for the specified architecture` for this BIF,
>   yet the key source is applied.)
> - **AES-CBC** with HMAC (not AES-GCM like ZynqMP/Versal)
> - **No `destination_cpu`** — Zynq does not support CPU targeting
> - **Key source: BIF or command line.** Without `[keysrc_encryption]` in the BIF, pass
>   `-encrypt efuse` or `-encrypt bbram` (otherwise: `A key source must be specified`); if both
>   are given, the BIF wins.
> - Generating a missing `.nky` needs the part name: add `-p <part>` (for example
>   `-p xc7z020clg484`), otherwise `Partname must be specified with -p`.

---

## Example 24: VersalNet — RSA

Platform: VersalNet | Security: RSA-4096 | Features: metaheader, no
`bh_auth_enable` (VersalNet determines BH vs eFuse auth from eFuse
bits — `bifoptions.cpp:2784` emits `LOG_ERROR`), core `a78-0` (preferred
over `a72-0`), R5 core `r52-0` (preferred over `r5-0`).

```
// src:bifoptions.cpp:2784 (bh_auth_enable → LOG_ERROR on VersalNet)
// src:template_engine.py:3252 (id_code = 0x14D80093)
new_bif:
{
 pskfile = path/to/your/rsa4096_psk.pem
 sskfile = path/to/your/rsa4096_ssk.pem
 id_code = 0x14D80093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = rsa
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = rsa
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = rsa
  pskfile = path/to/your/rsa4096_psk.pem
  sskfile = path/to/your/rsa4096_ssk.pem
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = rsa
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = rsa
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = rsa
       file = path/to/your/apu_application.elf
   }
 }
}

/* Bootgen CLI: bootgen -arch versalnet -image this.bif -o boot.bin */
```

> **Key differences from Versal Gen 1 RSA (Example 2):**
>
> - **No `boot_config { bh_auth_enable }`** — VersalNet determines
>   authentication mode from eFuse bits, not from BIF flag
>   (`bifoptions.cpp:2784`)
> - **`id_code = 0x14D80093`** (not `0x14CA8093`)
> - **APU core `a78-0`** — preferred; `a72-0` is accepted as an alias and builds the same image
> - **R5 core `r52-0`** — preferred when R5 partitions are present; `r5-0` is accepted as an alias
> - **Grey keys accepted** — `efuse_gry_key` / `bbram_gry_key` are
>   valid on VersalNet (deprecated on Versal Gen 1 only,
>   `bifoptions.cpp:1263-1271`)
> - `-arch versalnet` on CLI (not `-arch versal`)

---

## Example 25: Versal — ECDSA-P384

Platform: Versal Gen 1 | Security: ECDSA-P384 | Features:
`boot_config { bh_auth_enable }`, metaheader. Demonstrates ECDSA key
files vs RSA key files (same `pskfile`/`sskfile` BIF tokens, different
PEM content).

```
// src:bif.l:265-266 (ecdsa / ecdsa-p384 → Authentication::ECDSA)
new_bif:
{
 pskfile = path/to/your/ecdsa-p384_psk.pem
 sskfile = path/to/your/ecdsa-p384_ssk.pem
 id_code = 0x14CA8093
 extended_id_code = 0x01
 id = 0x1
 boot_config
 {
  bh_auth_enable
 }
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = ecdsa-p384
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = ecdsa-p384
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = ecdsa-p384
  pskfile = path/to/your/ecdsa-p384_psk.pem
  sskfile = path/to/your/ecdsa-p384_ssk.pem
 }
}

/* Bootgen CLI: bootgen -arch versal -image this.bif -o boot.bin */
```

> **Key differences from Versal RSA (Example 2):**
>
> - `authentication = ecdsa-p384` (not `rsa`)
> - Key files contain EC P-384 keys (not RSA-4096)
> - `ecdsa-p384` and `ecdsa` are synonyms in the parser
>   (`bif.l:265-266`: both map to `Authentication::ECDSA`)
> - ECDSA-P521 is also valid on Versal but **forbidden on bootloader
>   and metaheader** (BootROM limitation) — use P384 for those partitions

---

## Example 26: Versal 2VE/2VM — ECDSA-P384

Platform: Versal 2VE/2VM | Security: ECDSA-P384 | Features:
metaheader, lpd_subsys, fpd_subsys, asufw (ELF id=0x0B, no PSM). No
`bh_auth_enable` (2VE/2VM does not support it).

```
// src:bifoptions.cpp:2784 (bh_auth_enable → LOG_ERROR on VERSALGEN2)
new_bif:
{
 pskfile = path/to/your/ecdsa-p384_psk.pem
 sskfile = path/to/your/ecdsa-p384_ssk.pem
 id_code = 0x04DB0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = ecdsa-p384
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = ecdsa-p384
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = ecdsa-p384
  pskfile = path/to/your/ecdsa-p384_psk.pem
  sskfile = path/to/your/ecdsa-p384_ssk.pem
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = ecdsa-p384
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = ecdsa-p384
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = asufw
  id = 0x1c000002
   partition
   {
       id = 0x0F
       type = cdo
       authentication = ecdsa-p384
       file = path/to/your/asu_data.cdo
   }
   partition
   {
       id = 0x0B
       core = asu
       authentication = ecdsa-p384
       file = path/to/your/asufw.elf
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = ecdsa-p384
       file = path/to/your/apu_application.elf
   }
 }
}

/* Bootgen CLI: bootgen -arch versal_2ve_2vm -image this.bif -o boot.bin */
```

---

## Example 27: SpartanUP — LMS-SHAKE256

Platform: SpartanUP (SU45+) | Security: LMS-SHAKE256 | Features: no
metaheader, no `bh_auth_enable`. Same BIF syntax as HSS on SpartanUP
(Example 16 shows HSS in the HSM flow) except for the `authentication`
value and the `.lms` key files — LMS uses a single Merkle tree vs HSS's
hierarchical tree.

```
// src:bif.l:268 (lms-shake256 → Authentication::LMS_SHAKE256)
// src:bif.y:795 (lms_key_params forbidden on Zynq/ZynqMP/Versal Gen 1)
// ug:UG1283 §authentication (SpartanUP LMS example)
new_bif:
{
 ppkfile = path/to/your/primary.lms.pub
 pskfile = path/to/your/primary.lms.prv
 spkfile = path/to/your/secondary.lms.pub
 sskfile = path/to/your/secondary.lms.prv
 id_code = 0x04EA0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = lms-shake256
       file = path/to/your/spartanup_fw.elf
   }
   partition
   {
       id = 0x02
       type = pldata
       authentication = lms-shake256
       file = path/to/your/bitstream.rcdo
   }
 }
}

/* Bootgen CLI: bootgen -arch spartanup -image this.bif -o boot.bin */
```

> **LMS vs HSS in BIF:**
>
> - Boot BIF syntax is identical — only the `authentication =` value
>   differs (`lms-shake256` vs `hss-shake256`)
> - Both use four key files: `ppkfile`, `pskfile`, `spkfile`, `sskfile`
> - The structural difference (single Merkle tree vs hierarchical) is
>   expressed in the `lms_key_params` block used during **key
>   generation** (`-generate_keys lms`), NOT in the boot BIF
> - `lms_key_params` is supported on 2VE/2VM and SpartanUP only
>   (`bif.y:795`: emits `LOG_ERROR` on Zynq / ZynqMP / Versal Gen 1)

---

## Example 28: Versal 2VE/2VM — LMS-SHAKE256

Platform: Versal 2VE/2VM | Security: LMS-SHAKE256 (post-quantum) |
Features: metaheader, lpd_subsys, fpd_subsys, asufw (ELF id=0x0B, no PSM).
Same layout as Example 6 (HSS-SHAKE256), with `authentication =
lms-shake256` and `.lms` key files.

```
// src:bif.l:268 (lms-shake256 → Authentication::LMS_SHAKE256)
new_bif:
{
 ppkfile = path/to/your/primary.lms.pub
 pskfile = path/to/your/primary.lms.prv
 spkfile = path/to/your/secondary.lms.pub
 sskfile = path/to/your/secondary.lms.prv
 id_code = 0x04DB0093
 extended_id_code = 0x01
 id = 0x1
 image
 {
  name = pmc_subsys
  id = 0x1c000001
   partition
   {
       id = 0x01
       type = bootloader
       authentication = lms-shake256
       file = path/to/your/plm.elf
   }
   partition
   {
       id = 0x09
       type = pmcdata
       authentication = lms-shake256
       load = 0xF2000000
       file = path/to/your/pmc_data.cdo
   }
 }
 metaheader
 {
  authentication = lms-shake256
  ppkfile = path/to/your/primary.lms.pub
  pskfile = path/to/your/primary.lms.prv
  spkfile = path/to/your/secondary.lms.pub
  sskfile = path/to/your/secondary.lms.prv
 }
 image
 {
  name = lpd_subsys
  id = 0x04210002
   partition
   {
       id = 0x0C
       type = cdo
       authentication = lms-shake256
       file = path/to/your/lpd_data.cdo
   }
 }
 image
 {
  name = fpd_subsys
  id = 0x420c003
   partition
   {
       id = 0x08
       type = cdo
       authentication = lms-shake256
       file = path/to/your/fpd_data.cdo
   }
 }
 image
 {
  name = asufw
  id = 0x1c000002
   partition
   {
       id = 0x0F
       type = cdo
       authentication = lms-shake256
       file = path/to/your/asu_data.cdo
   }
   partition
   {
       id = 0x0B
       core = asu
       authentication = lms-shake256
       file = path/to/your/asufw.elf
   }
 }
 image
 {
  name = apu_subsys
  id = 0x1c000003
   partition
   {
       id = 0x0a
       core = a78-0
       authentication = lms-shake256
       file = path/to/your/apu_application.elf
   }
 }
}

/* Bootgen CLI: bootgen -arch versal_2ve_2vm -image this.bif -o boot.bin */
```
