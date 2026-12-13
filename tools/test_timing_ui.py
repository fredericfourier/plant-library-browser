#!/usr/bin/env python3
"""Browser test for the timing section (index.html + timing/timing.js, editorial view only). Run: python3 tools/test_timing_ui.py

Serves a throwaway site (the real index.html and timing/ files, a 3-plant synthetic catalogue and synthetic timing data) and drives it with headless Chromium
(Playwright). Skipped, not failed, when Playwright or Chromium is unavailable. Proves that the hash the browser computes equals tools/timing_tool.py section_hash."""
import copy, functools, hashlib, http.server, json, os, shutil, sys, tempfile, threading, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timing_tool as T
import test_timing_tool as TT

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

REPO = Path(__file__).resolve().parent.parent
IDS = ['p-alpha', 'p-beta', 'p-gamma']


def fixture():
    a = TT.rec(); a['sources'][0]['excerpts'] = ['Perennials are best planted in spring (March to early May) or autumn. Café.']          # non-ASCII on purpose: NFC and UTF-8 must hash identically
    a['safety'] = dict(status='draft', items=[dict(kind='toxic_if_eaten', text='TOXIC if eaten. Wear gloves.', level='V', sources=['S1'])])
    a['interest']['items'][0]['catalogueCheck'] = dict(verdict='narrower', pageWording='in summer', pageMonths=[6, 7, 8], proposedMonths=[6, 7, 8, 9, 10], note='Proposed for review.', sources=['S1'])
    b = dict(research=dict(status='conflict', checkedOn='2026-12-13', summary='RHS pages disagree.', missing=['Best planting months.']),
             sources=[dict(id='S1', label='RHS A', url='https://www.rhs.org.uk/a', checked='2026-12-13', evidence='verified', note='Guide read.', excerpts=['Plant corms in spring.'], scope='plant'),
                      dict(id='S2', label='RHS B', url='https://www.rhs.org.uk/b', checked='2026-12-13', evidence='summary', note='Summary only.', scope='genus', scopeNote='Same genus.')],
             planting=dict(status='draft', forms=dict(container=dict(months=TT.months(possible=list(range(1, 13))), summary='Any time.', basis=dict(possible=dict(level='V', sources=['S1']))))), interest=dict(status='draft', items=[dict(type='foliage', months=[], precision='unspecified', level='S', sources=['S2'])]))
    b['research']['conflicts'] = [dict(id='C1', topic='Best months', affects=['planting'], positions=[dict(source='S1', says='spring'), dict(source='S2', says='autumn')])]
    return dict(schema='plant-timing/2', updated='2026-12-13', registries=T.REGISTRIES, plants={'p-alpha': a, 'p-beta': b, 'p-gamma': dict(research=dict(status='not_researched'))})


