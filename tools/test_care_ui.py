#!/usr/bin/env python3
"""Browser test for the care section and engine availability indicators (index.html + care/care.js). Run: python3 tools/test_care_ui.py

Serves a throwaway site (the real index.html and care/ files, a 5-plant synthetic catalogue, synthetic care and snapshot files) and drives it with
headless Chromium (Playwright). Skipped, not failed, when Playwright or Chromium is unavailable. Nothing real is read except index.html and care/.
Also proves that the hash the browser computes equals tools/care_tool.py content_hash, by downloading the edited file and applying it with the tool."""
import datetime, functools, hashlib, http.server, json, os, shutil, sys, tempfile, threading, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care_tool as T

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

REPO = Path(__file__).resolve().parent.parent
CAT = 'ab' * 32
IDS = ['p-alpha', 'p-beta', 'p-gamma', 'p-delta', 'p-eps']
NOW = datetime.datetime.now(datetime.timezone.utc)


def stamp(days=0): return (NOW - datetime.timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')


def snapshot(env, days=1, cat=CAT, plants=None):
    plants = plants or {'p-alpha': dict(eligible='yes'), 'p-beta': dict(eligible='conditional', conditions=dict(eligible=7, total=9), exclusions=[dict(light='full_shade', moisture='dry'), dict(light='full_shade', moisture='moist')]),
                        'p-gamma': dict(eligible='no'), 'p-delta': dict(eligible='no')}
    return dict(schema='engine-eligibility/1', environment=env, retrievedAt=stamp(days), build=dict(commit='c4253022ab'), engine=dict(line='e3-cottage-beta', plantGate='beta-pool', poolSha16='c70c81d43e7068e6'),
                policy=dict(version='1.1.0-staging', sha256='7' * 64) if env == 'preview' else None, catalogue=dict(sharedDataSha256=cat), plants=plants)


def care_doc():
    src = dict(label='RHS plant profile', url='https://www.rhs.org.uk/x')
    it = lambda i, **k: dict(dict(id=i, task='cut_back', months=[], text='Cut back after flowering.', source=src, status='draft'), **k)
    ok = it('p-beta-ok', months=[3, 4], text='Mulch in spring.', task='mulch'); ok.update(status='approved', approvedOn='2026-12-01'); ok['approvedHash'] = T.content_hash(ok)
    bad = it('p-gamma-bad', text='Tampered after approval.', status='approved', approvedOn='2026-12-01', approvedHash='0' * 64)
    return dict(schema='plant-care/1', updated='2026-12-01', general=[], plants={
        'p-alpha': [it('p-alpha-1', season='summer', flags=['SEASON_NOT_IN_SOURCE_QUOTE'])],      # draft with a flag: needs attention
        'p-beta': [ok, it('p-beta-2')],                                                           # approved + draft
        'p-gamma': [bad]})                                                                        # approval does not match the content: void


def make_site(root, snaps=None, care=True):
    (root / 'data/engine').mkdir(parents=True); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html'); shutil.copytree(REPO / 'care', root / 'care')
    plants = [dict(id=i, botanicalName=f'Plantus {i[2:]}', commonName=i[2:], type='perennial', heightCm=60, spreadCm=40, light=['full_sun'], description='d') for i in IDS]
    (root / 'data/plants.json').write_text(json.dumps(dict(schemaVersion=8, updated='2026-12-01', catalogue=dict(version='t', sharedDataSha256=CAT), plants=plants)))
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))
    if care: (root / 'data/care.json').write_text(T.dump(care_doc()))
    for env, d in (snaps or {}).items(): (root / f'data/engine/{env}.json').write_text(json.dumps(d))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


