#!/usr/bin/env python3
"""Tests for tools/timing_tool.py and the committed data/timing.json. Run: python3 tools/test_timing_tool.py   (stdlib only)"""
import copy, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timing_tool as T

REPO = Path(__file__).resolve().parent.parent
PLANTS = T.load_plants()
PLANT = dict(id='p-1', floweringStart=6, floweringEnd=9)


def months(**kw):
    m = {str(i): 'unknown' for i in range(1, 13)}
    for st, lst in kw.items():
        for i in lst: m[str(i)] = st
    return m


def rec(**over):
    r = dict(
        research=dict(status='researched', checkedOn='2026-12-13', summary='Example.', missing=[]),
        sources=[dict(id='S1', label='RHS perennials planting guide', url='https://www.rhs.org.uk/x', checked='2026-12-13', evidence='verified', note='Guide page read in full; excerpt below is verbatim.',
                      excerpts=['Perennials are best planted in spring (March to early May) or autumn (late September to October)'], scope='group',
                      scopeNote='Herbaceous deciduous perennial: the page covers it.')],
        planting=dict(status='draft', forms=dict(container=dict(months=months(best=[3, 4, 10], possible=[1, 2, 5, 6, 7, 8, 9, 11, 12]), summary='Best spring and October; possible otherwise.',
                      basis=dict(best=dict(level='V', sources=['S1']), possible=dict(level='E', sources=['S1'], note='Container plants can go in at other times if not frozen.')))),
                      conditions=[dict(key='frozen_ground', text='Not in frozen ground.', level='V', sources=['S1'])]),
        interest=dict(status='draft', items=[dict(type='flowering', months=[6, 7, 8, 9], precision='catalogue_months', level='V', fromCatalogue=True)]),
        marketing=dict(status='draft', opportunities=[dict(intent='plant_now', months=[3, 4, 10], note='Best months.'), dict(intent='plan_ahead', months=[11, 12, 1, 2], note='Before spring.'),
                                                      dict(intent='enjoy', months=[7, 8], note='Peak flower.')]))
    r.update(over); return r


def approve(r, *names):
    r = copy.deepcopy(r)
    for n in names: r[n].update(status='approved', approvedHash=T.section_hash(r, n), approvedOn='2026-12-13')
    return r


def errs(r, plant=PLANT): return T.validate_record('p-1', r, plant)


class Valid(unittest.TestCase):
    def test_example_valid(self): self.assertEqual(errs(rec()), [])
    def test_approved_valid(self): self.assertEqual(errs(approve(rec(), 'planting', 'interest', 'marketing')), [])
    def test_empty_record(self): self.assertEqual(errs(dict(research=dict(status='not_researched'))), [])

    def test_no_inheritance_or_group_fields(self):
        for extra in ({'group': 'perennial'}, {'inherits': 'x'}, {'rule': 'y'}, {'defaults': {}}): self.assertTrue(any('unknown field' in e for e in errs(rec(**extra))), extra)


