#!/usr/bin/env python3
"""Plant timing data (data/timing.json): validate, add one researched plant record at a time, approve the sections the owner authorised. Stdlib only.

  timing_tool.py check [--timing data/timing.json]    validate the file against data/plants.json (CI runs this)
  timing_tool.py status                                progress record: researched / useful draft / partial / unknown / conflicts / approved
  timing_tool.py init                                  one-off: add an empty not_researched record for every catalogue plant that has none
  timing_tool.py put <plant-id> <record.json>          validate ONE plant's researched record and merge it as DRAFT (refuses approvals; refuses other plants)
  timing_tool.py approve --list approvals.json --authorisation "<reference>" [--dry-run] [--skip-refused]
                                                       approve ONLY the plant sections named in the list, after the owner has reviewed the report and said so; each is recorded on its own
  timing_tool.py accept <plant-id> --authorisation "<reference>"   record the owner's acceptance of the catalogue flowering months for monthly marketing (voids that plant's interest approval)
  (the approved snapshot for consumers is made by tools/export_timing.py)

Purpose: facts for Marketing Studio seasonal content (plant now / plan ahead / enjoy this month). Nothing here is read by the engine, the package or the PDFs.
Rules (see docs/PLANT_TIMING.md)
  * One record per plant, researched individually. There is NO inheritance: no group rules, no defaults. A fact that is not recorded for a plant is unknown.
  * Every known value says how it is known: level V (a source states it, cited by id) or E (editorial interpretation, with a note). Unknown carries no basis.
  * Three sections are approved independently, per plant: planting, interest, marketing. approvedHash = section_hash(...); change anything hashed and the
    approval no longer matches (`check` fails on a mismatch; `put` returns an edited section to draft). The marketing hash covers the content digests of only the sections its
    opportunities rely on (see section_hash). An unresolved source conflict blocks approval of the sections it affects.
  * eligibility() is the only supported way to read this data for content: it uses approved, hash-valid sections only, and unknown never becomes a recommendation.
"""
import argparse, datetime, hashlib, json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMING = ROOT / 'data/timing.json'
PLANTS = ROOT / 'data/plants.json'
SCHEMA = 'plant-timing/2'
STATES = ('best', 'possible', 'unsuitable', 'unknown')
KNOWN = ('best', 'possible', 'unsuitable')
SECTIONS = ('planting', 'interest', 'marketing', 'safety')
RESEARCH = ('not_researched', 'researched', 'partial', 'unknown', 'conflict')
LEVELS = ('V', 'S', 'E')   # V = stated by a source whose page was retrieved and held verbatim; S = rests on a source summary only; E = editorial interpretation
EVIDENCE = ('verified', 'summary')
PRECISION = ('catalogue_months', 'source_months', 'season_mapped', 'year_round', 'unspecified')
ENJOY_PRECISION = ('catalogue_months', 'source_months')   # the only precisions that CAN reach a monthly 'enjoy this month' opportunity
# PROVENANCE of interest months: source_months = stated by an external source page (level V); catalogue_months = the original catalogue's own flowering months (level C, NOT externally verified);
# season_mapped = our conversion of a broad season (level E). A monthly Enjoy needs source_months, or catalogue_months the OWNER has accepted in `monthlyAcceptance`.
ITEM_LEVEL_FOR_CATALOGUE = 'C'
BROAD_PRECISION = ('season_mapped',)                       # editorial season conversion: broad seasonal content only, never a monthly claim
# year_round: reported separately as a characteristic; unspecified: no months, no opportunity
CAT_VERDICTS = ('agrees', 'narrower', 'wider', 'differs', 'not_comparable')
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
              'seedheads': 'Seedheads', 'winter_structure': 'Winter structure', 'stems': 'Coloured or architectural stems', 'scent': 'Scent'},
    safety={'toxic_if_eaten': 'Toxic or harmful if eaten', 'toxic_to_pets': 'Toxic or harmful to pets', 'skin_eye_irritant': 'Skin or eye irritant', 'skin_allergen': 'Skin allergen',
            'other_warning': 'Other handling or contact warning', 'none_found': 'No specific concern found in the reviewed sources (not a statement that the plant is safe)'})
SECTION_KEYS = dict(planting={'status', 'forms', 'conditions', 'approvedHash', 'approvedOn', 'approval'}, interest={'status', 'items', 'approvedHash', 'approvedOn', 'approval'}, marketing={'status', 'opportunities', 'approvedHash', 'approvedOn', 'approval', 'approvedDeps'},
                    safety={'status', 'items', 'approvedHash', 'approvedOn', 'approval'})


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


def _digest(o): return hashlib.sha256(canon_json(o).encode('utf-8')).hexdigest()


def _cited(rec, ids):
    """The cited source records as they are hashed. Verbatim excerpts and extracted facts are hashed through their SHA-256 (`excerptsSha`, `factsSha`), so an approved snapshot can drop the
    bulky wording and still verify: if the field is present its digest is computed, otherwise the stored digest is used."""
    by = {s['id']: s for s in rec.get('sources') or []}
    out = []
    for i in sorted(set(ids)):
        if i not in by: continue
        s = by[i]; o = {k: s.get(k, '') for k in ('id', 'label', 'url', 'evidence', 'note', 'scope', 'scopeNote')}
        o['excerptsSha'] = _digest(s['excerpts']) if 'excerpts' in s else s.get('excerptsSha') or _digest([])
        o['factsSha'] = _digest(s['facts']) if 'facts' in s else s.get('factsSha') or _digest({})
        out.append(o)
    return out


