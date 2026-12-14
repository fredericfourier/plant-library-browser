#!/usr/bin/env python3
"""Tests for tools/care_tool.py and the committed data/care.json. Run: python3 tools/test_care_tool.py   (stdlib only)"""
import collections, copy, hashlib, json, os, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care_tool as T

REPO = Path(__file__).resolve().parent.parent
IDS = {p['id'] for p in json.loads((REPO / 'data/plants.json').read_text())['plants']}


def item(**kw):
    d = dict(id='x-1', task='cut_back', months=[3, 4], text='Cut back in spring.', source=dict(label='RHS plant profile', url='https://www.rhs.org.uk/x'), status='draft')
    d.update(kw); return d


def doc(items=(), general=()):
    return dict(schema='plant-care/2', general=list(general), plants={'salvia-caradonna': list(items)} if items else {})


def classify(it, timing='general', weather='none', keep=None):
    it['timing'], it['weather'] = timing, weather
    if keep: it['keep'] = keep
    it['timingApproval'] = dict(hash=T.timing_hash(it), on='2026-12-14', authorisation='Owner decisions of 2026-12-14 (test)'); return it


def approved_unclassified(**kw):
    it = item(**kw); it['status'] = 'approved'; it['approvedHash'] = T.content_hash(it); it['approvedOn'] = '2026-12-03'; return it


def approved(timing='general', weather='none', keep=None, **kw):
    return classify(approved_unclassified(**kw), timing, weather, keep)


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
        self.assertIn('plant-care/2', ' '.join(self.errs(dict(schema='plant-care/1', general=[], plants={}))))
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
        # and the approved care snapshot exporter (owner-authorised 2026-12-14), which carries approved, hash-valid, classified items only (tools/test_export_care.py)
        self.assertEqual(sorted(p.name for p in (REPO / 'tools').glob('*export*') if p.name not in ('export_timing.py', 'test_export_timing.py', 'export_care.py', 'test_export_care.py')), [])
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


ORIGINAL_APPROVALS_SHA256 = 'c52aa7c7c0774104e10bde7bceb075572cc027b2c6b8db1479a5b1f01e450f97'   # sha256(json.dumps(sorted (id, approvedHash))) of the 275 items before timing was added (2026-12-14)
ORIGINAL_WORDING_SHA256 = '11e306f1781dc17bbbb7ce848dd546f851e694c74db8360e951ba0110def6f80'      # same for (id, text)


