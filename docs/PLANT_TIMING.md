# Plant timing data for Marketing Studio (`data/timing.json`, schema `plant-timing/2`)

Audience: maintainers and coding agents. Purpose: individually researched, sourced facts about **when each plant can be planted** and **when it offers seasonal interest**, so Marketing Studio can later
produce honest "Plant now", "Plan ahead" and "Enjoy this month" content. Nothing here is read by the engine, the planting package, the PDFs or the result page. `plants.json` and `care.json` are not changed.

## Principles
- **One researched record per plant. No inheritance.** There are no group rules, defaults or fallbacks, and the validator rejects any field that would imply one. A fact that is not recorded is *unknown*.
- **Every known value says how it is known.** Level `V` = a cited source states it (source ids point at records holding the URL, the relevant wording and the date checked). Level `E` = editorial interpretation of source wording, with a note saying what was interpreted. Unknown carries no basis.
- **Group or genus sources are evidence, not rules.** A source with scope `genus` or `group` must carry a `scopeNote` explaining why it applies to this particular plant.
- **Conflicts are kept, never silently resolved.** A conflict lists each position with its source; until the owner records a decision it blocks approval of the sections it affects and the record's status is `conflict`.
- **Draft until approved, per section, per plant.** Nothing is approved by any tool on its own, and there is no approval screen. After the owner has reviewed the research report and instructed Claude in words, `tools/timing_tool.py approve` approves exactly the plant sections listed (one record each, with its own hash, date and authorisation reference), the same way prices and care are managed. Never in bulk by default: the list must name every plant and section.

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
`approvedHash = sha256(section + "\n" + canonical JSON)` of the section content plus the cited source records (id, label, url, evidence, note, scope, scopeNote and the SHA-256 of the verbatim excerpts and facts). Canonical JSON = NFC-normalised strings, sorted keys, no whitespace. Dates checked, research notes, flags, status and the approval record (`approval`: by, authorisation, action, run) are not hashed. **The marketing hash covers `approvedDeps`: the content digests of ONLY the sections its opportunities rely on** (`plant_now` / `plan_ahead` rely on planting; `enjoy` on interest; see `needs()`), taken when it was approved. It does not contain those sections themselves. So editing or omitting a section the marketing opportunities do not rely on never voids the marketing approval, and a snapshot can leave an unapproved section out. Each intent is checked against the dependency it needs: if the section it relies on is edited (and so loses its approval) or no longer matches the digest, that intent switches off and the others stay.
A mismatching approval is void; `check` fails on an approved section whose hash does not match, on approval while a blocking conflict is unresolved, on nothing-known sections, and on approvals of un-researched plants. `put` refuses to change an approved section without `--force`, which returns it to draft and logs it. There is no bulk approval anywhere: `approve` needs an explicit list of {plant, section} pairs and a written authorisation reference, refuses wildcards and "all", and refuses the whole run (writes nothing) if any listed section fails the gates, unless `--skip-refused`.

## Reading the data: `eligibility(record, month)`
The only supported way to use timing for content. It returns `plant_now`, `plan_ahead`, `enjoy`, plus the `conditions` the caller must check (frozen ground, waterlogging, drought…). It uses **approved, hash-valid sections only**; a draft, a void approval, an unresolved conflict, a month that is `possible` or `unknown`, or a plant not researched yields no recommendation. Marketing Studio integration (Slice 2) must use this and nothing else.

## Working on records (one plant at a time)
```
python3 tools/timing_tool.py init                       # one empty not_researched record per catalogue plant (already done)
python3 tools/timing_tool.py put <plant-id> record.json  # validates ONE plant's record and merges it as DRAFT; refuses approvals and approved-content changes
python3 tools/timing_tool.py check                       # whole file; CI runs it
python3 tools/timing_tool.py approve --list approvals.json --authorisation "owner message <date/id>"   # only after the owner has reviewed the report and said so; [{"plant": id, "section": name}, ...]
python3 tools/timing_tool.py accept <plant-id> --authorisation "..."   # the owner's acceptance of catalogue flowering months for monthly Enjoy (interest returns to draft)
python3 tools/export_timing.py                         # regenerate the approved snapshot data/timing-approved.json (+ manifest); CI fails if it is stale
```
Public visibility: the repository is public, so `data/timing.json` (drafts, research notes, source wording) and the audit log are readable in the repository and in Git history, but they are NOT served on GitHub Pages and the Plant Browser has no timing screen. Only the approved snapshot `data/timing-approved.json` is published.

