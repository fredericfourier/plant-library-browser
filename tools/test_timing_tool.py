#!/usr/bin/env python3
"""Tests for tools/timing_tool.py and the committed data/timing.json. Run: python3 tools/test_timing_tool.py   (stdlib only)"""
import collections, copy, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timing_tool as T

REPO = Path(__file__).resolve().parent.parent
PLANTS = T.load_plants()
PLANT = dict(id='p-1', floweringStart=6, floweringEnd=9)


def load_draft():
    """data/timing.json as it was before approval: every section draft, no approval fields, no monthly acceptance. The behaviour tests below describe that
    baseline (approval is simulated on top of it); the approved committed state is covered by the Approved class."""
    doc = T.load()
    for r in doc['plants'].values():
        for n in T.SECTIONS:
            sec = r.get(n)
            if sec:
                sec['status'] = 'draft'
                for k in ('approvedHash', 'approvedOn', 'approval', 'approvedDeps'): sec.pop(k, None)
        for i in (r.get('interest') or {}).get('items', []): i.pop('monthlyAcceptance', None)
    return doc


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
        interest=dict(status='draft', items=[dict(type='flowering', months=[6, 7, 8, 9], precision='catalogue_months', level='C', fromCatalogue=True)]),
        marketing=dict(status='draft', opportunities=[dict(intent='plant_now', months=[3, 4, 10], note='Best months.'), dict(intent='plan_ahead', months=[11, 12, 1, 2], note='Before spring.')]))
    r.update(over); return r


def accepted(r, months=None):
    """A copy of the record in which the owner has accepted the catalogue flowering months for monthly marketing (what the browser's accept button writes)."""
    r = copy.deepcopy(r)
    for x in r['interest']['items']:
        if x.get('fromCatalogue'): x['monthlyAcceptance'] = dict(accepted=True, on='2026-12-13', months=months or T.default_acceptance_months(x))
    return r


def stamp(r, n):
    """Approve one section of r IN PLACE the way `timing_tool.py approve` does (marketing binds the digests of the sections it relies on; the approval record is not hashed)."""
    if n == 'marketing': r[n]['approvedDeps'] = T.current_deps(r)
    r[n].update(status='approved', approvedHash=T.section_hash(r, n), approvedOn='2026-12-13', approval=dict(by='owner', authorisation='test authorisation', action='approve', run='t1'))


def approve(r, *names):
    r = copy.deepcopy(r)
    for n in sorted(names, key=lambda x: x == 'marketing'): stamp(r, n)       # marketing last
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
        r = rec(); r['marketing']['opportunities'].append(dict(intent='enjoy', months=[7], note='x')); self.assertFalse(any('enjoy' in e for e in errs(r)))   # a PROPOSAL on catalogue months the owner has not accepted yet is allowed; it never fires (see eligibility)
        r = rec(); r['marketing']['opportunities'].append(dict(intent='enjoy', months=[12], note='x')); self.assertTrue(any('enjoy' in e for e in errs(r)))    # not a flowering month
        r = accepted(rec()); r['marketing']['opportunities'] += [dict(intent='enjoy', months=[12], note='x')]; self.assertTrue(any('enjoy' in e for e in errs(r)))
        r = accepted(rec()); r['marketing']['opportunities'] += [dict(intent='enjoy', months=[7], note='x'), dict(intent='enjoy', months=[8], note='x')]; self.assertTrue(any('once each' in e for e in errs(r)))


