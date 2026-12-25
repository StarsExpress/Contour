"""Tests for branches, ranges, sync and policy refs against Git."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import checks, cli, policy  # noqa: E402
from support import errors, make_git_repo, warnings  # noqa: E402


class BranchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = policy.load(Path("/nonexistent"))

    def test_trunk_is_rejected_as_current_branch(self) -> None:
        self.assertTrue(errors(checks.check_branch("main", self.policy)))

    def test_trunk_is_allowed_with_the_flag(self) -> None:
        allowed = policy.deep_merge(self.policy, {"commits": {"allow_direct_to_default": True}})
        self.assertEqual(checks.check_branch("main", allowed), [])

    def test_side_branch_matches_naming(self) -> None:
        self.assertEqual(checks.check_branch("feat/contour-check", self.policy), [])

    def test_unknown_type_is_rejected(self) -> None:
        self.assertTrue(errors(checks.check_branch("wip/contour-check", self.policy)))

    def test_uppercase_is_rejected(self) -> None:
        self.assertTrue(errors(checks.check_branch("feat/Contour-Check", self.policy)))

    def test_a_declared_long_lived_branch_is_accepted(self) -> None:
        long_lived = policy.deep_merge(
            self.policy,
            {"branch": {"side": "long-lived", "long_lived": ["dev"]}},
        )
        self.assertEqual(checks.check_branch("dev", long_lived), [])

    def test_an_undeclared_long_lived_name_is_still_rejected(self) -> None:
        long_lived = policy.deep_merge(
            self.policy,
            {"branch": {"side": "long-lived", "long_lived": ["dev"]}},
        )
        self.assertTrue(errors(checks.check_branch("develop", long_lived)))

    def test_long_slug_warns(self) -> None:
        branch = "feat/one-two-three-four-five-six"
        self.assertEqual(errors(checks.check_branch(branch, self.policy)), [])
        self.assertTrue(warnings(checks.check_branch(branch, self.policy)))


class SnapshotBranchTest(unittest.TestCase):
    """Snapshot branches are records: no commits, no pull requests."""

    def setUp(self) -> None:
        self.policy = policy.deep_merge(
            policy.DEFAULTS,
            {"branch": {"snapshots": ["v1-release", "v2-traces"]}},
        )

    def test_a_snapshot_list_accepts_branch_names(self) -> None:
        self.assertEqual(errors(policy.validate(self.policy)), [])

    def test_the_default_branch_must_not_be_a_snapshot(self) -> None:
        broken = policy.deep_merge(
            self.policy, {"branch": {"default": "v1-release"}}
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_long_lived_branch_must_not_be_a_snapshot(self) -> None:
        broken = policy.deep_merge(
            self.policy,
            {"branch": {"side": "long-lived", "long_lived": ["v1-release"]}},
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_snapshot_must_not_be_the_pull_request_base(self) -> None:
        broken = policy.deep_merge(self.policy, {"prs": {"base": "v1-release"}})

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_snapshot_shaped_like_a_side_branch_warns(self) -> None:
        warned = policy.deep_merge(
            self.policy, {"branch": {"snapshots": ["feat/archive"]}}
        )

        self.assertTrue(
            any(
                item.key == "branch.snapshots" and "never delete it" in item.message
                for item in policy.validate(warned)
            )
        )

    def test_a_record_shaped_name_does_not_warn(self) -> None:
        self.assertEqual(
            [
                item
                for item in policy.validate(self.policy)
                if item.key == "branch.snapshots"
            ],
            [],
        )

    def test_a_snapshot_branch_accepts_no_work(self) -> None:
        found = checks.check_branch("v1-release", self.policy)

        self.assertTrue(any("snapshot branch" in item.message for item in found))

    def test_an_ordinary_branch_is_still_accepted(self) -> None:
        self.assertEqual(checks.check_branch("feat/thing", self.policy), [])


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class AlignStateTest(unittest.TestCase):
    """A pull-request branch must contain the default branch's head."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))
        self.policy = policy.deep_merge(policy.DEFAULTS, {"prs": {"align": "require"}})
        self.git("switch", "-q", "-c", "feat/thing")

    def git(self, *arguments: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.root), *arguments], check=True, capture_output=True
        )

    def test_a_branch_without_the_default_head_is_a_finding(self) -> None:
        self.git("switch", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "feat: ahead")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-q", "feat/thing")
        found = checks.align_state(self.root, self.policy, "feat/thing")

        self.assertTrue(any(item.key == "prs.align" for item in found))

    def test_a_branch_with_the_default_head_is_clean(self) -> None:
        self.git("switch", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "feat: ahead")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-q", "feat/thing")
        self.git("merge", "-q", "--no-edit", "origin/main")

        self.assertEqual(checks.align_state(self.root, self.policy, "feat/thing"), [])

    def test_off_skips_the_check(self) -> None:
        off = policy.deep_merge(self.policy, {"prs": {"align": "off"}})

        self.assertEqual(checks.align_state(self.root, off, "feat/thing"), [])

    def test_the_default_and_snapshot_branches_are_skipped(self) -> None:
        snapshot = policy.deep_merge(
            self.policy, {"branch": {"snapshots": ["v1-release"]}}
        )

        self.assertEqual(checks.align_state(self.root, snapshot, "main"), [])
        self.assertEqual(checks.align_state(self.root, snapshot, "v1-release"), [])

    def test_align_must_be_two_values(self) -> None:
        broken = policy.deep_merge(self.policy, {"prs": {"align": "sometimes"}})

        self.assertTrue(errors(policy.validate(broken)))


