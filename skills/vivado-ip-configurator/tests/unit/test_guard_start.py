"""guard_mcp.start_arguments: what vivado_start sends upstream."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
try:
    from guard_mcp import start_arguments
except ImportError as exc:  # guard_mcp needs the mcp package
    raise unittest.SkipTest('guard_mcp not importable: %s' % exc)

PINNED = '/tools/2026.2/Vivado/bin/vivado'


class StartArguments(unittest.TestCase):
    def test_pinned_vivado_replaces_the_callers_choice(self):
        sent = start_arguments({'working_dir': '/w', 'vivado_path': '/tools/2026.1/Vivado/bin/vivado'},
                               'structured', None, PINNED)
        self.assertEqual(sent['vivado_path'], PINNED)

    def test_pinned_vivado_is_added_when_the_caller_names_none(self):
        self.assertEqual(start_arguments({'working_dir': '/w'}, 'structured', None, PINNED)['vivado_path'],
                         PINNED)

    def test_without_a_pin_the_callers_vivado_stands(self):
        sent = start_arguments({'working_dir': '/w', 'vivado_path': '/x/bin/vivado'}, 'structured')
        self.assertEqual(sent['vivado_path'], '/x/bin/vivado')
        self.assertNotIn('vivado_path', start_arguments({'working_dir': '/w'}, 'structured'))

    def test_structured_profile_forces_headless_ipi_and_merges_env(self):
        given = {'working_dir': '/w', 'gui_mode': True, 'env': {'A': '1'}}
        sent = start_arguments(given, 'structured', {'HOME': '/h'})
        self.assertEqual((sent['gui_mode'], sent['session_type']), (False, 'ipi'))
        self.assertEqual(sent['env'], {'A': '1', 'HOME': '/h'})
        self.assertEqual(given, {'working_dir': '/w', 'gui_mode': True, 'env': {'A': '1'}})

    def test_legacy_profile_keeps_the_session_type(self):
        sent = start_arguments({'working_dir': '/w', 'session_type': 'hw'}, 'legacy')
        self.assertEqual(sent['session_type'], 'hw')


if __name__ == '__main__':
    unittest.main()