def _ids_in(o):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k == 'sources' and isinstance(v, list): out += [x for x in v if isinstance(x, str)]
            else: out += _ids_in(v)
    elif isinstance(o, list):
        for x in o: out += _ids_in(x)
    return out


NOT_CONTENT = ('status', 'approvedHash', 'approvedOn', 'approvedDeps', 'approval')


def _content(rec, name):
    sec = rec.get(name) or {}
    body = {k: v for k, v in sec.items() if k not in NOT_CONTENT}
    return dict(body=body, sources=_cited(rec, _ids_in(body)))


def content_digest(rec, name):
    """SHA-256 of one section's content and cited sources (what its own approvedHash covers), whether or not it is approved."""
    return hashlib.sha256((name + '\n' + canon_json(_content(rec, name))).encode('utf-8')).hexdigest()


def needs(rec):
    """The sections the marketing opportunities actually rely on: planting for plant_now / plan_ahead, interest for enjoy. Nothing else."""
    ops = {o.get('intent') for o in (rec.get('marketing') or {}).get('opportunities') or [] if isinstance(o, dict)}
    return sorted(({'planting'} if ops & {'plant_now', 'plan_ahead'} else set()) | ({'interest'} if 'enjoy' in ops else set()))


def current_deps(rec):
    """What an approval of the marketing section binds today: the content digest of each section it relies on (see needs)."""
    return {n: content_digest(rec, n) for n in needs(rec)}


def section_hash(rec, name):
    """SHA-256 of everything Marketing Studio could rely on for one section: its content and the cited source records (id, label, url, evidence, note, scope, scopeNote and the digests of the excerpts
    and facts). Dates checked, research notes, flags, status and the approval record are not hashed. The marketing hash also covers `approvedDeps`: the content digests of ONLY the sections its
    opportunities rely on (planting for plant_now / plan_ahead, interest for enjoy), taken when it was approved. It does not contain those sections themselves, so a snapshot may leave an
    unapproved section out without invalidating the marketing approval; the reader checks each intent against the dependency it needs (see eligibility)."""
    c = _content(rec, name)
    if name == 'marketing': c['deps'] = dict(sorted(((rec.get('marketing') or {}).get('approvedDeps') or {}).items()))
    return hashlib.sha256((name + '\n' + canon_json(c)).encode('utf-8')).hexdigest()


def weak(rec, name):
    """Reasons a section cannot be approved yet because its evidence is not directly verified: a claim that rests on a source summary (level S), or a cited source
    that has not been opened. Each section is judged on its own; a marketing intent also needs the section it relies on to be valid (eligibility checks that)."""
    out = []
    for sec in (name,):
        body = {k: v for k, v in (rec.get(sec) or {}).items() if k not in NOT_CONTENT}
        lv = []
        for f in (body.get('forms') or {}).values(): lv += [b.get('level') for b in (f.get('basis') or {}).values()]
        lv += [c.get('level') for c in body.get('conditions') or []] + [i.get('level') for i in body.get('items') or []]
        if 'S' in lv: out.append(f'{sec} has claims resting on a source summary')
        by = {s['id']: s for s in rec.get('sources') or []}
        if any(by.get(i, {}).get('evidence') != 'verified' for i in _ids_in(body)): out.append(f'{sec} cites a source whose page has not been directly verified')
    return sorted(set(out))


def valid_approval(rec, name):
    s = rec.get(name) or {}
    if name == 'marketing' and sorted((s.get('approvedDeps') or {})) != needs(rec): return False       # an approval must bind exactly the sections its opportunities rely on
    return s.get('status') == 'approved' and s.get('approvedHash') == section_hash(rec, name) and not blocked(rec, name) and not weak(rec, name)


def blocked(rec, name):
    return [c['id'] for c in (rec.get('research') or {}).get('conflicts') or [] if not nfc(c.get('decision')) and name in (c.get('affects') or [])]


def window_months(form, state):
    return sorted(int(m) for m, s in form['months'].items() if s == state)


def known_content(rec, name):
    s = rec.get(name) or {}
    if name == 'planting': return any(any(v in KNOWN for v in f['months'].values()) for f in (s.get('forms') or {}).values())
    if name in ('interest', 'safety'): return bool(s.get('items'))
    return bool(s.get('opportunities'))


