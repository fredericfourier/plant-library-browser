#!/usr/bin/env python3
"""Approved plant timing snapshot for consumers (Marketing Studio in the Control Centre), modelled on the care export (border-designer ux-prototype/tools/export_care.py).

  python3 tools/export_timing.py            write data/timing-approved.json and data/timing-approved.manifest.json from data/timing.json
  python3 tools/export_timing.py --check    re-derive both in memory and compare with the committed files (CI runs this; fails when the snapshot is stale)

data/timing.json (schema plant-timing/2) stays the single source of truth and the only place timing is written. The snapshot keeps ONLY:
  * sections that are approved and still valid (hash matches, no blocking conflict, evidence verified), each with its own approvedHash / approvedOn / approval record (and the
    approvedDeps of a marketing section);
  * the source records those sections cite, WITHOUT the verbatim excerpts and extracted facts (their SHA-256 digests stay, because the section hash covers them);
  * research.status for every plant, plus one word (safetyStatus: warnings | none_found) when an UNAPPROVED safety record exists, so the Control Centre can still warn the editor; and, for an unresolved conflict, only its id and the sections it affects (no description).
It drops draft research notes, QA notes, summaries, conflict positions, unapproved or void sections, unapproved safety classifications (kinds and text) and uncited sources.
It FAILS (nothing written) unless eligibility() gives exactly the same answer for every plant and month on the snapshot as on the full file. Exporting never approves anything.
data/timing-approved.manifest.json = what the Control Centre checks before installing: sha256 and size of the snapshot, plant count, updated date, the source file's sha256 and
how many sections are approved and valid. All 108 plants are always present, so the plant count is stable."""
import argparse, copy, datetime, hashlib, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timing_tool as T

ROOT = T.ROOT
SOURCE = T.TIMING
OUT = ROOT / 'data/timing-approved.json'
MANIFEST = ROOT / 'data/timing-approved.manifest.json'
SRC_KEEP = ('id', 'label', 'url', 'evidence', 'note', 'scope', 'scopeNote')


class ExportError(Exception):
    pass


def _source(s):
    o = {k: s[k] for k in SRC_KEEP if k in s}
    o['excerptsSha'] = T._digest(s.get('excerpts', [])); o['factsSha'] = T._digest(s.get('facts', {}))
    return o


def _plant(rec):
    o = {'research': {'status': rec['research']['status']}}
    open_ = [dict(id=c['id'], affects=sorted(c.get('affects') or []), decision='') for c in rec['research'].get('conflicts') or [] if not T.nfc(c.get('decision'))]
    if open_: o['research']['conflicts'] = open_
    if rec.get('safety') and not T.valid_approval(rec, 'safety') and T.safety_status(rec) in ('warnings', 'none_found'): o['research']['safetyStatus'] = T.safety_status(rec)   # one word, no classification
    keep = [s for s in T.SECTIONS if rec.get(s) and T.valid_approval(rec, s)]
    cited = set()
    for s in keep:
        o[s] = copy.deepcopy(rec[s])
        cited |= set(T._ids_in({k: v for k, v in rec[s].items() if k not in T.NOT_CONTENT}))
    by = {s['id']: s for s in rec.get('sources') or []}
    if cited: o['sources'] = [_source(by[i]) for i in sorted(cited) if i in by]
    return o


def build(doc):
    out = dict(schema=doc['schema'], updated=doc.get('updated'), registries=doc['registries'], export=dict(source='data/timing.json', tool='tools/export_timing.py'),
               plants={pid: _plant(rec) for pid, rec in sorted(doc['plants'].items())})
    for pid, rec in doc['plants'].items():                      # fail closed: the snapshot must behave exactly like the full file
        for m in range(1, 13):
            if T.eligibility(rec, m) != T.eligibility(out['plants'][pid], m): raise ExportError(f'{pid} month {m}: eligibility differs between the full file and the snapshot')
        for s in T.SECTIONS:
            if T.valid_approval(rec, s) != T.valid_approval(out['plants'][pid], s): raise ExportError(f'{pid}.{s}: approval validity differs between the full file and the snapshot')
    return out


def render(doc, source_bytes):
    snap = build(doc); snap['export']['sourceSha256'] = hashlib.sha256(source_bytes).hexdigest()
    blob = (json.dumps(snap, indent=1, ensure_ascii=False) + '\n').encode('utf-8')
    ok = {s: sum(1 for r in snap['plants'].values() if T.valid_approval(r, s)) for s in T.SECTIONS}
    man = dict(schema=snap['schema'], file='timing-approved.json', sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob), plants=len(snap['plants']), updated=snap.get('updated'),
               sourceSha256=snap['export']['sourceSha256'], approvedValid=ok)
    return blob, (json.dumps(man, indent=1) + '\n').encode('utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('--check', action='store_true'); a = ap.parse_args()
    src = SOURCE.read_bytes(); doc = json.loads(src)
    errs = T.validate(doc, T.load_plants())
    if errs: print('\n'.join(errs)); sys.exit('refused: data/timing.json does not validate; nothing written')
    try: blob, man = render(doc, src)
    except ExportError as e: sys.exit(f'refused: {e}')
    if a.check:
        ok = OUT.exists() and MANIFEST.exists() and OUT.read_bytes() == blob and MANIFEST.read_bytes() == man
        print('timing-approved: committed snapshot is current' if ok else 'timing-approved: the committed snapshot is STALE or missing: run `python3 tools/export_timing.py` and commit data/timing-approved.json and data/timing-approved.manifest.json')
        return 0 if ok else 1
    OUT.write_bytes(blob); MANIFEST.write_bytes(man); print('wrote', OUT.name, 'and', MANIFEST.name, json.loads(man)['approvedValid'])
    return 0


if __name__ == '__main__': sys.exit(main())
