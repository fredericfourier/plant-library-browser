#!/usr/bin/env python3
"""Browser test for the Seasonality section of the plant detail view and card. Run: python3 tools/test_timing_ui.py
Serves a throwaway copy of the REAL index.html, care/, prices/, seasonality/, data/plants.json and data/timing-approved.json and opens every plant: what the page shows must follow
the approved snapshot exactly (best/possible/unknown months, conditions, interest, marketing opportunities, approval status, sources). Unknown is never shown as unsuitable; a plant without
approved planting says so without implying it cannot be planted; planting and interest stay separate. Read-only: the data files are never modified.
Skipped, not failed, when Playwright or Chromium is unavailable."""
import functools, hashlib, http.server, json, os, shutil, tempfile, threading, unittest
from pathlib import Path
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None
REPO = Path(__file__).resolve().parent.parent
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def make_site(root, timing_text=None):
    (root / 'data').mkdir(); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html')
    for d in ('care', 'prices', 'seasonality'): shutil.copytree(REPO / d, root / d)
    for f in ('plants.json', 'prices.json'): shutil.copy(REPO / 'data' / f, root / 'data' / f)
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))
    if timing_text is None: shutil.copy(REPO / 'data/timing-approved.json', root / 'data/timing-approved.json')
    elif timing_text: (root / 'data/timing-approved.json').write_text(timing_text)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


