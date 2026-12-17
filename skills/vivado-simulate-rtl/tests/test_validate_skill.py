# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Tests for validate_headless_value_queries() in scripts/validate_skill.py."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import validate_skill  # noqa: E402

GOOD = """# Headless waveform

Value queries also work without a viewer:

```tcl
get_value -radix hex <object>
report_values <scope>/*
```

`report_objects <scope>/*` lists object names and types only, with no values.

## Uses

```tcl
report_objects <scope>/*
```
"""


class HeadlessValueQueryTest(unittest.TestCase):
    def check(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "headless-waveform.md"
            path.write_text(text, encoding="utf-8")
            errors: list[str] = []
            with mock.patch.object(validate_skill, "HEADLESS_REFERENCE", path):
                validate_skill.validate_headless_value_queries(errors)
            return errors

    def test_repository_reference_passes(self):
        errors: list[str] = []
        validate_skill.validate_headless_value_queries(errors)
        self.assertEqual(errors, [])

    def test_report_values_with_prose_and_later_sections_passes(self):
        self.assertEqual(self.check(GOOD), [])

    def test_wildcard_report_objects_instead_of_report_values_fails(self):
        errors = self.check(GOOD.replace("report_values <scope>/*", "report_objects <scope>/*", 1))
        self.assertEqual(len(errors), 2)
        self.assertIn("must use 'report_values <scope>/*'", errors[0])
        self.assertIn("'report_objects' is not a value query", errors[1])

    def test_missing_report_values_fails(self):
        errors = self.check(GOOD.replace("report_values <scope>/*\n", "", 1))
        self.assertEqual(len(errors), 1)
        self.assertIn("must use 'report_values <scope>/*'", errors[0])

    def test_report_objects_next_to_report_values_fails(self):
        errors = self.check(GOOD.replace("report_values <scope>/*\n", "report_values <scope>/*\nreport_objects <scope>\n", 1))
        self.assertEqual(len(errors), 1)
        self.assertIn("'report_objects' is not a value query", errors[0])

    def test_deleted_value_query_section_fails(self):
        errors = self.check("# Headless waveform\n\n## Uses\n")
        self.assertEqual(errors, ["references/headless-waveform.md: value-query section is missing"])

    def test_missing_reference_fails(self):
        errors: list[str] = []
        with mock.patch.object(validate_skill, "HEADLESS_REFERENCE", Path("/nonexistent/headless-waveform.md")):
            validate_skill.validate_headless_value_queries(errors)
        self.assertEqual(errors, ["references/headless-waveform.md: file is missing"])


if __name__ == "__main__":
    unittest.main()
