#!/usr/bin/env python3
"""Tests for tools/publish_catalogue.py validation, using throwaway git repositories.
Nothing is published: remote lookups are replaced by stubs."""
import hashlib, json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish_catalogue as pc

HEADER = ("| Version (tag) | Commit | Published | Description | Records changed | Previous | `plants.json` SHA-256 | Border Designer source file SHA-256 |\n"
          "|---|---|---|---|---|---|---|---|\n")


def run(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()


SRC = "1043f2876d872f422036466093b02a2cbe0b68b8c71b9388ee1059aebf818e22"


def row(tag, commit, sha, src=SRC):
    return "| `%s` | %s | 2026-12-03 | test | baseline | none | `%s` | `%s` |\n" % (tag, commit, sha, src)


class Fixture:
    def __init__(self, version="1.5.0-candidate", ref="default"):
        self.dir = tempfile.mkdtemp()
        d = self.dir
        run(d, "init", "-q", "-b", "main")
        run(d, "config", "user.email", "t@example.com"); run(d, "config", "user.name", "t")
        os.makedirs(os.path.join(d, "data")); os.makedirs(os.path.join(d, "docs"))
        cat = {"version": version}
        if ref == "default":
            cat["engineCatalogueRef"] = {"path": "x.json", "fileSha256": SRC}
        elif ref is not None:
            cat["engineCatalogueRef"] = ref
        self.plants = json.dumps({"catalogue": cat, "plants": []}).encode()
        open(os.path.join(d, "data/plants.json"), "wb").write(self.plants)
        open(os.path.join(d, "x"), "w").write("1")
        run(d, "add", "-A"); run(d, "commit", "-qm", "export")
        self.target = run(d, "rev-parse", "HEAD")
        self.sha = hashlib.sha256(self.plants).hexdigest()
        self.tag = "catalogue-" + version
        self.write_log(row(self.tag, self.target[:7], self.sha))

    def write_log(self, rows):
        open(os.path.join(self.dir, "docs/CATALOGUE_RELEASES.md"), "w").write("# Log\n\n" + HEADER + rows + "\nTrailing text\n")
        run(self.dir, "add", "-A"); run(self.dir, "commit", "-qm", "log")

    def check(self, tag=None, target=None, remote=False, release=False):
        return pc.validate(self.dir, tag or self.tag, target or self.target, "main", lambda t: remote, lambda t: release)


class T(unittest.TestCase):
    def fails(self, fx, text, **kw):
        with self.assertRaises(pc.CheckFailed) as cm:
            fx.check(**kw)
        self.assertIn(text, str(cm.exception))

    def test_ok_candidate(self):
        fx = Fixture(); info = fx.check()
        self.assertTrue(info["prerelease"])
        self.assertIn(fx.sha, info["notes"]); self.assertIn("Version (tag)", info["notes"])
        self.assertNotIn("Trailing", info["notes"])

    def test_ok_stable_not_prerelease(self):
        fx = Fixture("1.6.0"); self.assertFalse(fx.check()["prerelease"])

    def test_bad_tag_names(self):
        fx = Fixture()
        for t in ["v1.5.0", "catalogue-1.5", "catalogue-1.5.0-", "catalogue-1.5.0 x", "catalogue-", "Catalogue-1.5.0", "catalogue-1.5.0/../x"]:
            self.fails(fx, "does not match", tag=t)

    def test_bad_sha_format(self):
        fx = Fixture()
        self.fails(fx, "40-character", target=fx.target[:7])
        self.fails(fx, "40-character", target=fx.target.upper())

    def test_missing_commit(self):
        self.fails(Fixture(), "does not exist", target="0" * 40)

    def test_not_reachable_from_main(self):
        fx = Fixture(); run(fx.dir, "switch", "-qc", "side")
        open(os.path.join(fx.dir, "y"), "w").write("2"); run(fx.dir, "add", "-A"); run(fx.dir, "commit", "-qm", "side")
        side = run(fx.dir, "rev-parse", "HEAD"); run(fx.dir, "switch", "-q", "main")
        self.fails(fx, "not reachable", target=side)

    def test_version_mismatch(self):
        fx = Fixture(); self.fails(fx, "does not match catalogue.version", tag="catalogue-1.6.0")

    def test_missing_row_not_created(self):
        fx = Fixture(); fx.write_log("")
        self.fails(fx, "no release-log row")

    def test_duplicate_row(self):
        fx = Fixture(); fx.write_log(row(fx.tag, fx.target[:7], fx.sha) * 2)
        self.fails(fx, "expected exactly one")

    def test_row_commit_mismatch(self):
        fx = Fixture(); fx.write_log(row(fx.tag, "deadbee", fx.sha))
        self.fails(fx, "commit")

    def test_row_sha_mismatch(self):
        fx = Fixture(); fx.write_log(row(fx.tag, fx.target[:7], "0" * 64))
        self.fails(fx, "SHA-256")

    def test_row_only_on_branch_not_main(self):
        fx = Fixture(); fx.write_log("")  # main has no row
        run(fx.dir, "switch", "-qc", "other")
        fx.write_log(row(fx.tag, fx.target[:7], fx.sha)); run(fx.dir, "switch", "-q", "main")
        self.fails(fx, "no release-log row")

    def test_source_checksum_match_passes(self):
        fx = Fixture(); self.assertEqual(fx.check()["tag"], fx.tag)

    def test_source_checksum_mismatch(self):
        fx = Fixture(); fx.write_log(row(fx.tag, fx.target[:7], fx.sha, "0" * 64))
        self.fails(fx, "source file SHA-256")

    def test_source_checksum_missing_in_plants(self):
        for ref in (None, {"path": "x.json"}):
            fx = Fixture(ref=ref); self.fails(fx, "has no catalogue.engineCatalogueRef.fileSha256")

    def test_source_checksum_malformed_in_plants(self):
        fx = Fixture(ref={"path": "x", "fileSha256": "abc"}); self.fails(fx, "malformed")

    def test_source_checksum_malformed_in_log(self):
        fx = Fixture(); fx.write_log(row(fx.tag, fx.target[:7], fx.sha, "abc"))
        self.fails(fx, "malformed")

    def test_tag_exists_locally(self):
        fx = Fixture(); run(fx.dir, "tag", fx.tag, fx.target); self.fails(fx, "locally")

    def test_tag_exists_remote(self):
        self.fails(Fixture(), "remote", remote=True)

    def test_release_exists(self):
        self.fails(Fixture(), "release already exists", release=True)

    def test_validation_has_no_side_effects(self):
        fx = Fixture(); fx.check()
        self.assertEqual(run(fx.dir, "tag"), "")


if __name__ == "__main__":
    unittest.main()