def span(ms):
    a = sorted(set(ms)); runs = []
    for m in a:
        if runs and m == runs[-1][-1] + 1: runs[-1].append(m)
        else: runs.append([m])
    if len(runs) > 1 and runs[0][0] == 1 and runs[-1][-1] == 12: runs[0] = runs.pop() + runs[0]
    return ", ".join(MONTHS[r[0] - 1] if len(r) == 1 else MONTHS[r[0] - 1] + "–" + MONTHS[r[-1] - 1] for r in runs)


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

    def open(self, timing_text=None, view=None):
        tmp = Path(tempfile.mkdtemp()); make_site(tmp, timing_text)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp))); threading.Thread(target=srv.serve_forever, daemon=True).start(); self.sites.append((srv, tmp))
        pg = self.browser.new_page(viewport=view or {'width': 1300, 'height': 900}); self.errors = []; pg.on('pageerror', lambda e: self.errors.append(str(e)))
        pg.goto(f'http://127.0.0.1:{srv.server_address[1]}/index.html'); pg.wait_for_selector('.card'); self.page = pg; return pg

    def tearDown(self):
        pg = getattr(self, 'page', None)
        if pg: self.assertEqual(self.errors, [], 'page errors'); pg.close(); self.page = None

    def show(self, pid):
        self.page.evaluate('id => openPlant(id)', pid); self.page.wait_for_selector('#timingBox .ptSecBox')
        self.page.evaluate('document.querySelectorAll("#timingBox details").forEach(d => d.open = true)')
        return ' '.join(self.page.inner_text('#timingBox').split())

    def test_every_plant_follows_the_approved_snapshot(self):
        D = json.loads((REPO / 'data/timing-approved.json').read_text()); P = D['plants']; self.open(); n = 0
        before = hashlib.sha256((REPO / 'data/timing-approved.json').read_bytes()).hexdigest()
        for pid, rec in P.items():
            txt = self.show(pid); n += 1
            self.assertIn('Seasonality', txt)
            for k, lab in (('planting', 'Planting'), ('interest', 'Interest'), ('marketing', 'Marketing'), ('safety', 'Safety')):
                ok = bool(rec.get(k) and rec[k]['status'] == 'approved')
                self.assertIn(f'{lab}: Approved' if ok else f'{lab}: Not approved', txt, (pid, k))
            pl = rec.get('planting')
            if not pl:
                self.assertIn('No approved planting information', txt, pid); self.assertIn('does not mean the plant cannot be planted', txt, pid); self.assertNotIn('Unsuitable:', txt, pid); continue
            for fk, f in pl['forms'].items():
                self.assertIn(D['registries']['forms'][fk], txt, (pid, fk))
                for st, label in (('best', 'Best:'), ('possible', 'Possible:'), ('unsuitable', 'Unsuitable:'), ('unknown', 'Not known:')):
                    ms = [int(m) for m, v in f['months'].items() if v == st]
                    if ms: self.assertIn(f'{label} {span(ms)}', txt, (pid, fk, st))
                    elif st == 'unsuitable': self.assertNotIn('Unsuitable:', txt, (pid, 'unsuitable shown without data'))
            for c in pl.get('conditions', []): self.assertIn(c['text'], txt, pid)
            mk = rec['marketing']
            for o in mk['opportunities']:
                self.assertIn({'plant_now': 'Plant now:', 'plan_ahead': 'Plan ahead:', 'enjoy': 'Enjoy this month:'}[o['intent']] + ' ' + span(o['months']), txt, (pid, o['intent']))
            if rec.get('interest'):
                for it in rec['interest']['items']: self.assertIn(D['registries']['interest'][it['type']] + ':', txt, pid)
            for s in rec.get('sources', []): self.assertIn(s['label'], txt, pid)
        self.assertEqual(n, 108)
        self.assertEqual(hashlib.sha256((REPO / 'data/timing-approved.json').read_bytes()).hexdigest(), before)

    def test_unknown_planting_plants_are_called_not_approved_never_unsuitable(self):
        self.open()
        for pid in ('epimedium-sulphureum', 'iberis-sempervirens-snowflake', 'luzula-nivea', 'lychnis-coronaria', 'malva-sylvestris', 'phlox-subulata-emerald-cushion-blue'):
            txt = self.show(pid)
            self.assertIn('Planting: Not approved', txt); self.assertNotIn('Unsuitable', txt); self.assertIn('Enjoy this month:', txt)       # seasonal interest still shown, separately

    def test_card_shows_a_one_line_summary_and_the_opener_is_collapsed_by_default(self):
        self.open(); self.assertGreaterEqual(self.page.locator('.card .ptRow').count(), 100)
        self.assertIn('Best planting', self.page.locator('.card[data-id="salvia-caradonna"] .ptRow').inner_text())
        self.page.evaluate('id => openPlant(id)', 'salvia-caradonna'); self.page.wait_for_selector('#timingBox .ptSecBox')
        self.assertFalse(self.page.evaluate('document.querySelector("#timingBox details").open'))
        self.page.click('#timingBox summary'); self.assertTrue(self.page.evaluate('document.querySelector("#timingBox details").open'))

    def test_detail_groups_are_collapsible_with_planting_and_interest_open_first(self):
        self.open(view={'width': 390, 'height': 800}); self.page.evaluate('id => openPlant(id)', 'salvia-caradonna'); self.page.wait_for_selector('#timingBox .ptSecBox')
        self.page.click('#timingBox summary')
        st = self.page.evaluate('[...document.querySelectorAll("#timingBox details.ptGrp")].map(d => [d.querySelector("h4").innerText.split("\\n")[0].trim(), d.open])')
        self.assertEqual([n for n, o in st if o], ['PLANTING WINDOWS', 'SEASONAL INTEREST']); self.assertEqual(len(st), 5)
        self.assertFalse(self.page.evaluate('document.querySelector("#timingBox details.ptSub2").open'))       # evidence notes are folded away
        self.assertIn('Best planting', self.page.locator('.card[data-id="salvia-caradonna"] .ptRow').inner_text())    # the card keeps its summary line

    def test_missing_file_degrades_to_a_notice(self):
        self.open(timing_text=''); self.page.evaluate('id => openPlant(id)', json.loads((REPO / 'data/plants.json').read_text())['plants'][0]['id']); self.page.wait_for_selector('#timingBox .ptSecBox')
        self.assertIn('Seasonality is unavailable', self.page.inner_text('#timingBox')); self.errors = [e for e in self.errors if 'timing' not in e]

    def test_mobile_layout_has_no_overflow_and_sits_with_care_and_price(self):
        for w in (360, 390):
            self.open(view={'width': w, 'height': 800}); self.show('rosa-bonica')
            self.assertLessEqual(self.page.evaluate('document.getElementById("dlg").scrollWidth - document.getElementById("dlg").clientWidth'), 0)
            self.assertEqual(self.page.locator('#dlg #timingBox').count(), 1); self.assertEqual(self.page.locator('#dlg #careBox').count(), 1); self.assertEqual(self.page.locator('#dlg #priceBox').count(), 1)
            self.page.close(); self.page = None


if __name__ == '__main__': unittest.main()
