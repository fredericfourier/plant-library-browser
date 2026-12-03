#!/usr/bin/env python3
"""Validate and publish a catalogue release (annotated tag + GitHub release).

Used by .github/workflows/publish-catalogue.yml. Standard library only.

    python3 tools/publish_catalogue.py --tag catalogue-1.5.0-candidate --target <40-hex sha> --dry-run
    python3 tools/publish_catalogue.py --tag ... --target ... --publish

--dry-run (default) performs every check and prints the release text; it only reads
(git objects, `git ls-remote`, one GitHub API GET) and never creates anything.
--publish runs the same checks first, then creates the tag and the release.
Nothing is corrected silently: any mismatch stops with a message and exit code 1.
A tag is never moved, deleted or force-pushed.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

TAG_RE = re.compile(r"^catalogue-(?P<version>[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z][0-9A-Za-z.]*)?)$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LOG_PATH = "docs/CATALOGUE_RELEASES.md"
PLANTS_PATH = "data/plants.json"


class CheckFailed(Exception):
    pass


def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if check and p.returncode != 0:
        raise CheckFailed("git %s failed: %s" % (" ".join(args), p.stderr.decode(errors="replace").strip()))
    return p


def git_show(repo, rev, path):
    return git(repo, "show", "%s:%s" % (rev, path)).stdout


def parse_log_row(log_text, tag):
    """Return (header_lines, row_line, cells) for the single row whose first cell is `tag`."""
    lines = log_text.splitlines()
    rows = []
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] == "`%s`" % tag:
            rows.append((i, line, cells))
    if not rows:
        raise CheckFailed("no release-log row for `%s` in %s on main; add it by a reviewed PR first" % (tag, LOG_PATH))
    if len(rows) > 1:
        raise CheckFailed("release log has %d rows for `%s`; expected exactly one" % (len(rows), tag))
    i, row, cells = rows[0]
    # the table header and separator are the two lines above the first row of its block
    start = i
    while start > 0 and lines[start - 1].startswith("|"):
        start -= 1
    return lines[start:start + 2], row, cells


def validate(repo, tag, target, main_ref, remote_tag_exists, release_exists):
    """Run all nine checks. Returns a dict with release text and flags. Raises CheckFailed."""
    m = TAG_RE.match(tag)
    if not m:  # check 3
        raise CheckFailed("tag %r does not match catalogue-<version>, e.g. catalogue-1.5.0 or catalogue-1.5.0-candidate" % tag)
    version = m.group("version")
    if not SHA_RE.match(target):
        raise CheckFailed("target_commit must be a full 40-character lowercase hex SHA, got %r" % target)
    # 1 exists
    if git(repo, "cat-file", "-e", target + "^{commit}", check=False).returncode != 0:
        raise CheckFailed("commit %s does not exist in this repository" % target)
    # 2 reachable from main
    if git(repo, "rev-parse", "--verify", "-q", main_ref, check=False).returncode != 0:
        raise CheckFailed("cannot resolve %s" % main_ref)
    if git(repo, "merge-base", "--is-ancestor", target, main_ref, check=False).returncode != 0:
        raise CheckFailed("commit %s is not reachable from %s" % (target, main_ref))
    # 4 plants.json version at target
    plants_bytes = git_show(repo, target, PLANTS_PATH)
    try:
        plants_version = json.loads(plants_bytes)["catalogue"]["version"]
    except (ValueError, KeyError, TypeError) as e:
        raise CheckFailed("%s at %s has no catalogue.version (%s)" % (PLANTS_PATH, target, e))
    if plants_version != version:
        raise CheckFailed("tag version %r does not match catalogue.version %r in %s at %s" % (version, plants_version, PLANTS_PATH, target))
    # 5 log row on current main
    try:
        log_text = git_show(repo, main_ref, LOG_PATH).decode()
    except CheckFailed:
        raise CheckFailed("%s does not exist on %s" % (LOG_PATH, main_ref))
    header, row, cells = parse_log_row(log_text, tag)
    # 6 commit and plants.json SHA-256 match
    if len(cells) < 8:
        raise CheckFailed("release-log row for `%s` has %d columns, expected 8" % (tag, len(cells)))
    row_commit = cells[1].strip("`").lower()
    if not re.fullmatch(r"[0-9a-f]{7,40}", row_commit) or not target.startswith(row_commit):
        raise CheckFailed("release-log commit %r does not match target %s" % (cells[1], target))
    row_sha = cells[6].strip("`").lower()
    actual_sha = hashlib.sha256(plants_bytes).hexdigest()
    if row_sha != actual_sha:
        raise CheckFailed("release-log plants.json SHA-256 %s does not match %s at target (%s)" % (row_sha, PLANTS_PATH, actual_sha))
    # 6b Border Designer source catalogue checksum (final column) matches plants.json at target
    plants_obj = json.loads(plants_bytes)
    ref = plants_obj["catalogue"].get("engineCatalogueRef")
    src_sha = ref.get("fileSha256") if isinstance(ref, dict) else None
    if src_sha is None:
        raise CheckFailed("%s at %s has no catalogue.engineCatalogueRef.fileSha256" % (PLANTS_PATH, target))
    if not isinstance(src_sha, str) or not SHA256_RE.match(src_sha):
        raise CheckFailed("catalogue.engineCatalogueRef.fileSha256 at %s is malformed: %r" % (target, src_sha))
    row_src = cells[7].strip("`").lower()
    if not SHA256_RE.match(row_src):
        raise CheckFailed("release-log source file SHA-256 %r for `%s` is malformed" % (cells[7], tag))
    if row_src != src_sha:
        raise CheckFailed("release-log Border Designer source file SHA-256 %s does not match catalogue.engineCatalogueRef.fileSha256 %s at target" % (row_src, src_sha))
    # 7 tag absent locally and remotely
    if git(repo, "rev-parse", "-q", "--verify", "refs/tags/" + tag, check=False).returncode == 0:
        raise CheckFailed("tag %s already exists locally; it is never moved or overwritten" % tag)
    if remote_tag_exists(tag):
        raise CheckFailed("tag %s already exists on the remote; it is never moved or overwritten" % tag)
    # 8 no release
    if release_exists(tag):
        raise CheckFailed("a GitHub release already exists for %s" % tag)
    return {
        "tag": tag, "target": target, "version": version,
        "prerelease": "candidate" in version.lower(),
        "notes": "\n".join(header + [row]) + "\n",
    }


# ---- remote lookups (read-only) -------------------------------------------------------------

def remote_tag_exists(repo):
    def f(tag):
        p = git(repo, "ls-remote", "--tags", "origin", "refs/tags/" + tag, check=False)
        if p.returncode != 0:
            raise CheckFailed("cannot query remote tags: " + p.stderr.decode(errors="replace").strip())
        return bool(p.stdout.strip())
    return f


def release_exists(repo_slug):
    def f(tag):
        p = subprocess.run(["gh", "api", "repos/%s/releases/tags/%s" % (repo_slug, tag)], capture_output=True)
        if p.returncode == 0:
            return True
        if b"404" in p.stderr or b"Not Found" in p.stderr:
            return False
        raise CheckFailed("cannot query releases: " + p.stderr.decode(errors="replace").strip())
    return f


# ---- publishing ------------------------------------------------------------------------------

RECOVERY = """
RECOVERY: the tag %(tag)s was pushed and points at %(target)s, but the GitHub release was NOT created.
The tag is correct and must NOT be moved, deleted or re-created. To finish safely:
  Open Releases > Draft a new release, choose the EXISTING tag %(tag)s (do not create a new tag),
  paste the matching row of docs/CATALOGUE_RELEASES.md as the description, tick 'pre-release' if the
  version is a candidate, and publish. (Or: gh release create %(tag)s --verify-tag --title %(tag)s
  --notes-file <file holding the table header and the row>.)
