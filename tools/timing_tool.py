#!/usr/bin/env python3
"""Plant timing data (data/timing.json): validate, apply browser edits, add one researched plant record at a time. Stdlib only.

  timing_tool.py check [--timing data/timing.json]    validate the file against data/plants.json (CI runs this)
  timing_tool.py status                                progress record: researched / useful draft / partial / unknown / conflicts / approved
  timing_tool.py init                                  one-off: add an empty not_researched record for every catalogue plant that has none
  timing_tool.py put <plant-id> <record.json>          validate ONE plant's researched record and merge it as DRAFT (refuses approvals; refuses other plants)
  timing_tool.py apply <downloaded.json> [--allow-stale]   validate a file downloaded from the browser and write it to data/timing.json

Purpose: facts for Marketing Studio seasonal content (plant now / plan ahead / enjoy this month). Nothing here is read by the engine, the package or the PDFs.
Rules (see docs/PLANT_TIMING.md)
  * One record per plant, researched individually. There is NO inheritance: no group rules, no defaults. A fact that is not recorded for a plant is unknown.
  * Every known value says how it is known: level V (a source states it, cited by id) or E (editorial interpretation, with a note). Unknown carries no basis.
  * Three sections are approved independently, per plant: planting, interest, marketing. approvedHash = section_hash(...); change anything hashed and the
    approval no longer matches (the browser returns the section to draft; `check` fails on a mismatch). The marketing hash also covers the planting and interest
    content it relies on. An unresolved source conflict blocks approval of the sections it affects.
  * eligibility() is the only supported way to read this data for content: it uses approved, hash-valid sections only, and unknown never becomes a recommendation.
"""
import argparse, datetime, hashlib, json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMING = ROOT / 'data/timing.json'
PLANTS = ROOT / 'data/plants.json'
SCHEMA = 'plant-timing/1'
STATES = ('best', 'possible', 'unsuitable', 'unknown')
KNOWN = ('best', 'possible', 'unsuitable')
SECTIONS = ('planting', 'interest', 'marketing')
RESEARCH = ('not_researched', 'researched', 'partial', 'unknown', 'conflict')
LEVELS = ('V', 'E')
SCOPES = ('plant', 'genus', 'group', 'catalogue')
INTENTS = ('plan_ahead', 'plant_now', 'enjoy')
STATUSES = ('draft', 'approved')
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
HASH = re.compile(r'^[0-9a-f]{64}$')
SID = re.compile(r'^S\d{1,3}$')
CID = re.compile(r'^C\d{1,3}$')
URL = re.compile(r'^https://\S+$')
MONTH_KEYS = [str(m) for m in range(1, 13)]
REGISTRIES = dict(
    forms={'container': 'Container-grown', 'bare_root': 'Bare-root', 'dry_bulb': 'Dry bulb, corm or tuber', 'in_the_green': 'Bulb planted in the green', 'rootball': 'Root-balled', 'plug': 'Plug plants'},
    conditions={'frozen_ground': 'Frozen ground', 'waterlogged_soil': 'Waterlogged soil', 'drought': 'Drought or dry soil', 'hot_dry_weather': 'Hot or dry weather', 'heavy_wet_soil': 'Heavy or wet soil',
                'winter_wet': 'Winter wet', 'cold_wind': 'Cold or exposed position', 'frost_tender': 'Frost tender', 'other': 'Other'},
    interest={'flowering': 'Flowers', 'foliage': 'Foliage', 'evergreen_structure': 'Evergreen structure', 'autumn_colour': 'Autumn colour', 'fruit_berries': 'Fruit or berries',
              'seedheads': 'Seedheads', 'winter_structure': 'Winter structure', 'stems': 'Coloured or architectural stems', 'scent': 'Scent'})
SECTION_KEYS = dict(planting={'status', 'forms', 'conditions', 'approvedHash', 'approvedOn'}, interest={'status', 'items', 'approvedHash', 'approvedOn'}, marketing={'status', 'opportunities', 'approvedHash', 'approvedOn'})


