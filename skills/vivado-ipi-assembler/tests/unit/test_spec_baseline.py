# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""A DesignSpec cannot lose a requirement between the first plan draft and the plan check."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import compile_assembly_plan as compiler
import spec_baseline

SPEC = {
    "name": "design", "target_device": "part-1", "board_part": "vendor:board:part0:1.0",
    "blocks": [
        {"name": "cpu", "interfaces": [{"name": "m_axi", "scope": "internal"}], "parameters": {"cores": 4}},
        {"name": "uart", "interfaces": [{"name": "s_axi", "scope": "internal"}, {"name": "tx", "scope": "top_level"}],
         "parameters": {"baud": 115200}, "constraints": {"clock_mhz": 100.0}},
    ],
    "clock_domains": [{"name": "control", "frequency_mhz": 100.0}],
    "global_constraints": {"reference_groups": {"application": ["apu_0", "apu_1"]}},
    "functional_contracts": {
        "control_reachability": [{"master": "application", "target": "uart", "required": True, "reason": "console"}],
        "memory_reachability": [{"master": "host.master", "memory": "ddr.low", "required": True},
                                {"master": "application", "memory": "ddr.low", "required": False}],
        "fixed_address_windows": [{"name": "win_uart", "target": "uart", "masters": ["application"],
                                   "offset": "0x1000", "range": "0x1000"}],
    },
}


class RequirementIdentity(unittest.TestCase):
    def lost(self, edit):
        changed = copy.deepcopy(SPEC)
        edit(changed)
        return spec_baseline.lost(changed, {"requirements": spec_baseline.requirements(SPEC)})

    def test_wording_order_and_additions_lose_nothing(self):
        def edit(spec):
            contracts = spec["functional_contracts"]
            contracts["control_reachability"][0]["reason"] = "serial console for bring-up"
            contracts["memory_reachability"].reverse()
            contracts["interrupts"] = [{"source": "uart", "destination": "cpu.irq0"}]
            spec["blocks"][1]["interfaces"].append({"name": "rx", "scope": "top_level"})
            spec["blocks"].append({"name": "timer"})
            spec["blocks"][0]["description"] = "the processor"
        self.assertEqual(self.lost(edit), [])

    def test_a_deleted_contract_is_named(self):
        def edit(spec):
            spec["functional_contracts"]["memory_reachability"] = [
                item for item in spec["functional_contracts"]["memory_reachability"] if item["master"] != "host.master"]
        self.assertEqual(self.lost(edit), ["memory_reachability: master=host.master memory=ddr.low"])

    def test_a_contract_made_optional_or_given_another_value_is_lost(self):
        def optional(spec):
            spec["functional_contracts"]["control_reachability"][0]["required"] = False
        self.assertEqual(len(self.lost(optional)), 1)

        def moved(spec):
            spec["functional_contracts"]["fixed_address_windows"][0]["offset"] = "0x2000"
        self.assertIn("fixed_address_windows", self.lost(moved)[0])

    def test_a_contract_that_was_never_required_can_go(self):
        def edit(spec):
            spec["functional_contracts"]["memory_reachability"].pop()
        self.assertEqual(self.lost(edit), [])

    def test_renaming_a_reference_group_or_writing_out_its_members_loses_nothing(self):
        def rename(spec):
            spec["global_constraints"]["reference_groups"] = {"linux": ["apu_1", "apu_0"]}
            spec["functional_contracts"]["control_reachability"][0]["master"] = "linux"
            spec["functional_contracts"]["fixed_address_windows"][0]["masters"] = ["apu_0", "apu_1"]
        self.assertEqual(self.lost(rename), [])

        def shrink(spec):
            spec["global_constraints"]["reference_groups"]["application"] = ["apu_0"]
        self.assertEqual(len(self.lost(shrink)), 2)

    def test_a_removed_block_interface_or_changed_parameter_is_named(self):
        def edit(spec):
            spec["blocks"][1]["interfaces"].pop()
            spec["blocks"][1]["parameters"]["baud"] = 9600
            spec["blocks"][1]["constraints"] = {}
            spec["blocks"].pop(0)
        self.assertEqual(self.lost(edit), ["block cpu", "constraint uart.clock_mhz = 100.0", "interface cpu.m_axi",
                                           "interface uart.tx", "parameter cpu.cores = 4", "parameter uart.baud = 115200"])


class BaselineFile(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.spec = Path(self.folder.name) / "design_spec.json"
        self.spec.write_text(json.dumps(SPEC))

    def test_the_first_check_records_and_later_checks_compare(self):
        self.assertEqual(spec_baseline.check(self.spec), [])
        baseline = spec_baseline.baseline_path(self.spec)
        self.assertTrue(baseline.is_file())
        recorded = baseline.read_text()
        self.assertFalse(spec_baseline.record(self.spec))
        self.assertEqual(baseline.read_text(), recorded)
        changed = copy.deepcopy(SPEC)
        changed["functional_contracts"]["control_reachability"] = []
        self.spec.write_text(json.dumps(changed))
        self.assertEqual(spec_baseline.check(self.spec), ["control_reachability: master=application target=uart"])
        self.assertEqual(baseline.read_text(), recorded)

    def test_command_line_reports_one_status_line(self):
        self.assertEqual(spec_baseline.main(["record", "--spec", str(self.spec)]), 0)
        self.assertEqual(spec_baseline.main(["check", "--spec", str(self.spec)]), 0)
        changed = copy.deepcopy(SPEC)
        changed["blocks"].pop()
        self.spec.write_text(json.dumps(changed))
        self.assertEqual(spec_baseline.main(["check", "--spec", str(self.spec)]), 1)

    def test_the_plan_checker_refuses_a_spec_that_lost_a_requirement(self):
        plan = Path(self.folder.name) / "assembly_plan.json"
        plan.write_text(json.dumps({"schema_version": 1, "stages": [
            {"name": "board", "operations": [{"id": "bd", "op": "create_bd_design", "name": "design_1"}]}]}))
        out = Path(self.folder.name) / "plan.tcl"
        spec_baseline.record(self.spec)
        changed = copy.deepcopy(SPEC)
        changed["functional_contracts"]["memory_reachability"] = []
        self.spec.write_text(json.dumps(changed))
        import contextlib
        import io
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            code = compiler.main([str(plan), "--out", str(out), "--spec", str(self.spec)])
        self.assertEqual(code, 1)
        self.assertIn("ASSEMBLY_PLAN_FAIL:SPEC_BASELINE_FAIL:1 requirement(s)", stderr.getvalue())
        self.assertIn("master=host.master memory=ddr.low", stderr.getvalue())
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
