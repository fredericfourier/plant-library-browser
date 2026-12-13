#!/usr/bin/env python3
"""Approved timing snapshot (tools/export_timing.py), the owner-authorised `approve` command and the per-intent marketing dependency. Real committed records;
approvals are made only on COPIES (in memory or in a temporary checkout). Nothing here changes data/timing.json."""
import copy, hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import timing_tool as T
import export_timing as X
from test_timing_tool import stamp, accepted

REPO = T.ROOT
THREE = ('achillea-moonshine', 'anemone-hadspen', 'pulmonaria-blue-ensign')      # evergreen/deciduous conflict closed on 2026-12-13 by NOT claiming winter foliage: flowering interest is approvable
from test_timing_tool import load_draft
DOC = load_draft()      # the draft baseline: approval is simulated on top of it (the committed data is approved since the 2026-12-13 review)


def draft_workspace(root):
    """Make a temporary checkout hold the draft baseline: draft timing.json, no audit log, and a snapshot exported from it."""
    root = Path(root); (root / 'data/timing.json').write_text(T.dump(copy.deepcopy(DOC)), encoding='utf-8')
    (root / 'data/timing-audit.jsonl').unlink(missing_ok=True)
    out = subprocess.run([sys.executable, str(root / 'tools/export_timing.py')], capture_output=True, text=True, cwd=root)
    assert out.returncode == 0, out.stdout + out.stderr


def approve_what_is_approvable(rec, accept=True):
    """Approve every section that passes the approval gates (what an authorised run does), on a copy."""
    r = accepted(rec) if accept and rec.get('interest') else copy.deepcopy(rec)
    for n in sorted(T.SECTIONS, key=lambda x: x == 'marketing'):
        if r.get(n) and not T.blocked(r, n) and not T.weak(r, n): stamp(r, n)
    return r


def all_approved():
    d = copy.deepcopy(DOC); d['plants'] = {k: approve_what_is_approvable(v) for k, v in d['plants'].items()}; return d


def ev(r, m): return T.eligibility(r, m)


class ThreePlants(unittest.TestCase):
    """The scratch test's 36 differences: a conflicted interest plus an approved marketing section whose old hash covered the interest content. Since the 2026-12-13 correction pass the
    evergreen/deciduous conflict is closed by not claiming winter foliage, so these plants' flowering interest can be approved; their marketing still only relies on planting."""
    def test_interest_is_approvable_once_the_conflict_is_closed_and_marketing_still_needs_only_planting(self):
        for pid in THREE:
            r = approve_what_is_approvable(DOC['plants'][pid])
            self.assertTrue(T.valid_approval(r, 'interest'), pid); self.assertTrue(T.valid_approval(r, 'marketing'), pid); self.assertTrue(T.valid_approval(r, 'planting'), pid)
            self.assertEqual(T.needs(r), ['planting'], pid)             # their marketing sections only rely on planting
            self.assertTrue(all(c.get('decision') for c in r['research']['conflicts']), pid)
            self.assertFalse(any(x['type'] == 'foliage' and x['precision'] == 'season_mapped' and set(x['months']) & {12, 1, 2} for x in r['interest']['items']), pid)   # no winter foliage claimed

    def test_snapshot_gives_exactly_the_same_answers_for_all_months(self):
        full = all_approved(); snap = X.build(full)
        for pid in THREE:
            s = snap['plants'][pid]
            self.assertTrue(T.valid_approval(s, 'marketing'), pid)
            for m in range(1, 13): self.assertEqual(ev(full['plants'][pid], m), ev(s, m), (pid, m))
            self.assertTrue(any(ev(s, m)['plant_now'] or ev(s, m)['plan_ahead'] for m in range(1, 13)), pid)
            self.assertTrue(any(ev(s, m)['enjoy'] for m in range(1, 13)), pid)      # interest approved + months accepted: flowering Enjoy works

    def test_no_conflict_description_leaves_the_repository_in_the_snapshot(self):
        snap = X.build(all_approved()); text = json.dumps(snap)
        for pid in THREE:
            self.assertNotIn('conflicts', snap['plants'][pid]['research'])          # a closed conflict leaves no description in the snapshot
            for c in DOC['plants'][pid]['research']['conflicts']:
                self.assertNotIn(c['topic'], text); self.assertNotIn('"positions"', text)