class SyncStateTest(unittest.TestCase):
    """A long-lived branch behind the default branch is a finding, not a normal state."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()

        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")

        (self.root / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: initial")
        self.git("branch", "dev")
        self.policy = policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
                "sync": {"after_merge": "fast-forward"},
            },
        )

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit_on(self, branch: str, message: str) -> None:
        self.git("switch", "-q", branch)
        name = f"{branch.replace('/', '-')}.txt"
        (self.root / name).write_text(branch, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", message)

    def test_a_branch_level_with_the_default_is_clean(self) -> None:
        self.assertEqual(checks.sync_state(self.root, self.policy), [])

    def test_a_branch_behind_the_default_is_a_finding(self) -> None:
        self.commit_on("main", "feat: land the merge")

        violations = checks.sync_state(self.root, self.policy)
        self.assertEqual(len(violations), 1)
        self.assertIn("behind", violations[0].message)

    def test_a_branch_ahead_of_the_default_is_clean(self) -> None:
        self.commit_on("dev", "feat: work in progress")

        self.assertEqual(checks.sync_state(self.root, self.policy), [])

    def test_diverged_branches_are_a_finding(self) -> None:
        self.commit_on("main", "feat: land the merge")
        self.commit_on("dev", "feat: work in progress")

        violations = checks.sync_state(self.root, self.policy)
        self.assertEqual(len(violations), 1)
        self.assertIn("diverged", violations[0].message)

    def test_a_custom_remote_is_used(self) -> None:
        self.git("commit", "-q", "--allow-empty", "-m", "feat: ahead")
        self.git("update-ref", "refs/remotes/upstream/main", "HEAD")
        self.git("reset", "-q", "--hard", "HEAD~1")

        default_found = checks.sync_state(self.root, self.policy)

        self.policy["branch"]["remote"] = "upstream"
        upstream_found = checks.sync_state(self.root, self.policy)

        self.assertEqual(default_found, [])
        self.assertTrue(any("behind 'main'" in item.message for item in upstream_found))

    def test_reset_advice_checks_the_content_first(self) -> None:
        self.policy["sync"]["after_merge"] = "reset"
        self.git("switch", "-q", "dev")

        (self.root / "b.txt").write_text("b", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: b")

        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--squash", "dev")
        self.git("commit", "-q", "-m", "feat: squashed")

        safe = checks.sync_state(self.root, self.policy)
        self.assertIn("reset 'dev' to 'main'", safe[0].message)

        self.git("switch", "-q", "dev")
        (self.root / "c.txt").write_text("c", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: new work")

        self.git("switch", "-q", "main")
        unsafe = checks.sync_state(self.root, self.policy)

        self.assertIn("holds content", unsafe[0].message)
        self.assertNotIn("reset 'dev' to 'main'", unsafe[0].message)

    def test_reset_mode_warns_about_unshared_content(self) -> None:
        self.policy["sync"]["after_merge"] = "reset"
        self.git("switch", "-q", "dev")

        (self.root / "b.txt").write_text("b", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: b")

        self.git("switch", "-q", "main")
        (self.root / "c.txt").write_text("c", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: c")

        found = checks.sync_state(self.root, self.policy)

        self.assertTrue(any("holds content" in item.message for item in found))

    def test_after_merge_none_is_not_enforced(self) -> None:
        self.commit_on("main", "feat: land the merge")
        relaxed = policy.deep_merge(self.policy, {"sync": {"after_merge": "none"}})

        self.assertEqual(checks.sync_state(self.root, relaxed), [])

    def test_a_short_lived_side_is_not_checked(self) -> None:
        self.commit_on("main", "feat: land the merge")
        short = policy.deep_merge(self.policy, {"branch": {"side": "short-lived"}})

        self.assertEqual(checks.sync_state(self.root, short), [])

    def test_the_cli_flag_exits_one_on_a_lagging_branch(self) -> None:
        self.commit_on("main", "feat: land the merge")
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            '[branch]\nside = "long-lived"\nlong_lived = ["dev"]\n'
            '\n[sync]\nafter_merge = "fast-forward"\n',
            encoding="utf-8",
        )

        with contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--root", str(self.root), "check", "--sync"])

        self.assertEqual(code, 1)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class SyncExemptionTest(unittest.TestCase):
    """A long-lived branch named in sync.exempt is not reported."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))
        self.git("branch", "dev")
        self.git("commit", "-q", "--allow-empty", "-m", "feat: ahead")
        self.policy = policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
                "sync": {"after_merge": "fast-forward"},
            },
        )

    def git(self, *arguments: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.root), *arguments], check=True, capture_output=True
        )

    def test_an_exempt_branch_is_not_reported(self) -> None:
        found = checks.sync_state(self.root, self.policy)
        self.assertTrue(any("behind" in item.message for item in found))

        self.policy["sync"]["exempt"] = ["dev"]
        self.assertEqual(checks.sync_state(self.root, self.policy), [])


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class NewRangeTest(unittest.TestCase):
    """--new checks the commits the default branch lacks."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))

    def git(self, *arguments: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.root), *arguments], check=True, capture_output=True
        )

    def run_check(self, *extra: str) -> tuple[int, str, str]:
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "check", *extra])

        return code, output.getvalue(), errors.getvalue()

    def test_new_checks_only_the_branch_commits(self) -> None:
        self.git("switch", "-q", "-c", "feat/new")
        self.git(
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "feat: x.",
            "-m",
            "Why: y.\nVerification: z.",
        )

        code, output, _ = self.run_check("--new")

        self.assertEqual(code, 0)
        self.assertIn("checked 1 commit(s)", output)

    def test_new_on_the_trunk_checks_nothing(self) -> None:
        code, output, _ = self.run_check("--new")

        self.assertEqual(code, 0)
        self.assertIn("checked 0 commit(s)", output)

    def test_new_combines_with_neither_commit_nor_message(self) -> None:
        code, _, errors = self.run_check("--new", "--commit", "HEAD")

        self.assertEqual(code, 2)
        self.assertIn("--new combines", errors)


class RangeCheckTest(unittest.TestCase):
    """A range judges every commit it names, and nothing outside it."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()

        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")

        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            "[commits]\nbody_required = []\n", encoding="utf-8"
        )

        self.first = self.commit("feat: first")
        self.bad = self.commit("not a conventional message")
        self.third = self.commit("feat: third")

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

        return self.git("rev-parse", "--short", "HEAD").strip()

    def check(self, revision: str, *extra: str) -> tuple[int, str, str]:
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "check", "--commit", revision, *extra])

        return code, output.getvalue(), errors.getvalue()

    def test_a_bad_commit_inside_the_range_is_named(self) -> None:
        code, output, _ = self.check(f"{self.first}..HEAD")

        self.assertEqual(code, 1)
        self.assertIn(self.bad, output)
        self.assertIn("commit.subject", output)

    def test_a_bad_commit_outside_the_range_is_not_reported(self) -> None:
        code, output, _ = self.check(f"{self.bad}..HEAD")

        self.assertEqual(code, 0)
        self.assertIn("no violations", output)

    def test_an_empty_range_is_clean(self) -> None:
        code, output, _ = self.check("HEAD..HEAD")

        self.assertEqual(code, 0)
        self.assertIn("checked 0 commit(s)", output)
        self.assertIn("no violations", output)

    def test_a_range_reports_its_count(self) -> None:
        _, output, _ = self.check(f"{self.first}..HEAD")

        self.assertIn("checked 2 commit(s)", output)

    def test_a_single_revision_reports_one(self) -> None:
        _, output, _ = self.check(self.bad)

        self.assertIn("checked 1 commit(s)", output)

    def test_a_triple_dot_is_rejected(self) -> None:
        code, _, _ = self.check(f"{self.first}...HEAD")

        self.assertEqual(code, 2)

    def test_an_unreadable_base_exits_two(self) -> None:
        code, _, _ = self.check("nope..HEAD")

        self.assertEqual(code, 2)

    def test_json_carries_the_commit_and_the_count(self) -> None:
        _, output, _ = self.check(f"{self.first}..HEAD", "--json")
        payload = json.loads(output)

        self.assertEqual(payload["violations"][0]["commit"], self.bad)
        self.assertEqual(payload["checked"], 2)

    def test_a_run_without_a_commit_has_no_count(self) -> None:
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            cli.main(["--root", str(self.root), "check", "--branch", "feat/x", "--json"])

        self.assertNotIn("checked", json.loads(output.getvalue()))

    def test_a_single_revision_is_unchanged(self) -> None:
        code, output, _ = self.check(self.bad)

        self.assertEqual(code, 1)
        self.assertIn("commit.subject", output)

    def test_a_shallow_clone_hints_at_the_fetch_depth(self) -> None:
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        shallow = Path(clone.name) / "shallow"
        subprocess.run(
            ["git", "clone", "--quiet", "--depth", "1", self.root.as_uri(), str(shallow)],
            check=True,
            capture_output=True,
        )

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ) as errors:
            code = cli.main(["--root", str(shallow), "check", "--commit", f"{self.first}..HEAD"])

        self.assertEqual(code, 2)
        self.assertIn("fetch-depth: 0", errors.getvalue())

    def test_a_full_clone_does_not_hint_at_the_fetch_depth(self) -> None:
        code, _, errors = self.check("nope..HEAD")

        self.assertEqual(code, 2)
        self.assertNotIn("fetch-depth", errors)

    def test_range_commits_marks_the_merge(self) -> None:
        self.git("switch", "-q", "-c", "feat/x")
        self.commit("feat: work")
        self.git("switch", "-q", "main")
        self.git("merge", "--no-ff", "feat/x", "-m", "Merge branch 'feat/x' into main")

        entries = checks.range_commits(self.root, f"{self.first}..HEAD")
        merged = [entry for entry in entries if entry[2]]

        self.assertEqual(len(merged), 1)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class RangeAuthorsTest(unittest.TestCase):
    """The authors a squash must credit, minus the person squashing."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))
        subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "feat: by another.",
                "--author",
                "A Person <a@example.com>",
            ],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", "feat: by me."],
            check=True,
        )

    def test_the_squasher_is_not_their_own_coauthor(self) -> None:
        authors = checks.range_authors(self.root, "HEAD~2..HEAD")

        self.assertEqual(authors, ["A Person <a@example.com>"])


class UnbornHeadTest(unittest.TestCase):
    """A repository with no commit has nothing to check, not a traceback."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        subprocess.run(["git", "-C", str(self.root), "init", "-q", "-b", "main"], check=True)
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            'contour = 1\n[branch]\nside = "none"\n\n[commits]\n'
            "allow_direct_to_default = true\nallow_pr_to_default = false\n",
            encoding="utf-8",
        )

    def run_check(self, *extra: str) -> tuple[int, str, str]:
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "check", *extra])

        return code, output.getvalue(), errors.getvalue()

    def test_current_is_clean_without_a_commit(self) -> None:
        code, output, errors = self.run_check("--current")

        self.assertEqual(code, 0)
        self.assertIn("checked 0 commit(s)", output)
        self.assertNotIn("Traceback", errors)

    def test_an_explicit_head_is_still_an_error(self) -> None:
        code, _, errors = self.run_check("--commit", "HEAD")

        self.assertEqual(code, 2)
        self.assertIn("cannot read HEAD", errors)
        self.assertNotIn("Traceback", errors)


