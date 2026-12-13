#!/usr/bin/env python3
"""Tests for tools/care_tool.py and the committed data/care.json. Run: python3 tools/test_care_tool.py   (stdlib only)"""
import copy, hashlib, json, os, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care_tool as T

REPO = Path(__file__).resolve().parent.parent
IDS = {p['id'] for p in json.loads((REPO / 'data/plants.json').read_text())['plants']}


def item(**kw):
    d = dict(id='x-1', task='cut_back', months=[3, 4], text='Cut back in spring.', source=dict(label='RHS plant profile', url='https://www.rhs.org.uk/x'), status='draft')
    d.update(kw); return d


def doc(items=(), general=()):
    return dict(schema='plant-care/1', general=list(general), plants={'salvia-caradonna': list(items)} if items else {})


def approved(**kw):
    it = item(**kw); it['status'] = 'approved'; it['approvedHash'] = T.content_hash(it); it['approvedOn'] = '2026-12-03'; return it


class Hash(unittest.TestCase):
    def test_vector(self):  # the browser test checks the same string from JavaScript
        h = hashlib.sha256('cut_back\n3,4\n\nCut back in spring.\nRHS plant profile\nhttps://www.rhs.org.uk/x'.encode()).hexdigest()
        self.assertEqual(T.content_hash(item()), h)

    def test_order_whitespace_unicode(self):
        self.assertEqual(T.content_hash(item(months=[4, 3])), T.content_hash(item()))
        self.assertEqual(T.content_hash(item(text='  Cut back in spring. ')), T.content_hash(item()))
        self.assertEqual(T.content_hash(item(text='Café')), T.content_hash(item(text='Café')))

    def test_every_customer_visible_field_is_hashed_but_not_flags_or_note(self):
        base = T.content_hash(item())
        for ch in (dict(task='prune'), dict(months=[3]), dict(season='spring'), dict(text='Different.'), dict(source=dict(label='Other', url='https://www.rhs.org.uk/x')),
                   dict(source=dict(label='RHS plant profile', url='https://example.org/'))):
            self.assertNotEqual(T.content_hash(item(**ch)), base, ch)
        self.assertEqual(T.content_hash(item(flags=['SAFETY_NOTE'])), base)
        self.assertEqual(T.content_hash(item(source=dict(label='RHS plant profile', url='https://www.rhs.org.uk/x', note='anchor'))), base)


class Validate(unittest.TestCase):
    def errs(self, d): return T.validate(d, IDS)

    def test_valid(self):
        self.assertEqual(self.errs(doc([item(), approved(id='x-2')], general=[item(id='g-1')])), [])

    def test_rejects(self):
        cases = {
            'duplicate care id': doc([item(), item()]),
            'task must be': doc([item(task='nope')]),
            'months must be': doc([item(months=[0])]),
            'months must be ': doc([item(months=[13])]),
            'months must be  ': doc([item(months=[3, 3])]),
            'months must be   ': doc([item(months=['3'])]),
            'text is required': doc([item(text='  ')]),
            'source.label is required': doc([item(source=dict(label='', url='https://a.b'))]),
            'http(s) link': doc([item(source=dict(label='RHS', url='javascript:alert(1)'))]),
            'status must be': doc([item(status='proposed')]),
            'needs approvedHash': doc([item(status='approved', approvedOn='2026-12-03')]),
            'needs approvedOn': doc([dict(approved(), approvedOn='yesterday')]),
            'must not carry': doc([item(approvedHash='a' * 64)]),
            'unknown field': doc([item(confidence=0.9)]),
            'season must be': doc([item(season='monsoon')]),
        }
        for want, d in cases.items():
            e = ' | '.join(self.errs(d)); self.assertIn(want.strip(), e, want)
        e = ' | '.join(self.errs(doc([item(season='spring', months=[3])]))); self.assertIn('season is only a hint', e)
        self.assertEqual(self.errs(doc([item(season='spring', months=[])])), [])
        it = approved(flags=['STAKING_CONFLICT_CATALOGUE_FALSE']); self.assertIn('unresolved catalogue conflict', ' '.join(self.errs(doc([it]))))
        self.assertEqual(self.errs(doc([approved(flags=['SAFETY_NOTE'])])), [])      # other flags do not block
        d = doc([approved()]); d['plants']['not-a-plant'] = [item(id='y-1')]; self.assertIn('unknown plant id', ' '.join(self.errs(d)))
        self.assertTrue(self.errs(dict(schema='x', general=[], plants={})))

    def test_edit_after_approval_is_detected(self):
        it = approved(); it['text'] = 'Changed after approval.'
        self.assertIn('does not match the content', ' '.join(self.errs(doc([it]))))
        it = approved(); it['months'] = [5]
        self.assertIn('does not match the content', ' '.join(self.errs(doc([it]))))