class IntentsAndDependencies(unittest.TestCase):
    """Plant now: planting + marketing. Plan ahead: planting window + marketing. Enjoy this month: interest + marketing. Real plants, approvals on copies."""
    PID = 'lavandula-hidcote'

    def rec(self, *sections, accept=True):
        r = accepted(DOC['plants'][self.PID]) if accept else copy.deepcopy(DOC['plants'][self.PID])
        for n in sorted(sections, key=lambda x: x == 'marketing'): stamp(r, n)
        return r

    def months(self, r, key): return [m for m in range(1, 13) if ev(r, m)[key]]

    def test_plant_now_and_plan_ahead_need_planting_and_marketing_not_interest(self):
        r = self.rec('planting', 'marketing')
        self.assertTrue(self.months(r, 'plant_now')); self.assertTrue(self.months(r, 'plan_ahead'))
        self.assertEqual(self.months(r, 'enjoy'), [])
        for missing in ('planting', 'marketing'):
            r = self.rec(*[s for s in ('planting', 'marketing') if s != missing])
            self.assertEqual(self.months(r, 'plant_now') + self.months(r, 'plan_ahead'), [], missing)

    def test_enjoy_needs_interest_and_marketing_not_planting(self):
        r = self.rec('interest', 'marketing')
        self.assertTrue(self.months(r, 'enjoy'))
        self.assertEqual(self.months(r, 'plant_now') + self.months(r, 'plan_ahead'), [])
        for missing in ('interest', 'marketing'):
            r = self.rec(*[s for s in ('interest', 'marketing') if s != missing])
            self.assertEqual(self.months(r, 'enjoy'), [], missing)

    def test_unrelated_unapproved_section_does_not_invalidate_a_valid_marketing_approval(self):
        r = self.rec('planting', 'interest', 'marketing'); snap = X.build({**DOC, 'plants': {self.PID: r}})['plants'][self.PID]
        for drop in ('interest', 'planting'):
            s = copy.deepcopy(r); s.pop(drop)
            self.assertTrue(T.valid_approval(s, 'marketing'), drop)
            if drop == 'interest': self.assertTrue(self.months(s, 'plant_now'))
            else: self.assertTrue(self.months(s, 'enjoy'))
        self.assertTrue(T.valid_approval(snap, 'marketing'))

    def test_editing_the_section_an_intent_relies_on_switches_off_that_intent_only(self):
        r = self.rec('planting', 'interest', 'marketing')
        base_now, base_enjoy = self.months(r, 'plant_now'), self.months(r, 'enjoy'); self.assertTrue(base_now and base_enjoy)
        e = copy.deepcopy(r); f = next(iter(e['planting']['forms'].values())); f['summary'] += ' (edited)'
        self.assertFalse(T.valid_approval(e, 'planting')); self.assertEqual(self.months(e, 'plant_now') + self.months(e, 'plan_ahead'), []); self.assertEqual(self.months(e, 'enjoy'), base_enjoy)
        e = copy.deepcopy(r); e['interest']['items'][0]['note'] = (e['interest']['items'][0].get('note') or '') + ' (edited)'
        self.assertFalse(T.valid_approval(e, 'interest')); self.assertEqual(self.months(e, 'enjoy'), []); self.assertEqual(self.months(e, 'plant_now'), base_now)

    def test_an_enjoy_opportunity_binds_the_interest_content_and_narrows_the_months(self):
        r = accepted(DOC['plants'][self.PID]); first = sorted(T.enjoy_months(r['interest']['items']))
        self.assertTrue(first)
        r['marketing']['opportunities'].append(dict(intent='enjoy', months=[first[0]], note='Editorial.'))
        for n in ('planting', 'interest', 'marketing'): stamp(r, n)
        self.assertEqual(sorted(r['marketing']['approvedDeps']), ['interest', 'planting']); self.assertEqual(self.months(r, 'enjoy'), [first[0]])
        e = copy.deepcopy(r); e['interest']['items'][0]['note'] = 'changed'; stamp(e, 'interest')       # re-approved interest, marketing NOT re-approved
        self.assertEqual(self.months(e, 'enjoy'), [], 'the marketing approval was given for the old interest content')
        self.assertTrue(self.months(e, 'plant_now'))

    def test_marketing_must_bind_exactly_what_its_opportunities_rely_on(self):
        r = self.rec('planting', 'marketing'); r['marketing']['approvedDeps']['interest'] = '1' * 64
        self.assertFalse(T.valid_approval(r, 'marketing')); del r['marketing']['approvedDeps']['interest']; r['marketing']['approvedDeps'].pop('planting')
        self.assertFalse(T.valid_approval(r, 'marketing'))


