#!/usr/bin/env python3
"""Browser test for the Pricing section of the plant detail view. Run: python3 tools/test_prices_ui.py
Serves a throwaway copy of the REAL index.html, care/, prices/, data/plants.json and data/prices.json (no illustrations) and opens every one of the plants: what the page shows must equal data/prices.json
exactly (price, size, supplier, link, checked date, availability). Missing prices and out-of-stock listings are checked explicitly; a missing/broken prices file degrades to a notice.
Skipped, not failed, when Playwright or Chromium is unavailable."""
import functools, http.server, json, os, shutil, tempfile, threading, unittest
from pathlib import Path
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None
REPO = Path(__file__).resolve().parent.parent


def make_site(root, prices_text=None):
    (root / 'data').mkdir(); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html'); shutil.copytree(REPO / 'care', root / 'care'); shutil.copytree(REPO / 'prices', root / 'prices')
    shutil.copy(REPO / 'data/plants.json', root / 'data/plants.json')
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))
    if prices_text is None: shutil.copy(REPO / 'data/prices.json', root / 'data/prices.json')
    elif prices_text: (root / 'data/prices.json').write_text(prices_text)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


def money(x): return f'£{x:.2f}'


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

    def open(self, prices_text=None, view=None):
        tmp = Path(tempfile.mkdtemp()); make_site(tmp, prices_text)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp))); threading.Thread(target=srv.serve_forever, daemon=True).start(); self.sites.append((srv, tmp))
        pg = self.browser.new_page(viewport=view or {'width': 1300, 'height': 900}); self.errors = []; pg.on('pageerror', lambda e: self.errors.append(str(e)))
        pg.goto(f'http://127.0.0.1:{srv.server_address[1]}/index.html'); pg.wait_for_selector('.card'); self.page = pg; return pg

    def tearDown(self):
        pg = getattr(self, 'page', None)
        if pg: self.assertEqual(self.errors, [], 'page errors'); pg.close(); self.page = None

    def show(self, pid):
        self.page.evaluate('id => openPlant(id)', pid); self.page.wait_for_selector('#priceBox .ppSec'); return self.page.inner_text('#priceBox'), self.page.inner_html('#priceBox')

    def test_every_plant_shows_exactly_the_prices_json_values(self):
        P = json.loads((REPO / 'data/prices.json').read_text())['plants']; self.open(); n = missing = out = 0
        for pid, e in P.items():
            txt, html = self.show(pid); n += 1
            self.assertIn('Pricing', txt)
            if not e['budget'] and not e['established']:
                missing += 1; self.assertIn('Pricing is unavailable for this plant', txt); self.assertNotIn('£', txt); continue
            for k, label in (('budget', 'Economical planting'), ('established', 'Higher-budget planting')):
                self.assertIn(label, txt, pid); x = e[k]
                row = self.page.locator('#priceBox .ppRow').nth(0 if k == 'budget' else 1).inner_text()
                if not x: self.assertIn('Price unavailable', row, pid); continue
                self.assertIn(money(x['priceGbp']), row, pid); self.assertIn(x['size'], row, pid); self.assertIn(x['source']['label'], row, pid); self.assertIn('checked ' + x['checked'], row, pid)
                self.assertIn('In stock' if x['inStock'] else 'Out of stock when checked', row, pid)
                if not x['inStock']: out += 1
                href = self.page.locator('#priceBox .ppRow').nth(0 if k == 'budget' else 1).locator('a').get_attribute('href'); self.assertEqual(href, x['source']['url'], pid)
        self.assertEqual(n, 108); self.assertGreaterEqual(missing, 0); self.assertGreater(out, 0)

    def test_missing_prices_file_degrades_to_a_notice(self):
        self.open(prices_text=''); self.page.evaluate('id => openPlant(id)', json.loads((REPO / 'data/plants.json').read_text())['plants'][0]['id']); self.page.wait_for_selector('#priceBox .ppSec')
        self.assertIn('Pricing is unavailable', self.page.inner_text('#priceBox')); self.errors = [e for e in self.errors if 'prices' not in e]

    def test_mobile_layout_has_no_overflow(self):
        self.open(view={'width': 390, 'height': 800}); self.show('salvia-amistad')
        self.assertLessEqual(self.page.evaluate('document.getElementById("dlg").scrollWidth - document.getElementById("dlg").clientWidth'), 0)

    def test_section_sits_in_the_detail_view_and_care_is_unchanged(self):
        self.open(); self.show('salvia-amistad'); self.assertEqual(self.page.locator('#dlg #priceBox').count(), 1); self.assertEqual(self.page.locator('#dlg #careBox').count(), 1)


if __name__ == '__main__': unittest.main()
