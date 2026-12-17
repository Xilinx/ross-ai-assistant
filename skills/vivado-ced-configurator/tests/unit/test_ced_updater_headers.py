# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Updater headers that name variables, as the Versal IBERT init.tcl does.

`gui_updater $watch_params $change_params $code` passes the lists that init.tcl's
`set` lines gave those variables, and Vivado builds the updater proc with exactly
those names as arguments. The index used to keep the header words literally, so the
Tcl name check reported argument_mismatch and skipped the updater: no line rate or
reference clock could be set.
"""
import shutil
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILL / 'scripts'))
from ced_index import parse_updaters  # noqa: E402

TCLSH = shutil.which('tclsh')
VLNV = 'xilinx.com:design:synthetic_ibert:1.0'

IBERT_STYLE = textwrap.dedent('''\
    set watch_params {GTY_QUAD_103_en.VALUE GTY_QUAD_103_ref.VALUE}
    set change_params {GTY_QUAD_103_en.ENABLEMENT GTY_QUAD_103_lr.VALUE}
    proc gui_code {args} { return "" }
    gui_updater $watch_params $change_params gui_code
    gui_updater {PROJECT_PARAM.BOARD_PART} {Preset.VALUE} gui_code
''')


class UpdaterHeaderParsingTests(unittest.TestCase):
    def test_variable_headers_resolve_to_the_lists_their_set_lines_gave(self):
        rows = parse_updaters(IBERT_STYLE)
        self.assertEqual(rows[0]['inputs'], ['GTY_QUAD_103_en.VALUE', 'GTY_QUAD_103_ref.VALUE'])
        self.assertEqual(rows[0]['outputs'], ['GTY_QUAD_103_en.ENABLEMENT', 'GTY_QUAD_103_lr.VALUE'])
        self.assertEqual(rows[1]['inputs'], ['PROJECT_PARAM.BOARD_PART'])

    def test_each_header_uses_the_latest_set_before_it(self):
        text = textwrap.dedent('''\
            set quad {A.VALUE}
            gui_updater $quad {B.VALUE} gui_code
            set quad {C.VALUE D.VALUE}
            gui_updater $quad {E.VALUE} gui_code
        ''')
        rows = parse_updaters(text)
        self.assertEqual([r['inputs'] for r in rows], [['A.VALUE'], ['C.VALUE', 'D.VALUE']])

    def test_bracketed_list_values_resolve(self):
        text = 'set quad [list X.VALUE Y.VALUE]\ngui_updater $quad {Z.VALUE} gui_code\n'
        self.assertEqual(parse_updaters(text)[0]['inputs'], ['X.VALUE', 'Y.VALUE'])

    def test_a_computed_list_stays_unresolved(self):
        """Only literal lists are read. A value built by a command keeps the `$name` word."""
        text = 'set quad [concat $base {Q.VALUE}]\ngui_updater $quad {Z.VALUE} gui_code\n'
        self.assertEqual(parse_updaters(text)[0]['inputs'], ['$quad'])

    def test_literal_headers_are_unchanged(self):
        rows = parse_updaters('gui_updater {PROJECT_PARAM.BOARD_PART} {CPM.VALUE} gui_code\n')
        self.assertEqual(rows[0]['inputs'], ['PROJECT_PARAM.BOARD_PART'])
        self.assertEqual(rows[0]['outputs'], ['CPM.VALUE'])


@unittest.skipIf(TCLSH is None, 'tclsh is not installed')
class UpdaterEvaluationTests(unittest.TestCase):
    """Index rows go into the shipped cedcfg::evaluate, as ced_session.py sends them."""

    def evaluate(self, init_text, proc_args=None):
        """proc_args gives the first updater's proc args; the others take their own header names."""
        rows = parse_updaters(init_text)
        stubs = '\n'.join('proc %s {%s} {return [dict create GTY_QUAD_103_lr.VALUE 5.94]}' % (
            r['proc'], proc_args if i == 0 and proc_args is not None else ' '.join(r['inputs'] + r['outputs']))
            for i, r in enumerate(rows))
        rows_tcl = '[list ' + ' '.join('[list {%s} {%s} {%s}]' % (r['proc'], ' '.join(r['inputs']), ' '.join(r['outputs']))
                                       for r in rows) + ']'
        script = textwrap.dedent('''\
            source {%(lib)s}
            namespace eval ::%(vlnv)s_example_design {
            %(stubs)s
            }
            set r [cedcfg::evaluate %(vlnv)s {GTY_QUAD_103_en.VALUE 1} %(rows)s]
            puts "ERRORS=[dict get $r errors]"
            puts "STATE=[dict get $r state]"
        ''') % dict(lib=SKILL / 'lib' / 'ced.tcl', vlnv=VLNV, stubs=stubs, rows=rows_tcl)
        done = subprocess.run([TCLSH], input=script, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = dict(line.split('=', 1) for line in done.stdout.splitlines() if '=' in line)
        return out['ERRORS'], out['STATE']

    def test_variable_header_updater_runs_when_its_args_match_the_resolved_names(self):
        args = 'GTY_QUAD_103_en.VALUE GTY_QUAD_103_ref.VALUE GTY_QUAD_103_en.ENABLEMENT GTY_QUAD_103_lr.VALUE'
        errors, state = self.evaluate(IBERT_STYLE, args)
        self.assertEqual(errors, '')
        self.assertIn('GTY_QUAD_103_lr.VALUE 5.94', state)

    def test_unresolved_variable_header_still_runs_with_the_procs_own_args(self):
        text = 'set quad [concat $base {Q.VALUE}]\ngui_updater $quad {GTY_QUAD_103_lr.VALUE} gui_code\n'
        errors, state = self.evaluate(text, 'GTY_QUAD_103_lr.VALUE Q.VALUE')
        self.assertNotIn('argument_mismatch', errors)
        self.assertIn('GTY_QUAD_103_lr.VALUE 5.94', state)

    def test_a_literal_header_that_disagrees_with_the_proc_is_still_refused(self):
        text = 'gui_updater {GTY_QUAD_103_en.VALUE} {GTY_QUAD_103_lr.VALUE} gui_code\n'
        errors, _ = self.evaluate(text, 'GTY_QUAD_103_en.VALUE GTY_QUAD_103_ref.VALUE')
        self.assertIn('argument_mismatch', errors)


if __name__ == '__main__':
    unittest.main()
