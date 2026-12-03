# Engine eligibility snapshots

Place `preview.json` and `live.json` here (installed with `python3 tools/engine_snapshot.py import`). **None is committed yet.** Until a valid, current snapshot exists for an environment the
Plant Browser shows Unknown for that environment. Do not create these files by hand or from assumptions. See `docs/PLANT_CARE.md` section 4 and the format in `tools/engine_snapshot.py`.

Minimal example of the format (illustrative values, not a real snapshot):

```json
{ "schema": "engine-eligibility/1", "environment": "preview", "retrievedAt": "2026-12-03T14:00:00Z",
  "build": { "commit": "c4253022" },
  "engine": { "line": "e3-cottage-beta", "plantGate": "beta-pool", "poolSha16": "c70c81d43e7068e6" },
  "policy": { "version": "1.1.0-staging", "sha256": "<64 hex>" },
  "catalogue": { "sharedDataSha256": "<catalogue.sharedDataSha256 from data/plants.json>" },
  "plants": {
    "salvia-caradonna": { "eligible": "yes" },
    "acanthus-mollis": { "eligible": "conditional", "conditions": { "eligible": 7, "total": 9 }, "exclusions": [ { "light": "full_shade", "moisture": "dry" } ] },
    "persicaria-firetail": { "eligible": "no" } } }
```