def validate_record(pid, rec, plant, reg=REGISTRIES):
    """Error strings for one plant's record."""
    e, w = [], f'plants.{pid}'
    if not isinstance(rec, dict): return [f'{w}: not an object']
    extra = set(rec) - {'research', 'sources', 'planting', 'interest', 'marketing', 'safety'}
    if extra: e.append(f'{w}: unknown field(s) {sorted(extra)} (no inheritance, defaults or group fields are allowed)')
    r = rec.get('research')
    if not isinstance(r, dict): return e + [f'{w}: research is required']
    if set(r) - {'status', 'checkedOn', 'summary', 'missing', 'conflicts', 'qa'}: e.append(f'{w}.research: unknown field(s)')
    rs = r.get('status')
    if rs not in RESEARCH: e.append(f'{w}.research.status must be one of {RESEARCH}')
    if rs != 'not_researched':
        if not DATE.match(str(r.get('checkedOn') or '')): e.append(f'{w}.research.checkedOn (YYYY-MM-DD) is required once researched')
        if not nfc(r.get('summary')): e.append(f'{w}.research.summary is required once researched')
    if not isinstance(r.get('qa', []), list) or not all(isinstance(x, str) for x in r.get('qa', [])): e.append(f'{w}.research.qa must be a list of strings')
    if not isinstance(r.get('missing', []), list) or not all(isinstance(x, str) for x in r.get('missing', [])): e.append(f'{w}.research.missing must be a list of strings')
    conflicts = r.get('conflicts', [])
    srcs = rec.get('sources', [])
    if not isinstance(srcs, list): return e + [f'{w}.sources must be a list']
    ids = set(); ev = {}
    for n, s in enumerate(srcs):
        sw = f'{w}.sources[{n}]'
        if not isinstance(s, dict): e.append(f'{sw}: not an object'); continue
        if set(s) - {'id', 'label', 'url', 'checked', 'evidence', 'note', 'excerpts', 'facts', 'scope', 'scopeNote'}: e.append(f'{sw}: unknown field(s)')
        if not SID.match(str(s.get('id'))): e.append(f'{sw}: id must look like S1')
        elif s['id'] in ids: e.append(f'{sw}: duplicate source id {s["id"]}')
        else: ids.add(s['id']); ev[s['id']] = s.get('evidence')
        if not nfc(s.get('label')): e.append(f'{sw}: label is required')
        if not URL.match(str(s.get('url') or '')): e.append(f'{sw}: url must be an https link')
        if not DATE.match(str(s.get('checked') or '')): e.append(f'{sw}: checked (YYYY-MM-DD) is required')
        if not nfc(s.get('note')): e.append(f'{sw}: note (a condensed description of what the source says; NOT a quotation) is required')
        ex = s.get('excerpts', [])
        if not isinstance(ex, list) or not all(isinstance(x, str) and nfc(x) for x in ex): e.append(f'{sw}: excerpts must be a list of non-empty strings (verbatim source wording)')
        if s.get('evidence') not in EVIDENCE: e.append(f'{sw}: evidence must be one of {EVIDENCE}')
        elif s['evidence'] == 'verified' and not (isinstance(ex, list) and ex): e.append(f'{sw}: a verified source needs at least one verbatim excerpt (tools/timing_sources.py verify checks them against the page)')
        if 'facts' in s and not isinstance(s['facts'], dict): e.append(f'{sw}: facts must be an object')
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
        if level not in LEVELS: e.append(f'{where}: level must be one of {LEVELS}'); return
        if not isinstance(lst, list) or not all(isinstance(x, str) for x in lst): e.append(f'{where}: sources must be a list of source ids'); return
        for x in lst:
            if x not in ids: e.append(f'{where}: unknown source id {x}')
        if level in ('V', 'S') and not lst: e.append(f'{where}: a V or S {kind} must cite at least one source')
        if level == 'V' and any(ev.get(x) != 'verified' for x in lst if x in ids): e.append(f'{where}: level V needs every cited source to be verified; use S for a source summary')
        if level == 'S' and lst and all(ev.get(x) == 'verified' for x in lst if x in ids): e.append(f'{where}: every cited source is verified; use V (stated by the source) or E (your interpretation)')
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
                if not isinstance(x, dict) or set(x) - {'type', 'months', 'precision', 'sourceWording', 'level', 'sources', 'note', 'fromCatalogue', 'catalogueCheck', 'monthlyAcceptance'}: e.append(f'{xw}: bad shape'); continue
                if x.get('type') not in reg['interest']: e.append(f'{xw}: type not in the interest registry')
                ms = x.get('months'); pr = x.get('precision')
                if pr not in PRECISION: e.append(f'{xw}: precision must be one of {PRECISION} (how exactly the months are known)')
                if not isinstance(ms, list) or any(type(v) is not int or not 1 <= v <= 12 for v in ms) or len(set(ms)) != len(ms): e.append(f'{xw}: months must be a list of distinct integers 1-12')
                elif not ms and pr != 'unspecified': e.append(f'{xw}: months may only be empty when precision is "unspecified" (interest is known but its months are not)')
                elif ms and pr == 'unspecified': e.append(f'{xw}: precision "unspecified" means no months are recorded')
                elif pr == 'year_round' and sorted(ms) != list(range(1, 13)): e.append(f'{xw}: year_round must list all twelve months')
                if pr in ('source_months', 'season_mapped') and not nfc(x.get('sourceWording')): e.append(f'{xw}: sourceWording (the source wording the months come from) is required for {pr}')
                if pr == 'season_mapped' and x.get('level') != 'E': e.append(f'{xw}: converting a season into months is editorial: level must be E')
                if x.get('fromCatalogue'):
                    if x.get('type') != 'flowering' or not cat or sorted(ms or []) != sorted(cat): e.append(f'{xw}: fromCatalogue is only for flowering and must equal the catalogue floweringStart/End ({cat})')
                    if x.get('level') != 'C': e.append(f'{xw}: a catalogue flowering range is level C (the original catalogue record, not externally verified)')
                    if x.get('sources'): e.append(f'{xw}: a catalogue range cites no external source; the comparison with RHS is in catalogueCheck')
                    if pr != 'catalogue_months': e.append(f'{xw}: a catalogue flowering range has precision catalogue_months')
                else:
                    if x.get('level') == 'C': e.append(f'{xw}: level C is only for the original catalogue flowering range')
                    refs(x.get('sources', []), xw, x.get('level'), x.get('note'), 'interest item')
                    if 'monthlyAcceptance' in x: e.append(f'{xw}: monthlyAcceptance is only for the catalogue flowering range')
                    if pr == 'catalogue_months': e.append(f'{xw}: precision catalogue_months is only for fromCatalogue items')
                ma = x.get('monthlyAcceptance')
                if ma is not None and x.get('fromCatalogue'):
                    if not isinstance(ma, dict) or set(ma) != {'accepted', 'on', 'months'} or ma.get('accepted') is not True or not nfc(ma.get('on')) or not isinstance(ma.get('months'), list) or not ma['months'] or not set(ma['months']) <= set(ms or []) or any(type(m) is not int for m in ma['months']):
                        e.append(f'{xw}.monthlyAcceptance: needs accepted true, the date `on`, and a non-empty `months` list inside the catalogue months (the owner accepted these months for monthly marketing)')
                cc = x.get('catalogueCheck')
                if cc is not None:
                    if not x.get('fromCatalogue') or not isinstance(cc, dict) or set(cc) - {'verdict', 'pageWording', 'pageMonths', 'proposedMonths', 'note', 'sources'}: e.append(f'{xw}.catalogueCheck: only on the catalogue flowering item; keys verdict, pageWording, pageMonths, proposedMonths, note, sources')
                    else:
                        if cc.get('verdict') not in CAT_VERDICTS: e.append(f'{xw}.catalogueCheck.verdict must be one of {CAT_VERDICTS}')
                        if cc.get('verdict') != 'not_comparable' and not nfc(cc.get('pageWording')): e.append(f'{xw}.catalogueCheck.pageWording (the source wording compared) is required')
                        if not nfc(cc.get('note')): e.append(f'{xw}.catalogueCheck.note is required')
                        for k in ('pageMonths', 'proposedMonths'):
                            v = cc.get(k, [])
                            if not isinstance(v, list) or any(type(m) is not int or not 1 <= m <= 12 for m in v): e.append(f'{xw}.catalogueCheck.{k} must be a list of months')
                        for sid in cc.get('sources', []):
                            if sid not in ids: e.append(f'{xw}.catalogueCheck: unknown source id {sid}')
    mk = rec.get('marketing')
    if mk is not None:
        if not isinstance(mk, dict) or set(mk) - SECTION_KEYS['marketing']: e.append(f'{w}.marketing: not an object or unknown field(s)')
        else:
            ops = mk.get('opportunities') or []
            if not isinstance(ops, list) or not ops: e.append(f'{w}.marketing.opportunities must not be empty (leave the section out instead)')
            best = set(); known_forms = (pl or {}).get('forms') or {} if isinstance(pl, dict) else {}
            for f in known_forms.values():
                if isinstance(f, dict) and isinstance(f.get('months'), dict): best |= {int(k) for k, v in f['months'].items() if v == 'best' and k in MONTH_KEYS}
            enjoy = proposable_enjoy_months((it or {}).get('items') or []) if isinstance(it, dict) else set()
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
                if o['intent'] == 'enjoy' and not set(ms) <= enjoy: e.append(f'{ow}: enjoy months must lie inside source-stated months or the catalogue flowering months (a proposal until the owner accepts them with monthlyAcceptance); season-mapped, year-round or month-less interest never gives a monthly opportunity')
    sf = rec.get('safety')
    if sf is not None:
        if not isinstance(sf, dict) or set(sf) - SECTION_KEYS['safety']: e.append(f'{w}.safety: not an object or unknown field(s)')
        else:
            items = sf.get('items') or []
            if not isinstance(items, list) or not items: e.append(f'{w}.safety.items must not be empty (not assessed = leave the section out)')
            kinds = [x.get('kind') for x in items if isinstance(x, dict)]
            for n, x in enumerate(items if isinstance(items, list) else []):
                xw = f'{w}.safety.items[{n}]'
                if not isinstance(x, dict) or set(x) - {'kind', 'text', 'level', 'sources', 'note'}: e.append(f'{xw}: bad shape'); continue
                if x.get('kind') not in reg['safety']: e.append(f'{xw}: kind not in the safety registry'); continue
                if not nfc(x.get('text')): e.append(f'{xw}: text (what the source says) is required')
                refs(x.get('sources', []), xw, x.get('level'), x.get('note'), 'safety item')
                if x['kind'] == 'none_found':
                    if len(items) != 1: e.append(f'{xw}: none_found must be the only safety item')
                    if x.get('level') == 'E' or not x.get('sources'): e.append(f'{xw}: none_found must name the reviewed source(s); it records that nothing was found there, not that the plant is safe')
                    if 'not evidence of safety' not in (x.get('note') or '').lower(): e.append(f'{xw}: none_found note must say that absence of a warning is not evidence of safety')
            if len(set(kinds)) != len(kinds): e.append(f'{w}.safety: each kind may appear once')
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
            ap = s.get('approval')
            if not isinstance(ap, dict) or set(ap) != {'by', 'authorisation', 'action', 'run'} or ap.get('action') != 'approve' or not all(nfc(ap.get(k)) for k in ap): e.append(f'{sw}: approved section needs an approval record (by, authorisation, action "approve", run)')
            if name == 'marketing':
                dd = s.get('approvedDeps')
                if not isinstance(dd, dict) or sorted(dd) != needs(rec) or not all(HASH.match(str(v)) for v in dd.values()): e.append(f'{sw}: approvedDeps must hold the content digest of exactly the sections its opportunities rely on {needs(rec)}')
            elif 'approvedDeps' in s: e.append(f'{sw}: approvedDeps belongs to the marketing section only')
            if blocked(rec, name): e.append(f'{sw}: approved while source conflict(s) {blocked(rec, name)} are unresolved')
            if weak(rec, name): e.append(f'{sw}: cannot be approved: {weak(rec, name)}')
            if rs in ('not_researched',): e.append(f'{sw}: cannot be approved for a plant that has not been researched')
        elif any(k in s for k in ('approvedHash', 'approvedOn', 'approvedDeps', 'approval')): e.append(f'{sw}: a draft must not carry an approval (approvedHash, approvedOn, approvedDeps, approval)')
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


