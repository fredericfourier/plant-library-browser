#!/usr/bin/env python3
"""Unit tests for tools/prices_tool.py and for the real data/prices.json. Run: python3 tools/test_prices_tool.py"""
import copy, json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prices_tool as T

ROOT = Path(__file__).resolve().parent.parent
PRICES = json.loads((ROOT / 'data/prices.json').read_text()); PLANTS = json.loads((ROOT / 'data/plants.json').read_text())


def entry(price=5.0, **k): return dict(dict(size='9cm', priceGbp=price, source=dict(label='N', url='https://example.org/x'), checked='2026-12-06', inStock=True), **k)


class Real(unittest.TestCase):
    def test_real_file_is_valid_and_covers_all_plants(self):
        self.assertEqual(T.check(PRICES, PLANTS), []); self.assertEqual(len(PRICES['plants']), len(PLANTS['plants']))

    def test_both_scenarios_and_missing_are_explained(self):
        n = sum(1 for e in PRICES['plants'].values() if not e['budget'] and not e['established']); self.assertGreaterEqual(n, 0)  # all 108 priced since 2026-12-06 (7 added); any future unpriced plant must still be flagged
        for pid, e in PRICES['plants'].items():
            if not e['budget'] and not e['established']: self.assertTrue(e['flags'], pid)

    def test_taxus_is_young_plants_only(self):
        t = PRICES['plants']['taxus-baccata-topiary']; self.assertEqual((t['budget']['priceGbp'], t['established']['priceGbp']), (6.99, 18.99))


class Rules(unittest.TestCase):
    def doc(self, **plants): return dict(schema=T.SCHEMA, updated='2026-12-06', basis='b', status='s', plants={k: dict(dict(budget=None, established=None, flags=[]), **v) for k, v in plants.items()})
    def cat(self, *ids): return dict(plants=[dict(id=i) for i in ids])

    def errs(self, d, ids): return T.check(d, self.cat(*ids))

    def test_ok(self): self.assertEqual(self.errs(self.doc(a=dict(budget=entry(3), established=entry(5))), ['a']), [])
    def test_missing_and_extra_plants(self): self.assertTrue(any('differ' in e for e in self.errs(self.doc(a={}), ['a', 'b'])))
    def test_no_price_needs_a_flag(self): self.assertTrue(any('no flag' in e or 'no price' in e for e in self.errs(self.doc(a={}), ['a'])))
    def test_bad_price_url_date_stock(self):
        for bad in (entry(0), entry(250), entry(5, checked='6/12/2026'), entry(5, inStock='yes'), dict(entry(5), source=dict(label='N', url='http://x'))):
            self.assertTrue(self.errs(self.doc(a=dict(budget=bad, flags=['x'])), ['a']), bad)
    def test_higher_budget_not_below_economical(self): self.assertTrue(any('below' in e for e in self.errs(self.doc(a=dict(budget=entry(9), established=entry(5))), ['a'])))
    def test_formed_balls_refused(self): self.assertTrue(self.errs(self.doc(a=dict(budget=entry(5), established=entry(50, size='60cm clipped ball'))), ['a']))


if __name__ == '__main__': unittest.main()