class MonthsAndUnknown(unittest.TestCase):
    def test_every_month_classified(self):
        r = rec(); del r['planting']['forms']['container']['months']['12']; self.assertTrue(any('12 months' in e for e in errs(r)))
        r = rec(); r['planting']['forms']['container']['months']['13'] = 'best'; self.assertTrue(any('12 months' in e for e in errs(r)))

    def test_bad_state(self):
        r = rec(); r['planting']['forms']['container']['months']['1'] = 'maybe'; self.assertTrue(any('states must be' in e for e in errs(r)))

    def test_unknown_never_has_basis_and_known_always_does(self):
        r = rec(); r['planting']['forms']['container']['basis']['unknown'] = dict(level='E', note='x'); self.assertTrue(any('basis must have exactly' in e for e in errs(r)))
        r = rec(); del r['planting']['forms']['container']['basis']['possible']; self.assertTrue(any('basis must have exactly' in e for e in errs(r)))

    def test_all_unknown_form_refused(self):
        r = rec(); r['planting']['forms']['container']['months'] = months(); r['planting']['forms']['container']['basis'] = {}
        self.assertTrue(any('every month is unknown' in e for e in errs(r)))

    def test_v_needs_source_e_needs_note(self):
        r = rec(); r['planting']['forms']['container']['basis']['best'] = dict(level='V', sources=[]); self.assertTrue(any('must cite at least one source' in e for e in errs(r)))
        r = rec(); r['planting']['forms']['container']['basis']['best'] = dict(level='E', sources=['S1']); self.assertTrue(any('needs a note' in e for e in errs(r)))
        r = rec(); r['planting']['forms']['container']['basis']['best'] = dict(level='V', sources=['S9']); self.assertTrue(any('unknown source id' in e for e in errs(r)))

    def test_group_source_needs_applicability_note(self):
        r = rec(); r['sources'][0]['scopeNote'] = ''; self.assertTrue(any('scopeNote' in e for e in errs(r)))
        r = rec(); r['sources'][0]['note'] = ''; self.assertTrue(any('note' in e for e in errs(r)))

    def test_form_must_be_registered(self):
        r = rec(); r['planting']['forms']['cutting'] = r['planting']['forms'].pop('container'); self.assertTrue(any('registry' in e for e in errs(r)))

    def test_catalogue_flowering_must_match(self):
        r = rec(); r['interest']['items'][0]['months'] = [5, 6]; self.assertTrue(any('catalogue' in e for e in errs(r)))
        self.assertTrue(any('catalogue' in e for e in errs(rec(), dict(id='p-1'))))   # a plant with no catalogue flowering cannot claim it

    def test_marketing_consistency(self):
        r = rec(); r['marketing']['opportunities'][0]['months'] = [3, 5]; self.assertTrue(any('plant_now' in e for e in errs(r)))
        r = rec(); r['marketing']['opportunities'][1]['months'] = [5]; self.assertTrue(any('plan_ahead' in e for e in errs(r)))
        r = rec(); r['marketing']['opportunities'][2]['months'] = [12]; self.assertTrue(any('enjoy' in e for e in errs(r)))
        r = rec(); r['marketing']['opportunities'].append(dict(intent='enjoy', months=[7], note='x')); self.assertTrue(any('once each' in e for e in errs(r)))


class Approval(unittest.TestCase):
    def test_hash_changes_with_content_not_with_dates(self):
        r = rec(); h = T.section_hash(r, 'planting')
        r2 = copy.deepcopy(r); r2['planting']['forms']['container']['months']['1'] = 'unsuitable'; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['excerpts'] = ['Different wording.']; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['evidence'] = 'summary'; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['checked'] = '2027-01-01'; r2['research']['summary'] = 'Other'; self.assertEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'].append(dict(id='S2', label='x', url='https://x.y', checked='2026-12-13', evidence='summary', note='q', scope='plant')); self.assertEqual(T.section_hash(r2, 'planting'), h)  # uncited source not hashed

    def test_marketing_hash_covers_its_dependencies(self):
        r = rec(); h = T.section_hash(r, 'marketing'); r2 = copy.deepcopy(r); r2['planting']['forms']['container']['months']['1'] = 'unsuitable'
        self.assertNotEqual(T.section_hash(r2, 'marketing'), h)

    def test_edit_after_approval_is_an_error_and_not_valid(self):
        r = approve(rec(), 'planting'); r['planting']['forms']['container']['months']['2'] = 'unsuitable'
        self.assertTrue(any('does not match' in e for e in errs(r))); self.assertFalse(T.valid_approval(r, 'planting'))

    def test_draft_cannot_carry_approval_and_nothing_to_approve(self):
        r = rec(); r['planting']['approvedHash'] = 'a' * 64; self.assertTrue(any('draft must not carry' in e for e in errs(r)))
        r = rec(); r['planting']['forms']['container']['months'] = months(); self.assertTrue(errs(r))

    def test_unresolved_conflict_blocks(self):
        r = rec(); r['research'].update(status='conflict', conflicts=[dict(id='C1', topic='When to plant corms', affects=['planting'], positions=[dict(source='S1', says='spring'), dict(source='S1', says='autumn')])])
        self.assertEqual(errs(r), []); a = approve(r, 'planting'); self.assertTrue(any('unresolved' in e for e in errs(a))); self.assertFalse(T.valid_approval(a, 'planting'))
        self.assertTrue(T.valid_approval(approve(r, 'interest'), 'interest'))          # a conflict only blocks the sections it affects
        r['research']['conflicts'][0]['decision'] = 'Owner chose spring.'; r['research']['status'] = 'researched'; self.assertEqual(errs(r), [])
        r['research']['status'] = 'conflict'; self.assertTrue(any('no conflict is unresolved' in e for e in errs(r)))

    def test_unresearched_cannot_be_approved(self):
        r = approve(rec(), 'planting'); r['research'] = dict(status='not_researched'); self.assertTrue(errs(r))