def safety_flags(rec):
    """Approved safety kinds for a plant, or [] when the section is missing, draft, void or only 'none_found'. [] means NOT ASSESSED OR NO WARNING RECORDED, never 'safe'.
    Marketing Studio must not publish a safety claim from this automatically; it is preparation for reviewed copy."""
    if not rec or not valid_approval(rec, 'safety'): return []
    return [x['kind'] for x in rec['safety']['items'] if x['kind'] != 'none_found']


def enjoy_months(items):
    """Months that may support a MONTHLY Enjoy opportunity: months stated by an external source (precision source_months), plus original catalogue months the owner
    has explicitly accepted (monthlyAcceptance.months). Unaccepted catalogue months, season-mapped, year-round and month-less interest never count."""
    out = set()
    for x in items or []:
        if not isinstance(x, dict): continue
        if x.get('precision') == 'source_months': out |= {m for m in x.get('months') or [] if type(m) is int}
        elif x.get('precision') == 'catalogue_months' and isinstance(x.get('monthlyAcceptance'), dict) and x['monthlyAcceptance'].get('accepted') is True:
            out |= {m for m in x['monthlyAcceptance'].get('months') or [] if type(m) is int and m in (x.get('months') or [])}
    return out


def proposable_enjoy_months(items):
    """Months an `enjoy` marketing opportunity may PROPOSE: source-stated months and original catalogue flowering months. Wider than enjoy_months() on purpose: an enjoy opportunity can be
    prepared (as a draft) before the owner has accepted the catalogue months, and an enjoy opportunity needs NO planting window. It never fires early: eligibility() still requires the month
    to be in enjoy_months() (source-stated or owner-accepted), so months that are only proposed produce nothing. Season-mapped, year-round and month-less interest never counts."""
    out = set()
    for x in items or []:
        if isinstance(x, dict) and x.get('precision') in ENJOY_PRECISION: out |= {m for m in x.get('months') or [] if type(m) is int}
    return out


