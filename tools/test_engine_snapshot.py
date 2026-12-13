#!/usr/bin/env python3
"""Tests for tools/engine_snapshot.py. Run: python3 tools/test_engine_snapshot.py   (stdlib only)"""
import datetime, json, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_snapshot as E

REPO = Path(__file__).resolve().parent.parent
IDS, CAT = E.load_catalogue()
NOW = datetime.datetime(2026, 12, 3, 12, tzinfo=datetime.timezone.utc)


def snap(env='preview', **kw):
    d = dict(schema='engine-eligibility/1', environment=env, retrievedAt='2026-12-01T10:00:00Z', build=dict(commit='c4253022'), engine=dict(line='e3-cottage-beta', plantGate='beta-pool', poolSha16='c70c81d43e7068e6'),
             policy=dict(version='1.1.0-staging', sha256='7' * 64), catalogue=dict(sharedDataSha256=CAT),
             plants={'salvia-caradonna': dict(eligible='yes'), 'acanthus-mollis': dict(eligible='conditional', conditions=dict(eligible=7, total=9), exclusions=[dict(light='full_shade', moisture='dry')]), 'persicaria-firetail': dict(eligible='no')})
    d.update(kw); return d


class Validate(unittest.TestCase):
    def test_good(self):
        self.assertEqual(E.validate(snap(), IDS, 'preview'), [])
        self.assertEqual(E.validate(snap(policy=None, engine=dict(line='e27', plantGate=None, poolSha16=None)), IDS), [])

    def test_bad(self):
        cases = {'schema': snap(schema='x'), 'environment': snap(environment='prod'), 'retrievedAt': snap(retrievedAt='yesterday'), 'retrievedAt ': snap(retrievedAt='2026-12-01T10:00:00'),
                 'build.commit': snap(build=dict(commit='zzz')), 'engine.line': snap(engine={}), 'engine.plantGate': snap(engine=dict(line='x', plantGate='all', poolSha16=None)),
                 'policy': snap(policy=dict(version='1')), 'catalogue.sharedDataSha256': snap(catalogue={}), 'plants must be': snap(plants={}),
                 'unknown plant id': snap(plants={'no-such-plant': dict(eligible='yes')}), 'eligible must be': snap(plants={'salvia-caradonna': dict(eligible='maybe')}),
                 'conditional needs': snap(plants={'salvia-caradonna': dict(eligible='conditional')}),
                 'conditional needs ': snap(plants={'salvia-caradonna': dict(eligible='conditional', conditions=dict(eligible=9, total=9))}),
                 'each exclusion': snap(plants={'salvia-caradonna': dict(eligible='conditional', conditions=dict(eligible=1, total=9), exclusions=[dict(light='moon', moisture='dry')])})}
        for want, d in cases.items(): self.assertIn(want.strip(), ' | '.join(E.validate(d, IDS)), want)
        self.assertIn('expected', ' '.join(E.validate(snap('live'), IDS, 'preview')))

    def test_fresh_stale_mismatch(self):
        self.assertEqual(E.assess(snap(), CAT, NOW)[0], 'ok')
        self.assertEqual(E.assess(snap(retrievedAt='2026-10-01T00:00:00Z'), CAT, NOW)[0], 'stale')
        self.assertEqual(E.assess(snap(), 'f' * 64, NOW)[0], 'mismatch')


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.old = E.DIR; E.DIR = self.tmp / 'engine'

    def tearDown(self):
        E.DIR = self.old; shutil.rmtree(self.tmp, True)

    def run_import(self, d, env='preview'):
        f = self.tmp / 'in.json'; f.write_text(json.dumps(d))
        class A: pass
        a = A(); a.file = str(f); a.environment = env; E.cmd_import(a)

    def test_import_installs_valid_only(self):
        self.run_import(snap(retrievedAt=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')))
        self.assertTrue((E.DIR / 'preview.json').is_file())
        with self.assertRaises(SystemExit): self.run_import(snap('preview', plants={}), 'live')
        self.assertFalse((E.DIR / 'live.json').exists())
        with self.assertRaises(SystemExit): self.run_import(snap('preview'), 'live')   # a Preview snapshot cannot be installed as Live

    def test_check_missing_is_fine_stale_is_warning_invalid_fails(self):
        class A: strict = False
        E.cmd_check(A)                                            # nothing installed: Unknown in the browser, not an error
        E.DIR.mkdir(); (E.DIR / 'preview.json').write_text(json.dumps(snap(retrievedAt='2020-01-01T00:00:00Z')))
        E.cmd_check(A)                                            # stale: warning only
        A.strict = True
        with self.assertRaises(SystemExit): E.cmd_check(A)
        A.strict = False; (E.DIR / 'preview.json').write_text(json.dumps(snap(schema='x')))
        with self.assertRaises(SystemExit): E.cmd_check(A)


class Repository(unittest.TestCase):
    def test_nothing_is_assumed(self):
        """No snapshot is fabricated: each installed file must validate, and none may exist unless it is a real, valid snapshot."""
        for env in E.ENVS:
            f = REPO / 'data/engine' / f'{env}.json'
            if f.is_file(): self.assertEqual(E.validate(json.loads(f.read_text()), IDS, env), [])
        self.assertEqual(sorted(p.name for p in (REPO / 'data/engine').iterdir() if p.name not in ('preview.json', 'live.json')), ['README.md', 'live-same-build.json'])
        rec = json.loads((REPO / 'data/engine/live-same-build.json').read_text())   # the one hand-kept record: Live runs the same build as Preview (identical git tree)
        self.assertEqual((rec['schema'], rec['environment'], rec['sameAs']), ('engine-same-build/1', 'live', 'preview')); self.assertEqual(rec['live']['tree'], rec['preview']['tree'])

    def test_test_fixtures_are_confined_to_tests(self):
        """The sample snapshots (commit c4253022ab, plant ids p-alpha...) exist only inside tools/test_care_ui.py's temporary site. Nothing shipped may contain them."""
        for f in ['index.html', 'care/care.js', 'care/care.css', 'data/care.json', 'data/engine/README.md'] + [f'data/engine/{e}.json' for e in E.ENVS if (REPO / f'data/engine/{e}.json').is_file()]:
            t = (REPO / f).read_text(); self.assertNotIn('c4253022ab', t, f); self.assertNotIn('p-alpha', t, f)
        self.assertNotIn('data/engine', (REPO / 'tools/test_care_ui.py').read_text().replace("(root / 'data/engine')", '').replace("root / f'data/engine/", '').replace("(self.tmp", ''))  # the UI test writes only under its temp root


if __name__ == '__main__':
    unittest.main()