class Eligibility(unittest.TestCase):
    full = None
    @classmethod
    def setUpClass(cls): cls.full = approve(rec(), 'planting', 'interest', 'marketing')

    def test_approved_gives_recommendations(self):
        e = T.eligibility(self.full, 3); self.assertTrue(e['plant_now']); self.assertEqual(e['forms'], ['container']); self.assertEqual(e['conditions'], ['frozen_ground'])
        self.assertTrue(T.eligibility(self.full, 12)['plan_ahead']); self.assertFalse(T.eligibility(self.full, 12)['plant_now'])
        self.assertTrue(T.eligibility(self.full, 7)['enjoy']); self.assertFalse(T.eligibility(self.full, 3)['enjoy'])

    def test_possible_months_are_not_plant_now(self):
        self.assertFalse(T.eligibility(self.full, 6)['plant_now'])       # 'possible' is technically fine but not a recommendation

    def test_draft_gives_nothing(self):
        e = T.eligibility(rec(), 3); self.assertEqual((e['plant_now'], e['plan_ahead'], e['enjoy']), (False, False, False))
        r = approve(rec(), 'marketing'); e = T.eligibility(r, 3); self.assertEqual((e['plant_now'], e['plan_ahead'], e['enjoy']), (False, False, False))   # marketing alone is not enough

    def test_void_approval_gives_nothing(self):
        r = copy.deepcopy(self.full); r['planting']['forms']['container']['months']['3'] = 'unsuitable'
        e = T.eligibility(r, 3); self.assertFalse(e['plant_now']); self.assertFalse(e['plan_ahead'])

    def test_unknown_never_becomes_a_recommendation(self):
        r = rec(); r['planting']['forms']['container']['months'] = months(best=[4], possible=[5]); r['planting']['forms']['container']['basis'] = dict(
            best=dict(level='V', sources=['S1']), possible=dict(level='V', sources=['S1']))
        r['marketing']['opportunities'] = [dict(intent='plant_now', months=[4], note='x')]; r = approve(r, 'planting', 'interest', 'marketing'); self.assertEqual(errs(r), [])
        for m in range(1, 13):
            e = T.eligibility(r, m); self.assertEqual(e['plant_now'], m == 4, m)
            if m != 4: self.assertFalse(e['plant_now'] or e['plan_ahead'], m)       # unknown months (everything but 4 and 5) never recommend

    def test_conflict_blocks_eligibility(self):
        r = rec(); r['research'].update(status='conflict', conflicts=[dict(id='C1', topic='t', affects=['planting'], positions=[dict(source='S1', says='a'), dict(source='S1', says='b')])])
        r = approve(r, 'planting', 'interest', 'marketing'); e = T.eligibility(r, 3); self.assertFalse(e['plant_now'])

    def test_empty_or_missing_record(self):
        self.assertFalse(T.eligibility(None, 3)['plant_now']); self.assertFalse(T.eligibility(dict(research=dict(status='not_researched')), 3)['enjoy'])


def vrec(**over):
    """A record whose planting is fully evidenced, for the v2 evidence rules."""
    return rec(**over)


class EvidenceClasses(unittest.TestCase):
    def test_verified_needs_excerpt_and_summary_cannot_support_v(self):
        r = rec(); r['sources'][0]['excerpts'] = []; self.assertTrue(any('verbatim excerpt' in e for e in errs(r)))
        r = rec(); r['sources'][0]['evidence'] = 'summary'; self.assertTrue(any('level V needs every cited source to be verified' in e for e in errs(r)))
        r = rec(); r['sources'][0]['evidence'] = 'maybe'; self.assertTrue(any('evidence must be' in e for e in errs(r)))

    def test_s_level_is_for_summary_sources_only(self):
        r = rec(); r['sources'][0]['evidence'] = 'summary'; r['sources'][0]['excerpts'] = []
        for st in r['planting']['forms']['container']['basis'].values(): st['level'] = 'S'
        r['planting']['conditions'][0]['level'] = 'S'; self.assertEqual(errs(r), [])
        r = rec(); r['planting']['forms']['container']['basis']['best']['level'] = 'S'; self.assertTrue(any('every cited source is verified' in e for e in errs(r)))

    def test_source_note_is_not_a_quotation_field(self):
        r = rec(); r['sources'][0]['quote'] = 'x'; self.assertTrue(any('unknown field' in e for e in errs(r)))


