# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import lite_scope  # noqa: E402

BASE = [
    "CELL\t/ps\txilinx.com:ip:versal_cips:3.4",
    "CFG\t/ps\tCONFIG.PS_PMC_CONFIG\t{PS_USE_M_AXI_FPD 1}",
    "CELL\t/noc\txilinx.com:ip:axi_noc:1.1",
    "CFG\t/noc\tCONFIG.NUM_MI\t1",
    "CELL\t/gpio\txilinx.com:ip:axi_gpio:2.0",
    "CFG\t/gpio\tCONFIG.C_ALL_INPUTS\t1",
    "NET\t/ps_pl0_ref_clk\t/ps/pl0_ref_clk,/gpio/s_axi_aclk",
    "INTF\t/ps_M_AXI_FPD\t/ps/M_AXI_FPD,/gpio/S_AXI",
    "ADDR\t/ps/Data1\t/ps/Data1/SEG_gpio_Reg\t/gpio/S_AXI/Reg\t0xA4000000\t0x10000\t0",
]


def write(path, rows):
    path.write_text("".join(row + "\n" for row in rows))


class LiteScopeTests(unittest.TestCase):
    def run_scope(self, current, touch=(), base=BASE):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            write(tmp / "b.tsv", base)
            write(tmp / "c.tsv", current)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = lite_scope.main(["--baseline", str(tmp / "b.tsv"), "--current", str(tmp / "c.tsv"),
                                        "--out", str(tmp / "changes.json"), "--touch", *touch])
            return code, out.getvalue(), json.loads((tmp / "changes.json").read_text())

    def test_unchanged_design_is_in_scope(self):
        code, text, record = self.run_scope(BASE)
        self.assertEqual(code, 0)
        self.assertIn("LITE_SCOPE:OK added_cells=0", text)
        self.assertEqual(record["outside_scope"], [])

    def test_additions_are_the_change(self):
        current = BASE[:6] + [
            "CELL\t/block_a/gpio\txilinx.com:ip:axi_gpio:2.0",
            "CFG\t/block_a/gpio\tCONFIG.C_ALL_INPUTS\t1",
            "NET\t/ps_pl0_ref_clk\t/ps/pl0_ref_clk,/gpio/s_axi_aclk,/block_a/gpio/s_axi_aclk",
            BASE[7], BASE[8],
            "INTF\t/block_a_S_AXI\t/block_a/gpio/S_AXI,/noc/M00_AXI",
            "ADDR\t/ps/Data1\t/ps/Data1/SEG_a_Reg\t/block_a/gpio/S_AXI/Reg\t0x20100000000\t0x10000\t0",
        ]
        code, text, record = self.run_scope(current)
        self.assertEqual(code, 0, text)
        self.assertEqual([cell["path"] for cell in record["added_cells"]], ["/block_a/gpio"])
        self.assertEqual(record["extended_nets"][0]["added_ends"], ["/block_a/gpio/s_axi_aclk"])
        self.assertEqual(record["added_nets"][0]["net"], "/block_a_S_AXI")
        self.assertEqual(record["added_addresses"][0]["offset"], "0x20100000000")

    def test_config_change_on_an_untouched_cell_is_refused(self):
        current = [row.replace("CONFIG.NUM_MI\t1", "CONFIG.NUM_MI\t2") for row in BASE]
        code, text, _ = self.run_scope(current)
        self.assertEqual(code, 1)
        self.assertIn("LITE_SCOPE_FAIL:1 change(s) outside the declared scope: existing cell /noc changed"
                      " CONFIG.NUM_MI 1 -> 2", text)

    def test_touched_cell_may_change_and_is_recorded(self):
        current = [row.replace("CONFIG.NUM_MI\t1", "CONFIG.NUM_MI\t2") for row in BASE]
        code, text, record = self.run_scope(current, touch=["noc"])
        self.assertEqual(code, 0, text)
        self.assertEqual(record["touched_cells"], {"/noc": {"CONFIG.NUM_MI": ["1", "2"]}})

    def test_removed_or_replaced_cell_is_refused(self):
        current = [row for row in BASE if "/gpio" not in row or row.startswith("NET")]
        current = [row.replace("axi_noc:1.1", "axi_noc:1.2") for row in current]
        code, text, _ = self.run_scope(current)
        self.assertEqual(code, 1)
        self.assertIn("existing cell /gpio was removed", text)
        self.assertIn("existing cell /noc changed IP", text)

    def test_lost_net_end_is_refused_unless_its_cell_is_touched(self):
        current = [row.replace(",/gpio/s_axi_aclk", "") for row in BASE]
        code, text, _ = self.run_scope(current)
        self.assertEqual(code, 1)
        self.assertIn("existing net /ps_pl0_ref_clk lost /gpio/s_axi_aclk", text)
        self.assertEqual(self.run_scope(current, touch=["/gpio"])[0], 0)

    def test_hierarchy_in_touch_covers_its_cells(self):
        base = BASE + ["CELL\t/blk/bram\txilinx.com:ip:axi_bram_ctrl:4.1", "CFG\t/blk/bram\tCONFIG.SINGLE_PORT_BRAM\t0"]
        current = BASE + ["CELL\t/blk/bram\txilinx.com:ip:axi_bram_ctrl:4.1", "CFG\t/blk/bram\tCONFIG.SINGLE_PORT_BRAM\t1"]
        self.assertEqual(self.run_scope(current, base=base)[0], 1)
        self.assertEqual(self.run_scope(current, touch=["/blk"], base=base)[0], 0)

    def test_moved_or_removed_address_is_refused(self):
        moved = [row.replace("0xA4000000", "0xA4010000") for row in BASE]
        code, text, _ = self.run_scope(moved)
        self.assertEqual(code, 1)
        self.assertIn("existing address mapping /ps/Data1/SEG_gpio_Reg in /ps/Data1 moved 0xa4000000/0x10000 ->"
                      " 0xa4010000/0x10000", text)
        code, text, _ = self.run_scope(BASE[:-1])
        self.assertIn("SEG_gpio_Reg in /ps/Data1 was removed", text)

    def test_reopened_project_padding_is_not_a_move(self):
        # Vivado 2026.1 read 0x00800000000 in the session that assigned it, 0x0000000800000000 after reopening.
        padded = [row.replace("0xA4000000\t0x10000", "0x00000000A4000000\t0x0000000000010000") for row in BASE]
        code, text, _ = self.run_scope(padded)
        self.assertEqual(code, 0, text)

    def test_empty_baseline_is_a_new_design(self):
        code, text, record = self.run_scope(BASE, base=[])
        self.assertEqual(code, 0, text)
        self.assertEqual(len(record["added_cells"]), 3)
        self.assertEqual(len(record["added_addresses"]), 1)

    def test_missing_file_is_reported(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(lite_scope.main(["--baseline", "/nonexistent/b.tsv", "--current", "/nonexistent/c.tsv"]), 1)
        self.assertIn("LITE_SCOPE_FAIL:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