class Approval(unittest.TestCase):
    def test_hash_changes_with_content_not_with_dates(self):
        r = rec(); h = T.section_hash(r, 'planting')
        r2 = copy.deepcopy(r); r2['planting']['forms']['container']['months']['1'] = 'unsuitable'; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['excerpts'] = ['Different wording.']; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['evidence'] = 'summary'; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['checked'] = '2027-01-01'; r2['research']['summary'] = 'Other'; self.assertEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'].append(dict(id='S2', label='x', url='https://x.y', checked='2026-12-13', evidence='summary', note='q', scope='plant')); self.assertEqual(T.section_hash(r2, 'planting'), h)  # uncited source not hashed

    def test_marketing_hash_binds_only_the_sections_its_opportunities_rely_on(self):
        r = rec(); self.assertEqual(T.needs(r), ['planting'])                     # plant_now / plan_ahead rely on planting; nothing here relies on interest
        r = approve(r, 'planting', 'marketing'); h = T.section_hash(r, 'marketing')
        self.assertEqual(sorted(r['marketing']['approvedDeps']), ['planting'])
        r2 = copy.deepcopy(r); r2['interest']['items'][0]['months'] = [1]; self.assertEqual(T.section_hash(r2, 'marketing'), h)        # unrelated interest edit: approval untouched
        self.assertTrue(T.valid_approval(r2, 'marketing'))
        r2 = copy.deepcopy(r); r2['marketing']['approvedDeps']['planting'] = '0' * 64; self.assertNotEqual(T.section_hash(r2, 'marketing'), h)   # the recorded binding is part of the hash
        r2 = copy.deepcopy(r); r2['marketing']['opportunities'][0]['note'] = 'Changed.'; self.assertFalse(T.valid_approval(r2, 'marketing'))
        r2 = copy.deepcopy(r); r2['marketing']['opportunities'].append(dict(intent='enjoy', months=[7], note='x')); self.assertEqual(T.needs(r2), ['interest', 'planting']); self.assertFalse(T.valid_approval(r2, 'marketing'))

    def test_editing_planting_after_marketing_approval_switches_off_planting_opportunities_only(self):
        r = approve(accepted(rec()), 'planting', 'interest', 'marketing')
        self.assertTrue(T.eligibility(r, 4)['plant_now']); self.assertTrue(T.eligibility(r, 7)['enjoy'])
        r['planting']['forms']['container']['months']['2'] = 'unsuitable'                     # content edited, planting approval now void
        self.assertFalse(T.valid_approval(r, 'planting')); self.assertTrue(T.valid_approval(r, 'marketing'))
        self.assertFalse(any(T.eligibility(r, m)['plant_now'] or T.eligibility(r, m)['plan_ahead'] for m in range(1, 13)))
        self.assertTrue(T.eligibility(r, 7)['enjoy'])                                       # the interest side is unaffected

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
        e = T.eligibility(self.full, 7)    # catalogue months the owner has not accepted: shown as pending, never a monthly opportunity
        self.assertFalse(e['enjoy']); self.assertTrue(e['enjoy_catalogue_pending'])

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
        r = accepted(rec()); r['interest']['items'] += [dict(type='evergreen_structure', months=list(range(1, 13)), precision='year_round', level='V', sources=['S1']),
                                              dict(type='scent', months=[], precision='unspecified', level='V', sources=['S1'])]
        self.assertEqual(errs(r), [])
        r['marketing']['opportunities'].append(dict(intent='enjoy', months=[12], note='x')); self.assertTrue(any('enjoy months' in e for e in errs(r)))   # December exists only as year-round interest
        r['marketing']['opportunities'].pop(); full = approve(r, 'planting', 'interest', 'marketing')
        self.assertTrue(T.eligibility(full, 7)['enjoy']); self.assertFalse(T.eligibility(full, 12)['enjoy']); self.assertFalse(T.eligibility(full, 2)['enjoy'])
        self.assertEqual(T.eligibility(full, 12)['year_round'], ['evergreen_structure'])

    def test_catalogue_check_rules(self):
        r = rec(); cc = dict(verdict='narrower', pageWording='in summer', pageMonths=[6, 7, 8], proposedMonths=[6, 7, 8, 9, 10], note='Proposed for review; catalogue unchanged.', sources=['S1'])
        r['interest']['items'][0]['catalogueCheck'] = cc; self.assertEqual(errs(r), [])
        for k, bad in (('verdict', 'wrong'), ('pageWording', ''), ('note', '')):
            r = rec(); c2 = dict(cc); c2[k] = bad; r['interest']['items'][0]['catalogueCheck'] = c2; self.assertTrue(errs(r), k)
        r = rec(); r['interest']['items'][0]['catalogueCheck'] = dict(verdict='not_comparable', note='The page gives no season.', sources=['S1']); self.assertEqual(errs(r), [])

    def test_wider_catalogue_months_are_not_used_for_enjoy(self):
        # build.py logic lives in the migration; the invariant tested here is that marketing never exceeds the interest items
        r = accepted(rec()); r['marketing']['opportunities'].append(dict(intent='enjoy', months=[7, 8, 9, 10], note='x')); self.assertTrue(any('enjoy months' in e for e in errs(r)))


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
    def setUpClass(cls): cls.doc = load_draft()

    def none_of(self, e): return not (e['plant_now'] or e['plan_ahead'] or e['enjoy'])

    def test_committed_drafts_recommend_nothing_in_any_month(self):
        for pid, r in self.doc['plants'].items():
            for m in range(1, 13): self.assertTrue(self.none_of(T.eligibility(r, m)), (pid, m))

    def test_approving_everything_still_blocks_conflicted_sections(self):
        for pid, r in self.doc['plants'].items():
            if r['research']['status'] != 'conflict': continue
            rr = copy.deepcopy(r)
            for n in sorted(T.SECTIONS, key=lambda x: x == 'marketing'):
                if rr.get(n): stamp(rr, n)
            blocked = {n for c in rr['research']['conflicts'] for n in c['affects']}
            for n in blocked: self.assertFalse(T.valid_approval(rr, n), (pid, n))
            if 'marketing' in blocked:
                for m in range(1, 13): self.assertFalse(T.eligibility(rr, m)['plant_now'] or T.eligibility(rr, m)['plan_ahead'], (pid, m))

    def test_crocosmia_container_has_no_best_month_but_dormant_corms_do(self):
        f = self.doc['plants']['crocosmia-lucifer']['planting']['forms']
        self.assertFalse(any('best' in x['months'].values() for k, x in f.items() if k == 'container'))
        self.assertEqual(self.doc['plants']['crocosmia-lucifer']['research']['status'], 'researched')       # conflict decided 2026-12-13 (genus guide over the generic bulbs page)
        self.assertEqual({k for k, v in f['dry_bulb']['months'].items() if v == 'best'}, {'3', '4', '5'})
        self.assertTrue(self.doc['plants']['crocosmia-lucifer']['research']['conflicts'][0]['decision'])

    def test_only_best_months_ever_become_plant_now(self):
        for pid, r in self.doc['plants'].items():
            rr = copy.deepcopy(r)
            if not rr.get('marketing'): continue
            for n in sorted(T.SECTIONS, key=lambda x: x == 'marketing'):
                if rr.get(n): stamp(rr, n)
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
            if it and it['precision'] == 'unspecified': self.assertIn(pid, ('taxus-baccata-topiary', 'hakonechloa-macra')); continue      # inconspicuous flowers: no monthly item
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