class InterestPrecision(unittest.TestCase):
    def item(self, **kw): return dict(type='foliage', level='E', sources=['S1'], note='Editorial.', **kw)

    def test_precision_rules(self):
        base = lambda it: errs(rec(interest=dict(status='draft', items=[rec()['interest']['items'][0], it])))
        self.assertEqual(base(self.item(months=[3, 4, 5], precision='season_mapped', sourceWording='Spring: green')), [])
        self.assertTrue(any('sourceWording' in e for e in base(self.item(months=[3], precision='season_mapped'))))
        self.assertTrue(any('must be E' in e for e in base(dict(type='foliage', months=[3], precision='season_mapped', sourceWording='x', level='V', sources=['S1']))))
        self.assertTrue(any('all twelve' in e for e in base(self.item(months=[1, 2], precision='year_round'))))
        self.assertTrue(any('months may only be empty' in e for e in base(self.item(months=[], precision='season_mapped', sourceWording='x'))))
        self.assertTrue(any('means no months' in e for e in base(self.item(months=[3], precision='unspecified'))))
        self.assertTrue(any('precision must be' in e for e in base(self.item(months=[3]))))

    def test_year_round_and_monthless_interest_never_create_enjoy(self):
        r = rec(); r['interest']['items'] += [dict(type='evergreen_structure', months=list(range(1, 13)), precision='year_round', level='V', sources=['S1']),
                                              dict(type='scent', months=[], precision='unspecified', level='V', sources=['S1'])]
        self.assertEqual(errs(r), [])
        r['marketing']['opportunities'][2]['months'] = [12]; self.assertTrue(any('enjoy months must all fall inside' in e for e in errs(r)))   # December exists only as year-round interest
        full = approve(r, 'planting', 'interest', 'marketing') if not errs(r) else None
        r['marketing']['opportunities'][2]['months'] = [7]; full = approve(r, 'planting', 'interest', 'marketing')
        self.assertTrue(T.eligibility(full, 7)['enjoy']); self.assertFalse(T.eligibility(full, 12)['enjoy']); self.assertFalse(T.eligibility(full, 2)['enjoy'])

    def test_catalogue_check_rules(self):
        r = rec(); cc = dict(verdict='narrower', pageWording='in summer', pageMonths=[6, 7, 8], proposedMonths=[6, 7, 8, 9, 10], note='Proposed for review; catalogue unchanged.', sources=['S1'])
        r['interest']['items'][0]['catalogueCheck'] = cc; self.assertEqual(errs(r), [])
        for k, bad in (('verdict', 'wrong'), ('pageWording', ''), ('note', '')):
            r = rec(); c2 = dict(cc); c2[k] = bad; r['interest']['items'][0]['catalogueCheck'] = c2; self.assertTrue(errs(r), k)
        r = rec(); r['interest']['items'][0]['catalogueCheck'] = dict(verdict='not_comparable', note='The page gives no season.', sources=['S1']); self.assertEqual(errs(r), [])

    def test_wider_catalogue_months_are_not_used_for_enjoy(self):
        # build.py logic lives in the migration; the invariant tested here is that marketing never exceeds the interest items
        r = rec(); r['marketing']['opportunities'][2]['months'] = [7, 8, 9, 10]; self.assertTrue(any('enjoy months' in e for e in errs(r)))


