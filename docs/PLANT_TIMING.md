# Plant timing data for Marketing Studio (`data/timing.json`, schema `plant-timing/1`)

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
Public visibility: `data/timing.json` is a public file like `data/care.json`; the browser shows timing only in the editorial view. This is not access control.
