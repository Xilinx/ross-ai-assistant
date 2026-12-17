# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Commit-keyed mirror behavior against a local git repository. Run with TMPDIR in scratch."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILL / 'scripts'))
import ced_store  # noqa: E402
from ced_store import Mirror, StoreError, release_branch, safe_root  # noqa: E402


def git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@example.com')
    return subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


class HelperTests(unittest.TestCase):
    def test_release_branch_from_vivado_version(self):
        self.assertEqual(release_branch('Vivado v2026.1 (64-bit)\nSW Build 6511674'), '2026.1')
        self.assertEqual(release_branch('Vivado v2026.1.1 (64-bit)'), '2026.1.1')
        with self.assertRaises(StoreError):
            release_branch('unknown tool')

    def test_design_roots_are_validated(self):
        self.assertEqual(safe_root('ced/Xilinx/IPI/Zynq_UltraScale+_MPSoC_Design_Presets'),
                         'ced/Xilinx/IPI/Zynq_UltraScale+_MPSoC_Design_Presets')
        for bad in ['ced/../etc', 'ced/Xilinx/*', 'other/Xilinx/IPI/x', '/ced/x']:
            with self.assertRaises(StoreError):
                safe_root(bad)

    def test_cache_under_home_is_refused(self):
        with self.assertRaises(StoreError):
            Mirror('/home/someone/ced-cache', '2026.1')


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.origin = root / 'origin'
        design = self.origin / 'ced/Xilinx/IPI/Alpha'
        design.mkdir(parents=True)
        (self.origin / 'catalog').mkdir()
        (self.origin / 'catalog/vivado_2026.1.json').write_text('{"catalog": {"items": []}}')
        (design / 'design.xml').write_text('<ExampleDesign><Name>alpha</Name></ExampleDesign>')
        (design / 'init.tcl').write_text('proc addOptions {a b} {}\n')
        (design / 'alpha_bd.tcl').write_text('# full design body\n')
        git(self.origin, 'init', '-q', '-b', '2026.1')
        git(self.origin, 'config', 'uploadpack.allowFilter', 'true')
        git(self.origin, 'add', '.')
        git(self.origin, 'commit', '-q', '-m', 'first')
        self.cache = root / 'cache'
        self.saved = ced_store.REPO
        ced_store.REPO = 'file://' + str(self.origin)

    def tearDown(self):
        ced_store.REPO = self.saved
        self.tmp.cleanup()

    def test_sparse_metadata_mirror_is_keyed_by_commit_and_designs_fetch_on_demand(self):
        first = Mirror(self.cache, '2026.1')
        info = first.resolve()
        head = git(self.origin, 'rev-parse', 'HEAD')
        self.assertEqual((info['sha'], info['source']), (head, 'live_git'))
        folder = Path(info['path']) / 'ced/Xilinx/IPI/Alpha'
        self.assertTrue((folder / 'design.xml').is_file())
        self.assertFalse((folder / 'alpha_bd.tcl').exists())
        self.assertEqual(first.add_design('ced/Xilinx/IPI/Alpha'), folder)
        self.assertTrue((folder / 'alpha_bd.tcl').is_file())

        (self.origin / 'ced/Xilinx/IPI/Alpha/init.tcl').write_text('proc addOptions {a b} {return {}}\n')
        git(self.origin, 'commit', '-qam', 'second')
        second = Mirror(self.cache, '2026.1').resolve()
        self.assertNotEqual(second['sha'], head)
        self.assertNotEqual(second['path'], info['path'])
        self.assertIn('return {}', (Path(second['path']) / 'ced/Xilinx/IPI/Alpha/init.tcl').read_text())

    def commit_designs(self, designs):
        """designs: {folder: (name, version, run.tcl text)} under ced/Xilinx/IPI, committed as a new head."""
        for folder, (name, version, run) in designs.items():
            design = self.origin / 'ced/Xilinx/IPI' / folder
            design.mkdir(parents=True, exist_ok=True)
            (design / 'design.xml').write_text('<ExampleDesign><Vendor>xilinx.com</Vendor><Library>design</Library>'
                                               '<Name>' + name + '</Name><Version>' + version + '</Version></ExampleDesign>')
            (design / 'init.tcl').write_text('source -notrace "$currentDir/run.tcl"\n')
            (design / 'run.tcl').write_text(run)
            (design / 'helper.tcl').write_text('# ' + name + ' ' + version + ' helper\n')
        git(self.origin, 'add', '.')
        git(self.origin, 'commit', '-qm', 'designs')

    def test_a_design_is_fetched_with_the_templates_it_instantiates_recursively(self):
        self.commit_designs({
            'A': ('a', '1.0', 'proc createDesign {d o} {\n  instantiate_example_design -template xilinx.com:design:b:* -design $d\n}\n'),
            'B/1.0': ('b', '1.0', '# old revision\n'),
            'B/2.0': ('b', '2.0', 'set x [instantiate_example_design -design $d \\\n   -template xilinx.com:design:c:1.0]\n'),
            'C': ('c', '1.0', '# instantiate_example_design -template xilinx.com:design:a:1.0 in a comment\n'
                              'instantiate_example_design -template $other -design $d\n'),
        })
        mirror = Mirror(self.cache, '2026.1')
        root = Path(mirror.resolve()['path']) / 'ced/Xilinx/IPI'
        self.assertFalse((root / 'B/2.0/helper.tcl').exists())
        self.assertEqual(mirror.add_design('ced/Xilinx/IPI/A'), root / 'A')
        self.assertEqual(mirror.templates('ced/Xilinx/IPI/A'), ['ced/Xilinx/IPI/B/2.0', 'ced/Xilinx/IPI/C'])
        for folder in ['A', 'B/2.0', 'C']:
            self.assertTrue((root / folder / 'helper.tcl').is_file(), folder)
        self.assertFalse((root / 'B/1.0/helper.tcl').exists())
        self.assertEqual(mirror.add_design('ced/Xilinx/IPI/C'), root / 'C')
        self.assertEqual(mirror.templates('ced/Xilinx/IPI/C'), [])

    def test_templates_that_instantiate_each_other_are_fetched_once(self):
        self.commit_designs({
            'A': ('a', '1.0', 'instantiate_example_design -template xilinx.com:design:b:1.0 -design $d\n'),
            'B': ('b', '1.0', 'instantiate_example_design -template xilinx.com:design:a:1.0 -design $d\n'
                              'instantiate_example_design -template xilinx.com:design:b:* -design $d\n'
                              'instantiate_example_design -template xilinx.com:design:missing:1.0 -design $d\n'),
        })
        mirror = Mirror(self.cache, '2026.1')
        root = Path(mirror.resolve()['path']) / 'ced/Xilinx/IPI'
        mirror.add_design('ced/Xilinx/IPI/A')
        self.assertEqual(mirror.templates('ced/Xilinx/IPI/A'), ['ced/Xilinx/IPI/B'])
        self.assertEqual(mirror.add_design('ced/Xilinx/IPI/B'), root / 'B')
        self.assertEqual(mirror.templates('ced/Xilinx/IPI/B'), ['ced/Xilinx/IPI/A'])
        self.assertTrue((root / 'A/helper.tcl').is_file() and (root / 'B/helper.tcl').is_file())
        self.assertIn('template xilinx.com:design:missing:1.0 instantiated by ced/Xilinx/IPI/B: not in the store',
                      mirror.info()['notes'])

    def test_http_mirror_fetches_templates_too(self):
        self.commit_designs({
            'A': ('a', '1.0', 'instantiate_example_design -template xilinx.com:design:b:* -design $d\n'),
            'B': ('b', '1.0', '# base\n'),
        })
        target = self.cache / 'http'
        files = [p.relative_to(self.origin).as_posix() for p in self.origin.rglob('*')
                 if p.is_file() and '.git' not in p.relative_to(self.origin).parts]
        for path in files:
            if path.startswith('catalog/') or path.rsplit('/', 1)[-1] in ced_store.METADATA:
                (target / path).parent.mkdir(parents=True, exist_ok=True)
                (target / path).write_bytes((self.origin / path).read_bytes())
        (target / '.tree.json').write_text(json.dumps(files))
        mirror = Mirror(self.cache, '2026.1')
        mirror.path, mirror.sha, mirror.source = target, 'b' * 40, 'live_http'
        fetched = []

        def download(sha, path, into):
            fetched.append(path)
            (into / path).write_bytes((self.origin / path).read_bytes())
        mirror.download = download
        mirror.add_design('ced/Xilinx/IPI/A')
        self.assertEqual(mirror.templates('ced/Xilinx/IPI/A'), ['ced/Xilinx/IPI/B'])
        self.assertIn('ced/Xilinx/IPI/B/helper.tcl', fetched)
        self.assertTrue((target / 'ced/Xilinx/IPI/B/run.tcl').is_file())

    def test_unreachable_store_falls_back_to_the_bundled_copy(self):
        ced_store.REPO = 'file://' + str(Path(self.tmp.name) / 'missing')
        bundled = Path(self.tmp.name) / 'bundled'
        (bundled / 'ced').mkdir(parents=True)
        (bundled / 'version.dat').write_text('GIT_BRANCH: 2026.1\nGIT_COMMIT_ID: ' + 'a' * 40 + '\n')
        mirror = Mirror(self.cache, '2026.1', bundled=bundled)
        mirror.resolve_http = lambda: (_ for _ in ()).throw(OSError('offline'))
        info = mirror.resolve()
        self.assertEqual((info['source'], info['sha']), ('bundled_offline', 'a' * 40))
        self.assertEqual(len(info['notes']), 2)


if __name__ == '__main__':
    unittest.main()