## Schema v2 (evidence and quality pass, 2026-12-13)
- **Sources** now have `evidence`: `verified` (the page was fetched and every `excerpts[]` line is verbatim in it; `python3 tools/timing_sources.py verify` re-checks all of them against the cached pages) or `summary` (not opened; blocks approval). `note` is a condensed paraphrase and is never a quotation; the old `quote` field is gone. `facts` hold values extracted by the tool (foliage, hardiness, flowering wording).
- **Claim levels:** `V` stated by a verified source; `S` rests on a source summary (cannot be approved); `E` editorial interpretation with a note (for example seasons to months, the half-month rule, combining a genus guide with the perennials guide).
- **Interest precision** per item: `catalogue_months`, `source_months`, `season_mapped` (level E, keeps `sourceWording`), `year_round` (all 12 months) or `unspecified` (no months). Only the first three can feed an Enjoy-this-month claim. Scent and "known but no months" never do.
- **`catalogueCheck`** on a flowering item compares the catalogue months with the RHS wording (`agrees|narrower|wider|differs|not_comparable`) and records a `proposedMonths` for review. The catalogue is never overwritten, and enjoy months are limited to months both agree on.
- **`safety` section** (fourth, independently approved): `toxic_if_eaten`, `toxic_to_pets`, `skin_eye_irritant`, `skin_allergen`, `other_warning`, or `none_found` (must be the only item, needs a verified source and the words "not evidence of safety"). A missing section means not assessed. `safety_flags()` returns approved kinds only. Nothing here generates copy.
- **Weak data cannot be approved or used:** a section with an `S` claim or a non-verified source cannot be approved, and `eligibility()` ignores an approval that is weak. Unresolved conflicts, drafts, unknown and `possible` months yield no recommendation.
- **`research.qa`** lists what the 2026-12-13 pass changed for that plant. `python3 tools/timing_triage.py` and `tools/timing_review.py` print the attention flags for the report the owner reviews.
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

**Owner acceptance:** `timing_tool.py accept <plant>` records "Accept these months for monthly marketing" for the catalogue flowering item (months proposed = the catalogue months, narrowed to the RHS-supported months where the RHS wording is narrower). It writes `monthlyAcceptance {accepted, on, months}` into the interest section (a content change: it voids an approved interest section, so it needs the section in draft first, and it enters the hash). It is per plant; there is no bulk acceptance. `timing_tool.py put` refuses to write it; it travels through the browser download and `apply` only. Accepting does not edit the catalogue.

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


## Approved snapshot and the Control Centre (Stage B, Option C)
Same pattern as care (`export_care.py`) and prices: `data/timing.json` is the source; `tools/export_timing.py` writes `data/timing-approved.json` + `data/timing-approved.manifest.json` containing only approved, valid sections, the sources they cite (without excerpts or facts, whose digests remain) and one word (`research.safetyStatus`) when an unapproved safety record exists. It refuses to write unless `eligibility()` gives identical answers on the snapshot and the full file for every plant and month. CI runs `export_timing.py --check` so the snapshot cannot go stale. The Control Centre does not poll: like prices and care it PINS one exact commit of this snapshot (border-designer `control-centre/tools/export_timing.py`, byte-for-byte copy plus `PIN.json` with commit, SHA-256, size, plant count and approved-valid counts, verified on every read). To adopt newer timing, merge it here, then re-pin in a reviewed pull request there.
Rules by marketing intent: **Plant now** and **Plan ahead** need valid planting and valid marketing (bound to the current planting content); **Enjoy this month** needs valid interest and valid marketing (when an `enjoy` opportunity is recorded it narrows the months and binds the interest content). The audit trail is `data/timing-audit.jsonl` (drafts saved, approvals voided, approvals, accepted months) plus Git history.


## Approval states and the audit log

