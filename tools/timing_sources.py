"""Fetch the source pages cited by data/timing.json and turn them into plain text, so that quoted wording can be checked
against the page itself instead of against a summary. Needs network; NOT run in CI. Cache dir: $TIMING_SRC_CACHE or /tmp/src.
  python3 tools/timing_sources.py fetch            # download every cited URL (polite, sequential)
  python3 tools/timing_sources.py text <url>       # print the cached plain text of one page
"""
import hashlib, html, json, os, re, subprocess, sys, time
from html.parser import HTMLParser
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.environ.get('TIMING_SRC_CACHE', '/tmp/src')
UA = 'Mozilla/5.0 (compatible; PlantLibraryBrowser-research)'

class _T(HTMLParser):
    SKIP = {'script', 'style', 'noscript', 'svg', 'head'}
    BLOCK = {'p', 'div', 'li', 'tr', 'td', 'th', 'h1', 'h2', 'h3', 'h4', 'h5', 'dt', 'dd', 'br', 'section', 'ul', 'table'}
    def __init__(s): super().__init__(); s.out = []; s.skip = 0
    def handle_starttag(s, t, a):
        if t in s.SKIP: s.skip += 1
        elif t in s.BLOCK: s.out.append('\n')
    def handle_endtag(s, t):
        if t in s.SKIP: s.skip = max(0, s.skip - 1)
        elif t in s.BLOCK: s.out.append('\n')
    def handle_data(s, d):
        if not s.skip: s.out.append(d)

def to_text(raw):
    p = _T(); p.feed(raw)
    t = html.unescape(''.join(p.out))
    t = t.replace(' ', ' ').replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    return '\n'.join(l for l in (re.sub(r'[ \t]+', ' ', x).strip() for x in t.split('\n')) if l)

def norm(s):
    """Normalisation used for verbatim checks: curly quotes straightened, whitespace collapsed, case kept."""
    s = s.replace(' ', ' ').replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"').replace('–', '-').replace('—', '-')
    return re.sub(r'\s+', ' ', s).strip()

def key(url): return hashlib.sha256(url.encode()).hexdigest()[:16]
def path(url, ext): return os.path.join(CACHE, key(url) + ext)

def fetch(url):
    os.makedirs(CACHE, exist_ok=True)
    f = path(url, '.html')
    if not os.path.exists(f) or os.path.getsize(f) < 2000:
        r = subprocess.run(['curl', '-sL', '-m', '40', '-A', UA, '-o', f, '-w', '%{http_code}', url], capture_output=True, text=True)
        code = r.stdout.strip()
        if code != '200': 
            if os.path.exists(f): os.unlink(f)
            return code
        time.sleep(0.4)
    raw = open(f, encoding='utf-8', errors='replace').read()
    open(path(url, '.txt'), 'w').write(to_text(raw))
    return '200'

def text(url):
    f = path(url, '.txt')
    return open(f).read() if os.path.exists(f) else None

def all_urls():
    d = json.load(open(os.path.join(ROOT, 'data/timing.json'))); P = d.get('plants', d)
    return sorted({s['url'] for v in P.values() for s in v.get('sources', []) if s['url'].startswith('http')})


# ---- RHS plant profile parser ----------------------------------------------------------------------------------------------------------------
SEASONS = ('Spring', 'Summer', 'Autumn', 'Winter')

