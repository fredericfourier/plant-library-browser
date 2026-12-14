#!/usr/bin/env python3
"""Tests for tools/export_care.py and the committed data/care-approved.json. Run: python3 tools/test_export_care.py   (stdlib only)"""
import collections, copy, hashlib, json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care_tool as C
import export_care as X

REPO = Path(__file__).resolve().parent.parent
DOC = json.loads((REPO / 'data/care.json').read_text())
SRC = (REPO / 'data/care.json').read_bytes()


def items(snap): return [i for l in snap['plants'].values() for i in l] + snap['general']


class Committed(unittest.TestCase):
    def test_snapshot_is_current_and_matches_its_manifest(self):
        blob, man = X.render(DOC, SRC)
        self.assertEqual((REPO / 'data/care-approved.json').read_bytes(), blob); self.assertEqual((REPO / 'data/care-approved.manifest.json').read_bytes(), man)
        m = json.loads(man); self.assertEqual((m['sha256'], m['bytes']), (hashlib.sha256(blob).hexdigest(), len(blob)))
        self.assertEqual((m['items'], m['plants'], m['approvedUnclassifiedSkipped']), (275, 108, 0))
        self.assertEqual(m['byTiming'], {'seasonal': 94, 'condition': 11, 'ongoing': 37, 'general': 133})
        self.assertEqual(m['byWeather'], {'none': 254, 'wording_conditional': 19, 'check_suggested': 2, 'check_required': 0})
        self.assertEqual(m['sourceSha256'], hashlib.sha256(SRC).hexdigest())

    def test_snapshot_carries_timing_weather_wording_source_and_approvals_unchanged(self):
        snap = json.loads((REPO / 'data/care-approved.json').read_text()); src = C.all_items(DOC); got = {i['id']: i for i in items(snap)}
        self.assertEqual(set(got), set(src))
        for cid, g in got.items():
            s = src[cid]
            for k in ('task', 'months', 'text', 'source', 'approvedHash', 'approvedOn', 'timing', 'weather', 'timingApproval'): self.assertEqual(g[k], s[k], (cid, k))
            self.assertEqual(g.get('keep'), s.get('keep')); self.assertEqual(g.get('season'), s.get('season'))
            self.assertTrue(C.timing_valid({**g, 'status': 'approved'}), cid)

    def test_no_month_is_invented_and_no_planting_data_is_in_the_snapshot(self):
        snap = json.loads((REPO / 'data/care-approved.json').read_text())
        self.assertTrue(all(i['months'] == [] for i in items(snap)))
        text = json.dumps(snap).lower(); self.assertNotIn('"planting"', text); self.assertNotIn('"interest"', text)


class Rules(unittest.TestCase):
    def render(self, mutate):
        d = copy.deepcopy(DOC); mutate(d); return X.build(d)

    def test_unclassified_and_draft_and_void_items_are_left_out(self):
        pid = 'salvia-amistad'
        def m(d):
            a, b = d['plants'][pid][:2]
            del a['timingApproval']                                    # approved but unclassified
            b['status'] = 'draft'; del b['approvedHash'], b['approvedOn'], b['timingApproval']   # draft
        snap, skipped = self.render(m)
        ids = {i['id'] for i in items(snap)}
        for it in DOC['plants'][pid][:2]: self.assertNotIn(it['id'], ids)
        self.assertIn(DOC['plants'][pid][2]['id'], ids)
        self.assertEqual(skipped, 1)                                   # only the approved-but-unclassified item counts as skipped; the draft is simply not approved

    def test_wording_edited_after_approval_stops_the_export(self):
        def m(d): d['plants']['salvia-amistad'][2]['text'] += ' Edited.'
        with self.assertRaises(X.ExportError) as c: self.render(m)    # a void approval makes data/care.json invalid: the export fails closed, nothing is written
        self.assertIn('does not match the content', str(c.exception))

    def test_a_changed_classification_is_not_exported_as_approved(self):
        def m(d): d['plants']['salvia-amistad'][1]['timing'] = 'general'
        with self.assertRaises(Exception) as c: self.render(m)         # validate refuses: timingApproval does not match
        self.assertIn('does not validate', str(c.exception))

    def test_export_is_deterministic(self):
        self.assertEqual(X.render(DOC, SRC), X.render(copy.deepcopy(DOC), SRC))


if __name__ == '__main__':
    unittest.main()
