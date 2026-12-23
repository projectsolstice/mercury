"""Offline coverage for publishing an update report as a pull request."""

import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import update_pr
from scripts import update_sources as sources

POLICY = sources.Policy(
    {"routine": sources.Group(automerge=True, title="routine"),
     "core": sources.Group(automerge=False, title="core")}, {})


def update(element, old="v1", new="v2", note="", links=""):
    return {"element": element, "files": [f"elements/{element}"], "old": old, "new": new,
            "links": links, "note": note}


class RenderTests(unittest.TestCase):
    def test_titles(self):
        one = {"updates": [update("apps/gum.bst")], "failures": []}
        self.assertEqual(update_pr.title(one, "routine"), "chore(deps): update gum v1 -> v2")
        two = {"updates": [update("a.bst"), update("b.bst")], "failures": []}
        self.assertEqual(update_pr.title(two, "routine"), "chore(deps): update 2 routine sources")
        self.assertEqual(update_pr.commit_title(update("x.bst", old="", new="")),
                         "chore(deps): update x")

    def test_body_lists_updates_failures_and_policy(self):
        report = {"updates": [update("a.bst", note="review | this")],
                  "deferred": [{"element": "c.bst", "old": "v1", "new": "v2",
                                "age_days": 1.2, "min_age_days": 3}],
                  "failures": [{"element": "b.bst", "error": "boom"}]}
        text = update_pr.body(report, "routine", True, "https://run")
        self.assertIn("| `a.bst` | `v1` → `v2` |", text)
        self.assertIn("review \\| this", text)
        self.assertIn("- `b.bst`: boom", text)
        self.assertIn("- `c.bst` (`v1` → `v2`): 1.2d old, needs 3d", text)
        self.assertIn("Merges itself", text)
        self.assertIn("A person reviews", update_pr.body(report, "core", False, ""))


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.remote = Path(tmp.name) / "remote.git"
        self.root = Path(tmp.name) / "work"
        self.sh("git", "init", "--quiet", "--bare", "--initial-branch=main", str(self.remote))
        self.sh("git", "clone", "--quiet", str(self.remote), str(self.root))
        (self.root / "elements").mkdir()
        for name in ("a", "b"):
            (self.root / "elements" / f"{name}.bst").write_text("ref: old\n")
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "base")
        self.git("push", "--quiet", "origin", "HEAD:main")
        self.gh_calls: list[tuple[str, ...]] = []
        self.open_pr = ""
        patch = mock.patch.object(sources, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(update_pr, "gh", side_effect=self.fake_gh)
        patch.start()
        self.addCleanup(patch.stop)

    def sh(self, *args):
        return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()

    def git(self, *args):
        return self.sh("git", "-C", str(self.root), *args)

    def fake_gh(self, *args, input=None):
        self.gh_calls.append(args)
        if args[:2] == ("pr", "list"):
            return self.open_pr
        if args[:2] == ("label", "list"):
            return "dependencies"
        if args[:2] == ("pr", "create"):
            return "https://example/pull/9"
        return ""

    def publish(self, report):
        with contextlib.redirect_stdout(io.StringIO()):
            return update_pr.publish(report, "main", "", POLICY)

    def test_one_commit_per_update_and_labels(self):
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        (self.root / "elements/b.bst").write_text("ref: new-b\n")
        report = {"group": "routine", "updates": [update("a.bst"), update("b.bst")], "failures": []}
        self.assertEqual(self.publish(report), 0)
        log = self.sh("git", "-C", str(self.remote), "log", "--format=%s|%ae", "auto/update-routine")
        self.assertEqual(log.splitlines()[:2], [
            f"chore(deps): update b v1 -> v2|{update_pr.BOT_EMAIL}",
            f"chore(deps): update a v1 -> v2|{update_pr.BOT_EMAIL}"])
        create = next(c for c in self.gh_calls if c[:2] == ("pr", "create"))
        self.assertIn("build", create)
        self.assertNotIn("automerge", create)
        created = [c[2] for c in self.gh_calls if c[:2] == ("label", "create")]
        self.assertEqual(created, ["build"])
        self.assertIn(
            ("pr", "merge", "https://example/pull/9", "--auto", "--rebase", "--delete-branch"),
            self.gh_calls,
        )

    def test_core_group_does_not_enable_automerge(self):
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        self.publish({"group": "core", "updates": [update("a.bst")], "failures": []})
        self.assertFalse(any(c[:2] == ("pr", "merge") for c in self.gh_calls))

    def test_major_update_waits_for_a_person(self):
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        major = dict(update("a.bst", old="1.5", new="3.3"), major=True)
        self.publish({"group": "routine", "updates": [major], "failures": []})
        self.assertFalse(any(c[:2] == ("pr", "merge") for c in self.gh_calls))

    def test_unreported_changes_abort(self):
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        (self.root / "elements/b.bst").write_text("ref: stray\n")
        with self.assertRaises(SystemExit):
            self.publish({"group": "routine", "updates": [update("a.bst")], "failures": []})

    def test_no_updates_closes_the_open_pr_only_when_clean(self):
        self.open_pr = "7"
        self.publish({"group": "routine", "updates": [], "failures": [{"element": "a.bst", "error": "404"}]})
        self.assertFalse(any(c[:2] == ("pr", "close") for c in self.gh_calls))

        self.publish({"group": "routine", "updates": [], "deferred": [{"element": "a.bst"}], "failures": []})
        self.assertFalse(any(c[:2] == ("pr", "close") for c in self.gh_calls))

        self.publish({"group": "routine", "updates": [], "failures": []})
        self.assertIn(("pr", "close", "7"), [c[:3] for c in self.gh_calls])

    def test_identical_branch_is_not_pushed_again(self):
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        report = {"group": "routine", "updates": [update("a.bst")], "failures": []}
        self.publish(report)
        first = self.sh("git", "-C", str(self.remote), "rev-parse", "auto/update-routine")
        self.git("checkout", "--quiet", "main")
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        self.open_pr = "9"
        self.publish(report)
        self.assertEqual(self.sh("git", "-C", str(self.remote), "rev-parse", "auto/update-routine"),
                         first)
        self.assertIn(("pr", "edit", "9"), [c[:3] for c in self.gh_calls])

    def test_human_commits_on_the_branch_are_left_alone(self):
        self.git("checkout", "--quiet", "-b", "auto/update-routine")
        (self.root / "elements/b.bst").write_text("ref: human-fix\n")
        self.git("-c", "user.name=h", "-c", "user.email=h@h", "commit", "--quiet", "-am", "fix")
        self.git("push", "--quiet", "origin", "auto/update-routine")
        human = self.git("rev-parse", "HEAD")
        self.git("checkout", "--quiet", "main")
        (self.root / "elements/a.bst").write_text("ref: new-a\n")
        self.publish({"group": "routine", "updates": [update("a.bst")], "failures": []})
        self.assertEqual(self.sh("git", "-C", str(self.remote), "rev-parse", "auto/update-routine"),
                         human)


if __name__ == "__main__":
    unittest.main()
