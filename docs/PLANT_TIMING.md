# Plant timing data for Marketing Studio (`data/timing.json`, schema `plant-timing/2`)

Audience: maintainers and coding agents. Purpose: individually researched, sourced facts about **when each plant can be planted** and **when it offers seasonal interest**, so Marketing Studio can later
produce honest "Plant now", "Plan ahead" and "Enjoy this month" content. Nothing here is read by the engine, the planting package, the PDFs or the result page. `plants.json` and `care.json` are not changed.

## Principles
- **One researched record per plant. No inheritance.** There are no group rules, defaults or fallbacks, and the validator rejects any field that would imply one. A fact that is not recorded is *unknown*.
- **Every known value says how it is known.** Level `V` = a cited source states it (source ids point at records holding the URL, the relevant wording and the date checked). Level `E` = editorial interpretation of source wording, with a note saying what was interpreted. Unknown carries no basis.
- **Group or genus sources are evidence, not rules.** A source with scope `genus` or `group` must carry a `scopeNote` explaining why it applies to this particular plant.
- **Conflicts are kept, never silently resolved.** A conflict lists each position with its source; until the owner records a decision it blocks approval of the sections it affects and the record's status is `conflict`.
- **Draft until approved, per section, per plant.** Nothing is approved by tools; approval is a deliberate click in the browser (editorial view), one section of one plant at a time.

## File shape
```
{ schema, updated,
  registries: { forms, conditions, interest },      # vocabularies: a new plant form, condition or interest type is added here (and in tools/timing_tool.py REGISTRIES) with no structural change
  plants: { <plant id>: {
      research: { status: not_researched|researched|partial|unknown|conflict, checkedOn, summary, missing:[...], conflicts:[{id,topic,positions:[{source,says}],affects:[sections],decision}] },
      sources:  [ {id:S1, label, url, checked, quote, scope: plant|genus|group|catalogue, scopeNote} ],
      planting: { status, forms: { <form>: { months:{"1".."12": best|possible|unsuitable|unknown}, summary, basis:{<state>:{level,sources,note}} } },
                  conditions:[{key,text,level,sources,note}], approvedHash, approvedOn },
      interest: { status, items:[{type, months:[..], level, sources, note, fromCatalogue}], approvedHash, approvedOn },
      marketing:{ status, opportunities:[{intent: plan_ahead|plant_now|enjoy, months:[..], note}], approvedHash, approvedOn } } } }
```
- `months` of a planting form classifies **all 12 months exactly once**. `best` = the source gives these as the recommended time; `possible` = can be planted but better at another time; `unsuitable` = the source says not to; `unknown` = not stated. A month is `best` only if the source's wording covers at least half of it; otherwise it is `possible` and the basis says so.
- `basis` must have one entry for each known state used, and none for `unknown`. A form with no known month is left out.
- Flowering months are not copied: an interest item with `fromCatalogue: true` must equal `floweringStart/End` in `plants.json` (the validator checks it), so the two cannot drift.
- Marketing opportunities are editorial and must agree with the data: `plant_now` months are all `best` months of some form; `plan_ahead` months each fall 1 to 4 months before a `best` month; `enjoy` months lie inside recorded interest months.
- Seasons stated by a source (RHS "Summer", "Winter") are mapped to months editorially (spring Mar–May, summer Jun–Aug, autumn Sep–Nov, winter Dec–Feb) and marked level `E` with a note.

## Approval and the content hash
`approvedHash = sha256(section + "\n" + canonical JSON)` of the section content plus the cited source records (id, label, url, quote, scope, scopeNote). Canonical JSON = NFC-normalised strings, sorted keys, no whitespace. The marketing hash also covers the planting and interest content it is derived from, so changing a window voids the marketing approval too. Dates checked, research notes, summary and status are not hashed. `tools/timing_tool.py` (`section_hash`) and `timing/timing.js` build the identical string; `tools/test_timing_ui.py` proves it in a browser, including a non-ASCII quote.
The browser returns a section to draft when it is edited and treats a mismatching approval as void; `check` fails on an approved section whose hash does not match, on approval while a blocking conflict is unresolved, on nothing-known sections, and on approvals of un-researched plants. There is no bulk approval anywhere.

## Reading the data: `eligibility(record, month)`
The only supported way to use timing for content. It returns `plant_now`, `plan_ahead`, `enjoy`, plus the `conditions` the caller must check (frozen ground, waterlogging, drought…). It uses **approved, hash-valid sections only**; a draft, a void approval, an unresolved conflict, a month that is `possible` or `unknown`, or a plant not researched yields no recommendation. Marketing Studio integration (Slice 2) must use this and nothing else.

