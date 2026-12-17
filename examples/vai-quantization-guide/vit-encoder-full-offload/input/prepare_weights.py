#!/usr/bin/env python
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Decompress the model weights before use.

The weights ship zstd-compressed (`*.onnx.data.zst`) to keep the repo small.
The ONNX graph references the *uncompressed* external-data file
(`*.onnx.data`), so run this once before quantizing/compiling the model.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ZST = HERE / "vit_encoder_1mha_1ffn.onnx.data.zst"


def decompress(zst: Path, out: Path) -> None:
    try:
        import zstandard  # noqa: F401
        import zstandard as zstd

        dctx = zstd.ZstdDecompressor()
        with zst.open("rb") as fin, out.open("wb") as fout:
            dctx.copy_stream(fin, fout)
        return
    except ImportError:
        pass
    if shutil.which("zstd") is None:
        sys.exit(
            "Need either the `zstandard` Python package or the `zstd` CLI to decompress."
        )
    subprocess.run(["zstd", "-d", "-f", "-o", str(out), str(zst)], check=True)


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--zst", type=Path, default=DEFAULT_ZST, help="compressed weights (.zst)"
    )
    ap.add_argument(
        "--force", action="store_true", help="overwrite existing uncompressed weights"
    )
    args = ap.parse_args(argv)

    out = args.zst.with_suffix("")  # drop trailing .zst
    if out.exists() and not args.force:
        print(f"already present: {out} (use --force to overwrite)")
        return
    decompress(args.zst, out)
    print(f"decompressed: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main(sys.argv[1:])