class Timing(unittest.TestCase):
    def errs(self, d, strict=True): return T.validate(d, IDS, strict_timing=strict)

    def test_classification_does_not_change_the_wording_hash(self):
        a = approved_unclassified(); h = a['approvedHash']; classify(a, 'ongoing', 'none'); self.assertEqual(T.content_hash(a), h); self.assertEqual(a['approvedHash'], h)

    def test_valid_classified_item(self):
        for t in T.TIMINGS:
            for w in T.WEATHERS: self.assertEqual(self.errs(doc([approved(t, w)])), [], (t, w))

    def test_enums_are_enforced(self):
        self.assertIn('timing must be', ' '.join(self.errs(doc([dict(approved(), timing='evergreen')]))))
        self.assertIn('weather must be', ' '.join(self.errs(doc([dict(approved(), weather='rain')]))))

    def test_approved_item_without_classification_fails_check_but_not_apply(self):
        d = doc([approved_unclassified()])
        self.assertIn('no timing classification', ' '.join(self.errs(d)))
        self.assertEqual(self.errs(d, strict=False), [])
        self.assertFalse(T.timing_valid(approved_unclassified()))

    def test_classification_is_bound_to_wording_and_values(self):
        a = approved('ongoing'); self.assertTrue(T.timing_valid(a))
        for field, val in (('timing', 'general'), ('weather', 'check_suggested'), ('keep', ['x'])):
            b = copy.deepcopy(a); b[field] = val; self.assertFalse(T.timing_valid(b), field); self.assertIn('timingApproval does not match', ' '.join(self.errs(doc([b]))), field)
        b = copy.deepcopy(a); b['text'] = 'Edited wording.'                 # wording edited: both approvals are void
        self.assertFalse(T.timing_valid(b)); e = ' '.join(self.errs(doc([b]))); self.assertIn('does not match the content', e)

    def test_draft_may_carry_a_proposal_but_never_an_approval(self):
        self.assertEqual(self.errs(doc([item(timing='seasonal', weather='none')])), [])
        d = item(); d['timingApproval'] = dict(hash='a' * 64, on='2026-12-14', authorisation='x y z'); self.assertIn('draft must not carry timingApproval', ' '.join(self.errs(doc([d]))))

    def test_timing_approval_needs_authorisation_and_date(self):
        a = approved(); a['timingApproval']['authorisation'] = ''; self.assertIn('timingApproval needs', ' '.join(self.errs(doc([a]))))
        a = approved(); a['timingApproval']['on'] = 'today'; self.assertIn('timingApproval needs', ' '.join(self.errs(doc([a]))))

    def test_keep_must_be_a_list_of_phrases(self):
        self.assertIn('keep must be', ' '.join(self.errs(doc([dict(approved(), keep=[])]))))
        self.assertIn('keep must be', ' '.join(self.errs(doc([dict(approved(), keep='new plants')]))))

    # ---- the committed file ----
    def test_committed_file_has_275_classified_items_with_the_owner_counts(self):
        d = json.loads((REPO / 'data/care.json').read_text()); its = list(T.all_items(d).values())
        self.assertEqual((d['schema'], len(its)), ('plant-care/2', 275))
        self.assertTrue(all(T.timing_valid(i) for i in its))
        self.assertEqual(collections.Counter(i['timing'] for i in its), {'general': 133, 'seasonal': 94, 'ongoing': 37, 'condition': 11})
        self.assertEqual(collections.Counter(i['weather'] for i in its), {'none': 254, 'wording_conditional': 19, 'check_suggested': 2})   # no check_required record exists
        self.assertEqual(self.errs(d), [])

    def test_original_ids_wording_and_wording_approvals_are_unchanged(self):
        its = T.all_items(json.loads((REPO / 'data/care.json').read_text()))
        self.assertEqual(hashlib.sha256(json.dumps(sorted((i, it['approvedHash']) for i, it in its.items())).encode()).hexdigest(), ORIGINAL_APPROVALS_SHA256)
        self.assertEqual(hashlib.sha256(json.dumps(sorted((i, it['text']) for i, it in its.items()), ensure_ascii=False).encode()).hexdigest(), ORIGINAL_WORDING_SHA256)

    def test_record_matches_the_owner_decision_file_exactly(self):
        src = json.loads((REPO / 'data/care-source/care_timing_classification_2026-12-14.json').read_text()); its = T.all_items(json.loads((REPO / 'data/care.json').read_text()))
        self.assertEqual(len(src['records']), 275); self.assertEqual({r['careId'] for r in src['records']}, set(its))
        for r in src['records']:
            it = its[r['careId']]
            self.assertEqual((it['timing'], it['weather'], it.get('keep'), it['approvedHash']), (r['timing'], r['weather'], r.get('keep'), r['careHash']), r['careId'])

    def test_owner_decisions_d3_and_d4(self):
        its = T.all_items(json.loads((REPO / 'data/care.json').read_text()))
        for pid in ('geranium-macrorrhizum', 'geranium-nodosum', 'geranium-phaeum-samobor', 'geranium-psilostemon', 'geranium-rozanne', 'geranium-sanguineum-max-frei'):
            it = [i for i in json.loads((REPO / 'data/care.json').read_text())['plants'][pid] if i['text'].startswith('Cut off the flowered stems')]
            self.assertEqual([i['timing'] for i in it], ['ongoing'], pid); self.assertEqual(it[0]['timingApproval']['group'], 'D3')
        d4 = [i for i in its.values() if i.get('timingApproval', {}).get('group') == 'D4']
        self.assertEqual(len(d4), 12); self.assertTrue(all(i['timing'] == 'general' and i.get('keep') for i in d4))
        for i in d4: self.assertTrue(all(k.lower() in i['text'].lower() for k in i['keep']), i['id'])     # the phrases to preserve really are in the approved wording
        self.assertEqual(sum(1 for i in its.values() if i.get('keep')), 26)                                   # D4 (12) + the 14 further establishment notes (D4A)

    def test_owner_example_notes(self):
        d = json.loads((REPO / 'data/care.json').read_text())
        def one(pid, start): return [i for i in d['plants'][pid] if i['text'].startswith(start)][0]
        self.assertEqual(one('aquilegia-vulgaris-nora-barlow', 'Cut away any leaves spoilt')['timing'], 'condition')
        self.assertEqual(one('salvia-amistad', 'Snip off flower spikes')['timing'], 'ongoing')
        self.assertEqual(one('taxus-baccata-topiary', 'Clip as needed')['timing'], 'ongoing')
        self.assertEqual(one('alcea-rosea-halo-white', 'After flowering, cut back')['timing'], 'seasonal')      # D-G1
        self.assertEqual({one('penstemon-garnet', 'In cold areas')['weather'], one('verbena-bonariensis', 'Where winters are cold')['weather']}, {'check_suggested'})

    def test_no_months_were_invented(self):
        its = T.all_items(json.loads((REPO / 'data/care.json').read_text()))
        self.assertTrue(all(it['months'] == [] for it in its.values()))                                         # no care item has any approved month: the 94 seasonal notes stay held
        w = [T.publishing_window(it, None) for it in its.values() if it['timing'] == 'seasonal']
        self.assertEqual(collections.Counter(x['status'] for x in w), {'HOLD': 94})