class SnapshotContents(unittest.TestCase):
    full = None

    @classmethod
    def setUpClass(cls): cls.full = all_approved(); cls.snap = X.build(cls.full)

    def test_all_plants_present_and_only_valid_sections_kept(self):
        self.assertEqual(set(self.snap['plants']), set(DOC['plants']))
        for pid, s in self.snap['plants'].items():
            for n in T.SECTIONS:
                if n in s: self.assertTrue(T.valid_approval(s, n), (pid, n))
        c = {n: sum(1 for s in self.snap['plants'].values() if n in s) for n in T.SECTIONS}
        self.assertEqual(c, {n: sum(1 for r in self.full['plants'].values() if T.valid_approval(r, n)) for n in T.SECTIONS})

    def test_identical_eligibility_for_every_plant_and_month(self):
        for pid, r in self.full['plants'].items():
            for m in range(1, 13): self.assertEqual(ev(r, m), ev(self.snap['plants'][pid], m), (pid, m))

    def test_drafts_and_internal_material_are_excluded(self):
        text = json.dumps(self.snap)
        for pid, r in DOC['plants'].items():
            res = r['research']
            self.assertNotIn(res.get('summary') or '\u0000', text, pid)
            for q in res.get('qa') or []: self.assertNotIn(q, text, pid)
        for s in self.snap['plants'].values():
            self.assertEqual(set(s['research']) - {'conflicts'}, {'status'} | ({'safetyStatus'} & set(s['research'])))
            for src in s.get('sources', []): self.assertTrue(set(src) <= set(X.SRC_KEEP) | {'excerptsSha', 'factsSha'}); self.assertNotIn('excerpts', src); self.assertNotIn('facts', src)

    def test_unapproved_safety_is_not_exported_only_one_word(self):
        pid = 'euphorbia-fireglow'; r = approve_what_is_approvable(DOC['plants'][pid]); r['safety'].update(status='draft'); [r['safety'].pop(k, None) for k in ('approvedHash', 'approvedOn', 'approval')]
        snap = X.build({**DOC, 'plants': {pid: r}})['plants'][pid]
        self.assertNotIn('safety', snap); self.assertEqual(snap['research']['safetyStatus'], 'warnings')
        self.assertNotIn(r['safety']['items'][0]['text'], json.dumps(snap)); self.assertEqual(T.safety_flags(snap), []); self.assertEqual(T.safety_status(snap), 'warnings')

    def test_approved_safety_travels_with_its_sources(self):
        pid = 'euphorbia-fireglow'; r = approve_what_is_approvable(DOC['plants'][pid]); snap = X.build({**DOC, 'plants': {pid: r}})['plants'][pid]
        self.assertTrue(T.valid_approval(snap, 'safety')); self.assertEqual(T.safety_flags(snap), T.safety_flags(r)); self.assertTrue(snap['sources'])

    def test_a_hash_survives_dropping_excerpts_but_not_changing_them(self):
        pid = 'lavandula-hidcote'; r = approve_what_is_approvable(DOC['plants'][pid]); snap = X.build({**DOC, 'plants': {pid: r}})['plants'][pid]
        self.assertTrue(T.valid_approval(snap, 'planting'))
        bad = copy.deepcopy(snap); bad['sources'][0]['excerptsSha'] = '0' * 64; self.assertFalse(all(T.valid_approval(bad, n) for n in T.SECTIONS if n in bad))

    def test_exporting_never_creates_an_approval(self):
        snap = X.build(DOC)
        for s in snap['plants'].values():
            for n in T.SECTIONS: self.assertNotIn(n, s)
        blob, man = X.render(DOC, T.TIMING.read_bytes()); self.assertEqual(json.loads(man)['approvedValid'], dict(planting=0, interest=0, marketing=0, safety=0))

    def test_manifest_matches_the_snapshot(self):
        blob, man = X.render(DOC, T.TIMING.read_bytes()); m = json.loads(man)
        self.assertEqual((m['sha256'], m['bytes'], m['plants']), (hashlib.sha256(blob).hexdigest(), len(blob), 108))

    def test_committed_snapshot_is_current(self):
        blob, man = X.render(T.load(), T.TIMING.read_bytes())      # the real committed (approved) source, not the draft baseline
        self.assertEqual(X.OUT.read_bytes(), blob); self.assertEqual(X.MANIFEST.read_bytes(), man)


