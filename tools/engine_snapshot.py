#!/usr/bin/env python3
"""Engine eligibility snapshots (data/engine/preview.json, data/engine/live.json). Stdlib only.

A snapshot is the list of plants a running Border Designer engine reports as eligible for its composition engine. The Plant Browser only DISPLAYS
snapshots; it never derives eligibility from the catalogue, the beta pool or source code. With no snapshot, or a stale or inconsistent one, the browser
shows Unknown. This tool validates a snapshot file and installs it; it fetches nothing and invents nothing.

  engine_snapshot.py import <file.json> --environment preview|live   validate, then write data/engine/<environment>.json
  engine_snapshot.py check [--strict]                                 validate the installed snapshots (missing is fine: the browser shows Unknown).
                                                                      Stale or catalogue-mismatched snapshots are WARNINGS; --strict makes them failures.
  engine_snapshot.py status                                           one line per environment

Format (schema engine-eligibility/1), see docs/PLANT_CARE.md and data/engine/README.md:
  environment      "preview" | "live"
  retrievedAt      ISO 8601 UTC time the snapshot was taken from the running service
  build            {commit}  git commit the service was running
  engine           {line, plantGate, poolSha16}  plantGate / poolSha16 may be null (e.g. the frozen e27 line)
  policy           null, or {version, sha256}    the suitability policy in force (Preview only today)
  catalogue        {sharedDataSha256}            must equal data/plants.json catalogue.sharedDataSha256 or the browser shows Unknown
  plants           {plantId: {eligible: yes|conditional|no, conditions?: {eligible, total}, exclusions?: [{light, moisture}]}}
                   a plant missing from the map is Unknown. conditional needs conditions with 0 < eligible < total.
"""
import argparse, datetime, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / 'data/engine'
PLANTS = ROOT / 'data/plants.json'
SCHEMA = 'engine-eligibility/1'
ENVS = ('preview', 'live')
MAX_AGE_DAYS = 30     # keep in step with MAX_AGE_DAYS in care/care.js
ELIGIBLE = ('yes', 'conditional', 'no')
LIGHT = ('full_sun', 'part_shade', 'full_shade')
MOIST = ('dry', 'average', 'moist')
GATES = ('customer', 'beta-pool', 'research-preview')


def load_catalogue():
    d = json.loads(PLANTS.read_text(encoding='utf-8'))
    return {p['id'] for p in d['plants']}, (d.get('catalogue') or {}).get('sharedDataSha256')


def parse_time(s):
    try: return datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    except ValueError: return None