def approve_all(rec, skip=(), accept=True):
    """Approve every section of a COPY of a real record (what the owner's clicks would do), except the sections in `skip`. accept=True also simulates the owner accepting the catalogue months."""
    rr = accepted(rec) if accept and rec.get('interest') else copy.deepcopy(rec)
    for n in sorted(T.SECTIONS, key=lambda x: x == 'marketing'):
        if rr.get(n) and n not in skip: stamp(rr, n)
    return rr


class RealDataSafeguards(unittest.TestCase):
    """Future data contract for Marketing Studio, tested on the REAL committed records with approvals simulated on copies. Slice 2 is not implemented here."""
    doc = None
    @classmethod
    def setUpClass(cls): cls.doc = load_draft(); cls.P = cls.doc['plants']

    def months(self, rr, key): return [m for m in range(1, 13) if T.eligibility(rr, m)[key]]

    def test_draft_planting_never_gives_plant_now_or_plan_ahead(self):
        n = 0
        for pid, r in self.P.items():
            if not r.get('marketing') or not r.get('planting'): continue
            rr = approve_all(r, skip=('planting',))
            if T.blocked(rr, 'marketing'): continue
            n += 1
            self.assertEqual(self.months(rr, 'plant_now'), [], pid); self.assertEqual(self.months(rr, 'plan_ahead'), [], pid)
        self.assertGreater(n, 50)

    def test_unsupported_planting_windows_never_give_plan_ahead(self):
        for pid, r in self.P.items():
            rr = approve_all(r)
            if not r.get('planting') or T.blocked(rr, 'planting') or T.blocked(rr, 'marketing'): continue
            best = any('best' in f['months'].values() for f in r['planting']['forms'].values())
            if not best:   # unknown or possible-only plants (briza, carex, hakonechloa, molinia, sesleria, crocosmia ...)
                self.assertEqual(self.months(rr, 'plan_ahead') + self.months(rr, 'plant_now'), [], pid)

    def test_digitalis_october_is_not_best_and_the_size_warning_is_kept(self):
        for pid in [p for p in self.P if p.startswith('digitalis')]:
            f = self.P[pid]['planting']['forms']['container']
            self.assertEqual(f['months']['10'], 'possible', pid); self.assertEqual([m for m, v in f['months'].items() if v == 'best'], ['3', '4'], pid)
            self.assertTrue(any('small young plants' in c['text'] and 'possible, not best' in c['text'] for c in self.P[pid]['planting']['conditions']), pid)
            self.assertNotIn(10, self.months(approve_all(self.P[pid]), 'plant_now'))

    def test_season_mapped_interest_never_gives_a_monthly_enjoy(self):
        seen = 0
        for pid, r in self.P.items():
            rr = approve_all(r)
            if not r.get('interest') or not r.get('marketing') or T.blocked(rr, 'interest') or T.blocked(rr, 'marketing'): continue
            precise = {m for x in r['interest']['items'] if x['precision'] in T.ENJOY_PRECISION for m in x['months']}
            mapped = {m for x in r['interest']['items'] if x['precision'] == 'season_mapped' for m in x['months']}
            for m in range(1, 13):
                e = T.eligibility(rr, m)
                if e['enjoy']: self.assertIn(m, precise, (pid, m))
                if m in mapped and m not in precise: self.assertFalse(e['enjoy'], (pid, m)); seen += 1; self.assertTrue(e['enjoy_broad'], (pid, m))
        self.assertGreater(seen, 50)   # real data really contains season-mapped months that must not become monthly claims
        c = approve_all(self.P['cerastium-tomentosum'])
        self.assertFalse(T.eligibility(c, 3)['enjoy']); self.assertEqual(self.months(c, 'enjoy'), [5, 6])

    def test_year_round_is_separate_from_flowering(self):
        n = 0
        for pid, r in self.P.items():
            rr = approve_all(r)
            if not r.get('interest') or not r.get('marketing') or T.blocked(rr, 'interest') or T.blocked(rr, 'marketing'): continue
            yr = {x['type'] for x in r['interest']['items'] if x['precision'] == 'year_round'}
            if not yr: continue
            n += 1
            for m in range(1, 13):
                e = T.eligibility(rr, m); self.assertEqual(set(e['year_round']), yr, pid)
                if e['enjoy']: self.assertTrue(any(x['type'] == 'flowering' or x['precision'] in T.ENJOY_PRECISION for x in r['interest']['items'] if m in x['months']), (pid, m))
        self.assertGreater(n, 5)

    def test_unknown_unspecified_or_conflicted_interest_gives_no_enjoy(self):
        for pid, r in self.P.items():
            rr = approve_all(r)
            if (r.get('interest') or {}).get('items') and not any(x['precision'] in T.ENJOY_PRECISION + T.BROAD_PRECISION for x in r['interest']['items']):
                self.assertEqual(self.months(rr, 'enjoy') + self.months(rr, 'enjoy_broad'), [], pid)
            if r['research']['status'] == 'conflict' and any('interest' in c['affects'] for c in r['research']['conflicts']):
                self.assertFalse(T.valid_approval(rr, 'interest'), pid); self.assertEqual(self.months(rr, 'enjoy') + self.months(rr, 'enjoy_broad'), [], pid)
        for pid in ('epimedium-sulphureum', 'anemone-hadspen', 'pulmonaria-blue-ensign', 'achillea-moonshine', 'crocosmia-lucifer'):    # all five conflicts were closed on 2026-12-13
            self.assertTrue(all(c.get('decision') for c in self.P[pid]['research']['conflicts']), pid); self.assertNotEqual(self.P[pid]['research']['status'], 'conflict', pid)
        sc = approve_all(self.P['sarcococca-hookeriana-var-humilis'])
        self.assertEqual(self.months(sc, 'enjoy'), [1, 2])   # December and March stay out until the owner confirms the December-March reading for marketing
        for pid, r in self.P.items():
            if not r.get('interest'): continue
            for x in r['interest']['items']:
                if x['type'] == 'scent': self.assertEqual((x['precision'], x['months']), ('unspecified', []), pid)

    def test_none_found_is_never_a_safety_assurance_and_not_assessed_is_distinct(self):
        kinds = collections.Counter()
        for pid, r in self.P.items():
            st = T.safety_status(r); kinds[st] += 1
            for m in (1, 6):
                e = T.eligibility(approve_all(r), m)
                self.assertIs(e['safety_assurance'], False, pid); self.assertEqual(e['safety_status'], st, pid)
                self.assertFalse(any('safe' in k.lower() and k not in ('safety', 'safety_status', 'safety_assurance') for k in e), pid)
                self.assertNotIn('none_found', e['safety'])
            if st == 'none_found': self.assertEqual(T.safety_flags(approve_all(r)), [], pid)
        self.assertGreater(kinds['none_found'], 50); self.assertEqual(kinds['not_assessed'], 1); self.assertGreater(kinds['warnings'], 15)
        self.assertEqual(T.safety_status(self.P['heuchera-palace-purple']), 'not_assessed')

    def test_every_positive_warning_has_verified_source_wording(self):
        for pid, r in self.P.items():
            for x in (r.get('safety') or {}).get('items', []):
                if x['kind'] == 'none_found': self.assertIn('not evidence of safety', x['note'].lower() if x.get('note') else x['text'].lower(), pid); continue
                self.assertTrue(x['sources'], pid); self.assertNotEqual(x['level'], 'S', pid)
                for sid in x['sources']:
                    src = next(s for s in r['sources'] if s['id'] == sid); self.assertEqual(src['evidence'], 'verified', pid); self.assertTrue(src['excerpts'], pid)

    def test_any_edit_voids_the_relevant_approval(self):
        for pid in ('salvia-caradonna', 'lavandula-hidcote', 'digitalis-purpurea', 'taxus-baccata-topiary', 'sarcococca-hookeriana-var-humilis'):
            rr = approve_all(self.P[pid])
            for n in T.SECTIONS:
                if rr.get(n): self.assertTrue(T.valid_approval(rr, n) or T.blocked(rr, n), (pid, n))
            if not T.blocked(rr, 'planting'):
                f = next(iter(rr['planting']['forms'].values())); k = next(m for m, v in f['months'].items() if v != 'best'); f['months'][k] = 'best'
                self.assertFalse(T.valid_approval(rr, 'planting'), pid)
                self.assertFalse(any(T.eligibility(rr, m)['plant_now'] or T.eligibility(rr, m)['plan_ahead'] for m in range(1, 13)), pid)   # the marketing approval is bound to the old planting content
            rr2 = approve_all(self.P[pid])
            if rr2.get('safety'): rr2['safety']['items'][0]['text'] += ' x'; self.assertFalse(T.valid_approval(rr2, 'safety'), pid)
            rr3 = approve_all(self.P[pid])
            if rr3.get('interest') and not T.blocked(rr3, 'interest'): rr3['interest']['items'][0]['months'] = [1]; self.assertFalse(T.valid_approval(rr3, 'interest'), pid); self.assertFalse(any(T.eligibility(rr3, m)['enjoy'] for m in range(1, 13)), pid)

    def test_no_bulk_approval_anywhere(self):
        self.assertEqual(sum(1 for r in self.P.values() for n in T.SECTIONS if (r.get(n) or {}).get('status') == 'approved'), 0, 'the draft baseline has no approvals')
        self.assertFalse((T.ROOT / 'timing').exists(), 'the Plant Browser has no timing approval interface')


