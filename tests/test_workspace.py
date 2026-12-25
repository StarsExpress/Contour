"""Tests for the detached workspace and the archive."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import archive, cli, policy, work  # noqa: E402
from support import errors, make_git_repo  # noqa: E402


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class WorkTest(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))
        self.policy = policy.load(self.root)

    def git(self, *arguments: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.root), *arguments], check=True, capture_output=True
        )

    def test_start_requires_detached_mode(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            local = make_git_repo(Path(holder), mode="in-repo")
            with self.assertRaises(work.WorkError):
                work.start(local, policy.load(local))

    def test_start_unpacks_the_base_commit_and_ignores_the_workspace(self) -> None:
        target = work.start(self.root, self.policy)

        self.assertEqual((target / "src" / "a.txt").read_text(encoding="utf-8"), "alpha\n")
        state = work.read_state(self.root)
        self.assertEqual(len(state["base_commit"]), 40)
        excluded = (self.root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertIn("/.contour/work/", excluded.splitlines())
        self.assertFalse((self.root / ".gitignore").exists())

    def test_a_tracked_dotfile_survives_and_a_symlink_is_left_alone(self) -> None:
        (self.root / ".env.example").write_text("A=1\n", encoding="utf-8")
        (self.root / "link.txt").symlink_to("src/a.txt")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "chore: add files.")

        target = work.start(self.root, self.policy)

        self.assertTrue((target / ".env.example").is_file())
        self.assertEqual(work.plan(self.root, self.policy).changes, [])

    def test_a_commit_after_start_does_not_look_like_a_change(self) -> None:
        work.start(self.root, self.policy)
        (self.root / "src" / "a.txt").write_text("alpha committed\n", encoding="utf-8")
        self.git("commit", "-qam", "feat: change alpha.")

        self.assertEqual(work.plan(self.root, self.policy).changes, [])

    def test_start_refuses_an_unmarked_directory(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            target = Path(holder) / "staging"
            target.mkdir()
            (target / "notes.txt").write_text("mine\n", encoding="utf-8")
            self.policy["work"]["dir"] = str(target)

            with self.assertRaises(work.WorkError):
                work.start(self.root, self.policy)

            self.assertTrue((target / "notes.txt").is_file())

    def test_mirror_lists_what_it_removes(self) -> None:
        work.start(self.root, self.policy)
        (self.root / "scratch.txt").write_text("temporary\n", encoding="utf-8")

        kinds = {
            change.path: change.kind
            for change in work.plan(self.root, self.policy, mirror=True).changes
        }

        self.assertEqual(kinds.get("scratch.txt"), "removed")

    def test_apply_keeps_the_executable_bit(self) -> None:
        target = work.start(self.root, self.policy)
        script = target / "run.sh"
        script.write_text("#!/bin/sh\n", encoding="utf-8")
        script.chmod(0o755)

        work.apply(self.root, self.policy)

        self.assertTrue(os.access(self.root / "run.sh", os.X_OK))

    def test_the_state_file_is_not_in_the_repository(self) -> None:
        work.start(self.root, self.policy)
        status = subprocess.run(
            ["git", "-C", str(self.root), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

        self.assertTrue(work.state_path(self.root).is_file())
        self.assertFalse((self.root / ".contour" / "work-state.json").exists())
        self.assertNotIn("work-state", status)

    def test_status_classifies_every_kind(self) -> None:
        target = work.start(self.root, self.policy)
        (target / "src" / "a.txt").write_text("alpha changed\n", encoding="utf-8")
        (target / "src" / "c.txt").write_text("gamma\n", encoding="utf-8")
        (target / "src" / "b.txt").unlink()

        current = work.plan(self.root, self.policy)
        kinds = {change.path: change.kind for change in current.changes}

        self.assertEqual(kinds["src/a.txt"], "modified")
        self.assertEqual(kinds["src/b.txt"], "deleted")
        self.assertEqual(kinds["src/c.txt"], "added")
        self.assertEqual(current.conflicts, [])

    def test_apply_refuses_without_confirmation(self) -> None:
        target = work.start(self.root, self.policy)
        (target / "src" / "a.txt").write_text("alpha changed\n", encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--root", str(self.root), "work", "apply"])

        self.assertEqual(code, 3)
        self.assertEqual((self.root / "src" / "a.txt").read_text(encoding="utf-8"), "alpha\n")

    def test_apply_writes_the_workspace_onto_the_repository(self) -> None:
        target = work.start(self.root, self.policy)
        (target / "src" / "a.txt").write_text("alpha changed\n", encoding="utf-8")
        (target / "src" / "c.txt").write_text("gamma\n", encoding="utf-8")
        (target / "src" / "b.txt").unlink()

        work.apply(self.root, self.policy)

        text_a = (self.root / "src" / "a.txt").read_text(encoding="utf-8")
        text_c = (self.root / "src" / "c.txt").read_text(encoding="utf-8")

        self.assertEqual(text_a, "alpha changed\n")
        self.assertEqual(text_c, "gamma\n")
        self.assertFalse((self.root / "src" / "b.txt").exists())

    def test_apply_skips_a_file_the_human_changed(self) -> None:
        target = work.start(self.root, self.policy)
        (target / "src" / "a.txt").write_text("alpha changed\n", encoding="utf-8")
        (self.root / "src" / "a.txt").write_text("human edit\n", encoding="utf-8")

        current = work.apply(self.root, self.policy)

        self.assertEqual([change.path for change in current.conflicts], ["src/a.txt"])
        self.assertEqual((self.root / "src" / "a.txt").read_text(encoding="utf-8"), "human edit\n")


    def test_start_writes_to_an_external_directory(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            external = Path(holder) / "staging"
            self.policy["work"]["dir"] = str(external)

            target = work.start(self.root, self.policy)

            self.assertEqual(target, external)
            self.assertTrue((external / "src" / "a.txt").is_file())
            self.assertFalse((self.root / ".gitignore").exists())

            (external / "src" / "a.txt").write_text("alpha external\n", encoding="utf-8")
            work.apply(self.root, self.policy)

            self.assertEqual(
                (self.root / "src" / "a.txt").read_text(encoding="utf-8"),
                "alpha external\n",
            )

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores permissions")
    def test_start_reports_the_profile_grant_when_the_sandbox_denies_it(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            blocked = Path(holder) / "blocked"
            blocked.mkdir()
            blocked.chmod(0o500)
            self.policy["work"]["dir"] = str(blocked / "staging")

            try:
                with self.assertRaises(work.WorkError) as raised:
                    work.start(self.root, self.policy)

            finally:
                blocked.chmod(0o700)

            self.assertIn("additionalWritableRoots", str(raised.exception))

    def test_discard_uses_the_recorded_directory(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            external = Path(holder) / "staging"
            self.policy["work"]["dir"] = str(external)
            work.start(self.root, self.policy)

            self.policy["work"]["dir"] = str(Path(holder) / "another")
            work.discard(self.root, self.policy)

            self.assertFalse(external.exists())

    def test_mirror_removes_untracked_files_but_keeps_contour_files(self) -> None:
        work.start(self.root, self.policy)
        (self.root / "scratch.txt").write_text("temporary\n", encoding="utf-8")

        work.apply(self.root, self.policy, mirror=True)

        self.assertFalse((self.root / "scratch.txt").exists())
        self.assertTrue((self.root / ".contour" / "policy.toml").is_file())
        self.assertTrue((self.root / ".git" / "info" / "exclude").is_file())

    def test_discard_removes_the_workspace_and_leaves_the_repository(self) -> None:
        target = work.start(self.root, self.policy)
        (target / "src" / "a.txt").write_text("alpha changed\n", encoding="utf-8")

        work.discard(self.root, self.policy)

        self.assertFalse(target.exists())
        self.assertIsNone(work.read_state(self.root))
        self.assertEqual((self.root / "src" / "a.txt").read_text(encoding="utf-8"), "alpha\n")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class ArchiveTest(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)

        self.holder = Path(holder.name)
        self.root = make_git_repo(self.holder / "repo")
        self.target = self.holder / "snapshot"
        self.policy = policy.load(self.root)
        self.policy["archive"] = {"enabled": True, "dir": str(self.target), "events": ["commit"]}

    def test_sync_writes_the_branch_without_git(self) -> None:
        result = archive.sync(self.root, self.policy)

        self.assertEqual(result.written, 2)
        self.assertEqual(result.branch, "main")
        self.assertTrue((self.target / "src" / "a.txt").is_file())
        self.assertFalse((self.target / ".git").exists())

    def test_sync_clears_stale_files_first(self) -> None:
        self.target.mkdir(parents=True)
        work.mark(self.target)
        (self.target / "stale.txt").write_text("old\n", encoding="utf-8")

        result = archive.sync(self.root, self.policy)

        self.assertEqual(result.removed, 1)
        self.assertFalse((self.target / "stale.txt").exists())

    def test_status_reports_drift(self) -> None:
        archive.sync(self.root, self.policy)
        self.assertTrue(archive.status(self.root, self.policy).clean)

        (self.target / "src" / "a.txt").write_text("edited\n", encoding="utf-8")
        (self.target / "extra.txt").write_text("extra\n", encoding="utf-8")

        current = archive.status(self.root, self.policy)
        self.assertFalse(current.clean)
        self.assertEqual(current.modified, 1)
        self.assertEqual(current.extra, 1)
        self.assertEqual(current.missing, 0)

    def test_dry_run_changes_nothing(self) -> None:
        self.target.mkdir(parents=True)
        work.mark(self.target)
        (self.target / "stale.txt").write_text("old\n", encoding="utf-8")

        result = archive.sync(self.root, self.policy, dry_run=True)

        self.assertEqual(result.removed, 1)
        self.assertTrue((self.target / "stale.txt").exists())

    def test_disabled_archive_refuses_to_sync(self) -> None:
        self.policy["archive"]["enabled"] = False
        with self.assertRaises(work.WorkError):
            archive.sync(self.root, self.policy)

    def test_refuses_an_unmarked_directory(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "notes.txt").write_text("mine\n", encoding="utf-8")

        with self.assertRaises(work.WorkError):
            archive.sync(self.root, self.policy)

        self.assertTrue((self.target / "notes.txt").is_file())

    def test_refuses_to_clear_the_repository_itself(self) -> None:
        self.policy["archive"]["dir"] = str(self.root)
        with self.assertRaises(work.WorkError):
            archive.sync(self.root, self.policy)

    def test_refuses_to_clear_a_directory_that_contains_the_repository(self) -> None:
        self.policy["archive"]["dir"] = str(self.holder)
        with self.assertRaises(work.WorkError):
            archive.sync(self.root, self.policy)

    def test_policy_rejects_an_enabled_archive_without_a_directory(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"archive": {"enabled": True}})
        self.assertTrue(errors(policy.validate(broken)))

    def test_policy_rejects_an_unknown_event(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"archive": {"events": ["push"]}})
        self.assertTrue(errors(policy.validate(broken)))


if __name__ == "__main__":
    unittest.main()
