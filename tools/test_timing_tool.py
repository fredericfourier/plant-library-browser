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
        sources=[dict(id='S1', label='RHS perennials planting guide', url='https://www.rhs.org.uk/x', checked='2026-12-13', quote='Perennials are best planted in spring or autumn.', scope='group',
                      scopeNote='Herbaceous deciduous perennial: the page covers it.')],
        planting=dict(status='draft', forms=dict(container=dict(months=months(best=[3, 4, 10], possible=[1, 2, 5, 6, 7, 8, 9, 11, 12]), summary='Best spring and October; possible otherwise.',
                      basis=dict(best=dict(level='V', sources=['S1']), possible=dict(level='E', sources=['S1'], note='Container plants can go in at other times if not frozen.')))),
                      conditions=[dict(key='frozen_ground', text='Not in frozen ground.', level='V', sources=['S1'])]),
        interest=dict(status='draft', items=[dict(type='flowering', months=[6, 7, 8, 9], level='V', fromCatalogue=True)]),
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
        r = rec(); r['sources'][0]['quote'] = ''; self.assertTrue(any('quote' in e for e in errs(r)))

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
        r2 = copy.deepcopy(r); r2['sources'][0]['quote'] = 'Different wording.'; self.assertNotEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'][0]['checked'] = '2027-01-01'; r2['research']['summary'] = 'Other'; self.assertEqual(T.section_hash(r2, 'planting'), h)
        r2 = copy.deepcopy(r); r2['sources'].append(dict(id='S2', label='x', url='https://x.y', checked='2026-12-13', quote='q', scope='plant')); self.assertEqual(T.section_hash(r2, 'planting'), h)  # uncited source not hashed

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
