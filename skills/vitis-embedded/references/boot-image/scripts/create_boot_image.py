#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Create a Vitis boot image (BOOT.BIN / PDI) with Bootgen, from CLI arguments.

The flow is always: author/obtain a BIF -> run Bootgen -> validate. Pass --bif-only
to stop after authoring the BIF (the CREATE step; running Bootgen is the BUILD step).
Two ways to supply the BIF:
  Authored (normal)  --bif <path>   use a BIF authored from
                         references/canonical-bifs.md + platform-rules.md — works
                         for ANY case (non-secure, secure AES/RSA/HSM, Versal PDI,
                         DFX, ...). This is the general way.
  Auto shortcut      simple mode    let the driver assemble a ZynqMP/Zynq BIF from
                         components (convenience). Non-secure by default; only when
                         you pass --authenticate rsa (--psk --ssk) and/or --encrypt aes
                         (--aes-key --key-src) does it write the security attributes
                         listed in simple_bif_bracket (models Ex.10/19, Zynq RSA Ex.12).
                         Baremetal: --bootloader (+ --pmufw --bitstream --app)
                         Linux:     add --atf/--bl31, --dtb and --u-boot (ZynqMP).
                         Versal-family simple mode (bootloader only) needs --id-code.
                         Zynq-7000 AES / advanced secure: author the BIF (--bif).

Then runs:  bootgen -arch <arch> -image <bif> -o <output> -w on -log error
and validates the produced boot image.

Run with bootgen on PATH (<install>/bin; Linux: source <install>/settings64.sh,
Windows cmd: <install>\\settings64.bat), e.g.:
    python3 create_boot_image.py --arch zynqmp --bootloader fsbl.elf \
        --app hello.elf --output BOOT.BIN
On Windows, use py (or python) and put the command on one line:
    py create_boot_image.py --arch zynqmp --bootloader fsbl.elf --app hello.elf --output BOOT.BIN
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from typing import Callable, List, Optional, Tuple

_VERSAL_FAMILY = {"versal", "versalnet", "versal_2ve_2vm", "spartanup"}
_BRACKET = {"zynqmp", "zynq"}
# [keysrc_encryption] values the ZynqMP simple mode can write. bh_gry_key/bh_blk_key also
# need the obfuscated key file and the IV file in the BIF; efuse_gry_key/efuse_blk_key
# need the IV file only.
_KEY_SRC_PLAIN = ("efuse_red_key", "bbram_red_key", "kup_key")
_KEY_SRC_BH = ("bh_gry_key", "bh_blk_key")
_KEY_SRC_IV = ("efuse_gry_key", "efuse_blk_key")
_ZYNQ_ONLY_FLAGS = ("-nonbooting", "-process_bitstream")
_DTB_LOAD = "0x00100000"
_SECURITY_FLAGS = ("--authenticate", "--psk", "--ssk", "--ppk-select", "--encrypt",
                   "--aes-key", "--key-src", "--bh-keyfile", "--bh-key-iv")


def default_output(arch):
    return "BOOT.BIN" if arch in _BRACKET else "design.pdi"


def key_src_error(arch: str, key_src: str, bh_keyfile: Optional[str] = None,
                  bh_key_iv: Optional[str] = None) -> Optional[str]:
    """Return why --key-src cannot be written for this arch, or None when it can."""
    if arch != "zynqmp":
        return ("--key-src applies to ZynqMP simple mode only. For Zynq-7000 AES write a "
                "BIF (references/canonical-bifs.md Example 23) with [keysrc_encryption] "
                "efuse|bbram and encryption=aes on the partitions, then pass --bif; "
                "Bootgen's -encrypt efuse|bbram works only alongside such a BIF. "
                "Versal-family: author the BIF.")
    if key_src in _KEY_SRC_PLAIN:
        return None
    if key_src in _KEY_SRC_BH:
        if not (bh_keyfile and bh_key_iv):
            return (f"--key-src {key_src} needs --bh-keyfile <obfuscated key file> and "
                    f"--bh-key-iv <IV file>.")
        return None
    if key_src in _KEY_SRC_IV:
        if not bh_key_iv:
            return (f"--key-src {key_src} needs --bh-key-iv <IV file> (Bootgen: "
                    f"'Black/Grey IV is mandatory'); no --bh-keyfile is used.")
        return None
    return (f"--key-src {key_src} is not a ZynqMP key source Bootgen accepts; use one of "
            f"{', '.join(_KEY_SRC_PLAIN + _KEY_SRC_BH + _KEY_SRC_IV)}.")


