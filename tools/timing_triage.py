#!/usr/bin/env python3
"""REVIEW AID ONLY. Sorts every attention flag of data/timing.json into the five categories the owner asked for. Changes nothing.

Categories: correction_required, owner_decision, insufficient_evidence, minor_editorial, ready.
The rules are deliberately simple and written down here; the reason text names the rule. They are triage, not horticultural approval.
  conflict flag            -> insufficient_evidence (conflict is kept, never resolved by guessing)
  planting unknown         -> insufficient_evidence (no plant-specific or genus source found)
  safety not assessed      -> insufficient_evidence (the RHS page has no 'Botanical details' safety block)
  interest unspecified     -> ready (by design 'unspecified' cannot create an Enjoy opportunity; scent has no stated months)
  catalogue months differ  -> by verdict and by what the page says:
      narrower                                   -> minor_editorial (catalogue months lie inside the period the page describes)
      page gives only a season (no month names, no early/mid/late, no range) and at least one month overlaps
                                                  -> minor_editorial (RHS is coarser than the catalogue; enjoy already uses only shared months)
      page gives months or a part-season / range, or nothing overlaps
                                                  -> owner_decision (accept the proposed catalogue months or keep them)
"""
import csv, json, re, sys, collections
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent)); import timing_tool as tt
MONTHS = r'january|february|march|april|may|june|july|august|september|october|november|december'
def explicit(w):
    w = (w or '').lower()
    return bool(re.search(MONTHS, w) or re.search(r'\b(early|mid|late)\b', w) or re.search(r'\bfrom\b[^.;]*\b(to|through|until)\b|\bthrough to\b', w))
def triage(doc):
    rows = []
    for pid, rec in sorted(doc['plants'].items()):
        for flag in tt.attention(rec):
            cat, why = 'owner_decision', ''
            if flag == 'unresolved source conflict': cat, why = 'insufficient_evidence', 'conflict kept: ' + '; '.join(c['topic'] for c in rec['research'].get('conflicts', []))
            elif flag == 'planting unknown': cat, why = 'insufficient_evidence', 'no plant-specific or genus planting source found; left unknown'
            elif flag == 'safety not assessed': cat, why = 'insufficient_evidence', 'no safety information on the RHS page; not assessed (not "none found")'
            elif flag == 'interest months not established': cat, why = 'ready', 'unspecified interest cannot create an Enjoy opportunity (scent or seedheads without stated months)'
            elif flag.startswith('catalogue flowering'):
                items = [i for i in rec['interest']['items'] if i.get('catalogueCheck') and i['catalogueCheck']['verdict'] in ('narrower', 'wider', 'differs')]
                it = items[0]; cc = it['catalogueCheck']; ov = set(it['months']) & set(cc.get('pageMonths') or [])
                if pid == 'sarcococca-hookeriana-var-humilis': cat, why = 'owner_decision', 'catalogue Jan-Mar, RHS winter, owner Dec-Mar (2 Dec); marketing uses Jan-Feb only until confirmed'
                elif cc['verdict'] == 'narrower': cat, why = 'minor_editorial', 'catalogue months lie inside the period the page describes'
                elif not explicit(cc.get('pageWording')) and ov: cat, why = 'minor_editorial', 'page gives only a season; shared months %s are the only ones used for Enjoy' % sorted(ov)
                else: cat, why = 'owner_decision', 'page wording is more specific than or does not overlap the catalogue (%s): proposed %s vs catalogue %s' % (cc['verdict'], cc.get('proposedMonths'), it['months'])
            rows.append((pid, flag, cat, why))
    return rows
if __name__ == '__main__':
    doc = tt.load(); rows = triage(doc)
    out = sys.argv[1] if len(sys.argv) > 1 else None
    if out:
        with open(out, 'w', newline='') as f: w = csv.writer(f); w.writerow(['plant', 'flag', 'category', 'reason']); w.writerows(rows)
    print('flag rows', len(rows), 'plants flagged', len({r[0] for r in rows}))
    print('by flag-row category', dict(collections.Counter(r[2] for r in rows)))
    order = ['correction_required', 'owner_decision', 'insufficient_evidence', 'minor_editorial', 'ready']
    worst = {}
    for pid, _, cat, _ in rows: worst[pid] = min(worst.get(pid, 9), order.index(cat))
    print('by plant, highest category', {order[k]: v for k, v in sorted(collections.Counter(worst.values()).items())})