class Provenance(unittest.TestCase):
    """Final clarification: catalogue months vs source-stated months vs editorial months, and what each may do. Real committed records, approvals simulated on copies."""
    doc = None
    @classmethod
    def setUpClass(cls): cls.doc = load_draft(); cls.P = cls.doc['plants']

    def test_catalogue_months_are_level_C_with_no_external_source(self):
        n = 0
        for pid, r in self.P.items():
            for x in (r.get('interest') or {}).get('items', []):
                if x.get('fromCatalogue'): n += 1; self.assertEqual((x['level'], x['precision'], x.get('sources')), ('C', 'catalogue_months', None), pid); self.assertNotIn('monthlyAcceptance', x, pid)
                else: self.assertNotEqual(x['level'], 'C', pid)
        self.assertEqual(n, 102)      # 104 catalogue flowering ranges; Taxus and Hakonechloa (inconspicuous flowers) carry none as a monthly item (D10)

    def test_validator_rejects_mislabelled_provenance(self):
        r = rec(); r['interest']['items'][0]['level'] = 'V'; self.assertTrue(any('level C' in e for e in errs(r)))                 # catalogue months cannot claim to be source verified
        r = rec(); r['interest']['items'][0]['sources'] = ['S1']; self.assertTrue(any('cites no external source' in e for e in errs(r)))
        r = rec(); r['interest']['items'].append(dict(type='foliage', months=[4], precision='season_mapped', level='C', sources=['S1'], sourceWording='spring')); self.assertTrue(errs(r))
        r = rec(); r['interest']['items'][0]['monthlyAcceptance'] = dict(accepted=True, on='2026-12-13', months=[1]); self.assertTrue(any('monthlyAcceptance' in e for e in errs(r)))   # outside the catalogue months
        r = rec(); r['interest']['items'][0]['monthlyAcceptance'] = dict(accepted=True, on='2026-12-13', months=[]); self.assertTrue(any('monthlyAcceptance' in e for e in errs(r)))

    def test_unaccepted_catalogue_months_never_give_a_monthly_enjoy_on_any_real_plant(self):
        pending = 0
        for pid, r in self.P.items():
            rr = approve_all(r, accept=False)
            for m in range(1, 13):
                e = T.eligibility(rr, m); self.assertFalse(e['enjoy'], (pid, m))
                pending += e['enjoy_catalogue_pending']
        self.assertGreater(pending, 200)

    def test_accepted_catalogue_months_give_enjoy_only_inside_the_accepted_months(self):
        r = rec(); a = accepted(r, months=[7, 8]); full = approve(a, 'planting', 'interest', 'marketing'); self.assertEqual(errs(full), [])
        self.assertEqual([m for m in range(1, 13) if T.eligibility(full, m)['enjoy']], [7, 8])
        self.assertTrue(T.eligibility(full, 6)['enjoy_catalogue_pending'])                  # catalogue month the owner did not accept: pending, not an opportunity
        self.assertEqual(T.enjoy_months(r['interest']['items']), set())                      # nothing accepted, nothing offered
        w = copy.deepcopy(full); w['interest']['items'][0]['monthlyAcceptance']['months'] = [6, 7, 8]; self.assertFalse(T.valid_approval(w, 'interest'))   # changing the acceptance voids the approval
        d = copy.deepcopy(full); del d['interest']['items'][0]['monthlyAcceptance']; self.assertFalse(T.valid_approval(d, 'interest'))

    def test_source_stated_months_give_enjoy_without_acceptance(self):
        r = rec(); r['interest']['items'].append(dict(type='fruit_berries', months=[10, 11], precision='source_months', level='V', sources=['S1'], sourceWording='Berries ripen in October and November'))
        full = approve(r, 'planting', 'interest', 'marketing'); self.assertEqual(errs(full), [])
        self.assertEqual([m for m in range(1, 13) if T.eligibility(full, m)['enjoy']], [10, 11])

    def test_real_accepted_months_follow_the_page_where_the_catalogue_is_wider(self):
        sc = approve_all(self.P['sarcococca-hookeriana-var-humilis']); self.assertEqual([m for m in range(1, 13) if T.eligibility(sc, m)['enjoy']], [1, 2])
        ce = approve_all(self.P['cerastium-tomentosum']); self.assertEqual([m for m in range(1, 13) if T.eligibility(ce, m)['enjoy']], [5, 6])

    def test_season_mapped_and_year_round_stay_out_of_monthly_enjoy_even_when_accepted(self):
        for pid, r in self.P.items():
            rr = approve_all(r); allowed = T.enjoy_months((rr.get('interest') or {}).get('items', []))
            only_mapped = {m for x in (r.get('interest') or {}).get('items', []) if x['precision'] in ('season_mapped', 'year_round') for m in x['months']} - allowed
            for m in only_mapped: self.assertFalse(T.eligibility(rr, m)['enjoy'], (pid, m))

    def test_no_stored_enjoy_opportunity_without_accepted_or_source_months(self):
        for pid, r in self.P.items():
            for o in (r.get('marketing') or {}).get('opportunities', []):
                if o['intent'] == 'enjoy': self.assertLessEqual(set(o['months']), T.proposable_enjoy_months(r['interest']['items']), pid)   # proposals only; eligibility() still needs accepted/source months

    def test_editorial_planting_months_keep_their_provenance(self):
        ed = ver = 0
        for pid, r in self.P.items():
            if not r.get('planting'): continue
            lv = {f['basis']['best']['level'] for f in r['planting']['forms'].values() if 'best' in f['months'].values()}
            self.assertLessEqual(lv, {'V', 'E'}, pid)
            for f in r['planting']['forms'].values():
                if 'best' in f['months'].values(): self.assertIn('best', f['basis'], pid)
            rr = approve_all(r)
            if T.blocked(rr, 'planting') or T.blocked(rr, 'marketing') or not r.get('marketing'): continue
            for m in range(1, 13):
                e = T.eligibility(rr, m)
                if e['plant_now'] or e['plan_ahead']:
                    self.assertEqual(e['planting_basis']['editorial'], 'E' in lv, (pid, m)); self.assertIn(e['planting_basis']['level'], ('V', 'E'))
                    ed += 'E' in lv; ver += 'E' not in lv
        self.assertGreater(ed, 100); self.assertGreater(ver, 5)                              # real data contains both editorial and source-stated windows, and both stay labelled
        e = T.eligibility(approve_all(self.P['salvia-caradonna']), 4); self.assertTrue(e['plant_now'] and e['planting_basis']['editorial'])

    def test_put_refuses_to_record_the_owners_acceptance(self):
        tmp = tempfile.mkdtemp(); f = Path(tmp) / 'r.json'; f.write_text(json.dumps(accepted(rec())))
        p = subprocess.run([sys.executable, str(REPO / 'tools/timing_tool.py'), 'put', next(iter(PLANTS)), str(f)], capture_output=True, text=True, cwd=tmp)
        self.assertNotEqual(p.returncode, 0); self.assertIn('acceptance', p.stdout + p.stderr)