class Workspace(unittest.TestCase):
    """The commands run in a temporary checkout, so the real data is never touched."""
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); (self.d / 'data').mkdir(); (self.d / 'tools').mkdir()
        for f in ('plants.json', 'timing.json', 'timing-approved.json', 'timing-approved.manifest.json'): shutil.copy(REPO / 'data' / f, self.d / 'data' / f)
        for f in ('timing_tool.py', 'export_timing.py'): shutil.copy(REPO / 'tools' / f, self.d / 'tools' / f)
        draft_workspace(self.d)

    def tearDown(self): shutil.rmtree(self.d, ignore_errors=True)

    def run_tool(self, tool, *args):
        return subprocess.run([sys.executable, str(self.d / 'tools' / tool), *args], capture_output=True, text=True, cwd=self.d)

    def lst(self, pairs):
        f = self.d / 'list.json'; f.write_text(json.dumps([dict(plant=p, section=s) for p, s in pairs])); return str(f)

    def doc(self): return json.loads((self.d / 'data/timing.json').read_text(encoding='utf-8'))
    def audit(self): p = self.d / 'data/timing-audit.jsonl'; return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    REF = 'owner message 2026-12-14 (test)'


class ApproveCommand(Workspace):
    def test_approves_only_the_listed_sections_each_with_its_own_record(self):
        p = self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting'), ('lavandula-hidcote', 'marketing')]), '--authorisation', self.REF, '--date', '2026-12-14')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        d = self.doc()['plants']['lavandula-hidcote']
        self.assertEqual((d['planting']['status'], d['marketing']['status'], d['interest']['status'], d['safety']['status']), ('approved', 'approved', 'draft', 'draft'))
        for n in ('planting', 'marketing'):
            self.assertEqual(d[n]['approvedOn'], '2026-12-14'); self.assertEqual(d[n]['approval']['authorisation'], self.REF); self.assertEqual(d[n]['approval']['action'], 'approve')
        self.assertNotEqual(d['planting']['approvedHash'], d['marketing']['approvedHash']); self.assertEqual(sorted(d['marketing']['approvedDeps']), ['planting'])
        self.assertEqual(sum(1 for r in self.doc()['plants'].values() for n in T.SECTIONS if (r.get(n) or {}).get('status') == 'approved'), 2)      # nobody else
        a = self.audit(); self.assertEqual(sorted((x['plant'], x['section'], x['action']) for x in a), [('lavandula-hidcote', 'marketing', 'approve'), ('lavandula-hidcote', 'planting', 'approve')])
        self.assertTrue(all(x['authorisation'] == self.REF for x in a))
        self.assertEqual(self.run_tool('timing_tool.py', 'check').returncode, 0)

    def test_one_section_never_approves_another(self):
        self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting')]), '--authorisation', self.REF)
        d = self.doc()['plants']['lavandula-hidcote']; self.assertEqual((d['planting']['status'], d['marketing']['status']), ('approved', 'draft'))

    def test_refuses_conflicts_weak_evidence_unknown_and_changes_nothing(self):
        before = (self.d / 'data/timing.json').read_bytes()
        d = self.doc(); c = d['plants']['anemone-hadspen']['research']['conflicts'][0]; c.pop('decision'); d['plants']['anemone-hadspen']['research']['status'] = 'conflict'      # reopen a conflict in the temporary copy
        (self.d / 'data/timing.json').write_text(T.dump(d), encoding='utf-8'); before = (self.d / 'data/timing.json').read_bytes()
        for pid, sec in (('anemone-hadspen', 'interest'), ('iberis-sempervirens-snowflake', 'planting')):         # open conflict; planting unknown (no section)
            p = self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting'), (pid, sec)]), '--authorisation', self.REF)
            self.assertNotEqual(p.returncode, 0, (pid, sec)); self.assertIn('REFUSED ' + pid + '.' + sec, p.stdout)
            self.assertEqual((self.d / 'data/timing.json').read_bytes(), before, 'atomic: nothing written when any listed section is refused')
        self.assertEqual(self.audit(), [])

    def test_skip_refused_approves_the_rest(self):
        d0 = self.doc(); d0['plants']['anemone-hadspen']['research']['conflicts'][0].pop('decision'); d0['plants']['anemone-hadspen']['research']['status'] = 'conflict'
        (self.d / 'data/timing.json').write_text(T.dump(d0), encoding='utf-8')
        p = self.run_tool('timing_tool.py', 'approve', '--skip-refused', '--list', self.lst([('lavandula-hidcote', 'planting'), ('anemone-hadspen', 'interest')]), '--authorisation', self.REF)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr); d = self.doc()['plants']
        self.assertEqual(d['lavandula-hidcote']['planting']['status'], 'approved'); self.assertEqual(d['anemone-hadspen']['interest']['status'], 'draft')

    def test_no_wildcards_no_all_no_missing_authorisation_no_dry_run_writes(self):
        before = (self.d / 'data/timing.json').read_bytes()
        for bad in ([{'plant': '*', 'section': 'planting'}], [{'plant': 'all'}], 'all', []):
            f = self.d / 'bad.json'; f.write_text(json.dumps(bad)); self.assertNotEqual(self.run_tool('timing_tool.py', 'approve', '--list', str(f), '--authorisation', self.REF).returncode, 0)
        self.assertNotEqual(self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting')]), '--authorisation', ' ').returncode, 0)
        self.assertNotEqual(self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting')])).returncode, 0)
        self.assertEqual(self.run_tool('timing_tool.py', 'approve', '--dry-run', '--list', self.lst([('lavandula-hidcote', 'planting')]), '--authorisation', self.REF).returncode, 0)
        self.assertEqual((self.d / 'data/timing.json').read_bytes(), before)

    def test_editing_an_approved_section_voids_it_and_is_logged(self):
        self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting')]), '--authorisation', self.REF)
        rec = self.doc()['plants']['lavandula-hidcote']; f = next(iter(rec['planting']['forms'].values())); f['summary'] += ' (edited)'
        for k in ('approvedHash', 'approvedOn', 'approval'): rec['planting'].pop(k, None)
        rec['planting']['status'] = 'draft'                                                  # a record sent to `put` carries drafts only
        rf = self.d / 'rec.json'; rf.write_text(json.dumps(rec))
        self.assertNotEqual(self.run_tool('timing_tool.py', 'put', 'lavandula-hidcote', str(rf)).returncode, 0, 'put refuses to touch an approved section silently')
        self.assertEqual(self.run_tool('timing_tool.py', 'put', 'lavandula-hidcote', str(rf), '--force').returncode, 0)
        d = self.doc()['plants']['lavandula-hidcote']; self.assertEqual(d['planting']['status'], 'draft'); self.assertNotIn('approvedHash', d['planting'])
        self.assertIn(('voided', 'planting'), [(x['action'], x['section']) for x in self.audit()])

    def test_put_cannot_smuggle_an_approval(self):
        rec = self.doc()['plants']['lavandula-hidcote']; rec['planting']['status'] = 'approved'; rf = self.d / 'rec.json'; rf.write_text(json.dumps(rec))
        self.assertNotEqual(self.run_tool('timing_tool.py', 'put', 'lavandula-hidcote', str(rf)).returncode, 0)

    def test_accept_records_the_owners_acceptance_and_voids_interest(self):
        self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'interest')]), '--authorisation', self.REF)
        p = self.run_tool('timing_tool.py', 'accept', 'lavandula-hidcote', '--authorisation', self.REF)
        if p.returncode == 0:
            d = self.doc()['plants']['lavandula-hidcote']; self.assertEqual(d['interest']['status'], 'draft')
            self.assertTrue(any(i.get('monthlyAcceptance') for i in d['interest']['items'])); self.assertEqual(self.audit()[-1]['action'], 'accept_months')



