# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/change_report.py"


class ChangeReportTests(unittest.TestCase):
    def run_report(self, before, after, other_bd=False):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / name for name in ("before.bd", "after.bd")]
            for i, (path, data) in enumerate(zip(paths, (before, after))):
                info = {"device": "v", "name": "other" if i and other_bd else "test"}
                path.write_text(json.dumps({"design": {"design_info": info, **data}}))
            return subprocess.run([sys.executable, SCRIPT, *paths, "--operation", "rule on gpio",
                                   "--reason", "clock the requested peripheral"], capture_output=True, text=True)

    def test_reports_implicit_cells_parameters_nets_and_removed_window(self):
        old = {"components": {"gpio": {"parameters": {"WIDTH": {"value": "4"}}}}, "addressing": {"old": "seg"}}
        new = {"components": {"gpio": {"parameters": {"WIDTH": {"value": "8"}}},
                              "rst": {"vlnv": "vendor:ip:proc_sys_reset:5"}},
               "nets": {"resetn": {"pins": ["rst/out", "gpio/resetn"]}}}
        r = self.run_report(old, new)
        self.assertEqual(r.returncode, 0, r.stderr)
        for text in ("Added cell components/rst: vendor:ip:proc_sys_reset:5", 'WIDTH/value: "4" -> "8"',
                     "Added nets/resetn", "Removed addressing/old", "Reason: clock the requested peripheral"):
            self.assertIn(text, r.stdout)

    def test_empty_design_and_wrong_design(self):
        cells = {"components": {"sync": {"vlnv": "vendor:ip:reset:1"}}}
        self.assertIn("Added cell components/sync", self.run_report({}, cells).stdout)
        self.assertIn("No saved design changes", self.run_report(cells, cells).stdout)
        r = self.run_report({}, cells, other_bd=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(r.stdout)
