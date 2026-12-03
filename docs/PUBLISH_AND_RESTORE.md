# Publish and restore the Plant Browser

This guide is for the owner and anyone helping. It needs no knowledge of how the data is produced.

## Two versions of the same browser

| | **Published Browser** | **Development Browser** |
|---|---|---|
| Address | https://fredericfourier.github.io/plant-library-browser/ (unchanged) | https://fredericfourier.github.io/plant-library-browser/dev/ |
| Comes from | the `main` branch | the `dev` branch |
| Purpose | the approved, stable plant library that people see | where changes are made, reviewed and tested |
| Changes when | a publish pull request is merged | anything is pushed or merged to `dev` |
| Looks like | the normal browser | the same browser with a red **DEVELOPMENT** banner |

Both use the same application; only the branch differs. The Development Browser is **not private**: anyone with the address can open it. It only asks search engines not to index it. Do not put anything there that must stay confidential.

The editorial care view works on both: add `?editorial=1` to the address (for example `…/dev/?editorial=1`).

## Where to make changes

Make every change on `dev` (a pull request into `dev`, or a direct commit to `dev`), never directly on `main`. That includes catalogue exports from Border Designer, care edits applied with `tools/care_tool.py apply`, artwork imports and snapshot imports. Check the result at the `/dev/` address (it updates a few minutes after each change).

## Keep catalogue and care apart

A publication should contain **one kind** of change, so that undoing it cannot undo another kind of work:

- **Catalogue**: `data/plants.json` (and `data/additions.json` when a batch of new plants is announced).
- **Care**: `data/care.json`.
- **Engine availability**: `data/engine/*.json`.
- **Artwork**: images, `assets/plant-watercolours/manifest.json`, the approval ledger and status files.

If `dev` holds several kinds of change at once, publish them in separate pull requests (Claude can split them), and give each its own title.

## How to publish

1. Make and review the changes on `dev` (see above).
2. On GitHub open a pull request from `dev` into `main`. Title it, for example: `Publish catalogue 1.5.1: Geum moisture correction`.
3. Review the "Files changed" tab. A catalogue publication should list only catalogue files.
4. Press **Merge** when you are happy. The Published Browser updates a few minutes later.
5. Create a release tag on the merge commit: on GitHub, **Releases > Draft a new release**, choose the target `main`, tag name `catalogue-<version>-<date>` (the version is the `catalogue.version` shown in the browser header, for example `catalogue-1.5.1-20261210`), and write one line saying what changed, how many plant records changed and the previous release tag.

Only the person approving the publication merges it. Claude prepares the pull request and the release text but does not merge.

## How to restore the previous catalogue

Restoring puts back the **complete previous catalogue** (`data/plants.json`, plus `data/additions.json` if the publication changed it). It is done by a new pull request, so nothing in the history is lost or rewritten.

Easiest: ask Claude "Restore the catalogue to release `<tag>`". Claude opens the pull request for you to merge.

By hand:
- If the publication pull request changed **only** catalogue files: open that merged pull request on GitHub and press **Revert**. GitHub creates the restore pull request; merge it.
- Otherwise, from a checkout:
  ```
  git switch -c restore/catalogue-<tag> origin/main
  git checkout <tag> -- data/plants.json            # add data/additions.json only if that publication changed it
  git commit -m "Restore catalogue to <tag>"
  git push -u origin restore/catalogue-<tag>         # then open a pull request into main and merge it
  ```

Afterwards bring `dev` into line, or the next publication would bring the bad data back: merge `main` into `dev` (a pull request from `main` into `dev`), or fix the record on `dev`.

A restore does **not** bring back old care text, old artwork or approvals, or old engine snapshots, because it only touches the catalogue files above.

After a restore (and after any catalogue publication) the engine availability panel may show **Unknown**. That is expected: a snapshot is only shown when it was taken against exactly the catalogue on screen. A new snapshot is imported separately, as its own change.

## What a catalogue publication does NOT change

- Border Designer, its engine, the plants the engine may use, or its pinned catalogue copy. Border Designer reads its own catalogue file and never this browser; adopting a new catalogue there is a separate, reviewed Border Designer change.
- Preview or Live (the Railway services) or any of their settings.
- Care text or care approvals (`data/care.json`).
- Artwork files and artwork approvals.
- Engine availability snapshots (`data/engine/`).

Where plant records come from is unchanged: they are still exported from the Border Designer catalogue; the export now lands on `dev` first.

## How the two versions are built (for maintainers)

`.github/workflows/pages.yml` builds one Pages site from both branch heads every time: `main` at the root (with the illustrations ZIP) and `dev` under `/dev/` (no ZIP; its download link points to the published ZIP). The banner, the `noindex` tag and a `DEV ·` title prefix are added to `/dev/index.html` during the build; the `dev` branch's files are not edited. A push to `dev` runs `.github/workflows/dev-changed.yml`, which triggers the Pages workflow on `main`; the deployment therefore always runs from `main`, and the GitHub Pages environment needs no extra branch permission. If `main` ever contained a `dev/` folder the build stops instead of overwriting it.