def default_acceptance_months(item):
    """What the editorial view offers when the owner accepts a catalogue range: the catalogue months, narrowed to the months the RHS page also supports where it disagrees."""
    cc = item.get('catalogueCheck') or {}
    if cc.get('verdict') in ('wider', 'differs') and cc.get('pageMonths'): return sorted(set(item['months']) & set(cc['pageMonths']))
    return sorted(item['months'])


def safety_status(rec):
    """'warnings' (any recorded warning, approved or draft: a draft warning is still shown), 'none_found' (no warning found in the reviewed source; NOT an assurance of safety)
    or 'not_assessed' (no safety section). It never returns anything that says a plant is safe. An approved-only snapshot has no unapproved safety section, so it carries just this one
    word in research.safetyStatus (no kinds, no text): the reader then reports it unchanged, so an unapproved warning still raises an alert without the classification being exported."""
    items = ((rec or {}).get('safety') or {}).get('items') or []
    if not items:
        w = ((rec or {}).get('research') or {}).get('safetyStatus')
        return w if w in ('warnings', 'none_found') else 'not_assessed'
    return 'warnings' if any(x['kind'] != 'none_found' for x in items) else 'none_found'


def eligibility(rec, month, form=None):
    """What Marketing Studio may do with this plant in `month` (1-12). Reads APPROVED, hash-valid sections only; draft, void, conflicted or unknown data gives no recommendation.
    RULES
      plant_now / plan_ahead: planting AND marketing approved and valid, the marketing approval bound to the current planting content (approvedDeps); only `best` months; `possible` or unknown never. `planting_basis` says whether those months are stated by RHS (V)
        or are an editorial recommendation (E): approving means the owner accepts the recommendation and its conditions, not that RHS stated these months.
      enjoy (a monthly opportunity): interest AND marketing approved and valid (the owner has approved this plant for marketing use; when the marketing section also records an `enjoy` opportunity, the month must be in it and the approval is bound to the current interest content), and the month is in enjoy_months(): source-stated months, or original catalogue months the owner accepted.
      enjoy_catalogue_pending: month lies in catalogue months NOT yet accepted: information only, never an opportunity.
      (enjoy_broad / year_round also need marketing approved.)
      enjoy_broad: a season-mapped month (our conversion of a broad season): broad seasonal content only, never a monthly claim.
      year_round: characteristics present all year; never a flowering period.   safety_status/safety_assurance: none_found is never an assurance.
    `conditions` must be checked by the caller (weather)."""
    out = dict(plant_now=False, plan_ahead=False, enjoy=False, enjoy_catalogue_pending=False, enjoy_broad=False, year_round=[], conditions=[], forms=[], planting_basis=None, reasons=[],
               safety=safety_flags(rec), safety_status=safety_status(rec), safety_assurance=False)   # safety_assurance is always False: no field of this data says a plant is safe
    if not rec: out['reasons'].append('no record'); return out
    mk_ok = valid_approval(rec, 'marketing')
    ops = {o['intent']: o for o in (rec.get('marketing') or {}).get('opportunities') or []} if mk_ok else {}
    bound = lambda dep: valid_approval(rec, dep) and ((rec.get('marketing') or {}).get('approvedDeps') or {}).get(dep) == content_digest(rec, dep)   # approved AND unchanged since the marketing approval
    if valid_approval(rec, 'interest'):
        its = rec['interest']['items']
        out['enjoy_catalogue_pending'] = any(month in x['months'] and x.get('precision') == 'catalogue_months' for x in its) and month not in enjoy_months(its)   # information only
        if mk_ok:
            out['enjoy'] = month in enjoy_months(its) and ('enjoy' not in ops or (month in ops['enjoy']['months'] and bound('interest')))     # an `enjoy` opportunity, when recorded, narrows the months and binds the interest content
            out['enjoy_catalogue_pending'] = (not out['enjoy']) and any(month in x['months'] and x.get('precision') == 'catalogue_months' for x in its)
            out['enjoy_broad'] = any(month in x['months'] and x.get('precision') in BROAD_PRECISION for x in its)
            out['year_round'] = sorted({x['type'] for x in its if x.get('precision') == 'year_round'})
        else: out['reasons'].append('marketing is not approved: no enjoy this month')
    else: out['reasons'].append('interest is not approved: no enjoy this month')
    if mk_ok and bound('planting'):
        forms = {k: f for k, f in rec['planting']['forms'].items() if form in (None, k)}
        now = [k for k, f in forms.items() if f['months'][str(month)] == 'best']
        ahead = [k for k, f in forms.items() if any(1 <= (b - month) % 12 <= 4 for b in window_months(f, 'best'))]
        if 'plant_now' in ops and month in ops['plant_now']['months'] and now: out.update(plant_now=True, forms=sorted(now), conditions=[c['key'] for c in rec['planting'].get('conditions') or []])
        if 'plan_ahead' in ops and month in ops['plan_ahead']['months'] and ahead and not out['plant_now']: out['plan_ahead'] = True; out['forms'] = sorted(ahead)
        if out['plant_now'] or out['plan_ahead']:
            lv = {(forms[k].get('basis') or {}).get('best', {}).get('level') for k in out['forms']}
            out['planting_basis'] = dict(level='E' if 'E' in lv else 'V', editorial='E' in lv)
    else: out['reasons'].append('planting and marketing are not both approved (and unchanged since): no plant now or plan ahead')
    return out


