# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Tests for scripts/reglookup.py: part-to-register-file mapping, find, decode.

Uses a fake Vivado install (a temp folder with data/versal/<ps>/hiw/registers.cfg
in the install's JSON shape), so no Vivado is needed.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import reglookup  # noqa: E402

GEM = {"LPD_IOU_SLCR.GEM_CLK_CTRL": {
    "name": "LPD_IOU_SLCR.GEM_CLK_CTRL", "address": "0xf1a20320", "width": "32",
    "bitfields": {
        "TSU_CLK_SEL": {"start_bit": "20", "end_bit": "21", "value": "00"},
        "GEM0_REF_SRC_SEL": {"start_bit": "1", "end_bit": "1", "value": "0"},
        "GEM0_RX_SRC_SEL": {"start_bit": "0", "end_bit": "0", "value": "0"}}}}
WIDE = {"PSC_CMN.CFG": {"name": "PSC_CMN.CFG", "address": "0xf8814a00", "width": "64",
                        "bitfields": {"DIS": {"start_bit": "6", "end_bit": "6", "value": "0"}}}}


class RegLookup(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        hiw = os.path.join(self.root, "data", "versal", "ps11", "hiw")
        os.makedirs(hiw)
        with open(os.path.join(hiw, "registers.cfg"), "w") as handle:
            json.dump({"reginfo": [GEM, WIDE]}, handle)
        self.vivado = os.path.join(self.root, "bin", "vivado")

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = reglookup.main(["--vivado", self.vivado] + list(argv))
        return code, out.getvalue()

    def test_the_part_picks_the_ps_register_file(self):
        self.assertEqual(reglookup.ps_folder("xc2ve3558-sfva1440-2MP-e-S"), "ps11")
        self.assertEqual(reglookup.ps_folder("xc2vm3858"), "ps11")
        self.assertEqual(reglookup.ps_folder("xcvc1902-vsva2197-2MP-e-S"), "pmcps")
        self.assertIsNone(reglookup.ps_folder("xc2vp3102"))      # no register file in the install
        self.assertIsNone(reglookup.ps_folder("xczu9eg"))

    def test_find_gives_the_absolute_address_and_the_mrd_command(self):
        code, out = self.run_main("--part", "xc2ve3558", "find", "gem_clk_ctrl")
        self.assertEqual(code, 0)
        self.assertIn("LPD_IOU_SLCR.GEM_CLK_CTRL  0x00F1A20320  32-bit", out)
        self.assertIn("xsdb read: mrd -force 0xF1A20320 1", out)
        self.assertIn("[21:20] TSU_CLK_SEL", out)

    def test_a_64_bit_register_reads_two_words_low_first(self):
        code, out = self.run_main("--part", "xc2ve3558", "find", "PSC_CMN.*")
        self.assertIn("mrd -force 0xF8814A00 2", out)
        self.assertIn("low word (0xF8814A00) first, then the high word (0xF8814A04)", out)

    def test_decode_marks_fields_that_differ_from_reset(self):
        code, out = self.run_main("--part", "xc2ve3558", "decode", "GEM_CLK_CTRL", "0x00300000")
        self.assertEqual(code, 0)
        self.assertIn("TSU_CLK_SEL                  = 3 (0x3)   <- differs from reset", out)
        self.assertIn("GEM0_REF_SRC_SEL             = 0 (0x0)\n", out)

    def test_a_missing_register_or_part_points_to_the_register_reference(self):
        code, out = self.run_main("--part", "xc2ve3558", "find", "NO_SUCH_REG")
        self.assertEqual(code, 2)
        self.assertIn("vivado_doc_search", out)
        code, out = self.run_main("--part", "xc2vp3102", "find", "GEM_CLK_CTRL")
        self.assertEqual(code, 2)
        self.assertIn("No register file in the Vivado install for part xc2vp3102", out)


if __name__ == "__main__":
    unittest.main()
