#!/usr/bin/env python3
"""Review aid (not used by the app): compares each plant's draft timing record with the facts parsed from its own RHS profile page.
Prints discrepancies for the human reviewer to read; it changes nothing. Needs the page cache from `timing_sources.py fetch`."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import timing_sources as src
import timing_tool as tt

SEASON_OF = {12: 'Winter', 1: 'Winter', 2: 'Winter', 3: 'Spring', 4: 'Spring', 5: 'Spring', 6: 'Summer', 7: 'Summer', 8: 'Summer', 9: 'Autumn', 10: 'Autumn', 11: 'Autumn'}
WET = re.compile(r'winter wet|wet in winter|wet winters|waterlog|frost|tender|too wet|excessive wet|drought|dry|hot', re.I)

def profile_of(rec):
    for s in rec.get('sources', []):
        if s['scope'] == 'plant' and '/details' in s['url']: return s['url'], src.parse_profile(s['url'])
    return None, None

def review(pid, rec, plant):
    url, pf = profile_of(rec); flags = []
    if not pf: return url, None, ['no plant profile page cited']
    fl = {s for s, c in pf['table'].items() if 'flower' in c}
    desc = pf.get('description') or ''
    said = set()
    for sent in re.split(r'(?<=[.;])\s+', desc):
        if re.search(r'flower|bloom|bract|spike|plume|panicle|raceme|bud', sent, re.I):
            said |= {w.capitalize() for w in re.findall(r'spring|summer|autumn|winter', sent, re.I)}
    page_fl = fl | said
    cat = tt.months_of(plant.get('floweringStart'), plant.get('floweringEnd'))
    if cat:
        per = {s: [m for m in cat if SEASON_OF[m] == s] for s in set(SEASON_OF.values())}
        miss = {s: ms for s, ms in per.items() if ms and s not in page_fl}
        if not page_fl: flags.append(f'catalogue flowering {cat}: page gives NO flower season (table or description)')
        else:
            big = {s: ms for s, ms in miss.items() if len(ms) >= 2}
            small = {s: ms for s, ms in miss.items() if len(ms) == 1}
            if big: flags.append(f'catalogue flowering months {big} fall in seasons the page does not give ({sorted(page_fl)})')
            elif small: flags.append(f'(boundary only) catalogue month {small} outside page seasons {sorted(page_fl)}')
    elif page_fl: flags.append(f'no catalogue flowering but page flowers in {sorted(page_fl)}')
    items = (rec.get('interest') or {}).get('items', [])
    types = {i['type'] for i in items}
    fol = (pf['foliage'] or '').lower()
    if 'evergreen_structure' in types and 'evergreen' not in fol: flags.append(f'evergreen_structure recorded but page foliage is "{pf["foliage"]}"')
    if 'evergreen' in fol and 'semi' not in fol and 'evergreen_structure' not in types: flags.append('page says evergreen; no evergreen_structure item')
    if 'semi' in fol and ('evergreen_structure' in types): flags.append('page says SEMI evergreen; evergreen_structure recorded')
    autumn = pf['table'].get('Autumn', {})
    if 'autumn_colour' in types and not any(c for c in autumn.get('foliage', []) if c.strip() != 'Green'): flags.append('autumn_colour recorded but page autumn foliage is only green/absent')
    if 'fruit_berries' in types and not any('fruit' in c for c in pf['table'].values()): flags.append('fruit_berries recorded but page table has no fruit')
    if 'stems' in types and not any('stem' in c for c in pf['table'].values()): flags.append('stems recorded but page has no stem colour')
    if pf['harmful'] and not rec.get('safety'): flags.append('HARMFUL: ' + ' | '.join(pf['harmful'])[:140])
    txt = ' '.join(x or '' for x in (pf['cultivation'], pf['pruning'], pf['description']))
    hits = sorted(set(m.group(0).lower() for m in WET.finditer(txt)))
    conds = {c['key'] for c in (rec.get('planting') or {}).get('conditions', [])}
    if hits: flags.append(f'page words {hits}; recorded conditions {sorted(conds)}')
    for x in items:
        if x.get('fromCatalogue') and x['type'] == 'flowering' and fl and not {SEASON_OF[m] for m in x['months']} <= fl: pass
    return url, pf, flags

if __name__ == '__main__':
    doc = tt.load(); plants = tt.load_plants(); n = 0
    for pid, rec in doc['plants'].items():
        url, pf, flags = review(pid, rec, plants[pid])
        if len(sys.argv) > 1 and pid not in sys.argv[1:]: continue
        if flags:
            n += 1; print(f'## {pid}'); [print('   -', f) for f in flags]
    print(f'{n} plants with flags')