class Windows(unittest.TestCase):
    """Reference publishing rule (tools/care_tool.publishing_window). The Control Centre applies the same rule to its pinned copies."""
    TIMING = json.loads((REPO / 'data/timing-approved.json').read_text())['plants']

    def w(self, it, pid=None): return T.publishing_window(it, self.TIMING.get(pid) if pid else None)

    def test_general_and_condition_need_no_window(self):
        for t in ('general', 'condition'): self.assertEqual(self.w(approved(t))['status'], 'READY')

    def test_unclassified_is_held(self):
        r = self.w(approved_unclassified()); self.assertEqual((r['status'], r['reason']), ('HOLD', 'no valid approved classification'))

    def test_seasonal_needs_its_own_approved_months_and_ignores_the_season_hint(self):
        self.assertEqual(self.w(approved('seasonal', months=[]))['status'], 'HOLD')
        self.assertEqual(self.w(approved('seasonal', months=[], season='spring'))['status'], 'HOLD')                        # the hint is not a window
        r = self.w(approved('seasonal', months=[3, 4])); self.assertEqual((r['status'], r['months']), ('READY', [3, 4]))

    def test_ongoing_uses_approved_interest_months_never_planting_or_flowering_substitutes(self):
        r = self.w(approved('ongoing'), 'salvia-amistad'); self.assertEqual((r['status'], r['months']), ('READY', [7, 8, 9, 10]))
        rec = copy.deepcopy(self.TIMING['salvia-amistad']); rec['planting'] = {'status': 'approved', 'forms': {'container': {'months': {str(m): ('best' if m in (3, 4) else 'unsuitable') for m in range(1, 13)}}}}
        self.assertEqual(T.publishing_window(approved('ongoing'), rec)['months'], [7, 8, 9, 10])                  # planting months in the record change nothing
        gone = copy.deepcopy(self.TIMING['salvia-amistad']); gone['interest']['status'] = 'draft'
        self.assertEqual(T.publishing_window(approved('ongoing'), gone)['status'], 'HOLD')                        # interest no longer approved: held, no fallback
        self.assertEqual(T.publishing_window(approved('ongoing'), None)['status'], 'HOLD')

    def test_committed_totals_ready_180_hold_95(self):
        d = json.loads((REPO / 'data/care.json').read_text()); got = collections.Counter(); holds = collections.Counter()
        for pid, items in d['plants'].items():
            for it in items:
                r = T.publishing_window(it, self.TIMING.get(pid)); got[r['status']] += 1
                if r['status'] == 'HOLD': holds[r['reason']] += 1
        self.assertEqual(dict(got), {'READY': 180, 'HOLD': 95}); self.assertEqual(dict(holds), {'seasonal: no approved months': 94, 'ongoing: no approved interest months': 1})

    def test_original_examples(self):
        d = json.loads((REPO / 'data/care.json').read_text())
        def win(pid, start): it = [i for i in d['plants'][pid] if i['text'].startswith(start)][0]; return T.publishing_window(it, self.TIMING.get(pid))
        self.assertEqual(win('aquilegia-vulgaris-nora-barlow', 'Cut away any leaves')['status'], 'READY')
        self.assertEqual(win('salvia-amistad', 'Snip off flower spikes')['months'], [7, 8, 9, 10])
        self.assertEqual(win('geranium-rozanne', 'Cut off the flowered stems')['months'], [6, 7, 8, 9])
        self.assertEqual(win('taxus-baccata-topiary', 'Clip as needed')['status'], 'HOLD')
        self.assertEqual(win('alcea-rosea-halo-white', 'After flowering, cut back')['status'], 'HOLD')