def nfc(s): return unicodedata.normalize('NFC', s or '').strip()


def norm(o):
    """NFC-normalise every string (keys included) so the browser and this tool hash the same bytes."""
    if isinstance(o, str): return nfc(o)
    if isinstance(o, list): return [norm(x) for x in o]
    if isinstance(o, dict): return {nfc(k): norm(v) for k, v in o.items()}
    return o


def canon_json(o): return json.dumps(norm(o), sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def months_of(a, b):
    if not a or not b: return []
    out, m = [], a
    while True:
        out.append(m)
        if m == b or len(out) > 12: break
        m = m % 12 + 1
    return out


def _cited(rec, ids):
    by = {s['id']: s for s in rec.get('sources') or []}
    return [{k: by[i].get(k, '') for k in ('id', 'label', 'url', 'quote', 'scope', 'scopeNote')} for i in sorted(set(ids)) if i in by]


def _ids_in(o):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k == 'sources' and isinstance(v, list): out += [x for x in v if isinstance(x, str)]
            else: out += _ids_in(v)
    elif isinstance(o, list):
        for x in o: out += _ids_in(x)
    return out


def _content(rec, name):
    sec = rec.get(name) or {}
    body = {k: v for k, v in sec.items() if k not in ('status', 'approvedHash', 'approvedOn')}
    return dict(body=body, sources=_cited(rec, _ids_in(body)))


def section_hash(rec, name):
    """SHA-256 of everything Marketing Studio could rely on for one section: its content and the cited source records (id, label, url, quote, scope, scopeNote).
    Dates checked, research notes, flags and status are not hashed. The marketing hash also covers the planting and interest content it is derived from.
    care/timing.js builds the identical string."""
    c = _content(rec, name)
    if name == 'marketing': c['depends'] = dict(planting=_content(rec, 'planting'), interest=_content(rec, 'interest'))
    return hashlib.sha256((name + '\n' + canon_json(c)).encode('utf-8')).hexdigest()


def valid_approval(rec, name):
    s = rec.get(name) or {}
    return s.get('status') == 'approved' and s.get('approvedHash') == section_hash(rec, name) and not blocked(rec, name)


def blocked(rec, name):
    return [c['id'] for c in (rec.get('research') or {}).get('conflicts') or [] if not nfc(c.get('decision')) and name in (c.get('affects') or [])]


def window_months(form, state):
    return sorted(int(m) for m, s in form['months'].items() if s == state)


def known_content(rec, name):
    s = rec.get(name) or {}
    if name == 'planting': return any(any(v in KNOWN for v in f['months'].values()) for f in (s.get('forms') or {}).values())
    if name == 'interest': return bool(s.get('items'))
    return bool(s.get('opportunities'))


def validate_record(pid, rec, plant, reg=REGISTRIES):
    """Error strings for one plant's record."""
    e, w = [], f'plants.{pid}'
    if not isinstance(rec, dict): return [f'{w}: not an object']
    extra = set(rec) - {'research', 'sources', 'planting', 'interest', 'marketing'}
    if extra: e.append(f'{w}: unknown field(s) {sorted(extra)} (no inheritance, defaults or group fields are allowed)')
    r = rec.get('research')
    if not isinstance(r, dict): return e + [f'{w}: research is required']
    if set(r) - {'status', 'checkedOn', 'summary', 'missing', 'conflicts'}: e.append(f'{w}.research: unknown field(s)')
    rs = r.get('status')
    if rs not in RESEARCH: e.append(f'{w}.research.status must be one of {RESEARCH}')
    if rs != 'not_researched':
        if not DATE.match(str(r.get('checkedOn') or '')): e.append(f'{w}.research.checkedOn (YYYY-MM-DD) is required once researched')
        if not nfc(r.get('summary')): e.append(f'{w}.research.summary is required once researched')
    if not isinstance(r.get('missing', []), list) or not all(isinstance(x, str) for x in r.get('missing', [])): e.append(f'{w}.research.missing must be a list of strings')
    conflicts = r.get('conflicts', [])
    srcs = rec.get('sources', [])
    if not isinstance(srcs, list): return e + [f'{w}.sources must be a list']
    ids = set()
    for n, s in enumerate(srcs):
        sw = f'{w}.sources[{n}]'
        if not isinstance(s, dict): e.append(f'{sw}: not an object'); continue
        if set(s) - {'id', 'label', 'url', 'checked', 'quote', 'scope', 'scopeNote'}: e.append(f'{sw}: unknown field(s)')
        if not SID.match(str(s.get('id'))): e.append(f'{sw}: id must look like S1')
        elif s['id'] in ids: e.append(f'{sw}: duplicate source id {s["id"]}')
        else: ids.add(s['id'])
        if not nfc(s.get('label')): e.append(f'{sw}: label is required')
        if not URL.match(str(s.get('url') or '')): e.append(f'{sw}: url must be an https link')
        if not DATE.match(str(s.get('checked') or '')): e.append(f'{sw}: checked (YYYY-MM-DD) is required')
        if not nfc(s.get('quote')): e.append(f'{sw}: quote (the relevant source wording) is required')
        if s.get('scope') not in SCOPES: e.append(f'{sw}: scope must be one of {SCOPES}')
        if s.get('scope') in ('genus', 'group') and not nfc(s.get('scopeNote')): e.append(f'{sw}: a genus or group source needs scopeNote saying why it applies to THIS plant')
    if rs == 'not_researched' and (srcs or any(rec.get(k) for k in SECTIONS)): e.append(f'{w}: a not_researched record must be empty')
    unresolved = False; cids = set()
    if not isinstance(conflicts, list): e.append(f'{w}.research.conflicts must be a list'); conflicts = []
    for n, c in enumerate(conflicts):
        cw = f'{w}.research.conflicts[{n}]'
        if not isinstance(c, dict) or not CID.match(str(c.get('id'))) or c.get('id') in cids: e.append(f'{cw}: needs a unique id like C1'); continue
        cids.add(c['id'])
        if not nfc(c.get('topic')) or not isinstance(c.get('positions'), list) or len(c['positions']) < 2: e.append(f'{cw}: topic and at least two positions are required'); continue
        for p in c['positions']:
            if not isinstance(p, dict) or not nfc(p.get('says')) or p.get('source') not in ids: e.append(f'{cw}: every position needs "says" and a source id in this record')
        if not set(c.get('affects') or []) <= set(SECTIONS) or not c.get('affects'): e.append(f'{cw}: affects must list planting, interest and/or marketing')
        if set(c) - {'id', 'topic', 'positions', 'affects', 'decision'}: e.append(f'{cw}: unknown field(s)')
        if not nfc(c.get('decision')): unresolved = True
    if unresolved and rs != 'conflict': e.append(f'{w}.research.status must be "conflict" while a conflict is unresolved')
    if rs == 'conflict' and not unresolved: e.append(f'{w}.research.status is "conflict" but no conflict is unresolved')

    def refs(lst, where, level, note, kind):
        if level not in LEVELS: e.append(f'{where}: level must be V or E'); return
        if not isinstance(lst, list) or not all(isinstance(x, str) for x in lst): e.append(f'{where}: sources must be a list of source ids'); return
        for x in lst:
            if x not in ids: e.append(f'{where}: unknown source id {x}')
        if level == 'V' and not lst: e.append(f'{where}: a verified (V) {kind} must cite at least one source')
        if level == 'E' and not nfc(note): e.append(f'{where}: an editorial (E) {kind} needs a note explaining the interpretation')

    pl = rec.get('planting')
    if pl is not None:
        if not isinstance(pl, dict) or set(pl) - SECTION_KEYS['planting']: e.append(f'{w}.planting: not an object or unknown field(s)')
        else:
            forms = pl.get('forms') or {}
            if not isinstance(forms, dict) or not forms: e.append(f'{w}.planting.forms: at least one form (a form with no information is simply left out)')
            for fk, f in (forms.items() if isinstance(forms, dict) else []):
                fw = f'{w}.planting.forms.{fk}'
                if fk not in reg['forms']: e.append(f'{fw}: form is not in the forms registry'); continue
                if not isinstance(f, dict) or set(f) - {'months', 'summary', 'basis'}: e.append(f'{fw}: not an object or unknown field(s)'); continue
                m = f.get('months')
                if not isinstance(m, dict) or sorted(m) != sorted(MONTH_KEYS): e.append(f'{fw}.months must classify every one of the 12 months exactly once'); continue
                if any(v not in STATES for v in m.values()): e.append(f'{fw}.months: states must be one of {STATES}'); continue
                used = {v for v in m.values() if v in KNOWN}
                if not used: e.append(f'{fw}: every month is unknown; leave the form out instead'); continue
                if not nfc(f.get('summary')): e.append(f'{fw}.summary is required')
                b = f.get('basis') or {}
                if not isinstance(b, dict) or set(b) != used: e.append(f'{fw}.basis must have exactly one entry for each known state used ({sorted(used)}), and none for unknown')
                else:
                    for st, x in b.items():
                        if not isinstance(x, dict) or set(x) - {'level', 'sources', 'note'}: e.append(f'{fw}.basis.{st}: bad shape'); continue
                        refs(x.get('sources', []), f'{fw}.basis.{st}', x.get('level'), x.get('note'), 'basis')
            for n, c in enumerate(pl.get('conditions') or []):
                cw = f'{w}.planting.conditions[{n}]'
                if not isinstance(c, dict) or set(c) - {'key', 'text', 'level', 'sources', 'note'}: e.append(f'{cw}: bad shape'); continue
                if c.get('key') not in reg['conditions']: e.append(f'{cw}: key not in the conditions registry')
                if not nfc(c.get('text')): e.append(f'{cw}: text is required')
                refs(c.get('sources', []), cw, c.get('level'), c.get('note'), 'condition')
    it = rec.get('interest')
    cat = months_of(plant.get('floweringStart'), plant.get('floweringEnd'))
    if it is not None:
        if not isinstance(it, dict) or set(it) - SECTION_KEYS['interest']: e.append(f'{w}.interest: not an object or unknown field(s)')
        else:
            items = it.get('items') or []
            if not isinstance(items, list) or not items: e.append(f'{w}.interest.items must not be empty (no interest recorded = leave the section out)')
            for n, x in enumerate(items if isinstance(items, list) else []):
                xw = f'{w}.interest.items[{n}]'
                if not isinstance(x, dict) or set(x) - {'type', 'months', 'level', 'sources', 'note', 'fromCatalogue'}: e.append(f'{xw}: bad shape'); continue
                if x.get('type') not in reg['interest']: e.append(f'{xw}: type not in the interest registry')
                ms = x.get('months')
                if not isinstance(ms, list) or not ms or any(type(v) is not int or not 1 <= v <= 12 for v in ms) or len(set(ms)) != len(ms): e.append(f'{xw}: months must be a non-empty list of distinct integers 1-12')
                if x.get('fromCatalogue'):
                    if x.get('type') != 'flowering' or not cat or sorted(ms or []) != sorted(cat): e.append(f'{xw}: fromCatalogue is only for flowering and must equal the catalogue floweringStart/End ({cat})')
                    if x.get('level') != 'V': e.append(f'{xw}: a catalogue flowering range is level V')
                else: refs(x.get('sources', []), xw, x.get('level'), x.get('note'), 'interest item')
    mk = rec.get('marketing')
    if mk is not None:
        if not isinstance(mk, dict) or set(mk) - SECTION_KEYS['marketing']: e.append(f'{w}.marketing: not an object or unknown field(s)')
        else:
            ops = mk.get('opportunities') or []
            if not isinstance(ops, list) or not ops: e.append(f'{w}.marketing.opportunities must not be empty (leave the section out instead)')
            best = set(); known_forms = (pl or {}).get('forms') or {} if isinstance(pl, dict) else {}
            for f in known_forms.values():
                if isinstance(f, dict) and isinstance(f.get('months'), dict): best |= {int(k) for k, v in f['months'].items() if v == 'best' and k in MONTH_KEYS}
            enjoy = {m for x in ((it or {}).get('items') or []) if isinstance(x, dict) for m in (x.get('months') or []) if type(m) is int} if isinstance(it, dict) else set()
            seen = set()
            for n, o in enumerate(ops if isinstance(ops, list) else []):
                ow = f'{w}.marketing.opportunities[{n}]'
                if not isinstance(o, dict) or set(o) - {'intent', 'months', 'note'}: e.append(f'{ow}: bad shape'); continue
                if o.get('intent') not in INTENTS or o['intent'] in seen: e.append(f'{ow}: intent must be one of {INTENTS}, once each'); continue
                seen.add(o['intent'])
                ms = o.get('months')
                if not isinstance(ms, list) or not ms or any(type(v) is not int or not 1 <= v <= 12 for v in ms) or len(set(ms)) != len(ms): e.append(f'{ow}: months must be a non-empty list of distinct integers 1-12'); continue
                if not nfc(o.get('note')): e.append(f'{ow}: note (editorial reasoning) is required')
                if o['intent'] == 'plant_now' and not set(ms) <= best: e.append(f'{ow}: plant_now months must all be "best" planting months for some recorded form')
                if o['intent'] == 'plan_ahead' and not all(any(1 <= (b - m) % 12 <= 4 for b in best) for m in ms): e.append(f'{ow}: plan_ahead months must each fall 1 to 4 months before a "best" planting month')
                if o['intent'] == 'enjoy' and not set(ms) <= enjoy: e.append(f'{ow}: enjoy months must all fall inside recorded interest months')
    for name in SECTIONS:
        s = rec.get(name)
        if s is None: continue
        st = s.get('status') if isinstance(s, dict) else None
        sw = f'{w}.{name}'
        if st not in STATUSES: e.append(f'{sw}.status must be one of {STATUSES}'); continue
        if st == 'approved':
            if not known_content(rec, name): e.append(f'{sw}: nothing known to approve')
            if not HASH.match(str(s.get('approvedHash') or '')): e.append(f'{sw}: approved section needs approvedHash')
            elif s['approvedHash'] != section_hash(rec, name): e.append(f'{sw}: approvedHash does not match the content (edited after approval; return it to draft)')
            if not DATE.match(str(s.get('approvedOn') or '')): e.append(f'{sw}: approved section needs approvedOn (YYYY-MM-DD)')
            if blocked(rec, name): e.append(f'{sw}: approved while source conflict(s) {blocked(rec, name)} are unresolved')
            if rs in ('not_researched',): e.append(f'{sw}: cannot be approved for a plant that has not been researched')
        elif 'approvedHash' in s or 'approvedOn' in s: e.append(f'{sw}: a draft must not carry approvedHash or approvedOn')
    return e


def validate(doc, plants):
    """List of error strings (empty = valid). `plants` = {id: catalogue record}."""
    if not isinstance(doc, dict): return ['file is not a JSON object']
    errs = []
    if doc.get('schema') != SCHEMA: errs.append(f'schema must be {SCHEMA!r}')
    if doc.get('registries') != REGISTRIES: errs.append('registries must equal the registries in tools/timing_tool.py (forms, conditions, interest); change both together')
    if not isinstance(doc.get('plants'), dict): return errs + ['plants must be an object keyed by plant id']
    for pid, rec in doc['plants'].items():
        if pid not in plants: errs.append(f'plants.{pid}: unknown plant id'); continue
        errs += validate_record(pid, rec, plants[pid])
    return errs


def eligibility(rec, month, form=None):
    """What Marketing Studio may do with this plant in `month` (1-12). Reads APPROVED, hash-valid sections only; draft, void, conflicted or unknown data gives no
    recommendation. Returns dict(plant_now, plan_ahead, enjoy, conditions, forms, reasons). `conditions` must be checked by the caller (weather)."""
    out = dict(plant_now=False, plan_ahead=False, enjoy=False, conditions=[], forms=[], reasons=[])
    if not rec or not valid_approval(rec, 'marketing'): out['reasons'].append('marketing section is not approved'); return out
    ops = {o['intent']: o for o in rec['marketing']['opportunities']}
    pl_ok, it_ok = valid_approval(rec, 'planting'), valid_approval(rec, 'interest')
    if not pl_ok and not it_ok: out['reasons'].append('planting and interest are not approved'); return out
    if pl_ok:
        forms = {k: f for k, f in rec['planting']['forms'].items() if form in (None, k)}
        now = [k for k, f in forms.items() if f['months'][str(month)] == 'best']
        ahead = any(1 <= (b - month) % 12 <= 4 for f in forms.values() for b in window_months(f, 'best'))
        if 'plant_now' in ops and month in ops['plant_now']['months'] and now: out.update(plant_now=True, forms=sorted(now), conditions=[c['key'] for c in rec['planting'].get('conditions') or []])
        if 'plan_ahead' in ops and month in ops['plan_ahead']['months'] and ahead and not out['plant_now']: out['plan_ahead'] = True
    else: out['reasons'].append('planting is not approved: no plant now or plan ahead')
    if it_ok and 'enjoy' in ops and month in ops['enjoy']['months'] and any(month in x['months'] for x in rec['interest']['items']): out['enjoy'] = True
    elif not it_ok: out['reasons'].append('interest is not approved: no enjoy this month')
    return out


# ---- file handling ------------------------------------------------------------------------------------------------------------------------------
def load_plants(): return {p['id']: p for p in json.loads(PLANTS.read_text(encoding='utf-8'))['plants']}
def load(path=None): return json.loads(Path(path or TIMING).read_text(encoding='utf-8'))
def file_sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
REC_ORDER = ('research', 'sources', 'planting', 'interest', 'marketing')


def dump(doc):
    out = dict(schema=doc['schema'], updated=doc.get('updated'), registries=doc['registries'], plants={k: {x: v[x] for x in REC_ORDER if x in v} for k, v in sorted(doc['plants'].items())})
    return json.dumps(out, indent=1, ensure_ascii=False) + '\n'


def counts(doc, plants=None):
    recs = doc['plants']; c = dict(plants_in_catalogue=len(plants) if plants is not None else len(recs), records=len(recs))
    c['not_researched'] = sum(1 for r in recs.values() if r['research']['status'] == 'not_researched')
    c['researched_individually'] = len(recs) - c['not_researched']
    c['useful_draft_info'] = sum(1 for r in recs.values() if r['research']['status'] in ('researched', 'conflict') and known_content(r, 'planting') and known_content(r, 'interest'))
    c['partial_info'] = sum(1 for r in recs.values() if r['research']['status'] != 'not_researched' and (known_content(r, 'planting') != known_content(r, 'interest') or r['research']['status'] == 'partial'))
    c['unknown_nothing_found'] = sum(1 for r in recs.values() if r['research']['status'] == 'unknown')
    c['conflicts_for_owner'] = sum(1 for r in recs.values() if r['research']['status'] == 'conflict')
    for s in SECTIONS: c[f'{s}_approved'] = sum(1 for r in recs.values() if valid_approval(r, s))
    return c


def cmd_check(a):
    doc = load(a.timing); errs = validate(doc, load_plants())
    missing = sorted(set(load_plants()) - set(doc['plants']))
    if missing: errs.append(f'{len(missing)} catalogue plant(s) have no record (run init): {missing[:5]}')
    if errs: print('\n'.join(errs)); sys.exit(f'{len(errs)} problem(s) in {a.timing}')
    print('timing.json OK:', counts(doc, load_plants()))


def cmd_status(a): print(json.dumps(counts(load(a.timing), load_plants()), indent=1))


def cmd_init(a):
    plants = load_plants()
    doc = load() if TIMING.is_file() else dict(schema=SCHEMA, updated=datetime.date.today().isoformat(), registries=REGISTRIES, plants={})
    n = 0
    for pid in plants:
        if pid not in doc['plants']: doc['plants'][pid] = dict(research=dict(status='not_researched')); n += 1
    TIMING.write_text(dump(doc), encoding='utf-8'); print(f'added {n} empty records ({len(doc["plants"])} total)')


def cmd_put(a):
    plants = load_plants(); doc = load()
    if a.id not in plants: sys.exit(f'unknown plant id {a.id}')
    rec = json.loads(Path(a.file).read_text(encoding='utf-8'))
    for name in SECTIONS:
        s = rec.get(name)
        if isinstance(s, dict):
            if s.get('status') == 'approved' or 'approvedHash' in s or 'approvedOn' in s: sys.exit('refused: `put` only writes drafts; approvals are made one section at a time in the browser')
            s['status'] = 'draft'
    old = doc['plants'].get(a.id) or {}
    for name in SECTIONS:
        if (old.get(name) or {}).get('status') == 'approved' and a.id in doc['plants'] and canon_json(_content(old, name)) != canon_json(_content(rec, name)) and not a.force:
            sys.exit(f'refused: {a.id}.{name} is approved and would change; return it to draft in the browser first')
    errs = validate_record(a.id, rec, plants[a.id])
    if errs: print('\n'.join(errs)); sys.exit(f'refused: {len(errs)} problem(s); nothing written')
    doc['plants'][a.id] = rec; doc['updated'] = datetime.date.today().isoformat()
    TIMING.write_text(dump(doc), encoding='utf-8'); print(f'{a.id}: draft saved ({rec["research"]["status"]})')


def cmd_apply(a):
    new = json.loads(Path(a.file).read_text(encoding='utf-8')); old_raw = TIMING.read_bytes(); old = json.loads(old_raw)
    base = new.pop('baseSha256', None)
    if base != hashlib.sha256(old_raw).hexdigest() and not a.allow_stale:
        sys.exit('refused: the downloaded file was edited from a different version of data/timing.json (stale). Re-download from the current browser, or use --allow-stale after merging by hand.')
    errs = validate(new, load_plants())
    if errs: print('\n'.join(errs)); sys.exit(f'refused: {len(errs)} problem(s); nothing written')
    lost = [(p, s) for p, r in old['plants'].items() for s in SECTIONS if (r.get(s) or {}).get('status') == 'approved' and not (new['plants'].get(p, {}).get(s))]
    if lost: sys.exit(f'refused: approved section(s) removed: {lost}. Return them to draft first.')
    new['updated'] = datetime.date.today().isoformat(); TIMING.write_text(dump(new), encoding='utf-8')
    ch = [(p, s) for p, r in new['plants'].items() for s in SECTIONS if r.get(s) != (old['plants'].get(p) or {}).get(s)]
    print(f'applied: {len(ch)} section(s) changed. Review with `git diff data/timing.json`, then commit.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest='cmd', required=True)
    for name, fn in (('check', cmd_check), ('status', cmd_status)):
        p = sub.add_parser(name); p.add_argument('--timing', default=str(TIMING)); p.set_defaults(fn=fn)
    sub.add_parser('init').set_defaults(fn=cmd_init)
    p = sub.add_parser('put'); p.add_argument('id'); p.add_argument('file'); p.add_argument('--force', action='store_true'); p.set_defaults(fn=cmd_put)
    p = sub.add_parser('apply'); p.add_argument('file'); p.add_argument('--allow-stale', action='store_true'); p.set_defaults(fn=cmd_apply)
    a = ap.parse_args(); a.fn(a)


if __name__ == '__main__': main()