## Working on records (one plant at a time)
```
python3 tools/timing_tool.py init                       # one empty not_researched record per catalogue plant (already done)
python3 tools/timing_tool.py put <plant-id> record.json  # validates ONE plant's record and merges it as DRAFT; refuses approvals and approved-content changes
python3 tools/timing_tool.py check                       # whole file; CI runs it
python3 tools/timing_tool.py status                      # progress: researched / useful draft / partial / unknown / conflicts / approved
# in the browser (?editorial=1): inspect, record a conflict decision, approve or return to draft per section, Download timing.json, then
python3 tools/timing_tool.py apply ~/Downloads/timing.json
```
Public visibility: `data/timing.json` is a public file like `data/care.json`; the browser shows timing only in the editorial view. This is not access control: the repository is public, so every field in the file (drafts, research notes, source excerpts, draft safety classifications) is readable by anyone. See "What is public" below.

## How Marketing Studio receives it (automatic, no file transfer)
`data/timing.manifest.json` is written by `put`, `apply` and `python3 tools/timing_tool.py manifest`, and `check` (so CI) fails if it is missing or stale. It holds the file's SHA-256 and size, the plant count and how many sections are approved *and still valid*. The Control Centre pulls `data/timing.manifest.json` and `data/timing.json` from `main` about every 15 minutes, installs the data only if size, SHA-256, schema and approval counts all agree, and otherwise keeps the last good snapshot and shows the error under Settings > Plant timing. Only merged `main` is read. Approval remains a deliberate click per section per plant in this browser; nothing is approved by the sync.

## What is public
Everything in `data/timing.json` is public while the repository is public: 252 source records with 1,240 verbatim third-party excerpts, research summaries and QA notes, 5 open source conflicts, 122 draft safety classifications for 107 plants, and all draft planting and interest content. The page only shows it with `?editorial=1`. Only approved sections are ever used by Marketing Studio.

## Schema v2 (evidence and quality pass, 2026-12-13)
- **Sources** now have `evidence`: `verified` (the page was fetched and every `excerpts[]` line is verbatim in it; `python3 tools/timing_sources.py verify` re-checks all of them against the cached pages) or `summary` (not opened; blocks approval). `note` is a condensed paraphrase and is never a quotation; the old `quote` field is gone. `facts` hold values extracted by the tool (foliage, hardiness, flowering wording).
- **Claim levels:** `V` stated by a verified source; `S` rests on a source summary (cannot be approved); `E` editorial interpretation with a note (for example seasons to months, the half-month rule, combining a genus guide with the perennials guide).
- **Interest precision** per item: `catalogue_months`, `source_months`, `season_mapped` (level E, keeps `sourceWording`), `year_round` (all 12 months) or `unspecified` (no months). Only the first three can feed an Enjoy-this-month claim. Scent and "known but no months" never do.
- **`catalogueCheck`** on a flowering item compares the catalogue months with the RHS wording (`agrees|narrower|wider|differs|not_comparable`) and records a `proposedMonths` for review. The catalogue is never overwritten, and enjoy months are limited to months both agree on.
- **`safety` section** (fourth, independently approved): `toxic_if_eaten`, `toxic_to_pets`, `skin_eye_irritant`, `skin_allergen`, `other_warning`, or `none_found` (must be the only item, needs a verified source and the words "not evidence of safety"). A missing section means not assessed. `safety_flags()` returns approved kinds only. Nothing here generates copy.
- **Weak data cannot be approved or used:** a section with an `S` claim or a non-verified source cannot be approved, and `eligibility()` ignores an approval that is weak. Unresolved conflicts, drafts, unknown and `possible` months yield no recommendation.
- **`research.qa`** lists what the 2026-12-13 pass changed for that plant. The editorial view shows a "needs your attention" list (conflicts, summaries, catalogue differences, unknown planting) and has filters for each.
- `python3 tools/timing_sources.py fetch|verify` fetches and checks the pages; `tools/timing_review.py` prints discrepancies and changes nothing.

## Provenance and monthly Enjoy eligibility (final clarification, 2026-12-13)
Three kinds of month, never mixed:
| Provenance | Field values | What it is | Monthly Enjoy? |
|---|---|---|---|
| Original catalogue months | `fromCatalogue`, level `C`, precision `catalogue_months`, no sources | the catalogue's own flowering months (`plants.json`), kept unchanged and **not externally verified**; the RHS comparison sits beside them in `catalogueCheck` | only the months the owner accepted in `monthlyAcceptance` |
| Months stated by an external source | level `V`, precision `source_months`, `sourceWording` | a verified source page names the months | yes |
| Months inferred from a broad season | level `E`, precision `season_mapped`, `sourceWording` | our season-to-month convention | never monthly; `enjoy_broad` only |
Year-round characteristics (`year_round`) are listed separately and are never a flowering period; `unspecified` interest has no months and gives nothing.