Re-running Publish catalogue will refuse, because the tag already exists.
"""


def publish(repo, repo_slug, info):
    tag, target = info["tag"], info["target"]
    git(repo, "tag", "-a", tag, target, "-m", "Catalogue %s" % info["version"])
    # explicit refspec, no force: refuses if the remote tag appeared meanwhile
    git(repo, "push", "origin", "refs/tags/%s:refs/tags/%s" % (tag, tag))
    print("Pushed tag %s" % tag)
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as fh:
        fh.write(info["notes"])
        notes_file = fh.name
    cmd = ["gh", "release", "create", tag, "--repo", repo_slug, "--verify-tag", "--title", tag,
           "--notes-file", notes_file]
    if info["prerelease"]:
        cmd.append("--prerelease")
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        print("ERROR: release creation failed: " + p.stderr.decode(errors="replace").strip())
        print(RECOVERY % info)
        raise SystemExit(2)
    verify(repo, repo_slug, info)


def verify(repo, repo_slug, info):
    tag, target = info["tag"], info["target"]
    p = git(repo, "ls-remote", "origin", "refs/tags/%s^{}" % tag)
    resolved = p.stdout.decode().split()[:1]
    if resolved != [target]:
        print("ERROR: remote tag %s resolves to %s, expected %s" % (tag, resolved, target))
        raise SystemExit(3)
    q = subprocess.run(["gh", "release", "view", tag, "--repo", repo_slug, "--json", "tagName,isPrerelease"],
                       capture_output=True)
    if q.returncode != 0 or json.loads(q.stdout)["tagName"] != tag:
        print("ERROR: release for %s not found after creation. " % tag + RECOVERY % info)
        raise SystemExit(3)
    print("Verified: remote tag %s -> %s; release exists (prerelease=%s)" % (tag, target, json.loads(q.stdout)["isPrerelease"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "fredericfourier/plant-library-browser"))
    ap.add_argument("--main-ref", default="origin/main")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="validate only (default)")
    mode.add_argument("--publish", action="store_true")
    a = ap.parse_args(argv)
    try:
        info = validate(a.repo_dir, a.tag, a.target, a.main_ref, remote_tag_exists(a.repo_dir), release_exists(a.repo))
    except CheckFailed as e:
        print("VALIDATION FAILED: %s\nNothing was published." % e)
        return 1
    print("All checks passed for %s at %s (prerelease=%s)." % (info["tag"], info["target"], info["prerelease"]))
    print("Release description:\n" + info["notes"])
    if a.publish:
        publish(a.repo_dir, a.repo, info)
    else:
        print("Dry run: no tag or release created.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