@unittest.skipIf(sync_playwright is None, 'playwright not installed')
class UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cands = [os.environ.get('CHROMIUM_EXE'), '/opt/pw-browsers/chromium'] + [str(c) for c in sorted(Path('/opt/pw-browsers').glob('chromium-*/chrome-linux*/chrome'))]
            exe = next((c for c in cands if c and Path(c).is_file()), None)
            cls.browser = cls.pw.chromium.launch(executable_path=exe) if exe else cls.pw.chromium.launch()
        except Exception as e:  # pragma: no cover
            cls.pw.stop(); raise unittest.SkipTest(f'chromium unavailable: {e}')
        cls.sites = []

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()
        for srv, tmp in cls.sites: srv.shutdown(); shutil.rmtree(tmp, True)

    def open(self, snaps=None, care=True, view=None):
        tmp = Path(tempfile.mkdtemp()); make_site(tmp, snaps, care)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp))); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.sites.append((srv, tmp)); self.tmp = tmp
        pg = self.browser.new_page(viewport=view or {'width': 1300, 'height': 900}, accept_downloads=True); self.errors = []
        pg.on('pageerror', lambda e: self.errors.append(str(e))); pg.goto(f'http://127.0.0.1:{srv.server_address[1]}/index.html'); pg.wait_for_selector('.card'); self.page = pg; return pg

    def tearDown(self):
        pg = getattr(self, 'page', None)
        if pg: self.assertEqual(self.errors, [], 'page errors'); pg.close()

    def names(self): return sorted(self.page.eval_on_selector_all('.card .bot', 'e=>e.map(x=>x.textContent)'))

    def dots(self, pid):
        return self.page.eval_on_selector_all(f'.card[data-id="{pid}"] .pcEg', 'e=>e.map(x=>x.title)')

    def open_plant(self, pid):
        self.page.click(f'.card[data-id="{pid}"] .bot'); self.page.wait_for_selector('#careBox .pcSec')

    # ---- engine availability ----
    def test_no_snapshots_everything_is_unknown(self):
        self.open()
        for pid in IDS: self.assertEqual(self.dots(pid), ['Preview engine: Unknown', 'Live engine: Unknown'])
        self.page.select_option('#engineFilter', 'preview'); self.assertEqual(self.names(), [])
        self.page.select_option('#engineFilter', 'none'); self.assertEqual(self.names(), [])          # nothing is claimed to be unavailable without evidence
        self.page.select_option('#engineFilter', 'unknown'); self.assertEqual(len(self.names()), 5)
        self.page.select_option('#engineFilter', ''); self.open_plant('p-alpha')
        txt = self.page.inner_text('#careBox'); self.assertIn('Preview engine: Unknown', txt); self.assertIn('No Live snapshot has been loaded yet.', txt)
        self.assertIn('Eligible plants may be considered by the engine; they are not guaranteed to appear in a design.', txt)

    def test_valid_snapshots_states_filters_and_detail(self):
        live = snapshot('live', plants={'p-alpha': dict(eligible='no'), 'p-beta': dict(eligible='yes'), 'p-gamma': dict(eligible='no'), 'p-delta': dict(eligible='no')})
        self.open({'preview': snapshot('preview'), 'live': live})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Eligible', 'Live engine: Not eligible'])
        self.assertEqual(self.dots('p-beta'), ['Preview engine: Eligible in some conditions', 'Live engine: Eligible'])
        self.assertEqual(self.dots('p-eps'), ['Preview engine: Unknown', 'Live engine: Unknown'])      # not listed in either snapshot
        want = {'preview': ['Plantus alpha', 'Plantus beta'], 'live': ['Plantus beta'], 'none': ['Plantus delta', 'Plantus gamma'], 'unknown': ['Plantus eps'], '': 5}
        for f, w in want.items():
            self.page.select_option('#engineFilter', f); got = self.names(); self.assertEqual(got if isinstance(w, list) else len(got), w, f)
        self.page.select_option('#engineFilter', ''); self.open_plant('p-beta'); txt = self.page.inner_text('#careBox')
        self.assertIn('Eligible for the Preview engine in 7 of 9 conditions', txt); self.assertIn('full shade + dry soil', txt); self.assertIn('Eligible for the Live engine.', txt)
        self.assertIn('Snapshot', txt); self.assertIn('c425302', txt); self.assertIn('policy 1.1.0-staging', txt)

    def test_stale_mismatched_invalid_snapshots_show_unknown(self):
        bad = snapshot('live'); del bad['build']
        self.open({'preview': snapshot('preview', days=45), 'live': bad})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Unknown', 'Live engine: Unknown']); self.open_plant('p-alpha'); txt = self.page.inner_text('#careBox')
        self.assertIn('more than 30 days old', txt); self.assertIn('not valid', txt)
        self.page.close(); self.open({'preview': snapshot('preview', cat='cd' * 32)}); self.open_plant('p-alpha'); self.assertIn('different catalogue version', self.page.inner_text('#careBox'))
        self.page.close(); self.open({'preview': snapshot('live')}); self.assertEqual(self.dots('p-alpha')[0], 'Preview engine: Unknown')   # a Live snapshot cannot stand in for Preview

    # ---- care ----
    def test_care_filters_card_counts_and_states(self):
        self.open()
        self.assertEqual(self.page.inner_text('.card[data-id="p-beta"] .pcCare'), 'Care 2 · 1 draft')
        self.assertEqual(self.page.locator('.card[data-id="p-delta"] .pcCare').count(), 0)
        want = {'nocare': ['Plantus delta', 'Plantus eps'], 'draft': ['Plantus alpha', 'Plantus beta', 'Plantus gamma'], 'approved': ['Plantus beta'], 'attention': ['Plantus alpha', 'Plantus gamma']}
        for f, w in want.items(): self.page.select_option('#careFilter', f); self.assertEqual(self.names(), w, f)

    def test_detail_shows_task_timing_source_status_and_voids_tampered_approval(self):
        self.open(); self.open_plant('p-beta'); box = self.page.inner_text('#careBox')
        for s in ('Mulching', 'Mar–Apr', 'Mulch in spring.', 'RHS plant profile', 'Approved 2026-12-01', 'Draft', 'Cutting back'): self.assertIn(s, box)
        self.assertIn('CARE AND MAINTENANCE', box.upper())
        self.page.keyboard.press('Escape'); self.open_plant('p-gamma'); box = self.page.inner_text('#careBox'); self.assertIn('Approval void: edited', box)
        self.page.keyboard.press('Escape'); self.open_plant('p-alpha'); self.assertIn('Season not in the source quote', self.page.inner_text('#careBox')); self.assertIn('Summer (months not set)', self.page.inner_text('#careBox'))

    def test_edit_mode_is_off_by_default_and_no_bulk_approval_exists(self):
        self.open(); self.open_plant('p-alpha'); self.assertEqual(self.page.locator('#careBox [data-act=approve]').count(), 0)
        self.page.click('#careBox [data-act=edit-mode]'); self.assertEqual(self.page.locator('#careBox [data-act=approve]').count(), 1)
        self.page.keyboard.press('Escape'); self.page.click('#careReviewBtn'); self.page.wait_for_selector('#careList .pcItem')
        self.assertEqual(self.page.locator('#careDlg button', has_text='Approve all').count(), 0)
        n_items = self.page.locator('#careList .pcItem').count(); self.assertEqual(self.page.locator('#careList [data-act=approve]').count(), n_items)   # one button per item, each acts on its own item only
        self.assertIn('2 need attention', self.page.inner_text('#careSum'))

    def test_approve_edit_returns_to_draft_and_download_applies_with_matching_hash(self):
        self.open(); self.open_plant('p-alpha'); self.page.click('#careBox [data-act=edit-mode]')
        self.page.click('#careBox [data-act=edit]'); self.page.fill('#careForm textarea[name=text]', 'Cut back hard after the first flush.')
        for m in (6, 7): self.page.check(f'#careForm input[name=m][value="{m}"]')
        self.page.click('#careBox [data-act=save]'); self.assertIn('Jun–Jul', self.page.inner_text('#careBox'))
        self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
        # editing an approved item removes the approval; restore by approving again
        self.page.click('#careBox [data-act=edit]'); self.page.fill('#careForm textarea[name=text]', 'Cut back hard after the first flush, then feed.'); self.page.click('#careBox [data-act=save]')
        self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 0); self.assertIn('Draft', self.page.inner_text('#careBox'))
        self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
        self.page.click('#careBox [data-act=edit]'); self.page.click('#careBox [data-act=cancel]'); self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 1)   # cancel keeps the approval
        self.page.click('#careBox [data-act=add]'); self.page.select_option('#careForm select[name=task]', 'deadhead'); self.page.click('#careBox [data-act=save]')
        self.assertIn('Guidance text is required.', self.page.inner_text('#careErr')); self.page.fill('#careForm textarea[name=text]', 'Deadhead to keep it flowering.')
        self.page.click('#careBox [data-act=save]'); self.assertIn('Source name is required.', self.page.inner_text('#careErr')); self.page.fill('#careForm input[name=label]', 'RHS growing guide'); self.page.click('#careBox [data-act=save]')
        with self.page.expect_download() as dl: self.page.click('#careBox [data-act=download]')
        f = self.tmp / 'downloaded.json'; dl.value.save_as(str(f)); got = json.loads(f.read_text())
        self.assertEqual(got['baseSha256'], hashlib.sha256((self.tmp / 'data/care.json').read_bytes()).hexdigest())
        mine = got['plants']['p-alpha']; self.assertEqual([i['status'] for i in mine], ['approved', 'draft']); self.assertEqual(mine[0]['months'], [6, 7])
        self.assertEqual(mine[0]['approvedHash'], T.content_hash(mine[0]))          # the browser's SHA-256 equals care_tool.content_hash
        old = (T.CARE, T.PLANTS); T.CARE = self.tmp / 'data/care.json'; T.PLANTS = self.tmp / 'data/plants.json'
        plants = [dict(id=i) for i in IDS]; real = T.plant_ids; T.plant_ids = lambda: set(IDS)
        try:
            class A: pass
            a = A(); a.file = str(f); a.allow_stale = False; T.cmd_apply(a); out = json.loads(T.CARE.read_text())
            self.assertEqual(T.validate(out, set(IDS)), []); self.assertNotIn('baseSha256', out)
        finally: T.CARE, T.PLANTS = old; T.plant_ids = real

    def test_unsaved_edits_survive_reload_and_can_be_discarded(self):
        pg = self.open(); self.open_plant('p-alpha'); self.page.click('#careBox [data-act=edit-mode]'); self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
        pg.reload(); pg.wait_for_selector('.card'); self.assertIn('unsaved care edits', pg.inner_text('#stats'))
        self.open_plant('p-alpha'); self.assertEqual(pg.locator('#careBox .pcBadge.approved').count(), 1)
        pg.click('#careBox [data-act=discard]'); pg.wait_for_function("!document.querySelector('#careBox .pcBadge.approved')"); self.assertEqual(pg.locator('#careBox .pcBadge.approved').count(), 0); self.assertNotIn('unsaved', pg.inner_text('#stats'))

    def test_missing_care_file_and_mobile_layout(self):
        pg = self.open(care=False, view={'width': 390, 'height': 800})
        self.assertEqual(pg.locator('.pcCare').count(), 0); self.open_plant('p-alpha'); self.assertIn('No care information recorded', pg.inner_text('#careBox'))
        self.assertLessEqual(pg.evaluate('document.documentElement.scrollWidth'), 392)
        self.assertTrue(pg.evaluate("[...document.querySelectorAll('#careBox,#careBox *')].every(e=>e.getBoundingClientRect().right<=document.querySelector('#dlg').getBoundingClientRect().right+1)"))


if __name__ == '__main__':
    unittest.main()
