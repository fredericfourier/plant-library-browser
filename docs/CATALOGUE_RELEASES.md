# Catalogue releases

The Plant Browser is an internal management tool. Its site always shows the current state of `main`, which is the **workspace**: changes are reviewed there after they are merged. A **published catalogue** is a release tag `catalogue-<version>` on a `main` commit whose `data/plants.json` has been approved. Border Designer uses only published catalogues, one version per environment, and only after a separate reviewed change.

Plant facts are still exported from the Border Designer E3 catalogue (`data/plants.json` is never edited by hand). Care (`data/care.json`), artwork approvals and engine snapshots belong to this repository and are not versioned by these tags.

## Published versions

| Version (tag) | Commit | Published | Description | Records changed | Previous | `plants.json` SHA-256 | Border Designer source file SHA-256 |
|---|---|---|---|---|---|---|---|
| `catalogue-1.5.0-candidate` | f615b51 | 2026-12-04 | Baseline: 108 records, E3 catalogue 1.5.0-candidate; the version Preview and Live already pin | baseline | none | `1c8d89d0f65b9ededa30e566cb7fb36468c876be1098cfbf23c55dd12b2f759d` | `1043f2876d872f422036466093b02a2cbe0b68b8c71b9388ee1059aebf818e22` |

Tags are never moved or deleted. A withdrawn version keeps its row with "Withdrawn on <date>: <reason>" added to its description.

## Restore a previous catalogue

**In Border Designer (what customers see).** Each environment rolls back on its own: open a PR that reverts that environment's adoption PR (Preview: `integration/ui-engine-suitability-preview`; Live: `claude/project-thread-5x0e8r`, only with explicit approval). The older catalogue files are still in the repository, so the old pins become valid again. Merging redeploys only that environment. Then regenerate that environment's eligibility snapshot.

**In this workspace.** If an export merged into `main` is wrong, open a PR that restores only the catalogue file from the last good tag:
```
git switch -c restore/catalogue-<tag> origin/main
git checkout <tag> -- data/plants.json            # add data/additions.json only if the bad change touched it
git commit -m "Restore catalogue to <tag>"
```
or press **Revert** on the merged export PR when that PR changed only catalogue files. Never restore `data/care.json`, `data/engine/`, artwork, the approval ledger or status files this way. Easiest: ask Claude "Restore the catalogue to `<tag>`".

## Publish a new version

1. The new catalogue version is created in Border Designer (a delta, as today) and exported to this repository by a PR into `main` that changes only catalogue files. Review it in the browser after merging.
2. A small publish PR adds a row to the table above (version, commit of the reviewed export, date, one-line description, records changed compared with the previous tag, previous tag, both SHA-256 values). The owner reviews and merges it.
3. The owner runs the **Publish catalogue** workflow (below). It creates the annotated tag and the GitHub release; nobody creates tags or releases by hand.

### Run the Publish catalogue workflow

On GitHub: **Actions > Publish catalogue > Run workflow**, branch `main`, then fill in:
- `tag`: `catalogue-<version>`, where `<version>` is `catalogue.version` in `data/plants.json` (for example `catalogue-1.5.0-candidate`).
- `target_commit`: the full 40-character SHA of the commit named in the release-log row (the log shows the short form; copy the full SHA from the commit page).

The workflow uses only the built-in `GITHUB_TOKEN` (`contents: write`); there are no personal access tokens or other secrets. It stops, changes nothing and reports the problem unless all of these hold: the commit exists and is reachable from `main`; the tag is named `catalogue-<version>`; `data/plants.json` at the commit has that version; the release log on current `main` has exactly one row for the tag; that row's commit and `plants.json` SHA-256 match the target commit, and its final column (Border Designer source file SHA-256) equals `catalogue.engineCatalogueRef.fileSha256` in `data/plants.json` at that commit (missing or malformed values also fail); the tag exists neither locally nor on the remote; and no GitHub release exists for it. It never corrects a mismatch or writes a missing log row: fix the cause (usually a publish PR) and run it again.

When the checks pass it creates an annotated tag on exactly that commit, pushes only that tag (no force), creates the release from that tag with the release-log row as its description (marked **pre-release** when the version is a candidate, such as `1.5.0-candidate`), and checks that the remote tag resolves to the commit and the release exists. A tag is never moved, overwritten or deleted.

