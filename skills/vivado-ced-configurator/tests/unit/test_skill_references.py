# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""The skill's own files must not send Phase 2 to the IP configurator's contract.

references/phase2.md once pointed at engine/CONTRACT.md, which is the
vivado-ip-configurator SKILL.md body (batched describe, apply, session_preserved).
The CED flow uses none of those ops, so an agent that followed the pointer sent
requests the server rejects. The engine also shipped a stale, unreferenced
guard_mcp.py.bak.* copy that differs from guard_mcp.py.
"""
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]


class PhaseTwoReferenceTests(unittest.TestCase):
    def setUp(self):
        self.text = (SKILL / 'references' / 'phase2.md').read_text(encoding='utf-8')

    def test_phase2_does_not_point_at_the_ip_contract(self):
        self.assertNotIn('CONTRACT', self.text)

    def test_phase2_keeps_the_candidate_field_names(self):
        for field in ('write_mode', 'enablement_controls', 'unchanged_selections', 'value_mismatches'):
            with self.subTest(field=field):
                self.assertIn('`' + field + '`', self.text)


class EngineFolderTests(unittest.TestCase):
    def test_engine_ships_no_backup_copies(self):
        backups = sorted(str(p.relative_to(SKILL)) for p in (SKILL / 'engine').rglob('*.bak*'))
        self.assertEqual(backups, [])


if __name__ == '__main__':
    unittest.main()