class Classify(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); (self.tmp / 'data').mkdir(); shutil.copy(REPO / 'data/plants.json', self.tmp / 'data/plants.json')
        self.old = (T.CARE, T.PLANTS); T.CARE = self.tmp / 'data/care.json'; T.PLANTS = self.tmp / 'data/plants.json'
        self.a = approved_unclassified(id='x-1', text='Deadhead as the flowers fade.', task='deadhead', months=[])
        self.d = doc([self.a, item(id='x-2')]); T.CARE.write_text(T.dump(self.d))

    def tearDown(self):
        T.CARE, self.old_plants = self.old[0], None; T.PLANTS = self.old[1]; shutil.rmtree(self.tmp, True)

    def run_classify(self, records, apply=True, auth='Owner decision of 2026-12-14 recorded in the test list.'):
        f = self.tmp / 'list.json'; f.write_text(json.dumps(dict(decidedOn='2026-12-14', records=records)))
        class A: pass
        a = A(); a.list = str(f); a.authorisation = auth; a.apply = apply; T.cmd_classify(a)

    def rec(self, **kw):
        r = dict(careId='x-1', plantId='salvia-caradonna', timing='ongoing', weather='none', careHash=self.a['approvedHash']); r.update(kw); return r

    def test_preview_writes_nothing_and_apply_writes_a_valid_approval(self):
        before = T.CARE.read_bytes(); self.run_classify([self.rec()], apply=False); self.assertEqual(T.CARE.read_bytes(), before)
        self.run_classify([self.rec(ownerDecisionGroup='D3')]); out = json.loads(T.CARE.read_text()); it = out['plants']['salvia-caradonna'][0]
        self.assertEqual((it['timing'], it['weather'], it['timingApproval']['group']), ('ongoing', 'none', 'D3')); self.assertTrue(T.timing_valid(it))
        self.assertEqual((it['text'], it['approvedHash']), (self.a['text'], self.a['approvedHash']))               # wording and its approval untouched
        self.assertEqual(out['plants']['salvia-caradonna'][1], json.loads(T.dump(self.d))['plants']['salvia-caradonna'][1])

    def test_refusals_write_nothing(self):
        before = T.CARE.read_bytes()
        for r, msg in ((self.rec(careId='nope'), 'unknown'), (self.rec(plantId='lavandula-hidcote'), 'belongs to'), (self.rec(careHash='0' * 64), 'approved again'), (self.rec(timing='x'), 'invalid timing'),
                       (self.rec(careId='x-2'), 'not approved'), (self.rec(keep=['not in the wording']), 'not in the approved wording'), (self.rec(keep=[]), 'keep must be')):
            with self.assertRaises(SystemExit) as c: self.run_classify([r])
            self.assertEqual(T.CARE.read_bytes(), before, msg)
        with self.assertRaises(SystemExit): self.run_classify([self.rec()], auth='ok')                              # authorisation must say who decided and where
        with self.assertRaises(SystemExit): self.run_classify([self.rec(), self.rec()])                             # listed twice

    def test_reclassifying_after_a_wording_change_requires_a_new_decision(self):
        self.run_classify([self.rec()]); d = json.loads(T.CARE.read_text()); it = d['plants']['salvia-caradonna'][0]
        it['text'] = 'Deadhead often.'; it['approvedHash'] = T.content_hash(it)                                      # wording approved again; the old classification no longer matches
        self.assertFalse(T.timing_valid(it)); T.CARE.write_text(T.dump(d))
        with self.assertRaises(SystemExit) as c: self.run_classify([self.rec()])
        self.assertIn('nothing written', str(c.exception))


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
            d['plants']['salvia-caradonna'].pop(0); it = d['plants']['salvia-caradonna'][0]; it['status'] = 'draft'; del it['approvedHash'], it['approvedOn'], it['timingApproval']
        self.apply(self.download(m)); out = json.loads(T.CARE.read_text()); self.assertEqual([i['status'] for i in out['plants']['salvia-caradonna']], ['draft'])


if __name__ == '__main__':
    unittest.main()