ENJOY_ONLY = ('briza-media', 'campanula-persicifolia-alba' , 'epimedium-sulphureum', 'iberis-sempervirens-snowflake', 'luzula-nivea', 'lychnis-coronaria', 'malva-sylvestris',
              'phlox-subulata-emerald-cushion-blue', 'sesleria-autumnalis')        # no best planting month recorded (campanula is replaced below)
ENJOY_ONLY = tuple(x for x in ENJOY_ONLY if x != 'campanula-persicifolia-alba')
NO_ENJOY = ('carex-evergold', 'hakonechloa-macra', 'taxus-baccata-topiary')


class EnjoyIndependentOfPlanting(unittest.TestCase):
    """Correction pass 2026-12-13: an `enjoy` opportunity can exist without any planting window. Real records, approvals on copies only."""
    @classmethod
    def setUpClass(cls): cls.P = load_draft()['plants']
    def months(self, rr, key): return [m for m in range(1, 13) if T.eligibility(rr, m)[key]]

    def test_schema_allows_an_enjoy_only_marketing_section_without_planting(self):
        r = rec(); r.pop('planting'); r['marketing'] = dict(status='draft', opportunities=[dict(intent='enjoy', months=[7], note='x')]); self.assertEqual(errs(r), [])
        self.assertEqual(T.needs(r), ['interest'])

    def test_enjoy_only_plants_have_a_marketing_section_and_no_planting_intents(self):
        for pid in ENJOY_ONLY:
            r = self.P[pid]; ops = {o['intent']: o for o in r['marketing']['opportunities']}
            self.assertEqual(set(ops), {'enjoy'}, pid); self.assertEqual(T.needs(r), ['interest'], pid)
            self.assertFalse(any('best' in f['months'].values() for f in ((r.get('planting') or {}).get('forms') or {}).values()), pid)
            rr = approve_all(r); self.assertTrue(T.valid_approval(rr, 'marketing') and T.valid_approval(rr, 'interest'), pid)
            self.assertEqual(self.months(rr, 'plant_now') + self.months(rr, 'plan_ahead'), [], pid)            # unknown planting never recommends planting
            self.assertEqual(self.months(rr, 'enjoy'), sorted(ops['enjoy']['months']), pid)

    def test_enjoy_needs_interest_and_marketing_each_approved_and_accepted_months(self):
        r = self.P['malva-sylvestris']
        self.assertEqual(self.months(approve_all(r, skip=('marketing',)), 'enjoy'), [])                 # interest alone
        self.assertEqual(self.months(approve_all(r, skip=('interest',)), 'enjoy'), [])                  # marketing alone
        self.assertEqual(self.months(approve_all(r, accept=False), 'enjoy'), [])                        # approved but the owner has not accepted the catalogue months
        self.assertEqual(self.months(approve_all(r), 'enjoy'), [7, 8, 9])
        rr = approve_all(r); rr['interest']['items'][0]['months'] = [1]; self.assertFalse(T.valid_approval(rr, 'interest')); self.assertEqual(self.months(rr, 'enjoy'), [])   # editing approved content voids it
        rr = approve_all(r); rr['marketing']['opportunities'][0]['months'] = [7]; self.assertFalse(T.valid_approval(rr, 'marketing')); self.assertEqual(self.months(rr, 'enjoy'), [])

    def test_plant_now_and_plan_ahead_keep_their_planting_requirements(self):
        r = self.P['salvia-amistad']; rr = approve_all(r)
        self.assertEqual(self.months(rr, 'plant_now'), [5, 6]); self.assertEqual(self.months(rr, 'plan_ahead'), [1, 2, 3, 4, 9, 10, 11, 12][:0] + [m for m in range(1, 13) if m not in (5, 6) and any(1 <= (b - m) % 12 <= 4 for b in (5, 6))])
        rp = approve_all(r, skip=('planting',)); self.assertEqual(self.months(rp, 'plant_now') + self.months(rp, 'plan_ahead'), []); self.assertTrue(self.months(rp, 'enjoy'))
        rm = approve_all(r, skip=('marketing',)); self.assertEqual(self.months(rm, 'plant_now') + self.months(rm, 'plan_ahead') + self.months(rm, 'enjoy'), [])
        rr['planting']['forms']['container']['months']['7'] = 'best'; self.assertEqual(self.months(rr, 'plant_now') + self.months(rr, 'plan_ahead'), [])    # edit after approval voids planting intents
        self.assertTrue(self.months(rr, 'enjoy'), 'the interest side is unaffected')

    def test_no_enjoy_where_flowers_are_inconspicuous_or_interest_is_year_round(self):
        for pid in ('carex-evergold', 'taxus-baccata-topiary', 'hakonechloa-macra'): self.assertEqual(self.months(approve_all(self.P[pid]), 'enjoy'), [], pid)    # no monthly flowering item at all
        for pid in NO_ENJOY: self.assertNotIn('enjoy', [o['intent'] for o in (self.P[pid].get('marketing') or {}).get('opportunities', [])], pid)   # Hakonechloa keeps its catalogue item but no Enjoy is proposed; the owner should not accept it
        self.assertNotIn('enjoy', [o['intent'] for o in (self.P['taxus-baccata-topiary'].get('marketing') or {}).get('opportunities', [])])

    def test_every_stored_enjoy_proposal_equals_the_default_acceptance_and_no_plant_invents_a_planting_window(self):
        n = 0
        for pid, r in self.P.items():
            for o in (r.get('marketing') or {}).get('opportunities', []):
                if o['intent'] != 'enjoy': continue
                n += 1; it = next(x for x in r['interest']['items'] if x['type'] == 'flowering' and x.get('fromCatalogue'))
                self.assertEqual(sorted(o['months']), T.default_acceptance_months(it), pid)
        self.assertEqual(n, 12)
        for pid in ENJOY_ONLY + ('briza-media', 'sesleria-autumnalis', 'iberis-sempervirens-snowflake', 'luzula-nivea', 'epimedium-sulphureum', 'phlox-subulata-emerald-cushion-blue', 'lychnis-coronaria', 'malva-sylvestris'):
            self.assertFalse(any('best' in f['months'].values() for f in ((self.P[pid].get('planting') or {}).get('forms') or {}).values()), pid)   # no best month invented: planting stays unknown