# ---- file handling ------------------------------------------------------------------------------------------------------------------------------
def load_plants(): return {p['id']: p for p in json.loads(PLANTS.read_text(encoding='utf-8'))['plants']}
def load(path=None): return json.loads(Path(path or TIMING).read_text(encoding='utf-8'))
def file_sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
REC_ORDER = ('research', 'sources', 'planting', 'interest', 'marketing', 'safety')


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


def attention(rec):
    """Reasons a record needs the owner's attention before any approval (used by `quality` and mirrored by the browser's 'Needs attention' filter)."""
    r = rec['research']; out = []
    if r['status'] == 'not_researched': return ['not researched']
    if r['status'] == 'conflict': out.append('unresolved source conflict')
    if not known_content(rec, 'planting'): out.append('planting unknown')
    if not known_content(rec, 'safety'): out.append('safety not assessed')
    lv = []
    for sec in ('planting', 'interest', 'safety'):
        sx = rec.get(sec) or {}
        for f in (sx.get('forms') or {}).values(): lv += [b.get('level') for b in (f.get('basis') or {}).values()]
        lv += [c.get('level') for c in sx.get('conditions') or []] + [i.get('level') for i in sx.get('items') or []]
    if 'S' in lv: out.append('claims resting on a source summary')
    if any(s.get('evidence') != 'verified' for s in rec.get('sources', [])): out.append('source not directly verified')
    for i in (rec.get('interest') or {}).get('items', []):
        cc = i.get('catalogueCheck')
        if cc and cc.get('verdict') in ('narrower', 'wider', 'differs'): out.append('catalogue flowering months differ from the source'); break
    if any(i.get('precision') == 'unspecified' for i in (rec.get('interest') or {}).get('items', [])): out.append('interest months not established')
    return out


def quality(doc):
    """Evidence-quality measures over the whole file (the before/after table of the QA report)."""
    recs = {k: v for k, v in doc['plants'].items() if v['research']['status'] != 'not_researched'}
    srcs = [s for v in recs.values() for s in v.get('sources', [])]
    lv = {'V': 0, 'S': 0, 'E': 0, 'C': 0}; prec = {p: 0 for p in PRECISION}; ver = {}
    for v in recs.values():
        for sec in ('planting', 'interest', 'safety'):
            sx = v.get(sec) or {}
            for f in (sx.get('forms') or {}).values():
                for b in (f.get('basis') or {}).values(): lv[b['level']] += 1
            for c in sx.get('conditions') or []: lv[c['level']] += 1
            for i in sx.get('items') or []:
                lv[i['level']] += 1
                if sec == 'interest': prec[i['precision']] += 1; ver[i.get('catalogueCheck', {}).get('verdict')] = ver.get(i.get('catalogueCheck', {}).get('verdict'), 0) + 1
    return dict(plants=len(recs), sources=len(srcs), sources_verified=sum(1 for s in srcs if s.get('evidence') == 'verified'), sources_summary_only=sum(1 for s in srcs if s.get('evidence') != 'verified'),
                claims_by_level=lv, interest_by_precision=prec, catalogue_flowering_checks={k: n for k, n in ver.items() if k},
                planting_known=sum(1 for v in recs.values() if known_content(v, 'planting')), planting_best=sum(1 for v in recs.values() if any('best' in f['months'].values() for f in ((v.get('planting') or {}).get('forms') or {}).values())),
                safety_assessed=sum(1 for v in recs.values() if known_content(v, 'safety')),
                needs_attention=sum(1 for v in recs.values() if attention(v)))