Each section is in one of three states (`timing_tool.approval_state`): **never_approved** (no approval ever recorded), **approved** (status approved and still valid) or **invalidated** (approved once, now a draft or no longer matching its hash). The audit log (`data/timing-audit.jsonl`) records every draft save, approval and void; a `voided` entry carries the previous approval date, authorisation reference and hash. The exported snapshot only ever contains approved sections.

A section an intent relies on needs its **own** valid approval *and* must still match the digest the marketing approval was bound to: Plant now / Plan ahead need approved planting + approved marketing; Enjoy this month needs approved interest + approved marketing.


## Correction pass (2026-12-13): Enjoy without a planting window, closed conflicts, narrowed flowering proposals

- **An `enjoy` marketing opportunity needs no planting window.** `validate_record` lets its months lie inside the source-stated months or the catalogue flowering months (`proposable_enjoy_months`), so a plant with unknown planting can have a marketing section that holds only an `enjoy` opportunity (it then relies on the interest section only). `eligibility()` is unchanged: a month still fires only if it is in `enjoy_months()` (source-stated or owner-accepted) and interest and marketing are each approved and valid. Plant now and Plan ahead still need a `best` planting month, valid planting and valid marketing. Unknown planting never makes a planting recommendation, and no artificial window was created.
- **Flowering months.** Where the RHS wording is explicit or part-season (for example 'late spring and early summer', 'mid to late summer', 'June and July') and clearly excludes catalogue months, `catalogueCheck.proposedMonths` holds the narrower period and `accept` defaults to it. Where the RHS gives only a bare season ('summer', or a Colour & Scent table row), the catalogue months are kept and the verdict is `not_comparable` (not confirmed at month level). The catalogue is never overwritten.
- **Closed conflicts.** The evergreen/deciduous conflicts are closed by not claiming winter foliage; flowering interest is unaffected. Crocosmia: the RHS Crocosmia guide (dormant corms in spring; container plants any time except hot or dry weather) takes precedence over the generic bulbs page.
- **Taxus** keeps no monthly flowering item (inconspicuous flowers); evergreen structure is year-round and never a monthly Enjoy.
- **Owner decisions of 2026-12-13 applied:** season mapping kept (spring Mar-May, summer Jun-Aug, autumn Sep-Nov, winter Dec-Feb; early/mid/late only where the wording says so); October is possible, not best, for winter-wet plants and now also for Gaura, Leucanthemum and Hollyhock; container plants are possible all year where the ground is workable but a possible month never makes a Plant now post; catalogue flowering months the RHS cannot confirm at month level are kept and labelled `EDITORIAL ESTIMATE`; Sarcococca Enjoy stays January-February (the December-March reading is a recorded catalogue discrepancy for the normal catalogue workflow); Hakonechloa has no Enjoy opportunity; Luzula has one; cool-season grasses, Campanula persicifolia and Salvia 'Amistad' carry editorial planting windows labelled as such. Every section stays `draft`.

### Consistency check (2026-12-13)

- D4: Gaura and Leucanthemum 'Becky' have October `possible` (not `best`) in the stored records; the report flag that said otherwise was stale and is now derived from the data.
- D10: Hakonechloa's flowering item is now month-less (`unspecified`, like Taxus), so no Enjoy can be created even if every catalogue month is accepted. Luzula keeps Enjoy June-July.
- The regenerated snapshot is expected to differ from the pre-correction one; validation checks it is current (`export_timing.py --check`) with zero approvals.

## Seasonality section in the Plant Browser (read-only)
`seasonality/seasonality.js` (+ `.css`) adds an expandable **Seasonality** section to each plant's detail view (beside Pricing and Planting and care) and a one-line summary on each card. It reads only
`data/timing-approved.json`, the approved snapshot, so draft research is never shown: a section that is not in the snapshot is labelled "Not approved (draft or not recorded)" and never as unsuitable.
It shows planting windows (Best / Possible / Not known; Unsuitable only where a source says so), forms and conditions, seasonal interest, Marketing Studio opportunities (Plant now, Plan ahead, Enjoy),
safety, approval status per section and the cited sources, separating "Stated by a source" (V) from "Editorial interpretation" (E) and catalogue months (C). It has no editing or approval controls and writes nothing.
`python3 tools/test_seasonality_ui.py` opens all 108 plants and checks the page against the snapshot (needs Playwright; skipped otherwise).