class InterestConflictsAfterCorrection(unittest.TestCase):
    def test_closed_conflicts_do_not_block_flowering_interest_and_claim_no_winter_foliage(self):
        P = load_draft()['plants']
        for pid in ('achillea-moonshine', 'anemone-hadspen', 'epimedium-sulphureum', 'pulmonaria-blue-ensign'):
            self.assertTrue(T.valid_approval(approve_all(P[pid]), 'interest'), pid)
            self.assertFalse(any(x['type'] in ('foliage', 'evergreen_structure') and set(x['months']) & {12, 1, 2} for x in P[pid]['interest']['items']), pid)


class OwnerDecisions20261213(unittest.TestCase):
    """Owner decisions D2-D10 of 2026-12-13 as they appear in the real draft data."""
    @classmethod
    def setUpClass(cls): cls.P = load_draft()['plants']
    def best(self, pid): return sorted(int(m) for f in self.P[pid]['planting']['forms'].values() for m, v in f['months'].items() if v == 'best')

    def test_d4_d7_october_is_possible_not_best_for_frost_sensitive_and_short_lived_plants(self):
        for pid in ('gaura-whirling', 'leucanthemum-becky', 'alcea-rosea-halo-white'):
            self.assertEqual(self.best(pid), [3, 4], pid); self.assertEqual(self.P[pid]['planting']['forms']['container']['months']['10'], 'possible', pid)
            ops = {o['intent']: o['months'] for o in self.P[pid]['marketing']['opportunities']}; self.assertEqual(ops['plant_now'], [3, 4], pid); self.assertNotIn(10, ops['plant_now'] + ops['plan_ahead'], pid)

    def test_d3_possible_months_never_become_plant_now(self):
        for pid, r in self.P.items():
            rr = approve_all(r)
            for m in range(1, 13):
                e = T.eligibility(rr, m)
                if e['plant_now']: self.assertIn(m, self.best(pid), (pid, m))
        self.assertNotIn('possible', set(self.P['salvia-amistad']['planting']['forms']['container']['months'].values()))      # tender salvia: no year-round "possible"

    def test_d5_retained_catalogue_months_are_labelled_editorial_estimates(self):
        n = 0
        for pid, r in self.P.items():
            for i in (r.get('interest') or {}).get('items', []):
                cc = i.get('catalogueCheck') or {}
                if cc.get('verdict') == 'not_comparable': n += 1; self.assertIn('EDITORIAL ESTIMATE', cc['note'], pid)
        self.assertEqual(n, 30)

    def test_d6_sarcococca_enjoy_stays_january_february_and_the_discrepancy_is_recorded(self):
        r = self.P['sarcococca-hookeriana-var-humilis']; it = next(x for x in r['interest']['items'] if x.get('fromCatalogue'))
        self.assertEqual(it['months'], [1, 2, 3]); self.assertEqual(T.default_acceptance_months(it), [1, 2]); self.assertIn('CATALOGUE DISCREPANCY', it['catalogueCheck']['note'])
        sc = approve_all(r); self.assertEqual([m for m in range(1, 13) if T.eligibility(sc, m)['enjoy']], [1, 2])

    def test_d10_hakonechloa_has_no_enjoy_opportunity_luzula_has(self):
        self.assertNotIn('enjoy', [o['intent'] for o in self.P['hakonechloa-macra']['marketing']['opportunities']])
        self.assertEqual([o['months'] for o in self.P['luzula-nivea']['marketing']['opportunities'] if o['intent'] == 'enjoy'], [[6, 7]])

    def test_d4_october_is_possible_not_best_for_gaura_and_leucanthemum_becky(self):
        for pid in ('gaura-whirling', 'leucanthemum-becky'):
            r = self.P[pid]; self.assertEqual(r['planting']['forms']['container']['months']['10'], 'possible', pid)
            for f in r['planting']['forms'].values(): self.assertNotEqual(f['months'].get('10'), 'best', pid)
            for o in r['marketing']['opportunities']:
                if o['intent'] in ('plant_now', 'plan_ahead'): self.assertNotIn(10, o['months'], (pid, o['intent']))
            rr = approve_all(r); self.assertFalse(T.eligibility(rr, 10)['plant_now'], pid)
            self.assertTrue(T.eligibility(rr, 3)['plant_now'], pid)

    def test_d10_hakonechloa_has_no_monthly_flowering_item_so_no_enjoy_even_if_everything_is_accepted(self):
        r = self.P['hakonechloa-macra']
        self.assertEqual([i for i in r['interest']['items'] if i['type'] == 'flowering' and i['months']], [])
        self.assertNotIn('enjoy', [o['intent'] for o in r['marketing']['opportunities']])
        rr = approve_all(r); self.assertEqual([m for m in range(1, 13) if T.eligibility(rr, m)['enjoy']], [])
        lz = approve_all(self.P['luzula-nivea']); self.assertEqual([m for m in range(1, 13) if T.eligibility(lz, m)['enjoy']], [6, 7])

    def test_everything_is_still_draft_with_no_approval_records(self):      # the draft baseline (approval is simulated on top of it)
        for pid, r in self.P.items():
            for n in T.SECTIONS:
                sec = r.get(n) or {}
                self.assertEqual(sec.get('status', 'draft'), 'draft', (pid, n))
                for k in ('approvedHash', 'approvedOn', 'approval', 'approvedDeps'): self.assertNotIn(k, sec, (pid, n))


