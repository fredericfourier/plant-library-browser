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
    ok.update(timing='general', weather='none', keep=['in spring']); ok['timingApproval'] = {'hash': T.timing_hash(ok), 'on': '2026-12-14', 'authorisation': 'test fixture classification'}
    bad = it('p-gamma-bad', text='Tampered after approval.', status='approved', approvedOn='2026-12-01', approvedHash='0' * 64)
    return dict(schema='plant-care/2', updated='2026-12-01', general=[], plants={
        'p-alpha': [it('p-alpha-1', season='summer', flags=['SEASON_NOT_IN_SOURCE_QUOTE'])],      # draft with a flag: needs attention
        'p-beta': [ok, it('p-beta-2')],                                                           # approved + draft
        'p-gamma': [bad]})                                                                        # approval does not match the content: void


def make_site(root, snaps=None, care=True, conflict=False, raw=None):
    (root / 'data/engine').mkdir(parents=True); (root / 'assets/plant-watercolours').mkdir(parents=True)
    shutil.copy(REPO / 'index.html', root / 'index.html'); shutil.copytree(REPO / 'care', root / 'care')
    plants = [dict(id=i, botanicalName=f'Plantus {i[2:]}', commonName=i[2:], type='perennial', heightCm=60, spreadCm=40, light=['full_sun'], description='d') for i in IDS]
    (root / 'data/plants.json').write_text(json.dumps(dict(schemaVersion=8, updated='2026-12-01', catalogue=dict(version='t', sharedDataSha256=CAT), plants=plants)))
    (root / 'data/botanical-verification.json').write_text(json.dumps(dict(plants={}))); (root / 'data/additions.json').write_text(json.dumps(dict(batches=[])))
    (root / 'assets/plant-watercolours/manifest.json').write_text(json.dumps(dict(schemaVersion=1, assets={})))
    if care:
        cd = care_doc()
        if conflict: cd['plants']['p-delta'] = [dict(id='p-delta-1', task='stake', months=[], season='spring', text='May need support; put it in place in spring.', source=dict(label='RHS growing guide', url='https://www.rhs.org.uk/y'), status='draft', flags=['STAKING_CONFLICT_CATALOGUE_FALSE', 'CATALOGUE_STAKING_PROVISIONAL'])]
        (root / 'data/care.json').write_text(T.dump(cd))
    for name, text in (raw or {}).items(): (root / f'data/engine/{name}.json').write_text(text)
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

    def open(self, snaps=None, care=True, view=None, conflict=False, raw=None, editorial=True):
        tmp = Path(tempfile.mkdtemp()); make_site(tmp, snaps, care, conflict, raw)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp))); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.sites.append((srv, tmp)); self.tmp = tmp
        pg = self.browser.new_page(viewport=view or {'width': 1300, 'height': 900}, accept_downloads=True); self.errors = []
        pg.on('pageerror', lambda e: self.errors.append(str(e))); self.base = f'http://127.0.0.1:{srv.server_address[1]}/index.html'; pg.goto(self.base + ('?editorial=1' if editorial else '')); pg.wait_for_selector('.card'); self.page = pg; return pg

    def tearDown(self):
        pg = getattr(self, 'page', None)
        if pg: self.assertEqual(self.errors, [], 'page errors'); pg.close()

    def names(self): return sorted(self.page.eval_on_selector_all('.card .bot', 'e=>e.map(x=>x.textContent)'))

    def dots(self, pid):
        return self.page.eval_on_selector_all(f'.card[data-id="{pid}"] .pcEg', 'e=>e.map(x=>x.getAttribute("aria-label"))')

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

    def test_live_same_build_record_shows_preview_result_labelled(self):
        tree = 'e' * 40
        rec = dict(schema='engine-same-build/1', environment='live', sameAs='preview', verifiedOn='2026-12-13', live=dict(commit='a' * 40, tree=tree), preview=dict(commit='b' * 40, tree=tree), evidence=[])
        self.open({'preview': snapshot('preview')}, raw={'live-same-build': json.dumps(rec)})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Eligible', 'Live engine: Eligible'])
        self.open_plant('p-alpha'); txt = self.page.inner_text('#careBox')
        self.assertIn('Same build as Preview', txt); self.assertNotIn('No Live snapshot', txt); self.assertNotIn('Live engine: Unknown', txt)

    def test_live_same_build_record_ignored_when_trees_differ_or_preview_missing(self):
        rec = dict(schema='engine-same-build/1', environment='live', sameAs='preview', verifiedOn='2026-12-13', live=dict(commit='a' * 40, tree='e' * 40), preview=dict(commit='b' * 40, tree='f' * 40), evidence=[])
        self.open({'preview': snapshot('preview')}, raw={'live-same-build': json.dumps(rec)})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Eligible', 'Live engine: Unknown'])
        rec['preview']['tree'] = 'e' * 40
        self.open(None, raw={'live-same-build': json.dumps(rec)})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Unknown', 'Live engine: Unknown'])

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

    def test_card_indicator_is_labelled_and_tooltip_explains(self):
        self.open({'preview': snapshot('preview'), 'live': snapshot('live')})
        eg = self.page.locator('.card[data-id="p-beta"] .pcEg'); self.assertEqual(eg.all_inner_texts(), ['Preview', 'Live'])      # words, not letters
        tip = eg.first.get_attribute('title'); self.assertIn('Eligible in some conditions (7 of 9 conditions)', tip); self.assertIn('Snapshot ' + stamp(1)[:10], tip); self.assertIn('commit c425302', tip)
        self.assertIn('not guaranteed to appear in a design', tip)
        dots = self.page.eval_on_selector_all('.card[data-id="p-alpha"] .pcDot, .card[data-id="p-beta"] .pcDot, .card[data-id="p-gamma"] .pcDot, .card[data-id="p-eps"] .pcDot', 'e=>e.map(x=>x.className)')
        self.assertEqual(len(set(dots)), 4)   # eligible, some conditions, not eligible, unknown look different (shape as well as colour)

    def test_malformed_and_empty_snapshot_files_show_unknown(self):
        self.open(raw={'preview': 'not json {', 'live': ''})
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Unknown', 'Live engine: Unknown']); self.open_plant('p-alpha'); self.assertIn('could not be read', self.page.inner_text('#careBox'))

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
            self.assertEqual(T.validate(out, set(IDS), strict_timing=False), []); self.assertNotIn('baseSha256', out)
        finally: T.CARE, T.PLANTS = old; T.plant_ids = real

    # ---- editor: season hint vs months ----
    def edit_first(self, pid, idx=0):
        self.open_plant(pid); self.page.click('#careBox [data-act=edit-mode]'); self.page.locator('#careBox [data-act=edit]').nth(idx).click()

    def test_season_hint_and_months_never_combine_and_months_are_preserved(self):
        self.open(); self.edit_first('p-alpha')                                     # p-alpha-1: season summer, months empty
        sel = self.page.locator('#careForm select[name=season]'); self.assertEqual(sel.input_value(), 'summer'); self.assertFalse(sel.is_disabled())
        self.page.check('#careForm input[name=m][value="5"]'); self.assertTrue(sel.is_disabled()); self.assertEqual(sel.input_value(), '')   # choosing a month replaces the hint
        self.page.uncheck('#careForm input[name=m][value="5"]'); self.assertFalse(sel.is_disabled())
        self.page.check('#careForm input[name=m][value="5"]'); self.page.check('#careForm input[name=m][value="6"]'); self.page.click('#careBox [data-act=save]')
        txt = self.page.inner_text('#careBox'); self.assertIn('May–Jun', txt); self.assertNotIn('months not set', txt)
        self.page.click('#careBox [data-act=edit]'); self.assertEqual(self.page.eval_on_selector_all('#careForm input[name=m]:checked', 'e=>e.map(x=>+x.value)'), [5, 6])   # reopened with the same months
        self.assertTrue(self.page.locator('#careForm select[name=season]').is_disabled()); self.page.click('#careBox [data-act=cancel]')
        with self.page.expect_download() as dl: self.page.click('#careBox [data-act=download]')
        f = self.tmp / 'd.json'; dl.value.save_as(str(f)); it = json.loads(f.read_text())['plants']['p-alpha'][0]; self.assertEqual(it['months'], [5, 6]); self.assertNotIn('season', it)

    def test_saving_an_approved_item_without_changes_keeps_the_approval_and_its_months(self):
        self.open(); self.edit_first('p-beta')                                      # p-beta-ok: approved, months Mar-Apr
        self.assertEqual(self.page.eval_on_selector_all('#careForm input[name=m]:checked', 'e=>e.map(x=>+x.value)'), [3, 4])
        self.page.click('#careBox [data-act=save]'); self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 1); self.assertIn('Mar–Apr', self.page.inner_text('#careBox'))

    def test_editing_an_approved_item_keeps_its_classification_but_drops_the_classification_approval(self):
        self.open(); self.edit_first('p-beta')
        self.page.fill('#careForm textarea[name=text]', 'Mulch in early spring.'); self.page.click('#careBox [data-act=save]')
        with self.page.expect_download() as dl: self.page.click('#careBox [data-act=download]')
        f = self.tmp / 'cls.json'; dl.value.save_as(str(f)); it = json.loads(f.read_text())['plants']['p-beta'][0]
        self.assertEqual((it['timing'], it['weather'], it['keep']), ('general', 'none', ['in spring']))
        self.assertNotIn('timingApproval', it); self.assertEqual(it['status'], 'draft')

    # ---- approval integrity ----
    def test_editing_any_approved_field_voids_the_approval(self):
        edits = {'task': lambda pg: pg.select_option('#careForm select[name=task]', 'prune'), 'months': lambda pg: pg.check('#careForm input[name=m][value="9"]'),
                 'text': lambda pg: pg.fill('#careForm textarea[name=text]', 'Different wording.'), 'source name': lambda pg: pg.fill('#careForm input[name=label]', 'Another source'),
                 'source link': lambda pg: pg.fill('#careForm input[name=url]', 'https://example.org/other'), 'season hint': lambda pg: pg.select_option('#careForm select[name=season]', 'winter')}
        for field, do in edits.items():
            with self.subTest(field=field):
                if getattr(self, 'page', None): self.page.close(); self.page = None
                self.open(); self.edit_first('p-alpha')
                self.page.click('#careBox [data-act=cancel]'); self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
                self.page.click('#careBox [data-act=edit]'); do(self.page); self.page.click('#careBox [data-act=save]')
                self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 0, field); self.assertIn('Draft', self.page.inner_text('#careBox'))

    def test_download_apply_reload_keeps_valid_approvals_and_tampering_voids_them(self):
        self.open(); self.open_plant('p-alpha'); self.page.click('#careBox [data-act=edit-mode]'); self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
        with self.page.expect_download() as dl: self.page.click('#careBox [data-act=download]')
        f = self.tmp / 'dl.json'; dl.value.save_as(str(f))
        old = (T.CARE, T.PLANTS, T.plant_ids); T.CARE = self.tmp / 'data/care.json'; T.PLANTS = self.tmp / 'data/plants.json'; T.plant_ids = lambda: set(IDS)
        try:
            class A: pass
            a = A(); a.file = str(f); a.allow_stale = False; T.cmd_apply(a)
        finally: T.CARE, T.PLANTS, T.plant_ids = old
        self.page.evaluate('localStorage.clear()'); self.page.reload(); self.page.wait_for_selector('.card'); self.assertNotIn('unsaved', self.page.inner_text('#stats'))
        self.open_plant('p-alpha'); self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 1)                       # reload from the repository file: still approved
        doc = json.loads((self.tmp / 'data/care.json').read_text()); doc['plants']['p-alpha'][0]['text'] = 'Edited by hand after approval.'; (self.tmp / 'data/care.json').write_text(json.dumps(doc))
        self.page.evaluate('localStorage.clear()'); self.page.reload(); self.page.wait_for_selector('.card'); self.open_plant('p-alpha')
        self.assertIn('Approval void: edited', self.page.inner_text('#careBox')); self.assertEqual(self.page.locator('#careBox .pcBadge.approved').count(), 0)
        self.assertEqual(self.page.inner_text('.card[data-id="p-alpha"] .pcCare'), 'Care 1 · 1 draft')                                  # a void approval counts as a draft

    # ---- conflicts cannot be approved by accident ----
    def test_catalogue_conflict_blocks_approval_until_resolved(self):
        self.open(conflict=True); self.open_plant('p-delta'); self.page.click('#careBox [data-act=edit-mode]')
        self.assertIn('Conflicts with the catalogue staking flag', self.page.inner_text('#careBox')); self.assertIn('Catalogue staking value is provisional', self.page.inner_text('#careBox'))
        self.assertEqual(self.page.locator('#careBox [data-act=approve]').count(), 0); self.assertTrue(self.page.locator('#careBox button:has-text("Approve")').is_disabled())
        self.assertIn('Cannot be approved yet', self.page.inner_text('#careBox'))
        self.page.click('#careBox [data-act=edit]'); self.page.click('#careBox [data-act=save]')                                 # saving without resolving keeps the block
        self.assertEqual(self.page.locator('#careBox [data-act=approve]').count(), 0)
        self.page.click('#careBox [data-act=edit]'); self.page.check('#careForm input[name=resolved]'); self.page.click('#careBox [data-act=save]')
        self.assertNotIn('Conflicts with the catalogue', self.page.inner_text('#careBox')); self.assertIn('Catalogue staking value is provisional', self.page.inner_text('#careBox'))   # only the blocking flag is cleared
        self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')

    def test_review_flags_visible_and_approval_only_per_item(self):
        self.open(conflict=True); self.page.click('#careReviewBtn'); self.page.wait_for_selector('#careList .pcItem')
        self.assertIn('Season not in the source quote', self.page.inner_text('#careList')); self.assertIn('Conflicts with the catalogue staking flag', self.page.inner_text('#careList'))
        self.assertTrue(self.page.locator('#careList .pcFlag[title]').first.get_attribute('title'))                               # each flag explains itself
        self.page.click('#careDlg [data-act=edit-mode]'); n = self.page.locator('#careList .pcItem').count()
        self.assertEqual(self.page.locator('#careList [data-act=approve]').count() + self.page.locator('#careList button:disabled').count(), n)
        self.assertEqual(self.page.locator('#careDlg button', has_text='all').count(), 0)

    # ---- mobile ----
    def test_mobile_editor_and_review_fit_the_screen(self):
        pg = self.open(view={'width': 360, 'height': 780}, conflict=True); self.open_plant('p-alpha'); pg.click('#careBox [data-act=edit-mode]'); pg.click('#careBox [data-act=edit]')
        inside = "[...document.querySelectorAll('%s')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&(r.right>%d||r.left<0)}).map(e=>e.tagName+'.'+e.className)"
        self.assertEqual(pg.evaluate(inside % ('#dlg *', 361)), [])
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('#careForm button, #careForm select, #careForm .pcMonths label')].filter(e=>e.getBoundingClientRect().height<30).length"), 0)
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('#careForm .pcBtn')].filter(e=>e.getBoundingClientRect().height<36).length"), 0)
        pg.click('#careBox [data-act=cancel]'); pg.keyboard.press('Escape'); pg.click('#careReviewBtn'); pg.wait_for_selector('#careList .pcItem'); pg.click('#careDlg [data-act=edit-mode]')
        self.assertEqual(pg.evaluate(inside % ('#careDlg *', 361)), []); self.assertLessEqual(pg.evaluate('document.documentElement.scrollWidth'), 361)
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('#careDlg .pcItem, #careDlg p')].filter(e=>e.scrollWidth>e.clientWidth+1).length"), 0)       # no text overflow
        pg.screenshot(path=str(self.tmp / 'mobile-review.png'))

    # ---- public view: approved care only ----
    DRAFT_TEXTS = ('Cut back after flowering.', 'Tampered after approval.', 'May need support; put it in place in spring.')

    def public_html(self): return self.page.evaluate('document.documentElement.outerHTML')

    def test_public_detail_never_renders_draft_text_sources_or_flags(self):
        self.open(conflict=True, editorial=False)
        for pid in IDS:
            self.open_plant(pid); box = self.page.inner_html('#careBox'); self.page.keyboard.press('Escape')
            for t in self.DRAFT_TEXTS + ('rhs.org.uk/y', 'RHS growing guide', 'Season not in the source quote', 'Conflicts with the catalogue', 'Draft', 'Approval void', 'flag'): self.assertNotIn(t, box, (pid, t))
            for t in ('data-act', 'careForm', 'pcFlag', 'pcBadge'): self.assertNotIn(t, box, (pid, t))
        html = self.public_html()
        for t in self.DRAFT_TEXTS + ('rhs.org.uk/y', 'RHS growing guide'): self.assertNotIn(t, html, t)                    # nowhere in the page, not only in the care box
        self.assertEqual(self.page.locator('.pcCare, #careFilter, #careReviewBtn, #careDlg, [data-act=edit-mode], [data-act=download]').count(), 0)
        self.assertNotIn('draft', self.page.inner_text('#stats').lower()); self.assertNotIn('care for', self.page.inner_text('#stats'))

    def test_public_detail_shows_approved_records_and_a_neutral_message_otherwise(self):
        self.open(editorial=False); self.open_plant('p-beta'); txt = self.page.inner_text('#careBox')
        for s in ('Mulching', 'Mar–Apr', 'Mulch in spring.', 'RHS plant profile'): self.assertIn(s, txt)
        self.assertNotIn('Care guidance is being reviewed.', txt); self.assertEqual(self.page.locator('#careBox .pcItem').count(), 1)       # only the approved one of its two items
        self.assertEqual(self.page.get_attribute('#careBox a[href^="https://www.rhs.org.uk"]', 'href'), 'https://www.rhs.org.uk/x')
        for pid in ('p-alpha', 'p-gamma', 'p-delta', 'p-eps'):                                                                         # draft only, void approval, no items, no record
            self.page.keyboard.press('Escape'); self.open_plant(pid); t = self.page.inner_text('#careBox'); self.assertIn('Care guidance is being reviewed.', t, pid)
            self.assertNotIn('no maintenance', t.lower()); self.assertNotIn('no care', t.lower()); self.assertEqual(self.page.locator('#careBox .pcItem').count(), 0, pid)

    def test_public_view_without_a_care_file_is_neutral(self):
        self.open(care=False, editorial=False); self.open_plant('p-alpha'); self.assertIn('Care guidance is being reviewed.', self.page.inner_text('#careBox'))

    def test_public_view_ignores_unsaved_local_edits_and_keeps_engine_controls(self):
        self.open(snaps={'preview': snapshot('preview')}); self.open_plant('p-alpha'); self.page.click('#careBox [data-act=edit-mode]'); self.page.click('#careBox [data-act=approve]'); self.page.wait_for_selector('#careBox .pcBadge.approved')
        self.page.goto(self.base); self.page.wait_for_selector('.card'); self.open_plant('p-alpha')                                        # same browser, public address
        self.assertIn('Care guidance is being reviewed.', self.page.inner_text('#careBox')); self.assertNotIn('Cut back after flowering.', self.page.inner_html('#careBox'))
        self.assertEqual(self.dots('p-alpha'), ['Preview engine: Eligible', 'Live engine: Unknown']); self.assertEqual(self.page.locator('#engineFilter').count(), 1)
        self.page.goto(self.base + '?editorial=1'); self.page.wait_for_selector('.card'); self.assertIn('unsaved care edits', self.page.inner_text('#stats'))   # the editor's edit is still there

    def test_editorial_view_still_exposes_every_draft_and_all_workflows(self):
        self.open(conflict=True); self.assertIn('EDITORIAL MODE', self.page.inner_text('.controlPanel'))
        self.page.click('#careReviewBtn'); self.page.wait_for_selector('#careList .pcItem'); self.page.select_option('#careView', 'drafts')
        t = self.page.inner_text('#careList')
        for s in ('Cut back after flowering.', 'Tampered after approval.', 'May need support; put it in place in spring.', 'Season not in the source quote'): self.assertIn(s, t)
        self.assertEqual(self.page.locator('#careList .pcItem').count(), 4)                         # non-approved: alpha-1, beta-2, gamma (void), delta-1
        self.assertIn('need attention', self.page.inner_text('#careSum'))
        self.page.click('#careDlg [data-act=edit-mode]'); self.assertGreater(self.page.locator('#careList [data-act=approve]').count(), 0)

    def test_real_data_public_view_hides_all_216_drafts_and_editorial_view_shows_them(self):
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(REPO))); threading.Thread(target=srv.serve_forever, daemon=True).start(); self.sites.append((srv, self.tmp if hasattr(self, 'tmp') else Path(tempfile.mkdtemp())))
        base = f'http://127.0.0.1:{srv.server_address[1]}/index.html'; care = json.loads((REPO / 'data/care.json').read_text())
        texts = {i['text'] for v in care['plants'].values() for i in v if i['status'] == 'draft'}; self.assertGreaterEqual(len(texts), 150)
        pg = self.browser.new_page(viewport={'width': 1280, 'height': 900}); self.errors = []; pg.on('pageerror', lambda e: self.errors.append(str(e))); self.page = pg
        pg.goto(base); pg.wait_for_selector('.card'); pg.wait_for_timeout(500); html = pg.evaluate('document.documentElement.outerHTML')
        self.assertEqual([t for t in texts if t in html], [])
        pg.click('.card[data-id="salvia-caradonna"] .bot'); pg.wait_for_selector('#careBox .pcSec')
        self.assertIn('Care guidance is being reviewed.', pg.inner_text('#careBox')); html = pg.evaluate('document.documentElement.outerHTML'); self.assertEqual([t for t in texts if t in html], [])
        self.assertEqual(pg.locator('.pcCare').count(), 0)
        pg.goto(base + '?editorial=1'); pg.wait_for_selector('.card'); pg.wait_for_timeout(500); pg.click('#careReviewBtn'); pg.wait_for_selector('#careList .pcItem'); self.assertIn('216 items: 0 approved, 216 draft', pg.inner_text('#careSum'))
        pg.select_option('#careView', 'drafts'); self.assertEqual(pg.locator('#careList .pcItem').count(), 216)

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

