#!/usr/bin/env python3
"""Approved care snapshot for consumers (Marketing Studio in the Control Centre), modelled on tools/export_timing.py.

  python3 tools/export_care.py            write data/care-approved.json and data/care-approved.manifest.json from data/care.json
  python3 tools/export_care.py --check    re-derive both in memory and compare with the committed files (CI runs this; fails when the snapshot is stale)

data/care.json (schema plant-care/2) stays the single source of truth. The snapshot keeps ONLY care items that are approved AND hash-valid AND carry a valid approved timing
classification (timing, weather, keep, timingApproval; see tools/care_tool.py). Drafts, void approvals and approved-but-unclassified items are left out: a consumer that does not
find an item treats it as HELD. Wording, source, months and approval hashes are copied unchanged; flags and review notes are not exported. Exporting approves nothing and never
derives months from timing or from the `season` hint.
data/care-approved.manifest.json = what the Control Centre checks before installing: sha256 and size of the snapshot, item and plant counts, the source file's sha256, and the
counts by timing category and weather sensitivity."""
import argparse, collections, hashlib, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care_tool as C

ROOT = C.ROOT
OUT = ROOT / 'data/care-approved.json'
MANIFEST = ROOT / 'data/care-approved.manifest.json'
SCHEMA = 'plant-care-approved/1'
KEEP = ('id', 'task', 'months', 'season', 'text', 'source', 'approvedHash', 'approvedOn', 'timing', 'weather', 'keep', 'timingApproval')


class ExportError(Exception):
    pass


def _item(it):
    o = {k: it[k] for k in KEEP if k in it}
    o['months'] = sorted(o['months'])
    return o


def build(doc):
    errs = C.validate(doc, C.plant_ids(), strict_timing=False)
    if errs: raise ExportError('data/care.json does not validate: ' + '; '.join(errs[:3]))
    out = dict(schema=SCHEMA, updated=doc.get('updated'), export=dict(source='data/care.json', tool='tools/export_care.py'), general=[], plants={})
    skipped = 0
    for it in doc.get('general', []):
        if C.timing_valid(it): out['general'].append(_item(it))
        elif it.get('status') == 'approved': skipped += 1
    for pid, items in sorted(doc['plants'].items()):
        keep = []
        for it in items:
            if C.timing_valid(it): keep.append(_item(it))
            elif it.get('status') == 'approved': skipped += 1
        if keep: out['plants'][pid] = keep
    for pid, items in out['plants'].items():          # fail closed: every exported item must verify exactly as it does in the full file
        for it in items:
            if not C.timing_valid({**it, 'status': 'approved'}): raise ExportError(f'{it["id"]}: exported item does not verify')
    return out, skipped


def render(doc, source_bytes):
    snap, skipped = build(doc); snap['export']['sourceSha256'] = hashlib.sha256(source_bytes).hexdigest()
    items = [i for l in snap['plants'].values() for i in l] + snap['general']
    blob = (json.dumps(snap, indent=1, ensure_ascii=False) + '\n').encode('utf-8')
    man = dict(schema=SCHEMA, file='care-approved.json', sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob), plants=len(snap['plants']), items=len(items), updated=snap.get('updated'),
               sourceSha256=snap['export']['sourceSha256'], byTiming={k: sum(1 for i in items if i['timing'] == k) for k in C.TIMINGS},
               byWeather={k: sum(1 for i in items if i['weather'] == k) for k in C.WEATHERS}, approvedUnclassifiedSkipped=skipped)
    return blob, (json.dumps(man, indent=1) + '\n').encode('utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('--check', action='store_true'); a = ap.parse_args()
    src = C.CARE.read_bytes(); doc = json.loads(src)
    try: blob, man = render(doc, src)
    except ExportError as e: sys.exit(f'refused: {e}')
    if a.check:
        ok = OUT.exists() and MANIFEST.exists() and OUT.read_bytes() == blob and MANIFEST.read_bytes() == man
        print('care-approved: committed snapshot is current' if ok else 'care-approved: the committed snapshot is STALE or missing: run `python3 tools/export_care.py` and commit data/care-approved.json and data/care-approved.manifest.json')
        return 0 if ok else 1
    OUT.write_bytes(blob); MANIFEST.write_bytes(man); print('wrote', OUT.name, 'and', MANIFEST.name, json.loads(man)['byTiming'])
    return 0


if __name__ == '__main__': sys.exit(main())