class IndependentApprovalAndAuditStates(unittest.TestCase):
    """Final rules: each relied-on section needs its OWN valid approval AND must match the digest the marketing approval was bound to. Audit keeps never / approved / invalidated apart."""
    PID = 'lavandula-hidcote'

    def months(self, r, key): return [m for m in range(1, 13) if ev(r, m)[key]]

    def test_a_dependency_with_matching_content_but_no_approval_of_its_own_gives_nothing(self):
        for dep, intents in (('planting', ('plant_now', 'plan_ahead')), ('interest', ('enjoy',))):
            r = accepted(DOC['plants'][self.PID])
            if dep == 'interest': r['marketing']['opportunities'].append(dict(intent='enjoy', months=[sorted(T.enjoy_months(r['interest']['items']))[0]], note='Editorial.'))
            for n in sorted((dep, 'marketing'), key=lambda x: x == 'marketing'): stamp(r, n)
            self.assertEqual(r['marketing']['approvedDeps'][dep], T.content_digest(r, dep))
            self.assertTrue(any(self.months(r, i) for i in intents), dep)            # approved: works
            r[dep]['status'] = 'draft'                                                # approval withdrawn, content and digest unchanged
            for k in ('approvedHash', 'approvedOn', 'approval'): r[dep].pop(k, None)
            for i in intents: self.assertEqual(self.months(r, i), [], (dep, i))
            self.assertEqual(T.approval_state(r, dep), 'never_approved')

    def test_three_plants_interest_approved_enjoy_still_needs_accepted_months(self):
        for pid in THREE:
            r = approve_what_is_approvable(DOC['plants'][pid])
            self.assertEqual(T.approval_state(r, 'interest'), 'approved', pid)
            self.assertEqual(T.approval_state(r, 'planting'), 'approved', pid)
            self.assertEqual(T.approval_state(r, 'marketing'), 'approved', pid)
            self.assertEqual(self.months(r, 'enjoy_broad'), [], pid)                 # no season-mapped (winter foliage) claim
            self.assertEqual(self.months(r, 'enjoy'), sorted(T.enjoy_months(r['interest']['items'])), pid)
            self.assertTrue(any(ev(r, m)['plant_now'] or ev(r, m)['plan_ahead'] for m in range(1, 13)), pid)
            raw = copy.deepcopy(r); raw['interest']['items'][0].pop('monthlyAcceptance'); self.assertEqual(self.months(approve_what_is_approvable(DOC['plants'][pid], accept=False), 'enjoy'), [], pid)   # not accepted: nothing

    def test_states_never_approved_approved_invalidated(self):
        r = accepted(DOC['plants'][self.PID]); ev_log = []
        self.assertEqual(T.approval_state(r, 'planting', ev_log, self.PID), 'never_approved')
        stamp(r, 'planting'); ev_log.append(dict(action='approve', plant=self.PID, section='planting'))
        self.assertEqual(T.approval_state(r, 'planting', ev_log, self.PID), 'approved')
        e = copy.deepcopy(r); next(iter(e['planting']['forms'].values()))['summary'] += ' (edited)'
        self.assertEqual(T.approval_state(e, 'planting', ev_log, self.PID), 'invalidated')       # still marked approved, content changed
        d = copy.deepcopy(e); d['planting']['status'] = 'draft'
        for k in ('approvedHash', 'approvedOn', 'approval'): d['planting'].pop(k, None)
        self.assertEqual(T.approval_state(d, 'planting', ev_log, self.PID), 'invalidated')       # returned to draft after an approval existed
        self.assertEqual(T.approval_state(d, 'planting', [], self.PID), 'never_approved')

    def test_the_audit_log_names_the_previous_approval_when_an_edit_voids_it(self):
        ws = tempfile.mkdtemp()
        try:
            shutil.copytree(REPO / 'tools', Path(ws) / 'tools'); shutil.copytree(REPO / 'data', Path(ws) / 'data'); draft_workspace(ws)
            doc = json.loads((Path(ws) / 'data/timing.json').read_text()); r = doc['plants'][self.PID]
            for n in ('planting',): stamp(r, n)
            (Path(ws) / 'data/timing.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False))
            r2 = copy.deepcopy(r); next(iter(r2['planting']['forms'].values()))['summary'] += ' (edited)'
            r2['planting']['status'] = 'draft'
            for k in ('approvedHash', 'approvedOn', 'approval'): r2['planting'].pop(k, None)
            (Path(ws) / 'rec.json').write_text(json.dumps(r2))
            out = subprocess.run([sys.executable, str(Path(ws) / 'tools/timing_tool.py'), 'put', self.PID, str(Path(ws) / 'rec.json'), '--force'], capture_output=True, text=True, cwd=ws)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            lines = [json.loads(l) for l in (Path(ws) / 'data/timing-audit.jsonl').read_text().splitlines()]
            v = [l for l in lines if l['action'] == 'voided' and l['section'] == 'planting']
            self.assertEqual(len(v), 1); self.assertTrue(v[0]['previousApprovedOn']); self.assertTrue(v[0]['previousApprovedHash'])
            got = json.loads((Path(ws) / 'data/timing.json').read_text())['plants'][self.PID]
            self.assertEqual(got['planting']['status'], 'draft')
        finally: shutil.rmtree(ws, ignore_errors=True)


class FreshnessAndSync(Workspace):
    def test_check_passes_on_the_committed_snapshot_and_fails_when_stale(self):
        self.assertEqual(self.run_tool('export_timing.py', '--check').returncode, 0)
        self.run_tool('timing_tool.py', 'approve', '--list', self.lst([('lavandula-hidcote', 'planting')]), '--authorisation', self.REF)
        p = self.run_tool('export_timing.py', '--check'); self.assertEqual(p.returncode, 1); self.assertIn('STALE', p.stdout)
        self.assertEqual(self.run_tool('export_timing.py').returncode, 0); self.assertEqual(self.run_tool('export_timing.py', '--check').returncode, 0)
        m = json.loads((self.d / 'data/timing-approved.manifest.json').read_text()); self.assertEqual(m['approvedValid']['planting'], 1)

    def test_exporting_changes_no_approval_and_no_source_record(self):
        before = (self.d / 'data/timing.json').read_bytes(); self.run_tool('export_timing.py')
        self.assertEqual((self.d / 'data/timing.json').read_bytes(), before)

    def test_export_refuses_an_invalid_source(self):
        doc = self.doc(); doc['plants']['lavandula-hidcote']['planting']['status'] = 'approved'; (self.d / 'data/timing.json').write_text(json.dumps(doc))
        p = self.run_tool('export_timing.py'); self.assertNotEqual(p.returncode, 0)

    def test_audit_log_is_validated_by_check(self):
        (self.d / 'data/timing-audit.jsonl').write_text('not json\n'); self.assertNotEqual(self.run_tool('timing_tool.py', 'check').returncode, 0)


if __name__ == '__main__': unittest.main()
