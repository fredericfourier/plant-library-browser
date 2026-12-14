# Plant care information and engine availability

Audience: maintainers and coding agents. The Plant Browser is a static page (GitHub Pages): it reads JSON files and cannot write to the repository.
Edits are made in the browser, downloaded as a file, applied with a small script and committed through Git like any other change.

Nothing here changes `data/plants.json` (generated from the private catalogue), plant ids, the engine, the PDFs or any approval of artwork.

## 1. Care data: `data/care.json` (schema `plant-care/2`)

```json
{ "schema": "plant-care/1", "updated": "2026-12-03",
  "general": [ ...care items that apply to the whole border... ],
  "plants": { "<permanent plant id>": [ ...care items... ] } }
```

| Field | Meaning |
|---|---|
| `id` | permanent item id, e.g. `acanthus-mollis-9dab8d`; never reused |
| `task` | `plant`, `water`, `soil_prep`, `stake`, `precaution` (planting and establishment) or `cut_back`, `deadhead`, `prune`, `divide`, `feed`, `mulch`, `winter_protection`, `spread_control`, `other` (care and maintenance) |
| `months` | list of months 1-12, or `[]` if the task is not season-specific |
| `season` | optional hint (`spring` `summer` `autumn` `winter`). Imported drafts carry the season stated in the proposal; the months are left empty until a reviewer sets them. Months are never derived from a season automatically |
| `text` | one or two sentences of practical guidance |
| `source` | `{label, url?, note?}`: where it comes from; `note` locates the supporting statement |
| `status` | `draft` or `approved` |
| `approvedHash`, `approvedOn` | only on approved items (see below) |
| `flags` | optional list of review flags carried from the proposal, shown to the reviewer; they are not part of the approval |

There are no scores, confidence values or evidence structures.

### Approval and the content hash
An item is approved by one explicit action on that item. `approvedHash` is the SHA-256 of `task`, `months` (sorted), `season`, `text`, `source.label` and
`source.url` joined by newlines (text NFC-normalised and trimmed). Change any of those and the hash no longer matches: the browser returns the item to draft
when you save an edit, treats a mismatching approval as void ("Approval void: edited"), and `care_tool.py check` fails on it. Flags and `source.note` are not hashed.
The same function exists in `tools/care_tool.py` (`content_hash`) and `care/care.js` (`contentHash`); the browser test checks that they agree.
There is no bulk approval anywhere.

