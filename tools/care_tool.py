#!/usr/bin/env python3
"""Plant care data (data/care.json): validate, apply downloaded edits, one-off import of the proposed records. Stdlib only.

  care_tool.py check [--care data/care.json]          validate the file against data/plants.json (CI runs this)
  care_tool.py apply <downloaded.json> [--allow-stale] validate a file downloaded from the browser and write it to data/care.json
  care_tool.py import-proposals <triage.csv>           one-off: add the proposed items as DRAFTS (never approved); existing ids are left alone
  care_tool.py status                                  counts

Rules (see docs/PLANT_CARE.md)
  * data/care.json is separate from the generated data/plants.json, which this tool never writes.
  * An approved item carries approvedHash = content_hash(item). Change anything that is hashed and the approval no longer matches;
    the browser then returns the item to draft, and `check` fails on an approved item whose hash does not match.
  * Items are never silently dropped: `apply` refuses to remove an item that was approved in the file being replaced.
"""
import argparse, csv, datetime, hashlib, json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARE = ROOT / 'data/care.json'
PLANTS = ROOT / 'data/plants.json'
SCHEMA = 'plant-care/1'
TASKS = ('plant', 'water', 'soil_prep', 'stake', 'cut_back', 'deadhead', 'prune', 'divide', 'feed', 'mulch', 'winter_protection', 'spread_control', 'precaution', 'other')
SEASONS = ('spring', 'summer', 'autumn', 'winter')
STATUSES = ('draft', 'approved')
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
HASH = re.compile(r'^[0-9a-f]{64}$')
BLOCKING_FLAGS = ('STAKING_CONFLICT_CATALOGUE_FALSE',)   # an item with one of these cannot be approved until the conflict is resolved (flag removed in the browser); keep in step with care/care.js BLOCKING
ITEM_KEYS = {'id', 'task', 'months', 'season', 'text', 'source', 'status', 'approvedHash', 'approvedOn', 'flags'}


def nfc(s): return unicodedata.normalize('NFC', s or '').strip()


def content_hash(it):
    """SHA-256 of everything a customer would read: task, months, season, text, source label and url. Flags and source notes are not hashed.
    The browser (care/care.js, contentHash) builds the identical string."""
    src = it.get('source') or {}
    parts = [it.get('task') or '', ','.join(str(m) for m in sorted(it.get('months') or [])), it.get('season') or '', nfc(it.get('text')), nfc(src.get('label')), nfc(src.get('url'))]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()


ORDER = ('id', 'task', 'months', 'season', 'text', 'source', 'status', 'approvedHash', 'approvedOn', 'flags')


def canon(doc):
    """Stable key order, sorted plant ids and sorted months, so a Git diff shows only real changes."""
    def item(it):
        o = {k: it[k] for k in ORDER if k in it}; o['months'] = sorted(o['months'])
        o['source'] = {k: o['source'][k] for k in ('label', 'url', 'note') if k in o['source']}; return o
    return dict(schema=doc['schema'], updated=doc.get('updated'), general=[item(i) for i in doc['general']], plants={k: [item(i) for i in v] for k, v in sorted(doc['plants'].items()) if v})


def dump(d): return json.dumps(canon(d) if 'general' in d else d, indent=1, ensure_ascii=False) + '\n'
def file_sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def plant_ids():
    return {p['id'] for p in json.loads(PLANTS.read_text(encoding='utf-8'))['plants']}