def validate(doc, ids, env=None):
    """Structure errors only (list of strings)."""
    errs = []
    if not isinstance(doc, dict): return ['not a JSON object']
    if doc.get('schema') != SCHEMA: errs.append(f'schema must be {SCHEMA!r}')
    if doc.get('environment') not in ENVS: errs.append(f'environment must be one of {ENVS}')
    elif env and doc['environment'] != env: errs.append(f'environment is {doc["environment"]!r}, expected {env!r}')
    t = parse_time(doc.get('retrievedAt'))
    if t is None or t.tzinfo is None: errs.append('retrievedAt must be an ISO 8601 time with a time zone (e.g. 2026-12-03T14:00:00Z)')
    if not re.fullmatch(r'[0-9a-f]{7,40}', str((doc.get('build') or {}).get('commit') or '')): errs.append('build.commit must be a git commit hash (7-40 hex)')
    eng = doc.get('engine')
    if not isinstance(eng, dict) or not eng.get('line'): errs.append('engine.line is required')
    else:
        if eng.get('plantGate') not in GATES + (None,): errs.append(f'engine.plantGate must be one of {GATES} or null')
        if 'poolSha16' not in eng: errs.append('engine.poolSha16 is required (null if there is no pool)')
    pol = doc.get('policy', 'MISSING')
    if pol == 'MISSING': errs.append('policy is required (null if none)')
    elif pol is not None and (not isinstance(pol, dict) or not pol.get('version') or not re.fullmatch(r'[0-9a-f]{64}', str(pol.get('sha256') or ''))): errs.append('policy must be null or {version, sha256 (64 hex)}')
    if not re.fullmatch(r'[0-9a-f]{64}', str((doc.get('catalogue') or {}).get('sharedDataSha256') or '')): errs.append('catalogue.sharedDataSha256 must be a 64-hex hash')
    pl = doc.get('plants')
    if not isinstance(pl, dict) or not pl: errs.append('plants must be a non-empty object keyed by plant id'); return errs
    for pid, r in pl.items():
        w = f'plants.{pid}'
        if pid not in ids: errs.append(f'{w}: unknown plant id'); continue
        if not isinstance(r, dict) or r.get('eligible') not in ELIGIBLE: errs.append(f'{w}: eligible must be one of {ELIGIBLE}'); continue
        c = r.get('conditions')
        if r['eligible'] == 'conditional':
            if not (isinstance(c, dict) and type(c.get('eligible')) is int and type(c.get('total')) is int and 0 < c['eligible'] < c['total']): errs.append(f'{w}: conditional needs conditions {{eligible, total}} with 0 < eligible < total')
        for x in r.get('exclusions') or []:
            if not (isinstance(x, dict) and x.get('light') in LIGHT and x.get('moisture') in MOIST): errs.append(f'{w}: each exclusion needs light {LIGHT} and moisture {MOIST}')
    return errs


def assess(doc, cat_sha, now=None):
    """(state, reason): ok | stale | mismatch. Same rules as the browser."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if (doc.get('catalogue') or {}).get('sharedDataSha256') != cat_sha: return 'mismatch', 'snapshot was taken against a different catalogue version than data/plants.json'
    age = (now - parse_time(doc['retrievedAt'])).days
    if age > MAX_AGE_DAYS: return 'stale', f'snapshot is {age} days old (limit {MAX_AGE_DAYS})'
    return 'ok', ''


def cmd_import(a):
    ids, cat = load_catalogue(); doc = json.loads(Path(a.file).read_text(encoding='utf-8'))
    errs = validate(doc, ids, a.environment)
    if errs: print('\n'.join(errs)); sys.exit(f'refused: {len(errs)} problem(s); nothing written')
    state, why = assess(doc, cat)
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / f'{a.environment}.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'installed data/engine/{a.environment}.json ({len(doc["plants"])} plants).', 'The browser will show it.' if state == 'ok' else f'WARNING: the browser will show Unknown: {why}.')


def cmd_check(a):
    ids, cat = load_catalogue(); bad = warn = 0
    for env in ENVS:
        f = DIR / f'{env}.json'
        if not f.is_file(): print(f'{env}: no snapshot (the browser shows Unknown)'); continue
        doc = json.loads(f.read_text(encoding='utf-8')); errs = validate(doc, ids, env)
        if errs: bad += 1; print(f'{env}: INVALID\n  ' + '\n  '.join(errs)); continue
        state, why = assess(doc, cat)
        if state != 'ok': warn += 1; print(f'{env}: {state.upper()}: {why} (the browser shows Unknown)')
        else: print(f'{env}: OK, {len(doc["plants"])} plants, retrieved {doc["retrievedAt"]}, commit {doc["build"]["commit"][:7]}')
    if bad or (a.strict and warn): sys.exit(1)


def cmd_status(a):
    a.strict = False; cmd_check(a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('import'); p.add_argument('file'); p.add_argument('--environment', required=True, choices=ENVS); p.set_defaults(fn=cmd_import)
    p = sub.add_parser('check'); p.add_argument('--strict', action='store_true'); p.set_defaults(fn=cmd_check)
    p = sub.add_parser('status'); p.set_defaults(fn=cmd_status)
    a = ap.parse_args(); a.fn(a)


if __name__ == '__main__': main()