class ExportGate(unittest.TestCase):
    """No customer-facing export exists in this repository. approved_items is the only function a later export may use."""

    def test_only_valid_approved_items_pass(self):
        good = approved(id='ok'); void = approved(id='void'); void['text'] = 'edited after approval'; blocked = approved(id='blocked'); blocked['flags'] = ['STAKING_CONFLICT_CATALOGUE_FALSE']
        d = doc([item(id='draft'), good, void, blocked, item(id='flagged', flags=['SAFETY_NOTE'])], general=[approved(id='gen-ok'), item(id='gen-draft')])
        self.assertEqual(sorted(T.approved_items(d)), ['gen-ok', 'ok'])

    def test_committed_file_exports_nothing_unapproved(self):
        d = json.loads((REPO / 'data/care.json').read_text()); got = T.approved_items(d)
        self.assertTrue(all(i['status'] == 'approved' and i['approvedHash'] == T.content_hash(i) for i in got.values()))
        self.assertEqual(len(got), T.counts(d)['approved'])

    def test_nothing_else_publishes_care_data(self):
        for f in ('tools/build_illustrations_zip.py',): self.assertNotIn('care', (REPO / f).read_text().lower(), f)     # the downloadable ZIP carries no care data
        # the only exporters allowed are the timing snapshot exporter and its test (owner-approved 2026-12-13); none may touch care data
        self.assertEqual(sorted(p.name for p in (REPO / 'tools').glob('*export*') if p.name not in ('export_timing.py', 'test_export_timing.py')), [])
        self.assertNotIn('care', (REPO / 'tools/export_timing.py').read_text().lower().replace('care export', '').replace('export_care.py', ''))


# Items removed deliberately by the 2026-12-04 editorial audit (pure "no action needed" statements, one generic staking line, one duplicate).
REMOVED_BY_AUDIT_2026_12_04 = {
    'anemone-honorine-c32841', 'aster-little-carlow-f8b9cd', 'brunnera-jack-frost-8033dd', 'cerastium-tomentosum-c92f20',
    'echinacea-purpurea-18f549', 'gillenia-trifoliata-a83357', 'helleborus-hybridus-fdc695', 'luzula-nivea-2a132e',
    'malva-sylvestris-0aabe2', 'phlox-subulata-emerald-cushion-blue-a40060', 'rudbeckia-goldsturm-3c009f',
    'rudbeckia-goldsturm-6922be', 'stachys-byzantina-silver-carpet-0b8cf3', 'thalictrum-delavayi-74ddb8',
    # removed after the source verification of the same day (RHS silent / unsupported inference)
    'achillea-walther-funcke-1f3ac9', 'alchemilla-mollis-706c15',
}