def simple_bif_bracket(arch: str, bootloader: str, pmufw: Optional[str], apps: List[str],
                       bitstream: Optional[str], app_cpu: Optional[str],
                       atf: Optional[str], u_boot: Optional[str],
                       auth: Optional[str] = None, psk: Optional[str] = None,
                       ssk: Optional[str] = None, ppk_select: int = 0,
                       encrypt: Optional[str] = None, aes_key: Optional[str] = None,
                       key_src: Optional[str] = None, dtb: Optional[str] = None,
                       bh_keyfile: Optional[str] = None,
                       bh_key_iv: Optional[str] = None) -> str:
    """ZynqMP/Zynq BIF (the_ROM_image bracket format), non-secure or secure.

    Supports baremetal (fsbl + app) and Linux (fsbl + pmufw + bitstream + ATF/bl31 +
    dtb + u-boot; the DTB partition is ZynqMP only). Non-secure when auth/encrypt are
    None. Only when asked does it write security attributes, nothing else:
      auth="rsa"     ZynqMP: [fsbl_config] bh_auth_enable and [auth_params] ppk_select;
                     both archs: [pskfile]/[sskfile] and authentication=rsa per partition
      encrypt="aes"  one top-level [keysrc_encryption] <key_src> (plus [bh_keyfile] and
                     [bh_key_iv] for the bh_* sources) and encryption=aes plus an
                     aeskeyfile per partition
    Models canonical Examples 10 (ZynqMP RSA), 12 (Zynq RSA) and 19 (ZynqMP RSA+AES).
    """
    cpu = app_cpu or "a53-0"
    if encrypt == "aes":
        err = key_src_error(arch, key_src, bh_keyfile, bh_key_iv)
        if err:
            raise ValueError(err)

    def _key_for(tag):
        """Per-partition AES key file. The bootloader uses the --aes-key file as given;
        every later partition gets <base>_<tag>.nky next to it (this driver's naming).
        Bootgen derives a missing file from the bootloader key: Key 0 and IV 0 are the
        same in every file, only the file differs."""
        if not aes_key or tag == "bootloader":
            return aes_key
        base, ext = os.path.splitext(aes_key)
        return f"{base}_{tag}{ext or '.nky'}"

    def _sec(attrs, tag):
        """Append the per-partition security attributes (order: dest, auth, encrypt).
        tag names the partition so AES gets a per-partition key file."""
        if auth == "rsa":
            attrs.append("authentication=rsa")
        if encrypt == "aes":
            attrs.append("encryption=aes")
            key = _key_for(tag)
            if key:
                attrs.append(f"aeskeyfile={key}")
        return attrs

    lines = ["the_ROM_image:", "{"]
    # Top-level secure blocks (order matches the canonical secure examples).
    if auth == "rsa" and arch == "zynqmp":
        lines.append("  [fsbl_config] bh_auth_enable")
        lines.append(f"  [auth_params] ppk_select={ppk_select}")
    if encrypt == "aes":
        lines.append(f"  [keysrc_encryption] {key_src}")
        if key_src in _KEY_SRC_BH:
            lines.append(f"  [bh_keyfile] {bh_keyfile}")
        if key_src in _KEY_SRC_BH + _KEY_SRC_IV:
            lines.append(f"  [bh_key_iv] {bh_key_iv}")
    if auth == "rsa":
        lines.append(f"  [pskfile] {psk}")
        lines.append(f"  [sskfile] {ssk}")
    bl = ["bootloader"]
    if arch == "zynqmp":
        bl.append(f"destination_cpu={cpu}")
    lines.append(f"  [{', '.join(_sec(bl, 'bootloader'))}] {bootloader}")
    if pmufw and arch == "zynqmp":
        lines.append(f"  [{', '.join(_sec(['destination_cpu=pmu'], 'pmufw'))}] {pmufw}")
    if bitstream:
        if arch == "zynqmp":
            lines.append(f"  [{', '.join(_sec(['destination_device=pl'], 'pl'))}] {bitstream}")
        elif auth or encrypt:  # zynq secure: attrs only, no ZynqMP-only destination_device
            lines.append(f"  [{', '.join(_sec([], 'pl'))}] {bitstream}")
        else:  # zynq non-secure: plain .bit line
            lines.append(f"  {bitstream}")
    if atf:  # ARM Trusted Firmware (bl31) — EL3 secure monitor (aarch64/ZynqMP only)
        lines.append(f"  [{', '.join(_sec([f'destination_cpu={cpu}', 'exception_level=el-3', 'trustzone'], 'atf'))}] {atf}")
    if dtb and arch == "zynqmp":  # DTB partition, between ATF and u-boot as in Linux BIFs
        lines.append(f"  [{', '.join(_sec([f'load={_DTB_LOAD}'], 'dtb'))}] {dtb}")
    if u_boot:  # u-boot: EL2 on ZynqMP; a plain (optionally secured) partition on Zynq
        if arch == "zynqmp":
            lines.append(f"  [{', '.join(_sec([f'destination_cpu={cpu}', 'exception_level=el-2'], 'uboot'))}] {u_boot}")
        elif auth or encrypt:  # zynq secure: attrs but no ZynqMP-only fields
            lines.append(f"  [{', '.join(_sec([], 'uboot'))}] {u_boot}")
        else:  # zynq non-secure
            lines.append(f"  {u_boot}")
    for i, app in enumerate(apps):
        if arch == "zynqmp":
            lines.append(f"  [{', '.join(_sec([f'destination_cpu={cpu}'], f'app{i}'))}] {app}")
        elif auth or encrypt:  # zynq secure: attrs but no destination_cpu
            lines.append(f"  [{', '.join(_sec([], f'app{i}'))}] {app}")
        else:  # zynq non-secure
            lines.append(f"  {app}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def simple_bif_versal(arch: str, bootloader: str, id_code: str) -> str:
    """Minimal best-effort non-secure Versal-family BIF — bootloader (PLM) only.

    id_code is the device IDCODE of the target part (the platform's BIF has it); the
    PLM rejects an image whose id_code differs from the device's, so there is no default.

    Truly bootloader-only: application partitions are NOT emitted here because the
    APU core name is arch-specific (a72-0 on Versal Gen1, a78-0 on VersalNet/2VE-2VM)
    and a full boot PDI usually needs pmc_data.cdo + subsystem CDOs. For anything
    beyond the bootloader, author the BIF per references/canonical-bifs.md (Ex.1/3/5)
    and pass it via --bif (enforced in parse_args).
    """
    lines = ["new_bif:", "{", f"    id_code = {id_code}",
             "    extended_id_code = 0x01", "    id = 0x2",
             "    image", "    {", "        name = pmc_subsys, id = 0x1c000001",
             f"        {{ type = bootloader, file = {bootloader} }}",
             "    }", "}"]
    return "\n".join(lines) + "\n"


def _strip_hash_comments(text: str) -> Tuple[str, int]:
    """Cut each '#' comment out of `text`, leaving a '#' inside a quoted string, a
    '//' comment or a '/* */' comment alone (Bootgen accepts it there). Returns
    (cleaned_text, n_lines_stripped)."""
    cleaned, stripped, in_block = [], 0, False
    for line in text.splitlines():
        out, i, quoted, cut = [], 0, False, False
        while i < len(line):
            two = line[i:i + 2]
            if in_block:
                end = line.find("*/", i)
                if end < 0:
                    out.append(line[i:])
                    break
                out.append(line[i:end + 2])
                i, in_block = end + 2, False
                continue
            ch = line[i]
            if quoted:
                quoted = ch != '"'
            elif ch == '"':
                quoted = True
            elif two == "//":
                out.append(line[i:])
                break
            elif two == "/*":
                out.append(two)
                i, in_block = i + 2, True
                continue
            elif ch == "#":
                cut = True
                break
            out.append(ch)
            i += 1
        before = "".join(out)
        if not cut:
            cleaned.append(before)
            continue
        stripped += 1
        if before.strip():
            cleaned.append(before.rstrip())    # trailing '#' comment
        # else: whole line was a '#' comment
    return "\n".join(cleaned) + "\n", stripped


def sanitize_bif(bif_path: str, out_dir: str) -> Tuple[str, int]:
    """Strip '#' comments, which Bootgen rejects (Invalid character 0x23).

    Valid BIF comments are '//' and '/* */'. A BIF with '#' comments breaks bootgen on
    EVERY arch. Write a sanitized copy and run that, leaving the caller's original
    BIF untouched. Returns (path_to_run, n_lines_stripped).
    """
    with open(bif_path) as fh:
        text = fh.read()
    if "#" not in text:
        return bif_path, 0
    cleaned, stripped = _strip_hash_comments(text)
    if not stripped:
        return bif_path, 0
    san_path = os.path.join(out_dir, "bootgen_input.bif")
    if os.path.exists(san_path) and os.path.samefile(san_path, bif_path):
        san_path = os.path.join(out_dir, "bootgen_input_sanitized.bif")  # keep the authored BIF
    with open(san_path, "w") as fh:
        fh.write(cleaned)
    return san_path, stripped


def bootgen_command(exe: str, arch: str, bif: str, output: str,
                    extra_args: Optional[str] = None) -> List[str]:
    """The Bootgen command line the driver runs (and prints in the [next] hint)."""
    cmd = [exe, "-arch", arch, "-image", bif, "-o", output, "-w", "on", "-log", "error"]
    if extra_args:
        cmd += shlex.split(extra_args)
    return cmd


def zynq_only_flags(arch: str, extra_args: Optional[str]) -> List[str]:
    """Return the -nonbooting/-process_bitstream tokens in extra_args when arch is not
    zynq/zynqmp (Bootgen supports them there only; elsewhere they have no effect)."""
    if arch in _BRACKET or not extra_args:
        return []
    return [t for t in shlex.split(extra_args) if t in _ZYNQ_ONLY_FLAGS]


def split_outputs(output: str, keep: Optional[Callable[[str], bool]] = None) -> List[str]:
    """Files `-dual_qspi_mode` writes instead of <output>: <base>_1<ext> and <base>_2<ext>
    (Bootgen writes the extension in lower case). Always for `parallel`; for `stacked`
    only when the image is larger than the flash. Returns those that exist (and, when
    `keep` is given, pass it)."""
    base, ext = os.path.splitext(output)
    found = []
    for n in (1, 2):
        for e in dict.fromkeys((ext, ext.lower())):
            cand = f"{base}_{n}{e}"
            if os.path.isfile(cand) and (keep is None or keep(cand)):
                found.append(cand)
                break
    return found


def _stamp(path: str) -> Optional[Tuple[int, int]]:
    """(mtime_ns, size) of `path`, or None when it does not exist."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _input_files(args: argparse.Namespace) -> List[str]:
    """Files the simple-mode BIF would reference. Bootgen can hang on a zero-byte one."""
    files = [args.bootloader, args.pmufw, args.bitstream, args.atf, args.u_boot,
             args.psk, args.ssk, args.bh_keyfile, args.bh_key_iv] + list(args.app)
    if args.arch == "zynqmp":
        files.append(args.dtb)
    return [f for f in files if f]


def parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Create a boot image (BOOT.BIN/PDI) via Bootgen")
    p.add_argument("--arch", required=True,
                   choices=["versal", "versalnet", "versal_2ve_2vm", "spartanup",
                            "zynqmp", "zynq"])
    p.add_argument("--bif", default=None, help="Existing BIF to use (skips simple mode)")
    p.add_argument("--bif-only", action="store_true", dest="bif_only",
                   help="CREATE step only: author/resolve the BIF and STOP, without running "
                        "Bootgen. Emits BIF_RESULT json. Re-run without --bif-only (or pass "
                        "--bif <that file>) to BUILD the image.")
    p.add_argument("--output", default=None, help="Output image (default BOOT.BIN / design.pdi)")
    p.add_argument("--output-dir", default=None, help="Directory for the BIF/output (default: cwd)")
    p.add_argument("--bootgen-args", dest="bootgen_args", default=None,
                   help="Extra tokens appended verbatim to the bootgen command "
                        "(any arch), e.g. -p <part> (needed when Bootgen generates a "
                        ".nky), -dual_qspi_mode parallel|stacked <MB>. Zynq-7000 AES "
                        "needs a BIF whose partitions have encryption=aes (--bif); "
                        "-encrypt efuse|bbram here only works alongside such a BIF. "
                        "-nonbooting and -process_bitstream are zynq/zynqmp only.")
    # Simple-mode components (used when --bif is not given).
    p.add_argument("--bootloader", default=None, help="FSBL (ZynqMP/Zynq) or PLM (Versal) ELF")
    p.add_argument("--pmufw", default=None, help="PMU firmware ELF (ZynqMP)")
    p.add_argument("--app", action="append", default=[], help="Application ELF (repeatable)")
    p.add_argument("--bitstream", default=None, help="Bitstream for PL (ZynqMP/Zynq)")
    p.add_argument("--app-cpu", default=None, help="destination_cpu for apps (ZynqMP, default a53-0)")
    # Linux boot components (ZynqMP/Zynq).
    p.add_argument("--atf", "--bl31", dest="atf", default=None,
                   help="ARM Trusted Firmware bl31.elf (Linux boot, EL3)")
    p.add_argument("--u-boot", dest="u_boot", default=None,
                   help="u-boot.elf (Linux boot, EL2)")
    p.add_argument("--dtb", default=None,
                   help="Device tree blob (ZynqMP Linux simple mode): written as "
                        "[load=0x00100000] <dtb> between bl31 and u-boot. Ignored for "
                        "other archs; add the partition to your BIF instead.")
    p.add_argument("--id-code", default=None, dest="id_code",
                   help="Device IDCODE for the Versal-family simple-mode BIF, e.g. "
                        "0x14cd3093; copy the id_code line from the platform's BIF. "
                        "Required there.")
    # Secure-boot convenience (simple mode, ZynqMP/Zynq only; models canonical Ex.10/12/19).
    # For Versal-family or advanced secure layouts, author the BIF and pass --bif.
    sec = p.add_argument_group("secure boot (simple mode, ZynqMP/Zynq)")
    sec.add_argument("--authenticate", default=None, dest="auth", choices=["rsa"],
                     help="RSA-authenticate every partition (needs --psk and --ssk)")
    sec.add_argument("--psk", default=None, help="Primary secret key (PEM) for RSA auth")
    sec.add_argument("--ssk", default=None, help="Secondary secret key (PEM) for RSA auth")
    sec.add_argument("--ppk-select", type=int, default=0, dest="ppk_select",
                     help="ppk_select for [auth_params] (ZynqMP RSA; default 0)")
    sec.add_argument("--encrypt", default=None, choices=["aes"],
                     help="AES-encrypt every partition (ZynqMP; needs --aes-key and --key-src)")
    sec.add_argument("--aes-key", default=None, dest="aes_key",
                     help="AES key file (.nky) for the bootloader partition. Later "
                          "partitions use <base>_<partition>.nky next to it, which Bootgen "
                          "derives from this key. A missing file is generated by Bootgen "
                          "and needs -p <part> in --bootgen-args.")
    sec.add_argument("--key-src", default=None, dest="key_src",
                     help="ZynqMP [keysrc_encryption], written once at the top level: "
                          + ", ".join(_KEY_SRC_PLAIN + _KEY_SRC_BH + _KEY_SRC_IV))
    sec.add_argument("--bh-keyfile", default=None, dest="bh_keyfile",
                     help="Obfuscated key file; required for --key-src bh_gry_key|bh_blk_key")
    sec.add_argument("--bh-key-iv", default=None, dest="bh_key_iv",
                     help="IV file; required for --key-src bh_gry_key|bh_blk_key|"
                          "efuse_gry_key|efuse_blk_key")
    args = p.parse_args(argv)
    if args.bif:
        ignored = [flag for flag, val in (
            ("--authenticate", args.auth), ("--psk", args.psk), ("--ssk", args.ssk),
            ("--ppk-select", args.ppk_select or None), ("--encrypt", args.encrypt),
            ("--aes-key", args.aes_key), ("--key-src", args.key_src),
            ("--bh-keyfile", args.bh_keyfile), ("--bh-key-iv", args.bh_key_iv)) if val]
        if ignored:
            print(f"[warn] with --bif the driver does not edit the BIF; ignoring "
                  f"{' '.join(ignored)}. Put the security attributes in the BIF itself.")
    else:
        if (args.auth or args.encrypt) and args.arch not in _BRACKET:
            p.error("--authenticate/--encrypt convenience flags are ZynqMP/Zynq only; for "
                    "Versal-family or advanced secure layouts author the BIF and pass --bif "
                    "(see references/canonical-bifs.md).")
        if args.encrypt == "aes" and args.arch == "zynq":
            p.error("simple-mode AES is not supported for Zynq-7000: it needs one top-level key "
                    "source ([keysrc_encryption] efuse|bbram) in a BIF whose partitions have "
                    "encryption=aes. Author the BIF per references/canonical-bifs.md "
                    "(Example 23) and pass --bif; -encrypt efuse|bbram in --bootgen-args "
                    "works only alongside such a BIF.")
        if args.auth == "rsa" and not (args.psk and args.ssk):
            p.error("--authenticate rsa needs --psk <psk.pem> and --ssk <ssk.pem>.")
        if args.encrypt == "aes" and not args.aes_key:
            p.error("--encrypt aes needs --aes-key <key.nky>.")
        if args.encrypt == "aes" and not args.key_src:
            p.error("--encrypt aes needs --key-src <"
                    + "|".join(_KEY_SRC_PLAIN + _KEY_SRC_BH + _KEY_SRC_IV)
                    + ">; the driver does not pick a key source for you.")
        if args.key_src and args.encrypt != "aes":
            p.error("--key-src only applies together with --encrypt aes.")
        if args.key_src:
            err = key_src_error(args.arch, args.key_src, args.bh_keyfile, args.bh_key_iv)
            if err:
                p.error(err)
        if args.arch in _VERSAL_FAMILY and args.app:
            p.error("simple-mode Versal-family BIF is bootloader-only; application partitions "
                    "need an authored BIF (APU core differs by arch: a72-0 Versal, a78-0 "
                    "VersalNet/2VE-2VM). Author per references/canonical-bifs.md and pass --bif.")
        if args.arch in _VERSAL_FAMILY and not args.id_code:
            p.error("simple-mode Versal-family BIF needs --id-code <device IDCODE>: the id_code "
                    "line of the platform's BIF (<plat>/export/<plat>/hw/sdt/extracted/"
                    "<wrapper>_N/pdi_files/<board>.bif) or of the Vivado "
                    "<proj>.runs/impl_1/<top>_wrapper.bif. A family default would fail the "
                    "PLM's IDCODE check on other devices. Or author the BIF and pass --bif.")
        empty = [f for f in _input_files(args) if os.path.isfile(f) and os.path.getsize(f) == 0]
        if empty:
            p.error(f"input file is empty (0 bytes): {', '.join(empty)}")
    if args.atf and args.arch != "zynqmp":
        p.error("--atf/--bl31 (ARM Trusted Firmware, aarch64 EL3) applies to ZynqMP only; "
                "Zynq-7000 (Cortex-A9) has no bl31. Omit it, or author the BIF (--bif).")
    if args.id_code and args.arch in _BRACKET:
        p.error("--id-code applies to the Versal-family simple-mode BIF only.")
    if args.id_code and not re.fullmatch(r"0[xX][0-9a-fA-F]{1,8}", args.id_code):
        p.error("--id-code must be a hex value such as 0x14cd3093.")
    bad = zynq_only_flags(args.arch, args.bootgen_args)
    if bad:
        p.error(f"{' '.join(bad)} is supported for zynq/zynqmp only, not {args.arch}.")
    if args.dtb and (args.arch != "zynqmp" or args.bif):
        print("[warn] --dtb is written to the BIF only in ZynqMP simple mode; ignoring it. "
              f"Add a '[load={_DTB_LOAD}] <dtb>' partition to the BIF for other layouts.")
    if args.encrypt == "aes" and not args.bif and not os.path.isfile(args.aes_key):
        print(f"[warn] --aes-key '{args.aes_key}' does not exist: Bootgen will generate it "
              "(needs -p <part> via --bootgen-args); the image then decrypts only with that "
              "generated key.")
    return args


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    out_dir = os.path.abspath(args.output_dir or os.getcwd())
    os.makedirs(out_dir, exist_ok=True)
    output = args.output or default_output(args.arch)
    if not os.path.isabs(output):
        output = os.path.join(out_dir, output)

    # Resolve the BIF.
    if args.bif:
        bif_path = os.path.abspath(args.bif)
        if not os.path.isfile(bif_path):
            print(f"[error] --bif '{bif_path}' not found")
            return 2
        print(f"[info] using provided BIF: {bif_path}")
    else:
        if not args.bootloader:
            print("[error] simple mode needs --bootloader (or pass --bif). For secure/complex "
                  "BIFs, author one per references/canonical-bifs.md and pass --bif.")
            return 2
        if args.arch in _BRACKET:
            bif_text = simple_bif_bracket(args.arch, args.bootloader, args.pmufw,
                                          args.app, args.bitstream, args.app_cpu,
                                          args.atf, args.u_boot,
                                          auth=args.auth, psk=args.psk, ssk=args.ssk,
                                          ppk_select=args.ppk_select, encrypt=args.encrypt,
                                          aes_key=args.aes_key, key_src=args.key_src,
                                          dtb=args.dtb, bh_keyfile=args.bh_keyfile,
                                          bh_key_iv=args.bh_key_iv)
        else:
            bif_text = simple_bif_versal(args.arch, args.bootloader, args.id_code)
            print("[warn] simple-mode Versal BIF is bootloader-only/best-effort; for a full "
                  "boot PDI author one per references/canonical-bifs.md and pass --bif.")
        bif_path = os.path.join(out_dir, "boot.bif")
        with open(bif_path, "w") as fh:
            fh.write(bif_text)
        print(f"[info] generated BIF: {bif_path}\n{bif_text}")

    # Bootgen rejects '#' comments on every arch; sanitize into a temp copy.
    run_bif, n_stripped = sanitize_bif(bif_path, out_dir)
    if n_stripped:
        print(f"[warn] stripped {n_stripped} '#' comment line(s) from the BIF "
              f"(bootgen rejects '#'; use '//'); running sanitized copy {run_bif}")

    if args.bif_only:
        # CREATE step: BIF authored/resolved; do NOT run Bootgen (that is the BUILD step).
        result = {
            "arch": args.arch,
            "bif": run_bif,          # the BIF Bootgen will run (sanitized if '#' was stripped)
            "output": output,        # where the image will be written at build time
            "built": False,
            "succeeded": True,       # the create step succeeded (BIF is ready)
        }
        if n_stripped:
            result["bif_original"] = bif_path
        print("BIF_RESULT " + json.dumps(result))
        print(f"[ok] BIF authored (image not built): {run_bif}")
        hint_cmd = bootgen_command("bootgen", args.arch, run_bif, output, args.bootgen_args)
        hint = (subprocess.list2cmdline(hint_cmd) if os.name == "nt"   # cmd/PowerShell quoting
                else " ".join(shlex.quote(t) for t in hint_cmd))
        print(f"[next] build the image with: {hint}  (or re-run this driver without --bif-only)")
        return 0

    bootgen = shutil.which("bootgen")
    if not bootgen:
        print("[error] 'bootgen' not on PATH; add <install>/bin to PATH "
              "(Linux: source <install>/settings64.sh; Windows cmd: <install>\\settings64.bat)")
        return 2

    cmd = bootgen_command(bootgen, args.arch, run_bif, output, args.bootgen_args)
    print("[info] " + " ".join(cmd))
    base, ext = os.path.splitext(output)
    before = {f: _stamp(f) for f in [output] + [f"{base}_{n}{e}" for n in (1, 2)
                                                for e in dict.fromkeys((ext, ext.lower()))]}
    # stdout/stderr=PIPE + universal_newlines keep this runnable on Python 3.6
    # (capture_output=/text= are 3.7+). Prefer running via Vitis's own Python.
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    print(proc.stdout[-3000:])
    if proc.stderr:
        print(proc.stderr[-1500:])

    # Only files this run wrote count: a stale image from an earlier build must not pass.
    def fresh(path: str) -> bool:
        return _stamp(path) not in (None, before.get(path))

    exists = fresh(output)
    size = os.path.getsize(output) if exists else 0
    split = []
    if "-dual_qspi_mode" in shlex.split(args.bootgen_args or ""):
        split = split_outputs(output, fresh)    # dual QSPI writes <base>_1/_2 instead
    if len(split) == 2:
        produced, exists, size = split, False, 0
    else:
        split = []
        produced = [output] if exists else []
    succeeded = (proc.returncode == 0 and bool(produced)
                 and all(os.path.getsize(f) > 1024 for f in produced))

    result = {
        "arch": args.arch,
        "bif": run_bif,
        "output": output,
        "size": size,
        "bootgen_rc": proc.returncode,
        "succeeded": succeeded,
    }
    if n_stripped:
        result["bif_original"] = bif_path
    if split:
        result["split_outputs"] = split
    print("BOOT_RESULT " + json.dumps(result))
    if succeeded and split:
        print(f"[ok] boot images: {', '.join(split)}")
    elif succeeded:
        print(f"[ok] boot image: {output} ({size} bytes)")
    else:
        print(f"[error] boot image not produced (rc={proc.returncode}, exists={exists}, "
              f"size={size}). See bootgen output above.")
    return 0 if succeeded else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