def parse_profile(url):
    """Structured facts read from the page itself (colour table from the HTML, labelled fields from the text). Returns None if not cached/not a profile."""
    f = path(url, '.html')
    if not os.path.exists(f): return None
    raw = open(f, encoding='utf-8', errors='replace').read()
    tx = text(url) or ''
    lines = tx.split('\n')
    out = dict(table={}, foliage=None, hardiness=None, harmful=[], description=None, cultivation=None, pruning=None, propagation=None, habit=None, nameStatus=None, plantType=None)
    m = re.search(r'<div class="plant-color".*?</table>', raw, re.S)
    if m:
        for row in re.findall(r'<tr[^>]*>(.*?)</tr>', m.group(0), re.S):
            th = re.search(r'<th scope="row"[^>]*>(.*?)</th>', row, re.S)
            if not th: continue
            season = re.sub(r'<[^>]+>', '', th.group(1)).strip()
            cells = {}
            for lab, body in re.findall(r'<td data-label="([^"]+)"[^>]*>(.*?)</td>', row, re.S):
                cols = [html.unescape(re.sub(r'<[^>]+>', '', c)).strip() for c in re.findall(r'<span class="sr-only"[^>]*>(.*?)</span>', body, re.S)]
                if cols: cells[lab.lower()] = cols
            out['table'][season] = cells

    low = [l.lower() for l in lines]
    bi = low.index('botanical details') if 'botanical details' in low else None
    if bi is not None:
        seg = lines[bi:bi + 60]; sl = low[bi:bi + 60]
        stop = {'genus', 'name status', 'plant range', 'how to grow', 'advertise here'}
        def field(lab):
            if lab in sl:
                v = seg[sl.index(lab) + 1]
                return None if v.lower() in stop | {'habit', 'family'} else v
        out['foliage'] = field('foliage'); out['habit'] = field('habit'); out['nameStatus'] = field('name status')
        if 'potentially harmful' in sl:
            k = sl.index('potentially harmful') + 1
            while k < len(seg) and sl[k] not in stop: out['harmful'].append(seg[k]); k += 1
    for i, l in enumerate(lines):
        if re.fullmatch(r'H[1-7][ABCabc]?', l) and i > 0 and lines[i - 1].lower().startswith(('h7:', 'h7 ')):
            out['hardiness'] = l.upper(); break
    if not out['hardiness']:
        for i, l in enumerate(lines):
            if re.fullmatch(r'H[1-7][ABCabc]?', l): out['hardiness'] = l.upper(); break
    for lab, key_ in (('cultivation', 'cultivation'), ('propagation', 'propagation'), ('pruning', 'pruning')):
        idx = [i for i, l in enumerate(low) if l == lab]
        if idx and idx[-1] + 1 < len(lines): out[key_] = lines[idx[-1] + 1]
    if 'Search more plants' in lines:
        i = lines.index('Search more plants'); j = i + 1
        while j < len(lines) and not lines[j].startswith(('Position', 'Soil Types', 'Buy plants from', 'Hardiness')) and j < i + 30: j += 1
        region = lines[i + 1:j]
        out['plantType'] = region[0] if region else None
        cand = [x for x in region if len(x) > 60 and not x.startswith(('The RHS Recommended', 'Synonyms'))]
        out['description'] = max(cand, key=len) if cand else None
    if not out['description']:
        h1 = next((k for k, l in enumerate(lines) if l.lower().startswith('h1')), len(lines))
        cand = [x for x in lines[max(0, h1 - 60):h1] if len(x) > 80 and not x.startswith(('The RHS Recommended', 'Synonyms', 'Hardiness', 'All ratings'))]
        out['description'] = max(cand, key=len) if cand else None
    return out


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'fetch'
    if cmd == 'fetch':
        bad = {}
        for u in all_urls():
            c = fetch(u)
            if c != '200': bad[u] = c
        print('fetched', len(all_urls()) - len(bad), 'failed', len(bad))
        for u, c in bad.items(): print(c, u)
    elif cmd == 'text': print(text(sys.argv[2]) or 'not cached')
    elif cmd == 'verify':
        # Checks, against the cached page text, that every excerpt is verbatim, that tool-extracted facts still match, and that quoted wording in
        # catalogue checks and interest items is on the page. Network is needed only for `fetch`; this reads the cache.
        d = json.load(open(os.path.join(ROOT, 'data/timing.json')))['plants']; bad = []; n = 0
        for pid, r in d.items():
            for s in r.get('sources', []):
                N = norm(text(s['url']) or '')
                if not N: bad.append((pid, s['id'], 'page not cached')); continue
                for e in s.get('excerpts', []):
                    n += 1
                    if norm(e) not in N: bad.append((pid, s['id'], 'excerpt not on page: ' + e[:70]))
                if s.get('facts') and s['scope'] == 'plant':
                    pf = parse_profile(s['url']); f = s['facts']
                    for k, pk in (('foliage', 'foliage'), ('hardiness', 'hardiness'), ('colourScentTable', 'table'), ('potentiallyHarmful', 'harmful')):
                        if k in f and f[k] != pf[pk]: bad.append((pid, s['id'], f'fact {k} differs from the page'))
            by = {s['id']: s for s in r.get('sources', [])}
            for x in (r.get('interest') or {}).get('items', []):
                for w in [x.get('sourceWording')] + (x.get('catalogueCheck') or {}).get('pageWording', '').split(' | '):
                    if w and not w.startswith('Colour & Scent table') and not any(norm(w) in norm(text(by[i]['url']) or '') for i in (x.get('sources') or []) + ((x.get('catalogueCheck') or {}).get('sources') or [])):
                        bad.append((pid, 'interest', 'wording not on cited page: ' + w[:70]))
        print(f'checked {n} excerpts; {len(bad)} problem(s)'); [print(' ', b) for b in bad[:40]]
        sys.exit(1 if bad else 0)
    elif cmd == 'profile': print(json.dumps(parse_profile(sys.argv[2]), indent=1, ensure_ascii=False))