class Committed(unittest.TestCase):
    def test_committed_file_is_valid(self):
        d = json.loads((REPO / 'data/care.json').read_text())
        self.assertEqual(T.validate(d, IDS), [])
        self.assertEqual(len(IDS), 108)

    def test_import_makes_216_drafts_for_81_plants_and_is_repeatable(self):
        tmp = Path(tempfile.mkdtemp()); (tmp / 'data').mkdir(); shutil.copy(REPO / 'data/plants.json', tmp / 'data/plants.json')
        old = (T.CARE, T.PLANTS); T.CARE = tmp / 'data/care.json'; T.PLANTS = tmp / 'data/plants.json'
        try:
            class A: csv = str(REPO / 'data/care-source/care_items_triage_2026-12-03.csv')
            T.cmd_import(A); d = json.loads(T.CARE.read_text()); c = T.counts(d)
            self.assertEqual((c['items'], c['plants_with_items'], c['draft'], c['approved'], c['general']), (216, 81, 216, 0, 0))
            first = T.CARE.read_bytes(); T.cmd_import(A); self.assertEqual(T.CARE.read_bytes(), first)   # importing again adds nothing
            # flagged records are kept, not dropped
            self.assertEqual(sum(1 for v in d['plants'].values() for i in v if i.get('flags')), c['flagged_drafts'])
            self.assertGreater(c['flagged_drafts'], 0)
            # the committed file still contains every imported id (edits change text, never ids), except items removed on purpose
            # by the 2026-12-04 editorial audit; any other missing id is a mistake
            committed = {i['id'] for v in json.loads((REPO / 'data/care.json').read_text())['plants'].values() for i in v}
            self.assertLessEqual({i['id'] for v in d['plants'].values() for i in v} - committed, REMOVED_BY_AUDIT_2026_12_04)
        finally:
            T.CARE, T.PLANTS = old; shutil.rmtree(tmp, True)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); (self.tmp / 'data').mkdir()
        shutil.copy(REPO / 'data/plants.json', self.tmp / 'data/plants.json')
        self.plants_before = (self.tmp / 'data/plants.json').read_bytes()
        self.old = (T.CARE, T.PLANTS); T.CARE = self.tmp / 'data/care.json'; T.PLANTS = self.tmp / 'data/plants.json'
        T.CARE.write_text(T.dump(doc([item(), approved(id='x-2', text='Mulch in spring.', task='mulch', months=[3])])))

    def tearDown(self):
        T.CARE, T.PLANTS = self.old; shutil.rmtree(self.tmp, True)

    def download(self, mutate, base='current'):
        d = json.loads(T.CARE.read_text()); mutate(d)
        d['baseSha256'] = hashlib.sha256(T.CARE.read_bytes()).hexdigest() if base == 'current' else base
        f = self.tmp / 'dl.json'; f.write_text(json.dumps(d)); return f

    def apply(self, f, stale=False):
        class A: pass
        a = A(); a.file = str(f); a.allow_stale = stale; T.cmd_apply(a)

    def test_apply_happy_path_and_plants_json_untouched(self):
        def m(d):
            it = d['plants']['salvia-caradonna'][0]; it['status'] = 'approved'; it['approvedOn'] = '2026-12-03'; it['approvedHash'] = T.content_hash(it)
        self.apply(self.download(m))
        out = json.loads(T.CARE.read_text()); self.assertEqual([i['status'] for i in out['plants']['salvia-caradonna']], ['approved', 'approved'])
        self.assertNotIn('baseSha256', out); self.assertEqual((self.tmp / 'data/plants.json').read_bytes(), self.plants_before)

    def test_reimport_never_touches_approved_items(self):
        tmp = Path(tempfile.mkdtemp()); (tmp / 'data').mkdir(); shutil.copy(REPO / 'data/plants.json', tmp / 'data/plants.json')
        old = (T.CARE, T.PLANTS); T.CARE = tmp / 'data/care.json'; T.PLANTS = tmp / 'data/plants.json'
        try:
            class A: csv = str(REPO / 'data/care-source/care_items_triage_2026-12-03.csv')
            T.cmd_import(A); d = json.loads(T.CARE.read_text()); it = d['plants']['salvia-caradonna'][0]
            if it.get('flags'): it['flags'] = [f for f in it['flags'] if f != 'STAKING_CONFLICT_CATALOGUE_FALSE']
            it['status'] = 'approved'; it['approvedOn'] = '2026-12-03'; it['approvedHash'] = T.content_hash(it); T.CARE.write_text(T.dump(d))
            T.cmd_import(A); again = json.loads(T.CARE.read_text()); self.assertEqual(again, json.loads(T.dump(d)))     # nothing overwritten, nothing duplicated
            self.assertEqual(T.counts(again)['approved'], 1)
        finally: T.CARE, T.PLANTS = old; shutil.rmtree(tmp, True)

    def test_stale_download_refused(self):
        with self.assertRaises(SystemExit) as c: self.apply(self.download(lambda d: None, base='0' * 64))
        self.assertIn('stale', str(c.exception))

    def test_invalid_download_refused_and_nothing_written(self):
        before = T.CARE.read_bytes()
        def m(d): d['plants']['salvia-caradonna'][1]['text'] = 'edited but still marked approved'
        with self.assertRaises(SystemExit): self.apply(self.download(m))
        self.assertEqual(T.CARE.read_bytes(), before)

    def test_removing_an_approved_item_is_refused(self):
        with self.assertRaises(SystemExit) as c: self.apply(self.download(lambda d: d['plants']['salvia-caradonna'].pop(1)))
        self.assertIn('approved item', str(c.exception))

    def test_draft_can_be_removed_and_approval_returned_to_draft(self):
        def m(d):
            d['plants']['salvia-caradonna'].pop(0); it = d['plants']['salvia-caradonna'][0]; it['status'] = 'draft'; del it['approvedHash'], it['approvedOn']
        self.apply(self.download(m)); out = json.loads(T.CARE.read_text()); self.assertEqual([i['status'] for i in out['plants']['salvia-caradonna']], ['draft'])


if __name__ == '__main__':
    unittest.main()