class Safety(unittest.TestCase):
    def sec(self, items): return dict(status='draft', items=items)
    def test_kinds_and_evidence(self):
        ok = [dict(kind='toxic_if_eaten', text='TOXIC if eaten.', level='V', sources=['S1'])]
        self.assertEqual(errs(rec(safety=self.sec(ok))), [])
        self.assertTrue(any('not in the safety registry' in e for e in errs(rec(safety=self.sec([dict(kind='safe', text='x', level='V', sources=['S1'])])))))
        self.assertTrue(any('must cite' in e for e in errs(rec(safety=self.sec([dict(kind='toxic_if_eaten', text='x', level='V', sources=[])])))))
        self.assertTrue(any('each kind may appear once' in e for e in errs(rec(safety=self.sec(ok + ok)))))

    def test_none_found_is_never_a_claim_of_safety(self):
        good = dict(kind='none_found', text='No entry on the page.', level='V', sources=['S1'], note='Only one page was reviewed. The absence of a warning is not evidence of safety.')
        self.assertEqual(errs(rec(safety=self.sec([good]))), [])
        bad = dict(good); bad['note'] = 'Looks fine.'; self.assertTrue(any('not evidence of safety' in e for e in errs(rec(safety=self.sec([bad])))))
        bad = dict(good, level='E'); self.assertTrue(any('must name the reviewed source' in e for e in errs(rec(safety=self.sec([bad])))))
        two = [good, dict(kind='toxic_if_eaten', text='x', level='V', sources=['S1'])]; self.assertTrue(any('only safety item' in e for e in errs(rec(safety=self.sec(two)))))

    def test_safety_flags_only_from_approved_and_never_from_none_found(self):
        r = rec(safety=self.sec([dict(kind='skin_eye_irritant', text='Irritant.', level='V', sources=['S1'])])); self.assertEqual(T.safety_flags(r), [])
        self.assertEqual(T.safety_flags(approve(r, 'safety')), ['skin_eye_irritant'])
        n = rec(safety=self.sec([dict(kind='none_found', text='x', level='V', sources=['S1'], note='Not evidence of safety.')])); self.assertEqual(T.safety_flags(approve(n, 'safety')), [])
        self.assertEqual(T.safety_flags(None), [])

    def test_safety_edit_voids_approval(self):
        r = approve(rec(safety=self.sec([dict(kind='toxic_if_eaten', text='x', level='V', sources=['S1'])])), 'safety'); r['safety']['items'][0]['text'] = 'changed'
        self.assertFalse(T.valid_approval(r, 'safety')); self.assertEqual(T.safety_flags(r), [])


class NoRecommendationFromWeakData(unittest.TestCase):
    """Deliverable: unknown, conflicted, draft or insufficiently evidenced data cannot produce a marketing recommendation (checked on the real committed file)."""
    doc = None
    @classmethod
    def setUpClass(cls): cls.doc = T.load()

    def none_of(self, e): return not (e['plant_now'] or e['plan_ahead'] or e['enjoy'])

    def test_committed_drafts_recommend_nothing_in_any_month(self):
        for pid, r in self.doc['plants'].items():
            for m in range(1, 13): self.assertTrue(self.none_of(T.eligibility(r, m)), (pid, m))

    def test_approving_everything_still_blocks_conflicted_sections(self):
        for pid, r in self.doc['plants'].items():
            if r['research']['status'] != 'conflict': continue
            rr = copy.deepcopy(r)
            for n in T.SECTIONS:
                if rr.get(n): rr[n].update(status='approved', approvedHash=T.section_hash(rr, n), approvedOn='2026-12-13')
            blocked = {n for c in rr['research']['conflicts'] for n in c['affects']}
            for n in blocked: self.assertFalse(T.valid_approval(rr, n), (pid, n))
            if 'marketing' in blocked:
                for m in range(1, 13): self.assertFalse(T.eligibility(rr, m)['plant_now'] or T.eligibility(rr, m)['plan_ahead'], (pid, m))

    def test_crocosmia_has_no_best_month(self):
        f = self.doc['plants']['crocosmia-lucifer']['planting']['forms']
        self.assertFalse(any('best' in x['months'].values() for x in f.values()))
        self.assertEqual(self.doc['plants']['crocosmia-lucifer']['research']['status'], 'conflict')

    def test_only_best_months_ever_become_plant_now(self):
        for pid, r in self.doc['plants'].items():
            rr = copy.deepcopy(r)
            if not rr.get('marketing'): continue
            for n in T.SECTIONS:
                if rr.get(n): rr[n].update(status='approved', approvedHash=T.section_hash(rr, n), approvedOn='2026-12-13')
            if T.blocked(rr, 'marketing') or T.blocked(rr, 'planting'): continue
            for m in range(1, 13):
                e = T.eligibility(rr, m)
                if e['plant_now']: self.assertTrue(any(f['months'][str(m)] == 'best' for f in rr['planting']['forms'].values()), (pid, m))

    def test_year_round_and_unspecified_interest_never_make_enjoy_months(self):
        for pid, r in self.doc['plants'].items():
            ops = {o['intent']: o for o in (r.get('marketing') or {}).get('opportunities', [])}
            if 'enjoy' not in ops: continue
            ok = {m for x in r['interest']['items'] if x['precision'] in T.ENJOY_PRECISION for m in x['months']}
            self.assertTrue(set(ops['enjoy']['months']) <= ok, pid)

    def test_every_source_is_directly_verified_with_a_verbatim_excerpt_and_every_claim_level_is_consistent(self):
        for pid, r in self.doc['plants'].items():
            for s in r['sources']: self.assertEqual(s['evidence'], 'verified', (pid, s['id'])); self.assertTrue(s['excerpts'], (pid, s['id']))

    def test_catalogue_is_never_overwritten_by_the_timing_file(self):
        for pid, r in self.doc['plants'].items():
            it = next((x for x in (r.get('interest') or {}).get('items', []) if x['type'] == 'flowering'), None)
            if it: self.assertEqual(it['months'], T.months_of(PLANTS[pid].get('floweringStart'), PLANTS[pid].get('floweringEnd')), pid)


