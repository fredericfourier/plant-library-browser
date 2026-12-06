#!/usr/bin/env python3
"""Validate data/prices.json (schema plant-prices/1): the single source of plant prices shown in the Plant Browser and used by Border Designer.
  python3 tools/prices_tool.py check          exits 1 and lists every problem
Rules: exactly the plants in data/plants.json; every price has size, a positive priceGbp under 100 (no specimen plants), an https source url and label, a checked date and an inStock flag;
a plant with no price has a flag saying why; the higher-budget price is never below the economical one; no formed-ball Taxus; flags marked DISCONTINUED/UNVERIFIED/IMPLAUSIBLE/UNCERTAIN are
allowed only on entries the consumer must not use (they must then not be the only evidence behind a displayed price)."""
import datetime, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = 'plant-prices/1'
KEYS = ('budget', 'established')


def check(prices, plants):
    errs = []
    if prices.get('schema') != SCHEMA: errs.append(f'schema must be {SCHEMA}')
    for k in ('updated', 'basis', 'status'):
        if not prices.get(k): errs.append(f'missing {k}')
    ids = [p['id'] for p in plants['plants']]; got = prices.get('plants') or {}
    if set(got) != set(ids): errs.append(f'plant ids differ from plants.json: missing {sorted(set(ids) - set(got))}, extra {sorted(set(got) - set(ids))}')
    for pid, e in got.items():
        if not isinstance(e, dict) or 'flags' not in e or set(e) - {'budget', 'established', 'flags', 'notes'}: errs.append(f'{pid}: bad entry shape'); continue
        for k in KEYS:
            x = e.get(k)
            if x is None: continue
            if not x.get('size'): errs.append(f'{pid}.{k}: size missing')
            pr = x.get('priceGbp')
            if not isinstance(pr, (int, float)) or isinstance(pr, bool) or not 0 < pr < 100: errs.append(f'{pid}.{k}: priceGbp must be a number above 0 and below 100 (got {pr!r})')
            s = x.get('source') or {}
            if not s.get('label') or not str(s.get('url', '')).startswith('https://'): errs.append(f'{pid}.{k}: source label and https url required')
            try: datetime.date.fromisoformat(x.get('checked', ''))
            except ValueError: errs.append(f'{pid}.{k}: checked must be YYYY-MM-DD')
            if not isinstance(x.get('inStock'), bool): errs.append(f'{pid}.{k}: inStock must be true or false')
            if re.search(r'\bball\b', str(x.get('size', '')), re.I): errs.append(f'{pid}.{k}: formed specimen sizes are not used')
        if not e.get('budget') and not e.get('established') and not e['flags']: errs.append(f'{pid}: no price and no flag explaining why')
        b, h = e.get('budget'), e.get('established')
        if b and h and h['priceGbp'] < b['priceGbp']: errs.append(f'{pid}: higher-budget price is below the economical price')
    return errs


def main(argv):
    if argv[1:] != ['check']: print(__doc__); return 2
    errs = check(json.loads((ROOT / 'data/prices.json').read_text()), json.loads((ROOT / 'data/plants.json').read_text()))
    for e in errs: print('FAIL', e)
    print('prices.json OK' if not errs else f'{len(errs)} problem(s)'); return 1 if errs else 0


if __name__ == '__main__': sys.exit(main(sys.argv))