class PolicyRefTest(unittest.TestCase):
    """A check in CI reads the policy from the base commit, not the branch."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()

        subprocess.run(["git", "-C", str(self.root), "init", "-q", "-b", "main"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "Test"], check=True
        )

        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            "[commits]\nsubject_max = 72\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-q", "-m", "feat: policy."], check=True
        )

        # The branch relaxes the policy; the base commit still holds the strict one.
        (self.root / ".contour" / "policy.toml").write_text("[foo]\nbar = 1\n", encoding="utf-8")

    def run_check(self, *extra: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(["--root", str(self.root), "check", *extra])

    def test_the_working_tree_is_read_by_default(self) -> None:
        self.assertEqual(self.run_check(), 2)

    def test_the_ref_wins_over_the_working_tree(self) -> None:
        self.assertEqual(self.run_check("--policy-ref", "HEAD"), 0)

    def test_an_unknown_ref_exits_two(self) -> None:
        self.assertEqual(self.run_check("--policy-ref", "nope"), 2)

    def test_a_revision_without_a_policy_uses_the_working_tree(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()

            subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
            subprocess.run(
                ["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Test"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "--allow-empty", "-m", "seed"],
                check=True,
            )

            (root / ".contour").mkdir()
            (root / ".contour" / "policy.toml").write_text(
                '[branch]\nside = "long-lived"\nlong_lived = ["dev"]\n', encoding="utf-8"
            )
            errors = io.StringIO()

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                code = cli.main(
                    ["--root", str(root), "check", "--policy-ref", "HEAD", "--branch", "dev"]
                )

        self.assertEqual(code, 0)
        self.assertIn("using the working tree", errors.getvalue())

    def test_a_revision_without_a_policy_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()

            subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
            subprocess.run(
                ["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Test"], check=True
            )

            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "--allow-empty", "-m", "seed"],
                check=True,
            )
            errors = io.StringIO()

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                code = cli.main(["--root", str(root), "check", "--policy-ref", "HEAD"])

        self.assertEqual(code, 0)
        self.assertIn("using built-in defaults", errors.getvalue())


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class StrictAdoptionTest(unittest.TestCase):
    """The adoption warning does not become a failure under --strict."""

    def test_strict_keeps_the_adoption_clean(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
            subprocess.run(
                ["git", "-C", str(root), "config", "user.email", "test@example.com"],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Test"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "--allow-empty", "-m", "seed"],
                check=True,
            )

            (root / ".contour").mkdir()
            (root / ".contour" / "policy.toml").write_text(
                '[branch]\nside = "long-lived"\nlong_lived = ["dev"]\n',
                encoding="utf-8",
            )
            errors_io = io.StringIO()

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                errors_io
            ):
                code = cli.main(
                    [
                        "--root",
                        str(root),
                        "check",
                        "--policy-ref",
                        "HEAD",
                        "--branch",
                        "dev",
                        "--strict",
                    ]
                )

        self.assertEqual(code, 0)
        self.assertIn("using the working tree", errors_io.getvalue())


class AdoptionFixTest(unittest.TestCase):
    """Temporary branches, sync exemptions, a closed pipe and the strict adoption."""

    def temporary_policy(self) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {
                    "side": "long-lived",
                    "long_lived": ["dev"],
                    "temporary": "forbid",
                }
            },
        )

    def test_a_temporary_branch_is_refused(self) -> None:
        found = checks.check_branch("feat/thing", self.temporary_policy())

        self.assertTrue(any("branch.temporary" in item.message for item in found))

    def test_a_long_lived_branch_is_still_accepted(self) -> None:
        self.assertEqual(checks.check_branch("dev", self.temporary_policy()), [])

    def test_temporary_warns_outside_a_long_lived_side(self) -> None:
        warned = policy.deep_merge(
            policy.DEFAULTS, {"branch": {"temporary": "forbid"}}
        )

        self.assertTrue(
            any(
                item.key == "branch.temporary" and item.level == "warning"
                for item in policy.validate(warned)
            )
        )

    def test_a_sync_exemption_must_be_a_long_lived_branch(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
                "sync": {"exempt": ["other"]},
            },
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_closed_pipe_returns_zero(self) -> None:
        with mock.patch("contour.cli.cmd_show", side_effect=BrokenPipeError):
            code = cli.main(["show"])

        self.assertEqual(code, 0)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class SquashLandingCliTest(unittest.TestCase):
    """The suffix is exempt only for a commit the default branch contains."""

    def test_only_a_landed_commit_is_exempt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = make_git_repo(Path(temporary))
            (root / ".contour" / "policy.toml").write_text(
                '[merges]\nmethod = "squash"\nmessage_subject = "{title}"\n'
                "[commits]\nsubject_max = 20\nbody_required = []\n",
                encoding="utf-8",
            )
            message = "feat: " + "a" * 13 + ". (#12)"

            def run(*args: str) -> None:
                subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

            def judge() -> int:
                command = [sys.executable, "-m", "contour", "check", "--commit", "HEAD"]
                environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

                return subprocess.run(
                    command, cwd=root, env=environment, capture_output=True, check=False
                ).returncode

            run("switch", "-q", "-c", "feat/x")
            run("commit", "-q", "--allow-empty", "-m", message)
            self.assertEqual(judge(), 1)

            run("switch", "-q", "main")
            run("update-ref", "refs/remotes/origin/main", "HEAD")
            run("merge", "-q", "--ff-only", "feat/x")
            self.assertEqual(judge(), 0)


if __name__ == "__main__":
    unittest.main()