### Starting content
`data/care.json` started as the 216 items proposed in Border Designer (81 plants, the engine's beta pool), imported from `data/care-source/care_items_triage_2026-12-03.csv`
by `python3 tools/care_tool.py import-proposals <csv>`. All are drafts. Every flagged item was kept (77 carry flags; for example a season missing from the source quote,
a secondary source, a staking value that conflicts with the catalogue, an exact repeat). `task` was taken from the proposal's category; for pruning and seasonal items it was
guessed from the wording and marked `TASK_CHECK` when ambiguous. Plants outside the 81 have no items; nothing was researched or generated for them.

## 2. Editing and approving
0. **Public view (default address).** Shows approved, valid care items only: task, timing, guidance and source link. No drafts, draft sources, flags, status badges, counts, care filter, edit controls or Care review. A plant with no approved care says "Care guidance is being reviewed." (not "no maintenance needed").
   **Editorial view** is the same page with `?editorial=1` appended to the URL: everything below is only available there.
1. Open a plant in the editorial view (detail view). **Planting and care** lists its items with task, months or season, guidance, source link and Draft/Approved status.
2. Tick **Edit mode** (in the detail view or in **Care review**). Then you can Edit (task, months, text, source), Approve, Return to draft, Delete (drafts only; click twice) and **+ Add care item**.
3. **Care review** (button under *Care & engine*) lists records needing attention (flagged drafts and void approvals), all drafts, or approved items, grouped by plant, with the same per-item actions, and the general (border-wide) list.
4. Filters: *No care information*, *Has draft care*, *Has approved care*, *Records needing attention*. Cards show `Care n · m draft`.
5. Edits are kept in this browser (localStorage) until you download or discard them; the stats line says "unsaved care edits".

## 3. Download and apply
```
# in the browser: Download care.json   (saved as care.json in your downloads)
git checkout -b care/<topic>
python3 tools/care_tool.py apply ~/Downloads/care.json     # validates, refuses stale or invalid files, writes data/care.json
python3 tools/care_tool.py check
git diff data/care.json && git commit
```
`apply` refuses a file edited from a different version of `data/care.json` (stale), any invalid file (nothing is written), and removal of an approved item (return it to draft first).
`--allow-stale` exists for a hand-merged file. A void approval in the browser is saved as a draft on download. Other commands: `care_tool.py status`, `care_tool.py check`.
The public/editorial split is a display rule, not access control: `data/care.json` is a file in the repository and stays fetchable at its URL, and `?editorial=1` is just a URL parameter. To keep drafts truly unpublished the Pages build would have to publish only approved items (needs a decision). Only approved items are meant for export; no export to Border Designer exists yet and nothing here reaches customer PDFs.

## 4. Engine availability
The browser shows, per plant, whether it is **eligible for the Preview engine** and for the **Live engine**: Eligible, Eligible in some conditions, Not eligible or Unknown.
*Eligible plants may be considered by the engine; they are not guaranteed to appear in a design.* The indicator is informational only.

Availability is never derived in the browser from the catalogue, the beta pool or source code. It is read from two snapshot files produced from the running services:
`data/engine/preview.json` and `data/engine/live.json` (schema `engine-eligibility/1`, documented in `tools/engine_snapshot.py` and `data/engine/README.md`). Each records the environment,
retrieval time, build commit, engine line, plant gate and pool hash, suitability policy version and hash (null if none), the catalogue hash it was taken against, and per-plant eligibility
(for conditional plants: eligible conditions out of total, and the light + moisture exclusions).

**Unknown is shown when** the snapshot file is missing, is not valid, is for another environment, was taken against a different catalogue than `data/plants.json`
(`catalogue.sharedDataSha256`), is more than 30 days old, or does not list that plant. A plant is "Not available in either" only when both snapshots are valid and say not eligible.
**No snapshot is committed yet**, so today every plant shows Unknown. The three eligibility layers (plant gate, Preview suitability policy, design-time site and palette rules) are the
service's to report; the snapshot carries layers 1 and 2. Layer 3 is not an eligibility list.

### Installing a snapshot
```
python3 tools/engine_snapshot.py import <snapshot.json> --environment preview   # or live; validates, then writes data/engine/<env>.json
python3 tools/engine_snapshot.py check [--strict]                               # missing: fine; stale/mismatch: warning (failure with --strict); invalid: failure
```
Retrieving a snapshot from the running Preview or Live service needs an endpoint in Border Designer that does not exist yet (a later phase). Re-import after each engine deploy and after each catalogue change.

## 5. Checks
`python3 tools/care_tool.py check`, `python3 tools/engine_snapshot.py check`, and the tests `tools/test_care_tool.py`, `tools/test_engine_snapshot.py` (stdlib, run in CI) and
`tools/test_care_ui.py` (Playwright + Chromium; skipped when unavailable; set `CHROMIUM_EXE` to point at a Chromium binary).

## 6. Timing classification and weather sensitivity (schema `plant-care/2`)

Every approved care item carries an owner-approved **timing category** and a separate **weather sensitivity**. Both are stored per item. Nothing infers them from the task name or from keywords at run time.

### The four timing categories (`timing`)

| Value | Meaning | Publishing window |
|---|---|---|
| `seasonal` | The advice belongs to a named season or calendar period. | Needs the item's own approved `months`. No months means HOLD. The `season` hint is never a window. |
| `condition` | The advice is triggered by something observed (mildew, damage, unwanted runners). | None needed. The trigger stays in the wording. |
| `ongoing` | Recurring maintenance (deadheading, tidying after a flush). | The plant's approved **interest** (flowering) months from `data/timing-approved.json`. Never planting months. No approved interest months means HOLD. |
| `general` | Soil, exposure, habit, establishment, long-term advice. | None needed. |

What the categories do not mean:

- `general` does not mean unsupported or unconditional. Source, safety and content checks still apply, and qualifiers ("in dry spells", "on well-drained soil", "if necessary") stay in the published meaning.
- `condition` does not mean safe in every circumstance. The caption must keep the trigger.
- `ongoing` months decide when a post may be published. They do not change the advice: deadheading is not only possible in those months.
- `seasonal` needs its own approved window. It is never borrowed from flowering or planting months, and flowering months are never used as planting months or the reverse.

A care item with no valid classification is **unclassified**. Consumers treat it as held.

### Weather sensitivity (`weather`)

`none`, `wording_conditional` (the wording already states the condition), `check_suggested` (local weather could matter; never an automatic block) and `check_required` (supported by the schema; no record uses it). Weather is decided separately from timing and never replaces approved horticultural timing. A national forecast is not a reliable guide to a particular garden.

### Establishment wording (`keep`)

An item may list `keep` phrases that must stay in any caption built from it (for example "first summer", "until established", "in dry spells"). They are 26 of the 275 notes today, mostly establishment watering. A caption that loses one of them must be held for editorial review.

### Approval, hashes and versioning

- `approvedHash` still covers the wording only (task, months, season hint, text, source). The timing field does not change it, so the 275 wording approvals and their provenance stay valid.
- The classification has its own approval: `timingApproval {hash, on, authorisation}`, where `hash` binds the category, weather and `keep` list to the item's `approvedHash`. Editing the wording, or the classification, voids it, and the browser drops it when an approved item is edited.
- `python3 tools/care_tool.py classify --file <list.json> --authorisation "<sentence>"` previews; add `--apply` to write. The browser editor cannot set a classification.
- The 2026-12-14 owner decisions are in `data/care-source/care_timing_classification_2026-12-14.json` (275 records, owner decision groups D-G1 to D9B, including the D3 Geranium override to `ongoing`).
- `python3 tools/care_tool.py check` fails when an approved item has no valid classification.

### Snapshot for the Control Centre

`python3 tools/export_care.py` writes `data/care-approved.json` and `data/care-approved.manifest.json`: only approved, hash-valid and classified items, byte-stable. The export fails closed if `care.json` is invalid. `--check` (run in CI) fails when the committed snapshot is out of date. The Control Centre pins a snapshot by PLB commit and SHA-256, like the timing and price snapshots.

### Adding or changing a classification

1. Edit or add the entry in a classification list file, with the reason.
2. `classify --file ... --authorisation "..."` to preview, then `--apply`.
3. `export_care.py`, then run the tests and commit the changed files together.
4. The Control Centre picks the change up only through a reviewed PR that re-pins the snapshot.

Plant now (planting suitability and timing) is a different mechanism and is not affected by any of this.