def validate(doc, ids):
    """List of error strings (empty = valid)."""
    errs, seen = [], {}
    if not isinstance(doc, dict): return ['file is not a JSON object']
    if doc.get('schema') != SCHEMA: errs.append(f'schema must be {SCHEMA!r}')
    if not isinstance(doc.get('general'), list): errs.append('general must be a list')
    if not isinstance(doc.get('plants'), dict): errs.append('plants must be an object keyed by plant id')
    if errs: return errs
    groups = [('general', None, doc['general'])] + [(f'plants.{pid}', pid, items) for pid, items in doc['plants'].items()]
    for where, pid, items in groups:
        if pid is not None and pid not in ids: errs.append(f'{where}: unknown plant id (not one of the {len(ids)} catalogue ids)')
        if not isinstance(items, list): errs.append(f'{where}: must be a list'); continue
        for n, it in enumerate(items):
            w = f'{where}[{n}]'
            if not isinstance(it, dict): errs.append(f'{w}: not an object'); continue
            extra = set(it) - ITEM_KEYS
            if extra: errs.append(f'{w}: unknown field(s) {sorted(extra)}')
            iid = it.get('id')
            if not isinstance(iid, str) or not iid: errs.append(f'{w}: id is required')
            elif iid in seen: errs.append(f'{w}: duplicate care id {iid!r} (also {seen[iid]})')
            else: seen[iid] = w
            if it.get('task') not in TASKS: errs.append(f'{w}: task must be one of {TASKS}')
            m = it.get('months')
            if not isinstance(m, list) or any(type(x) is not int or not 1 <= x <= 12 for x in m) or len(set(m)) != len(m): errs.append(f'{w}: months must be a list of distinct integers 1-12 (empty if not season-specific)')
            if it.get('season') is not None and it.get('season') not in SEASONS: errs.append(f'{w}: season must be one of {SEASONS} when present')
            if it.get('season') and isinstance(m, list) and m: errs.append(f'{w}: season is only a hint while months are empty; remove it when months are set')
            if not isinstance(it.get('text'), str) or not nfc(it.get('text')): errs.append(f'{w}: text is required')
            s = it.get('source')
            if not isinstance(s, dict) or not nfc(s.get('label')): errs.append(f'{w}: source.label is required')
            else:
                if set(s) - {'label', 'url', 'note'}: errs.append(f'{w}: source may only hold label, url, note')
                if s.get('url') and not re.match(r'^https?://\S+$', s['url']): errs.append(f'{w}: source.url must be an http(s) link')
            st = it.get('status')
            if st not in STATUSES: errs.append(f'{w}: status must be one of {STATUSES}')
            if st == 'approved':
                if not HASH.match(str(it.get('approvedHash') or '')): errs.append(f'{w}: approved item needs approvedHash')
                elif it['approvedHash'] != content_hash(it): errs.append(f'{w}: approvedHash does not match the content (edited after approval; return it to draft)')
                if not DATE.match(str(it.get('approvedOn') or '')): errs.append(f'{w}: approved item needs approvedOn (YYYY-MM-DD)')
                if set(it.get('flags') or []) & set(BLOCKING_FLAGS): errs.append(f'{w}: approved item still has an unresolved catalogue conflict flag')
            elif st == 'draft' and ('approvedHash' in it or 'approvedOn' in it): errs.append(f'{w}: a draft must not carry approvedHash or approvedOn')
            if 'flags' in it and (not isinstance(it['flags'], list) or not all(isinstance(f, str) for f in it['flags'])): errs.append(f'{w}: flags must be a list of strings')
    return errs


def approved_items(doc):
    """The only items a customer-facing export may use: status approved AND approvedHash equal to the content hash AND no unresolved conflict. Drafts, void approvals and
    flagged conflicts are excluded. (No export exists yet; a later phase must use this and nothing else.)"""
    return {i: it for i, it in all_items(doc).items() if it.get('status') == 'approved' and it.get('approvedHash') == content_hash(it) and not set(it.get('flags') or []) & set(BLOCKING_FLAGS)}


def load_care(path=None):
    return json.loads(Path(path or CARE).read_text(encoding='utf-8'))


def all_items(doc):
    out = {it['id']: it for it in doc.get('general', [])}
    for items in doc.get('plants', {}).values():
        for it in items: out[it['id']] = it
    return out


def counts(doc):
    its = list(all_items(doc).values()); pl = doc.get('plants', {})
    return dict(plants_with_items=sum(1 for v in pl.values() if v), items=len(its), draft=sum(i['status'] == 'draft' for i in its), approved=sum(i['status'] == 'approved' for i in its),
                flagged_drafts=sum(1 for i in its if i['status'] == 'draft' and i.get('flags')), general=len(doc.get('general', [])))


def cmd_check(a):
    doc = load_care(a.care); errs = validate(doc, plant_ids())
    if errs: print('\n'.join(errs)); sys.exit(f'{len(errs)} problem(s) in {a.care}')
    print('care.json OK:', counts(doc))


def cmd_status(a): print(counts(load_care(a.care)))


def cmd_apply(a):
    new = json.loads(Path(a.file).read_text(encoding='utf-8')); old_raw = CARE.read_bytes(); old = json.loads(old_raw)
    base = new.pop('baseSha256', None)
    if base != hashlib.sha256(old_raw).hexdigest() and not a.allow_stale:
        sys.exit('refused: the downloaded file was edited from a different version of data/care.json (stale). Re-download from the current browser, or use --allow-stale after merging by hand.')
    errs = validate(new, plant_ids())
    if errs: print('\n'.join(errs)); sys.exit(f'refused: {len(errs)} problem(s); nothing written')
    before, after = all_items(old), all_items(new)
    lost = [i for i, it in before.items() if i not in after and it['status'] == 'approved']
    if lost: sys.exit(f'refused: approved item(s) removed: {lost}. Return them to draft first.')
    added = [i for i in after if i not in before]; removed = [i for i in before if i not in after]
    changed = [i for i in after if i in before and after[i] != before[i]]
    newly = [i for i in changed if after[i]['status'] == 'approved' and before[i]['status'] != 'approved']
    back = [i for i in changed if after[i]['status'] == 'draft' and before[i]['status'] == 'approved']
    new['updated'] = datetime.date.today().isoformat()
    CARE.write_text(dump(new), encoding='utf-8')
    print(f'applied: {len(added)} added, {len(removed)} removed, {len(changed)} changed ({len(newly)} newly approved, {len(back)} returned to draft). Review with `git diff data/care.json`, then commit.')