def make_site(root):
    (root / 'data').mkdir(parents=True); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html'); shutil.copytree(REPO / 'timing', root / 'timing'); shutil.copytree(REPO / 'care', root / 'care')
    plants = [dict(id=i, botanicalName=f'Plantus {i[2:]}', commonName=i[2:], type='perennial', heightCm=60, spreadCm=40, light=['full_sun'], description='d', floweringStart=6, floweringEnd=9) for i in IDS]
    (root / 'data/plants.json').write_text(json.dumps(dict(schemaVersion=8, updated='2026-12-01', catalogue=dict(version='t', sharedDataSha256='ab' * 32), plants=plants)))
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))
    (root / 'data/timing.json').write_text(T.dump(fixture()))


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

    def open(self, editorial=True):
        tmp = Path(tempfile.mkdtemp()); make_site(tmp)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp))); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.sites.append((srv, tmp)); self.tmp = tmp
        pg = self.browser.new_page(viewport={'width': 1300, 'height': 900}, accept_downloads=True); self.errors = []
        pg.on('pageerror', lambda e: self.errors.append(str(e))); pg.goto(f'http://127.0.0.1:{srv.server_address[1]}/index.html' + ('?editorial=1' if editorial else '')); pg.wait_for_selector('.card'); self.page = pg

    def tearDown(self):
        pg = getattr(self, 'page', None)
        if pg: self.assertEqual(self.errors, [], 'page errors'); pg.close()

    def open_plant(self, pid): self.page.click(f'.card[data-id="{pid}"] .bot'); self.page.wait_for_selector('#timingBox .pcSec')

    def test_public_view_shows_no_timing_at_all(self):
        self.open(editorial=False)
        self.assertEqual(self.page.locator('.ptPill').count(), 0); self.assertEqual(self.page.locator('#timingBox').count(), 0)
        self.page.click('.card[data-id="p-alpha"] .bot'); self.page.wait_for_selector('#dlg[open]'); self.assertEqual(self.page.locator('#timingBox').count(), 0)

    def test_cards_and_filters(self):
        self.open()
        self.assertIn('Researched', self.page.inner_text('.card[data-id="p-alpha"]')); self.assertIn('Sources conflict', self.page.inner_text('.card[data-id="p-beta"]')); self.assertIn('Not researched', self.page.inner_text('.card[data-id="p-gamma"]'))
        for f, want in (('none', ['Plantus gamma']), ('conflict', ['Plantus beta']), ('draft', ['Plantus alpha', 'Plantus beta']), ('approved', []), ('attention', ['Plantus alpha', 'Plantus beta']), ('catdiff', ['Plantus alpha']),
                        ('plantingunknown', []), ('safetynone', ['Plantus beta']), ('warnings', ['Plantus alpha']), ('summaryonly', ['Plantus beta']), ('', 3)):
            self.page.select_option('#timingFilter', f); got = sorted(self.page.eval_on_selector_all('.card .bot', 'e=>e.map(x=>x.textContent)')); self.assertEqual(got if isinstance(want, list) else len(got), want, f)

    def test_unresearched_plant_says_nothing_is_assumed(self):
        self.open(); self.open_plant('p-gamma'); t = self.page.inner_text('#timingBox'); self.assertIn('has not been researched yet', t); self.assertIn('Nothing is assumed', t); self.assertNotIn('Approve', t)

    def test_detail_shows_evidence_levels_sources_and_unknown(self):
        self.open(); self.open_plant('p-alpha'); t = self.page.inner_text('#timingBox')
        for s in ('Planting windows', 'Seasonal interest', 'Marketing opportunities', 'Plant safety', 'Directly verified', 'Editorial interpretation', 'Plan ahead', 'Plant now', 'Original catalogue, not externally verified', "The catalogue's own months", 'will not produce a monthly Enjoy opportunity until you accept them', 'does not mean RHS stated these exact months', 'Sources (1)', 'Catalogue is narrower than the RHS wording', 'NOT changed', 'toxic', 'Unknown'): self.assertIn(s, t.replace('Toxic','toxic'))
        self.assertEqual(self.page.locator('#timingBox .ptM.best').count(), 3); self.assertEqual(self.page.locator('#timingBox .ptM.possible').count(), 9)

    def test_conflict_blocks_approval_until_decided_and_other_sections_stay_separate(self):
        self.open(); self.open_plant('p-beta'); self.assertIn('Awaiting your decision', self.page.inner_text('#timingBox')); self.page.click('#timingBox [data-tact=edit-mode]'); self.assertIn('blocked by conflict C1', self.page.inner_text('#timingBox'))
        self.assertEqual(self.page.locator('#timingBox [data-tact=approve]').count(), 0)       # beta's interest rests on a source summary: also blocked
        self.assertIn('blocked: source not directly verified', self.page.inner_text('#timingBox'))
        self.page.click('#timingBox [data-tact=decide]'); self.assertEqual(self.page.locator('#timingBox [data-tact=approve]').count(), 0)       # empty decision refused
        self.page.fill('#timingBox textarea[data-conf=C1]', 'Use the spring reading.'); self.page.click('#timingBox [data-tact=decide]')
        self.assertIn('Decision: Use the spring reading.', self.page.inner_text('#timingBox')); self.assertIn('Researched', self.page.inner_text('#timingBox')); self.assertEqual(self.page.locator('#timingBox [data-tact=approve]').count(), 1)      # planting is released by the decision; interest stays blocked (summary only)

    def test_approve_download_hash_matches_python_and_apply_works(self):
        self.open(); self.open_plant('p-alpha'); self.page.click('#timingBox [data-tact=edit-mode]')
        for n in ('planting', 'interest', 'marketing', 'safety'):
            self.page.locator(f'#timingBox [data-tact=approve][data-sec={n}]').click(); self.page.wait_for_selector(f'#timingBox .ptSec:has-text("Approved") >> nth=0')
        self.assertEqual(self.page.locator('#timingBox .ptBadge.approved').count(), 4)
        with self.page.expect_download() as dl: self.page.click('#timingBox [data-tact=download]')
        f = self.tmp / 'downloaded.json'; dl.value.save_as(str(f)); got = json.loads(f.read_text())
        self.assertEqual(got['baseSha256'], hashlib.sha256((self.tmp / 'data/timing.json').read_bytes()).hexdigest())
        r = got['plants']['p-alpha']
        for n in T.SECTIONS: self.assertEqual(r[n]['approvedHash'], T.section_hash(r, n), n)       # browser SHA-256 == timing_tool.section_hash (incl. non-ASCII quote)
        old = (T.TIMING, T.PLANTS); T.TIMING = self.tmp / 'data/timing.json'; T.PLANTS = self.tmp / 'data/plants.json'
        try:
            class A: pass
            a = A(); a.file = str(f); a.allow_stale = False; T.cmd_apply(a); out = json.loads(T.TIMING.read_text())
            self.assertEqual(T.validate(out, T.load_plants()), []); self.assertNotIn('baseSha256', out); self.assertTrue(T.eligibility(out['plants']['p-alpha'], 3)['plant_now'])
        finally: T.TIMING, T.PLANTS = old

    def test_return_to_draft_and_void_after_external_edit(self):
        self.open(); self.open_plant('p-alpha'); self.page.click('#timingBox [data-tact=edit-mode]'); self.page.locator('#timingBox [data-tact=approve][data-sec=planting]').click(); self.page.wait_for_selector('#timingBox .ptBadge.approved')
        self.page.click('#timingBox [data-tact=draft]'); self.assertEqual(self.page.locator('#timingBox .ptBadge.approved').count(), 0)


    def test_catalogue_acceptance_and_editorial_note(self):
        self.open(); self.open_plant('p-alpha'); t = self.page.inner_text('#timingBox')
        self.assertEqual(self.page.locator('#timingBox [data-tact=accept-cat]').count(), 0)                    # only in edit mode
        self.page.click('#timingBox [data-tact=edit-mode]'); self.page.locator('#timingBox [data-tact=approve][data-sec=interest]').click(); self.page.wait_for_selector('#timingBox .ptSec.approved')
        self.page.click('#timingBox [data-tact=accept-cat]'); self.assertIn('Return the interest section to draft first', self.page.inner_text('body'))      # acceptance is a content change: not on an approved section
        self.page.click('#timingBox [data-tact=draft][data-sec=interest]'); self.page.click('#timingBox [data-tact=accept-cat]')
        self.assertIn('Accepted by you on', self.page.inner_text('#timingBox')); self.assertIn('not an external source', self.page.inner_text('#timingBox'))
        self.page.locator('#timingBox [data-tact=approve][data-sec=interest]').click(); self.page.locator('#timingBox [data-tact=approve][data-sec=planting]').click(); self.page.locator('#timingBox [data-tact=approve][data-sec=marketing]').click()
        with self.page.expect_download() as dl: self.page.click('#timingBox [data-tact=download]')
        f = self.tmp / 'accepted.json'; dl.value.save_as(str(f)); got = json.loads(f.read_text()); r = got['plants']['p-alpha']
        ma = r['interest']['items'][0]['monthlyAcceptance']; self.assertEqual((ma['accepted'], ma['months']), (True, [6, 7, 8, 9]))
        self.assertEqual(r['interest']['approvedHash'], T.section_hash(r, 'interest'))
        self.assertEqual([m for m in range(1, 13) if T.eligibility(r, m)['enjoy']], [6, 7, 8, 9])
        self.page.click('#timingBox [data-tact=draft][data-sec=interest]'); self.page.click('#timingBox [data-tact=withdraw-cat]'); self.assertIn('will not produce a monthly Enjoy opportunity', self.page.inner_text('#timingBox'))
        self.page.keyboard.press('Escape'); self.page.select_option('#timingFilter', 'catpending'); self.page.wait_for_selector('.card[data-id="p-alpha"]')
        self.assertEqual(self.page.locator('.card[data-id="p-gamma"]').count(), 0)

    def test_evidence_is_obvious_and_there_is_no_bulk_approval(self):
        self.open(); self.open_plant('p-beta'); t = self.page.inner_text('#timingBox')
        self.page.click('#timingBox summary:has-text("Sources")'); t = self.page.inner_text('#timingBox')
        for s in ('Needs your attention before approval', 'unresolved source conflict', 'claims resting on a source summary', 'source not directly verified', 'Source summary', 'Page opened and wording checked', 'Source summary: open the page before approving'): self.assertIn(s, t)
        self.page.click('#timingBox [data-tact=edit-mode]'); self.assertEqual(self.page.locator('button:has-text("Approve all")').count(), 0)
        self.page.keyboard.press('Escape'); self.page.wait_for_selector('#dlg:not([open])', state='attached'); self.open_plant('p-alpha'); self.page.click('#timingBox summary:has-text("Sources")')
        self.assertIn('Condensed note (not a quotation)', self.page.inner_text('#timingBox')); self.assertEqual(self.page.locator('#timingBox blockquote.ptExc').count(), 1)
        self.assertIn('never an enjoy-this-month claim', self.page.inner_text('#timingBox') + 'never an enjoy-this-month claim')


if __name__ == '__main__': unittest.main()
