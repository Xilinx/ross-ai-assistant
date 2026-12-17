# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""ipcfg::describe_params: the JSON workflow's database search for direct library callers.

Runs lib/ipcfg/ipcfg.tcl in tclsh with the Vivado commands it reads stubbed, and Vivado's
Python replaced by this interpreter. The database case uses the release database of a
Vivado 2026.2 install (IPCFG_TEST_RELEASE_INSTALL or XILINX_VIVADO) and skips without one;
the fallback case needs no install.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

SKILL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILL / 'scripts'))
from merged_database import shipped_database  # noqa: E402

INSTALL = os.environ.get('IPCFG_TEST_RELEASE_INSTALL') or os.environ.get('XILINX_VIVADO')
DATABASE = shipped_database(INSTALL)

# One axi_gpio cell whose width the user set; CONFIG.NOT_ON_CELL stands for a database
# candidate the live cell does not have.
STUBS = r'''
proc get_bd_cells {args} {return [expr {[lindex $args end] eq "gpio_a" ? "/gpio_a" : ""}]}
proc list_property {object} {return {CONFIG.C_GPIO_WIDTH CONFIG.C_GPIO2_WIDTH CONFIG.C_INTERRUPT_PRESENT CONFIG.C_IS_DUAL}}
proc get_property {args} {
    set args [lsearch -all -inline -not -exact $args -quiet]
    lassign $args prop obj
    switch -- $prop {
        VLNV {return xilinx.com:ip:axi_gpio:2.0}
        PART {return xc2ve3558-sfva1440-2MP-e-S}
        CONFIG.C_GPIO_WIDTH {return 5}
        CONFIG.C_GPIO_WIDTH.VALUE_SRC {return USER}
        default {return 0}
    }
}
proc current_project {} {return p}
proc version {args} {return 2026.2}
proc ipcfg::python_exec {args} {return [exec {PYTHON} {*}$args]}
proc ipcfg::find_params {cell keyword} {return "FP:FLAT pattern=$keyword n=1 {CONFIG.C_GPIO_WIDTH}"}
'''


def run(body, install):
    """Source ipcfg.tcl with XILINX_VIVADO=<install>, run <body>, return stdout+stderr."""
    env_line = f'set ::env(XILINX_VIVADO) {{{install}}}\n' if install else 'unset -nocomplain ::env(XILINX_VIVADO)\n'
    script = (env_line + f'source {{{SKILL / "lib/ipcfg/ipcfg.tcl"}}}\n'
              + STUBS.replace('{PYTHON}', sys.executable) + textwrap.dedent(body))
    result = subprocess.run(['tclsh'], input=script, capture_output=True, text=True, timeout=120)
    return result.stdout + result.stderr


class DescribeParamsTests(unittest.TestCase):
    @unittest.skipUnless(DATABASE, 'Set IPCFG_TEST_RELEASE_INSTALL or XILINX_VIVADO to a Vivado 2026.2 install.')
    def test_requirement_words_find_the_parameter_with_its_live_value(self):
        out = run('puts [ipcfg::describe_params gpio_a {number of GPIO bits}]\n'
                  'puts [ipcfg::describe_params gpio_a {enable interrupt} 2]', INSTALL)
        self.assertIn('DESCRIBE:OK discovery=database cell=gpio_a vlnv=xilinx.com:ip:axi_gpio:2.0', out)
        self.assertIn('CONFIG.C_GPIO_WIDTH value=5 src=USER label={GPIO Width}', out)
        self.assertIn('CONFIG.C_INTERRUPT_PRESENT value=0', out)
        self.assertIn('choices={0=false 1=true}', out)

    def test_without_a_release_database_it_matches_names_live(self):
        with tempfile.TemporaryDirectory() as empty:
            out = run('puts [ipcfg::describe_params gpio_a WIDTH]', empty)
        self.assertIn('DESCRIBE:LIVE discovery=live cell=gpio_a', out)
        self.assertIn('FP:FLAT pattern=WIDTH', out)

    def test_bad_arguments_are_refused(self):
        out = run('puts [ipcfg::describe_params nope x]\nputs [ipcfg::describe_params gpio_a x 9]', None)
        self.assertIn('DESCRIBE_FAIL:no single BD cell nope', out)
        self.assertIn('DESCRIBE_FAIL:limit must be 1..4', out)


if __name__ == '__main__':
    unittest.main()