To rehearse without publishing, run `python3 tools/publish_catalogue.py --tag <tag> --target <sha> --dry-run` in a checkout (full history; `origin/main` must exist). It performs the same checks and prints the release text.

#### Publishing checklist

Work through this list every time. A successful workflow run is not the end: finish with step 9.

1. Confirm the catalogue export PR has been reviewed and merged into `main`.
2. Confirm the release-log PR (the new row in the table above) has been reviewed and merged.
3. Check the version in `data/plants.json` (`catalogue.version`) and the target commit against the release-log row.
4. Obtain the complete 40-character target commit SHA from the commit page (the log shows only the short form).
5. Confirm that neither the tag nor a GitHub release for it already exists (**Code > Tags**, **Releases**).
6. Go to **Actions > Publish catalogue > Run workflow** and select the branch `main`.
7. Enter the tag (`catalogue-<version>`) and the full target commit SHA.
8. Inspect the workflow result. If a check fails, stop and report it; do not work around it (see the recovery section below for a tag without a release).
9. Verify the outcome yourself: the tag exists and points to the intended commit (the tag's commit equals the release-log row's commit), and the GitHub release exists, has the release-log row as its description and the correct pre-release status.

### Baseline publication (completed, historical)

The first publication is **done**. This is a record, not an instruction: do not publish it again, and do not create, move or delete its tag.
- Tag: `catalogue-1.5.0-candidate` (annotated), created by the Publish catalogue workflow.
- Target commit: `f615b514b6255760a794fae8101d0804bf552407`.
- GitHub release: created as a **pre-release** (the version is a candidate).
- Published: 2026-12-04.

### If the tag was created but the release was not

The workflow reports this case explicitly (the job fails with "RECOVERY"). The tag is correct: leave it. Do not delete it, move it or re-run the workflow (a re-run refuses, because the tag now exists). Instead open **Releases > Draft a new release**, choose the **existing** tag, paste the table header and the matching log row as the description, tick **pre-release** for a candidate version, and publish. Then confirm the release lists the tag and that the tag's commit equals the log row's commit. If the workflow failed before pushing the tag, nothing exists and it can simply be run again after fixing the reported problem.

Keep catalogue, care, artwork and snapshot changes in separate PRs, so restoring the catalogue can never undo care or artwork work.

## Instructions for AI assistants and coding agents

Any AI assistant or coding agent asked to publish a catalogue must:
- Read `README.md` and this file (`docs/CATALOGUE_RELEASES.md`) first, and treat this file as the authoritative publishing procedure.
- Inspect the current repository state (the release log, tags, releases and the open and merged PRs) instead of assuming that values from an earlier conversation or from this file's examples are still valid.
- Never invent a version, a commit SHA or a checksum. Take each from the repository and compare it with the release-log row.
- Never create or move tags manually. Use the Publish catalogue workflow, and verify the tag and release afterwards (checklist step 9). The only manual release step is the owner-run recovery described above for a tag that exists without a release.
- Never adopt a published catalogue into Border Designer automatically. Preview adoption is a separate reviewed Border Designer change, and Live adoption needs explicit owner approval naming Live and the tag.
- Stop and report any validation failure rather than bypassing or editing the checks.
- Keep catalogue, care, artwork and snapshot changes in separate PRs, and never touch Railway or Border Designer as part of a publication.

## How Border Designer adopts a version

A published tag changes nothing in Border Designer by itself. Adoption is a reviewed Border Designer PR into **one** environment's branch:
- **Preview first:** the PR moves the catalogue pins (the catalogue file the service ships and reads, the engine profile and design layer, the reference-engine SHA-256 expectations, and the package files that name their base catalogue) to the new version. Its description names the tag and the source file SHA-256, which must equal `catalogue.engineCatalogueRef.fileSha256` in this tag. The regression checks run; merging deploys Preview only. Then a new Preview eligibility snapshot is imported here by its own PR.
- **Live:** the same change into the Live branch, only after explicit owner approval naming Live and the tag. Never automatic. Preview and Live may run different versions.

## When to regenerate engine eligibility snapshots

For an environment, after it adopts or rolls back a catalogue version, after its beta pool, suitability policy, soil or gate settings, or eligibility-relevant engine code change, and every 30 days. Not after UX-only deploys or care or artwork changes. The browser shows Unknown whenever a snapshot was taken against a different catalogue than the one on screen; that is expected while `main` is ahead of an environment.