def cmd_check(a):
    doc = load(a.timing); errs = validate(doc, load_plants())
    missing = sorted(set(load_plants()) - set(doc['plants']))
    if missing: errs.append(f'{len(missing)} catalogue plant(s) have no record (run init): {missing[:5]}')
    errs += audit_errors()
    if errs: print('\n'.join(errs)); sys.exit(f'{len(errs)} problem(s) in {a.timing}')
    print('timing.json OK:', counts(doc, load_plants()))


def cmd_status(a):
    d = load(a.timing); print(json.dumps(counts(d, load_plants()), indent=1)); print(json.dumps(quality(d), indent=1))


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
            if s.get('status') == 'approved' or any(k in s for k in ('approvedHash', 'approvedOn', 'approvedDeps', 'approval')): sys.exit('refused: `put` only writes drafts; approvals are made only by `approve`, from a list the owner has authorised')
            s['status'] = 'draft'
    old = doc['plants'].get(a.id) or {}
    acc = lambda r: [x.get('monthlyAcceptance') for x in ((r.get('interest') or {}).get('items') or [])]
    if acc(rec) != acc(old) and any(acc(rec)): sys.exit('refused: `put` cannot record the owner\'s acceptance of catalogue months; use `accept`')
    for name in SECTIONS:
        if (old.get(name) or {}).get('status') == 'approved' and a.id in doc['plants'] and canon_json(_content(old, name)) != canon_json(_content(rec, name)) and not a.force:
            sys.exit(f'refused: {a.id}.{name} is approved and would change; use --force to return it to draft (its approval is voided and logged)')
    errs = validate_record(a.id, rec, plants[a.id])
    if errs: print('\n'.join(errs)); sys.exit(f'refused: {len(errs)} problem(s); nothing written')
    for name in SECTIONS:
        was, now = old.get(name) or {}, rec.get(name) or {}
        if canon_json(_content(old, name)) != canon_json(_content(rec, name)) or bool(was) != bool(now):
            extra = dict(previousApprovedOn=was.get('approvedOn'), previousApprovalRef=(was.get('approval') or {}).get('authorisation'), previousApprovedHash=was.get('approvedHash')) if was.get('status') == 'approved' else {}
            audit('voided' if was.get('status') == 'approved' else 'draft_saved', plant=a.id, section=name, contentHash=content_digest(rec, name) if now else None, **extra)
    doc['plants'][a.id] = rec; doc['updated'] = datetime.date.today().isoformat()
    TIMING.write_text(dump(doc), encoding='utf-8'); print(f'{a.id}: draft saved ({rec["research"]["status"]})')


AUDIT = ROOT / 'data/timing-audit.jsonl'
AUDIT_ACTIONS = ('draft_saved', 'voided', 'approve', 'accept_months')


def audit(action, **kw):
    """Append-only record of edits and approval decisions (git history keeps it tamper-evident). One JSON object per line."""
    line = json.dumps(dict(at=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), action=action, **kw), ensure_ascii=False, sort_keys=True)
    with AUDIT.open('a', encoding='utf-8') as fh: fh.write(line + '\n')


def audit_events():
    if not AUDIT.exists(): return []
    out = []
    for line in AUDIT.read_text(encoding='utf-8').splitlines():
        try: out.append(json.loads(line))
        except ValueError: pass
    return out


def approval_state(rec, name, events=(), pid=None):
    """The research record and the audit log keep three states apart for one plant section (the exported snapshot only ever carries 'approved'):
      'approved'        status approved and still valid (hash matches, no blocking conflict, not weak);
      'invalidated'     was approved at some point (an `approve` event in the audit log) but is now a draft, or is marked approved while its content no longer matches its hash;
      'never_approved'  no approval has ever been recorded for it."""
    sec = (rec or {}).get(name)
    if isinstance(sec, dict) and sec.get('status') == 'approved':
        return 'approved' if valid_approval(rec, name) else 'invalidated'
    return 'invalidated' if any(e.get('action') == 'approve' and e.get('section') == name and e.get('plant') == pid for e in events) else 'never_approved'


def audit_errors():
    if not AUDIT.exists(): return []
    out = []
    for n, line in enumerate(AUDIT.read_text(encoding='utf-8').splitlines(), 1):
        try: o = json.loads(line)
        except ValueError: out.append(f'{AUDIT.name} line {n}: not JSON'); continue
        if not isinstance(o, dict) or o.get('action') not in AUDIT_ACTIONS or not o.get('plant') or not o.get('at'): out.append(f'{AUDIT.name} line {n}: bad record')
    return out


def approval_problems(rec, name, rs):
    """Why a section may not be approved now (empty = it may). The same gates `check` enforces on an approved section."""
    out = []
    if not rec.get(name): return ['the section does not exist']
    if rs == 'not_researched': out.append('the plant has not been researched')
    if not known_content(rec, name): out.append('nothing known to approve (unknown stays unknown)')
    if blocked(rec, name): out.append(f'unresolved source conflict(s) {blocked(rec, name)}')
    out += weak(rec, name)
    return out