**Exact rule for a monthly Enjoy** (`eligibility(rec, month)['enjoy']`): the interest section is approved with a valid hash and not blocked by a conflict, AND the month is in `enjoy_months(items)`: the months of `source_months` items, plus the `monthlyAcceptance.months` of catalogue items the owner accepted. Everything else is false. `enjoy_catalogue_pending` marks a catalogue month that is not yet accepted: information only, never an opportunity. Marketing `enjoy` entries are no longer stored (they would be derived); if one is present the validator requires its months to be in `enjoy_months`.

**Owner acceptance:** in the editorial view, edit mode, the catalogue flowering item has "Accept these months for monthly marketing" (months proposed = the catalogue months, narrowed to the RHS-supported months where the RHS wording is narrower). It writes `monthlyAcceptance {accepted, on, months}` into the interest section (a content change: it voids an approved interest section, so it needs the section in draft first, and it enters the hash). It is per plant; there is no bulk acceptance. `timing_tool.py put` refuses to write it; it travels through the browser download and `apply` only. Accepting does not edit the catalogue.

**Planting provenance:** `planting.forms.*.basis.best.level` says whether the best months are stated by RHS for this plant (`V`) or are our editorial recommendation from general guidance (`E`, with the reasoning in `note`). `eligibility()` returns `planting_basis {level, editorial}` with every plant_now or plan_ahead. The editorial view says, under the planting and marketing sections, that approving accepts the recommendation and its conditions and does not mean RHS stated these exact months. Editorial months are kept, not downgraded.

**Plant now / Plan ahead:** planting AND marketing approved and valid; only `best` months; `possible` or unknown never. **Safety:** `eligibility()` returns `safety_status` (`warnings`, `none_found`, `not_assessed`) and `safety_assurance`, always `False`.
`python3 tools/timing_triage.py [out.csv]` sorts every attention flag into correction_required / owner_decision / insufficient_evidence / minor_editorial / ready. It changes nothing.

## Research conventions used for the first 108 draft records (editorial, for owner review)
These were applied while researching each plant individually. They are listed so the owner can accept or change them; none is a horticultural fact.
1. **No generic inheritance.** A group source (for example the RHS perennials planting guide) is cited as `scope: group` with a `scopeNote`, and was only used after checking the individual plant's own RHS profile for a restriction. Where the plant is an evergreen groundcover or evergreen sub-shrub (heuchera, epimedium, bergenia, dianthus, iberis, phlox subulata, stachys, euphorbia wulfenii, campanula persicifolia alba), a biennial or short-lived plant (foxgloves, hollyhock, rose campion, mallow), a plant with no cultivation text, or a plant a source does not cover, **planting is left unknown** and the record is `partial`.
2. **Seasons to months:** spring Mar–May, summer Jun–Aug, autumn Sep–Nov, winter Dec–Feb (level `E`). A month is `best` only if the source covers at least half of it.
3. **Winter-wet rule:** where a plant's own RHS page warns about winter wet (agastache, anemones, betonica, kniphofia, scabiosa, penstemon...), October is recorded `possible`, not `best`, even though the perennials guide names late September to October. Spring (March, April) is then the only `best` period.
4. **Possible months for container plants:** the perennials guide says container-grown perennials can go in at any time if the ground is not frozen or waterlogged, so other months are `possible`, never `best`. December to February are left unknown where the source does not address them (grasses, ferns, yew).
5. **Grasses:** the RHS grass guide names stipa, deschampsia, festuca and helictotrichon (autumn best) and miscanthus, panicum and pennisetum (late spring best). Genera it does not name (molinia, sesleria, hakonechloa, carex, briza) get no `best` month. Calamagrostis uses its own genus guide (autumn, while the ground is warm).
6. **Roses** use the RHS rose planting page (bare-root: late autumn at leaf fall and late winter to early spring; container: all year if neither frozen nor very dry). No month is `best` for containers.
7. **Evidence limits (superseded by schema v2):** in the first pass the page reader used for research returns summaries, not verbatim pages. `quote` fields are therefore condensed wording noted from the page; entries whose reader output was explicitly a paraphrase say so inside the quote. The owner should open the source URL before approving any section.
8. **Catalogue flowering months are kept** where they differ from RHS wording (RHS gives seasons, not months) and the difference is listed in the plant's `missing` notes; they are not a source conflict.
9. **Safety (superseded by the v2 `safety` section):** toxicity and irritant warnings (yew, foxgloves, delphinium, lupins, hellebores, euphorbias) are recorded in `missing` as notes for copywriters. The data model has no safety section yet; this is a candidate for Slice 2.