# ---- one-off import of the 216 proposed items (Border Designer audit triage CSV) -------------------------------------------------------------------------

def guess_task(category, text, flags, plant_type):
    """Task from the proposal's category; for pruning/seasonal items from the wording. Ambiguous wording is marked TASK_CHECK for the reviewer."""
    direct = dict(planting='plant', watering='water', staking='stake', winter='winter_protection')
    if category in direct: return direct[category], False
    t = text.lower()
    if 'SAFETY_NOTE' in flags or re.search(r'wear gloves|poisonous|irritat', t): return 'precaution', False
    hits = []
    if re.search(r'\bdivid|\blift and divide', t): hits.append('divide')
    if re.search(r'\bfeed|fertili[sz]er|compost dug', t): hits.append('feed')
    elif re.search(r'\bmulch', t): hits.append('mulch')
    if re.search(r'self-seed|seeds about|spreads? |spread by|runners|nuisance', t) and not t.startswith('deadhead'): hits.append('spread_control')
    if re.search(r'deadhead|remove (faded|flower|flowered)|faded flower', t.replace('no need to deadhead', '')): hits.append('deadhead')
    if re.search(r'\bprune|no (routine )?pruning|\bclip\b|trim', t) and plant_type == 'shrub': hits.append('prune')
    elif re.search(r'\bcut\b|\btrim|\bshear|\bsnip|\btidy|pull or cut|remove the old leaves', t): hits.append('cut_back')
    if re.search(r'no pruning needed', t): hits = ['prune']
    if re.search(r'replac|short-lived|biennial|woody', t) and not hits: hits.append('other')
    if not hits: return 'other', True
    return hits[0], len(set(hits)) > 1


def cmd_import(a):
    plants = {p['id']: p for p in json.loads(PLANTS.read_text(encoding='utf-8'))['plants']}
    doc = load_care() if CARE.is_file() else dict(schema=SCHEMA, updated=datetime.date.today().isoformat(), general=[], plants={})
    have = all_items(doc); seen = {}; added = 0
    rows = list(csv.DictReader(open(a.csv, encoding='utf-8')))
    for r in rows:
        pid = r['plant']
        if pid not in plants: sys.exit(f'unknown plant id in CSV: {pid}')
        flags = [f for f in r['flags'].split(';') if f]
        task, check = guess_task(r['category'], r['text'], flags, plants[pid]['type'])
        if check: flags.append('TASK_CHECK')
        base = f"{pid}-{hashlib.sha1('|'.join([pid, r['category'], r['season'], r['text']]).encode()).hexdigest()[:6]}"
        seen[base] = n = seen.get(base, 0) + 1
        if n > 1: flags.append('DUPLICATE_TEXT')   # exact repeat of an item for the same plant: kept for the reviewer to reject, never silently dropped
        iid = base if n == 1 else f'{base}-{n}'
        if iid in have: continue
        note = ': '.join(x for x in (r['evidence_section'], r['evidence_anchor']) if x)
        src = dict(label=r['evidence_source'], url=r['url'].split(';')[0].strip())
        if note: src['note'] = note
        it = dict(id=iid, task=task, months=[], text=r['text'], source=src, status='draft')
        if r['season']: it['season'] = r['season']
        if flags: it['flags'] = flags
        doc['plants'].setdefault(pid, []).append(it); have[iid] = it; added += 1
    doc['plants'] = dict(sorted(doc['plants'].items()))
    errs = validate(doc, set(plants))
    if errs: print('\n'.join(errs)); sys.exit('import produced an invalid file; nothing written')
    CARE.write_text(dump(doc), encoding='utf-8')
    print(f'imported {added} of {len(rows)} rows as drafts:', counts(doc))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest='cmd', required=True)
    for name, fn in (('check', cmd_check), ('status', cmd_status)):
        p = sub.add_parser(name); p.add_argument('--care', default=str(CARE)); p.set_defaults(fn=fn)
    p = sub.add_parser('apply'); p.add_argument('file'); p.add_argument('--allow-stale', action='store_true'); p.set_defaults(fn=cmd_apply)
    p = sub.add_parser('import-proposals'); p.add_argument('csv'); p.set_defaults(fn=cmd_import)
    a = ap.parse_args(); a.fn(a)


if __name__ == '__main__': main()