def cmd_approve(a):
    """Approve the sections named in a list the owner has authorised. One approval per (plant, section): its own hash, date and record. Nothing else is approved:
    approving planting never approves interest or marketing; the marketing approval records the digests of the sections it relies on but does not require them to be approved."""
    if not nfc(a.authorisation): sys.exit('refused: --authorisation (a reference to the owner\'s instruction) is required')
    wanted = json.loads(Path(a.list).read_text(encoding='utf-8'))
    if not isinstance(wanted, list) or not wanted or not all(isinstance(x, dict) and set(x) == {'plant', 'section'} for x in wanted): sys.exit('refused: the list must be a non-empty JSON array of {"plant": id, "section": name} pairs (no wildcards, no "all")')
    plants = load_plants(); doc = load(); seen = set(); refused = []; todo = []
    for x in wanted:
        k = (x['plant'], x['section'])
        if k in seen: refused.append((*k, 'listed twice')); continue
        seen.add(k)
        if x['plant'] not in doc['plants'] or x['section'] not in SECTIONS: refused.append((*k, 'unknown plant or section')); continue
        rec = doc['plants'][x['plant']]
        if (rec.get(x['section']) or {}).get('status') == 'approved' and valid_approval(rec, x['section']): refused.append((*k, 'already approved and valid')); continue
        why = approval_problems(rec, x['section'], rec['research']['status'])
        if why: refused.append((*k, '; '.join(why)))
        else: todo.append(k)
    for p, sec, why in refused: print(f'REFUSED {p}.{sec}: {why}')
    if refused and not a.skip_refused: sys.exit(f'refused: {len(refused)} of {len(wanted)} listed section(s) cannot be approved; nothing written (use --skip-refused to approve the rest)')
    run = hashlib.sha256((a.authorisation + json.dumps(sorted(todo))).encode()).hexdigest()[:10]; today = a.date or datetime.date.today().isoformat()
    for order in ('planting', 'interest', 'safety', 'marketing'):                 # marketing last: it binds the digests of the sections it relies on
        for pid, sec in sorted(t for t in todo if t[1] == order):
            rec = doc['plants'][pid]; s = rec[sec]
            if sec == 'marketing': s['approvedDeps'] = current_deps(rec)
            s['status'] = 'approved'; s['approvedOn'] = today; s['approvedHash'] = section_hash(rec, sec)
            s['approval'] = dict(by='owner', authorisation=nfc(a.authorisation), action='approve', run=run)
            print(f'approve {pid}.{sec} {s["approvedHash"][:12]}')
    errs = validate(doc, plants)
    if errs: print('\n'.join(errs)); sys.exit('refused: the result would not validate; nothing written')
    if a.dry_run: print(f'dry run: {len(todo)} approval(s) would be written'); return
    doc['updated'] = today; TIMING.write_text(dump(doc), encoding='utf-8')
    for pid, sec in sorted(todo, key=lambda t: (t[0], SECTIONS.index(t[1]))):
        audit('approve', plant=pid, section=sec, hash=doc['plants'][pid][sec]['approvedHash'], authorisation=nfc(a.authorisation), run=run, deps=doc['plants'][pid][sec].get('approvedDeps'))
    print(f'approved {len(todo)} section(s), run {run}. Now run: python3 tools/export_timing.py')


def cmd_accept(a):
    """The owner accepts the catalogue flowering months of one plant for monthly marketing (replaces the old browser button). Returns that plant's interest section to draft."""
    if not nfc(a.authorisation): sys.exit('refused: --authorisation is required')
    plants = load_plants(); doc = load(); rec = (doc['plants'].get(a.id) or {})
    items = [x for x in (rec.get('interest') or {}).get('items', []) if x.get('fromCatalogue')]
    if not items: sys.exit(f'{a.id}: no catalogue flowering item to accept')
    was = (rec['interest'] or {}).get('status')
    for x in items: x['monthlyAcceptance'] = dict(accepted=True, on=a.date or datetime.date.today().isoformat(), months=default_acceptance_months(x))
    for k in ('approvedHash', 'approvedOn', 'approval'): rec['interest'].pop(k, None)
    rec['interest']['status'] = 'draft'
    errs = validate_record(a.id, rec, plants[a.id])
    if errs: print('\n'.join(errs)); sys.exit('refused; nothing written')
    doc['updated'] = a.date or datetime.date.today().isoformat(); TIMING.write_text(dump(doc), encoding='utf-8')
    audit('accept_months', plant=a.id, section='interest', months=[x['monthlyAcceptance']['months'] for x in items], authorisation=nfc(a.authorisation), interestWas=was)
    print(f'{a.id}: catalogue months accepted for monthly marketing; interest is a draft again (approve it separately)')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest='cmd', required=True)
    for name, fn in (('check', cmd_check), ('status', cmd_status)):
        p = sub.add_parser(name); p.add_argument('--timing', default=str(TIMING)); p.set_defaults(fn=fn)
    sub.add_parser('init').set_defaults(fn=cmd_init)
    p = sub.add_parser('put'); p.add_argument('id'); p.add_argument('file'); p.add_argument('--force', action='store_true'); p.set_defaults(fn=cmd_put)
    p = sub.add_parser('approve'); p.add_argument('--list', required=True); p.add_argument('--authorisation', required=True); p.add_argument('--dry-run', action='store_true'); p.add_argument('--skip-refused', action='store_true'); p.add_argument('--date'); p.set_defaults(fn=cmd_approve)
    p = sub.add_parser('accept'); p.add_argument('id'); p.add_argument('--authorisation', required=True); p.add_argument('--date'); p.set_defaults(fn=cmd_accept)
    a = ap.parse_args(); a.fn(a)


if __name__ == '__main__': main()
