# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""The SKILL.md description must name transceiver and IBERT test designs, so an agent routes them here.

This checks the description text only. Real routing (which skill an agent loads first) needs a live agent run.
"""
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]


def _description() -> str:
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    frontmatter = text.split('---', 2)[1]
    match = re.search(r'^description:[ \t]*(.+)$', frontmatter, re.MULTILINE)
    if match is None:
        raise AssertionError('SKILL.md frontmatter has no single-line description')
    return match.group(1)


class DescriptionRoutingTests(unittest.TestCase):
    def test_description_names_transceiver_and_ibert_test_designs(self):
        description = _description()
        self.assertRegex(description, r'\btransceiver\b', 'description must name transceiver designs')
        self.assertRegex(description, r'\bIBERT\b', 'description must name IBERT designs')
        self.assertIn('test design', description.lower())

    def test_description_does_not_claim_link_debug_phrases_of_hw_ibert_gt_debug(self):
        # hw-ibert-gt-debug owns live link debug and scans; its trigger phrases must not be pulled in here.
        description = _description().lower()
        for phrase in ('eye scan', 'eye diagram', 'check ber', 'check snr', 'check signal quality',
                       'ibert status', 'ibert loopback', 'create ibert link', 'gt link health',
                       'tune tx emphasis', 'yk scan', 'serial link debug'):
            self.assertNotIn(phrase, description, f'description should not claim "{phrase}"')


if __name__ == '__main__':
    unittest.main()
