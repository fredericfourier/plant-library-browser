#!/usr/bin/env python3
"""Browser test for the ?plant=<id> deep link. Run: python3 tools/test_plant_deeplink.py
Serves a throwaway copy of the REAL index.html and data. A known id opens that plant's card (same dialog as clicking it); unknown ids, empty values and no parameter leave the
normal front page; ?editorial=1 combined with ?plant= still works. Skipped when Playwright or Chromium is unavailable."""
import functools, http.server, json, os, shutil, tempfile, threading, unittest
from pathlib import Path
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None
REPO = Path(__file__).resolve().parent.parent


def make_site(root):
    (root / 'data').mkdir(); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html')
    for d in ('care', 'prices', 'seasonality'): shutil.copytree(REPO / d, root / d)
    for f in ('plants.json', 'prices.json', 'timing-approved.json'):
        if (REPO / 'data' / f).exists(): shutil.copy(REPO / 'data' / f, root / 'data' / f)
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


@unittest.skipIf(sync_playwright is None, 'playwright not installed')
class DeepLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cands = [os.environ.get('CHROMIUM_EXE'), '/opt/pw-browsers/chromium'] + [str(c) for c in sorted(Path('/opt/pw-browsers').glob('chromium-*/chrome-linux*/chrome'))]
            exe = next((c for c in cands if c and Path(c).is_file()), None)
            cls.browser = cls.pw.chromium.launch(executable_path=exe) if exe else cls.pw.chromium.launch()
        except Exception as e:  # pragma: no cover
            cls.pw.stop(); raise unittest.SkipTest(f'chromium unavailable: {e}')
        cls.tmp = Path(tempfile.mkdtemp()); make_site(cls.tmp)
        cls.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(cls.tmp)))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.plants = json.loads((REPO / 'data/plants.json').read_text())['plants']

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop(); cls.srv.shutdown(); shutil.rmtree(cls.tmp, True)

    def open(self, query):
        pg = self.browser.new_page(viewport={'width': 1300, 'height': 900}); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto(f'http://127.0.0.1:{self.srv.server_address[1]}/index.html{query}'); pg.wait_for_selector('.card')
        pg.wait_for_timeout(300); self.addCleanup(pg.close); self.assertEqual(errs, []); return pg

    def is_open(self, pg): return pg.evaluate('document.querySelector("#dlg").open')

    def test_known_id_opens_card_for_every_plant(self):
        for p in self.plants:
            pg = self.open('?plant=' + p['id']); self.assertTrue(self.is_open(pg), p['id'])
            self.assertEqual(pg.evaluate('document.querySelector("#dlg").dataset.plantId'), p['id'])
            self.assertEqual(pg.inner_text('#title').strip(), p['botanicalName']); pg.close()

    def test_same_card_as_clicking(self):
        pid = self.plants[0]['id']; a = self.open('?plant=' + pid); b = self.open('')
        b.evaluate('id => document.querySelector(\'.card[data-id="\'+id+\'"]\').click()', pid); b.wait_for_timeout(200)
        self.assertEqual(a.inner_text('#title'), b.inner_text('#title')); self.assertEqual(a.inner_text('#common'), b.inner_text('#common'))
        self.assertEqual(a.evaluate('document.querySelector("#dlg").dataset.plantId'), b.evaluate('document.querySelector("#dlg").dataset.plantId'))

    def test_unknown_or_empty_falls_back_to_front_page(self):
        for q in ('', '?plant=', '?plant=no-such-plant', '?plant=%3Cscript%3E', '?other=1'):
            pg = self.open(q); self.assertFalse(self.is_open(pg), q); self.assertGreater(pg.locator('.card').count(), 50, q); pg.close()

    def test_editorial_mode_unaffected(self):
        pid = self.plants[0]['id']
        pg = self.open('?editorial=1&plant=' + pid); self.assertTrue(self.is_open(pg))
        pg2 = self.open('?editorial=1'); self.assertFalse(self.is_open(pg2))


if __name__ == '__main__': unittest.main()