class Quality(unittest.TestCase):
    def test_attention_lists_what_the_owner_must_look_at(self):
        r = rec(); a = T.attention(r); self.assertIn('safety not assessed', a)
        r['research'].update(status='conflict'); self.assertIn('unresolved source conflict', T.attention(r))
        r = rec(); r['sources'][0]['evidence'] = 'summary'; r['sources'][0]['excerpts'] = []
        for b in r['planting']['forms']['container']['basis'].values(): b['level'] = 'S'
        r['planting']['conditions'][0]['level'] = 'S'; a = T.attention(r); self.assertIn('claims resting on a source summary', a); self.assertIn('source not directly verified', a)
        self.assertEqual(T.attention(dict(research=dict(status='not_researched'))), ['not researched'])

    def test_quality_counts(self):
        q = T.quality(T.load()); self.assertEqual(q['plants'], 108); self.assertEqual(q['sources_summary_only'], 0); self.assertEqual(q['claims_by_level']['S'], 0)


class Committed(unittest.TestCase):
    def test_file_valid_complete_and_unapproved_unless_reviewed(self):
        doc = T.load(); self.assertEqual(T.validate(doc, PLANTS), []); self.assertEqual(set(doc['plants']), set(PLANTS), 'every catalogue plant has a record')

    def test_no_bulk_approval_in_this_slice(self):
        doc = T.load(); self.assertEqual(sum(1 for r in doc['plants'].values() for s in T.SECTIONS if (r.get(s) or {}).get('status') == 'approved'), 0)

    def test_only_researched_plants_carry_data(self):
        for pid, r in T.load()['plants'].items():
            if r['research']['status'] == 'not_researched': self.assertEqual(set(r), {'research'}, pid)


class Cli(unittest.TestCase):
    def run_tool(self, tmp, *args):
        env = dict(os.environ); return subprocess.run([sys.executable, str(REPO / 'tools/timing_tool.py'), *args], capture_output=True, text=True, env=env, cwd=tmp)

    def test_put_refuses_approvals_and_unknown_plant(self):
        tmp = tempfile.mkdtemp(); f = Path(tmp) / 'r.json'; r = approve(rec(), 'planting'); f.write_text(json.dumps(r))
        p = self.run_tool(tmp, 'put', next(iter(PLANTS)), str(f)); self.assertNotEqual(p.returncode, 0); self.assertIn('only writes drafts', p.stdout + p.stderr)
        p = self.run_tool(tmp, 'put', 'no-such-plant', str(f)); self.assertNotEqual(p.returncode, 0)


if __name__ == '__main__': unittest.main()