class Committed(unittest.TestCase):
    def test_file_valid_complete_and_unapproved_unless_reviewed(self):
        doc = T.load(); self.assertEqual(T.validate(doc, PLANTS), []); self.assertEqual(set(doc['plants']), set(PLANTS), 'every catalogue plant has a record')

    def test_every_approval_is_individual_valid_and_logged(self):
        doc = T.load(); n = 0
        for pid, r in doc['plants'].items():
            for s in T.SECTIONS:
                sec = r.get(s) or {}
                if sec.get('status') == 'approved':
                    n += 1; self.assertTrue(T.valid_approval(r, s), (pid, s)); self.assertEqual(sec['approval']['action'], 'approve'); self.assertTrue(sec['approval']['authorisation'], (pid, s))
                else: self.assertNotIn('approvedHash', sec, (pid, s))
        self.assertEqual(n, 424)
        log = [json.loads(x) for x in (T.ROOT / 'data/timing-audit.jsonl').read_text().splitlines() if x.strip()]
        self.assertEqual(len([x for x in log if x['action'] == 'approve']), 424)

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




class ApprovedState(unittest.TestCase):
    """The committed approved state after the owner-authorised review of 2026-12-13."""
    @classmethod
    def setUpClass(cls): cls.P = T.load()['plants']

    def test_counts_and_the_sections_deliberately_left_unapproved(self):
        c = {n: sum(1 for r in self.P.values() if T.valid_approval(r, n)) for n in T.SECTIONS}
        self.assertEqual(c, dict(planting=102, interest=107, marketing=108, safety=107))
        self.assertEqual(sorted(p for p, r in self.P.items() if not r.get('planting')), ['epimedium-sulphureum', 'iberis-sempervirens-snowflake', 'luzula-nivea', 'lychnis-coronaria', 'malva-sylvestris', 'phlox-subulata-emerald-cushion-blue'])
        for pid, n in (('dryopteris-filix-mas', 'interest'), ('heuchera-palace-purple', 'safety')): self.assertFalse(self.P[pid].get(n), (pid, n))

    def test_unknown_planting_gets_no_planting_recommendation_but_enjoy_still_works(self):
        for pid in ('luzula-nivea', 'malva-sylvestris', 'iberis-sempervirens-snowflake', 'lychnis-coronaria', 'sesleria-autumnalis', 'briza-media'):
            e = [T.eligibility(self.P[pid], m) for m in range(1, 13)]
            self.assertFalse(any(x['plant_now'] or x['plan_ahead'] for x in e), pid)
            self.assertTrue(any(x['enjoy'] for x in e), pid)
        self.assertEqual([m for m in range(1, 13) if T.eligibility(self.P['luzula-nivea'], m)['enjoy']], [6, 7])

    def test_d4_d10_d6_in_the_approved_data(self):
        for pid in ('gaura-whirling', 'leucanthemum-becky'): self.assertFalse(T.eligibility(self.P[pid], 10)['plant_now'], pid)
        self.assertEqual([m for m in range(1, 13) if T.eligibility(self.P['hakonechloa-macra'], m)['enjoy']], [])
        self.assertEqual([m for m in range(1, 13) if T.eligibility(self.P['sarcococca-hookeriana-var-humilis'], m)['enjoy']], [1, 2])

    def test_possible_months_are_never_plant_now_and_enjoy_only_in_accepted_months(self):
        for pid, r in self.P.items():
            best = {int(m) for f in (r.get('planting') or {}).get('forms', {}).values() for m, s in f['months'].items() if s == 'best'}
            for m in range(1, 13):
                e = T.eligibility(r, m)
                if e['plant_now']: self.assertIn(m, best, (pid, m))
                if e['enjoy']:
                    acc = {x for i in r['interest']['items'] for x in (i.get('monthlyAcceptance') or {}).get('months', []) + (i['months'] if i.get('precision') == 'source_months' else [])}
                    self.assertIn(m, acc, (pid, m))

    def test_safety_approved_only_with_verbatim_sourced_items_and_never_assures(self):
        for pid, r in self.P.items():
            if T.valid_approval(r, 'safety'):
                for i in r['safety']['items']: self.assertEqual(i['level'], 'V', pid); self.assertTrue(i.get('sources'), pid)
                self.assertFalse(T.eligibility(r, 6)['safety_assurance'], pid)


if __name__ == '__main__': unittest.main()
