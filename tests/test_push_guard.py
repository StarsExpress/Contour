"""Tests for the review push guard's count: what counts, what resets, and what is left alone.

Every case builds a real repository with a bare remote, so git's reflog decides the count exactly
as it would in a session. `gh` is a small stand-in on `PATH` that prints the open pull requests the
test wrote, which makes "had an open pull request" a fact of the fixture rather than a mock.
"""

from __future__ import annotations

import datetime
import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contour import push_guard  # noqa: E402

POLICY = "contour = 1\n\n[prs]\nmax_pushes_per_request = 1\n"
GH_STUB = f"""#!{sys.executable}
import json, os, sys

with open(os.environ["GH_JSON_FILE"], encoding="utf-8") as source:
    items = json.load(source)


def value(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


head = value("--head", None)
matching = [item for item in items if head in (None, item["headRefName"])]
print(json.dumps(matching[: int(value("--limit", 30))]))
"""


class GuardCase(unittest.TestCase):
    """One repository with a bare remote, a `feat` branch, and a controllable `gh`."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()

        self.remote = self.root / "remote.git"
        self.repo = self.root / "repo"
        self.state = self.root / "state"
        self.gh_file = self.root / "gh.json"
        self.patch_environment()
        self.open_pull_requests([("feat", "main")])

        self.git_init(self.remote, bare=True)
        self.git_init(self.repo)
        self.seed_files()

        self.git("add", "-A")
        self.git("commit", "-q", "-m", "seed")
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "-u", "origin", "main")

        self.git("switch", "-q", "-c", "feat")
        (self.repo / "src" / "a.txt").write_text("feature\nbase\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "feature")
        self.git("push", "-q", "-u", "origin", "feat")

    def patch_environment(self) -> None:
        """Put the stub `gh` first on PATH and keep the state out of the home directory."""
        stub = self.root / "bin" / "gh"
        stub.parent.mkdir()
        stub.write_text(GH_STUB, encoding="utf-8")
        stub.chmod(0o755)

        environment = mock.patch.dict(
            os.environ,
            {
                "CONTOUR_PUSH_GUARD_STATE_DIR": str(self.state),
                "GH_JSON_FILE": str(self.gh_file),
                "PATH": f"{stub.parent}:{os.environ['PATH']}",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)

    def seed_files(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "src" / "a.txt").write_text("alpha\nbase\n", encoding="utf-8")
        (self.repo / "src" / "b.txt").write_text("beta\n", encoding="utf-8")
        (self.repo / ".contour").mkdir()
        (self.repo / ".contour" / "policy.toml").write_text(POLICY, encoding="utf-8")

    def git_init(self, directory: Path, *, bare: bool = False) -> None:
        command = ["git", "init", "-q"]
        if bare:
            command.append("--bare")

        else:
            command.extend(["-b", "main"])

        subprocess.run([*command, str(directory)], check=True, capture_output=True)

        if bare:
            return

        self.run_git(directory, "config", "user.email", "test@example.com")
        self.run_git(directory, "config", "user.name", "Test")

    def run_git(self, directory: Path, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(directory), *arguments],
            capture_output=True,
            text=True,
            check=False,
        )

    def git(self, *arguments: str) -> subprocess.CompletedProcess:
        completed = self.run_git(self.repo, *arguments)

        if completed.returncode != 0:
            raise AssertionError(completed.stderr)

        return completed

    def shell(self, command: str) -> None:
        """Run a command the way a harness would, from the repository."""
        completed = subprocess.run(
            command, shell=True, cwd=str(self.repo), capture_output=True, text=True
        )

        if completed.returncode != 0:
            raise AssertionError(completed.stderr)

    def open_pull_requests(
        self, pairs: list[tuple[str, str]], created: str = "2000-01-01T00:00:00Z"
    ) -> None:
        payload = [
            {"headRefName": head, "baseRefName": base, "createdAt": created}
            for head, base in pairs
        ]
        self.gh_file.write_text(json.dumps(payload), encoding="utf-8")

    def payload(self, command: str | None = None, **extra: object) -> dict:
        event: dict[str, object] = {"session_id": "s1", "cwd": str(self.repo), **extra}

        if command is not None:
            event["tool_input"] = {"command": command}

        return event

    def event_at(
        self, directory: Path, command: str | None = None, prompt: str | None = None
    ) -> dict:
        """One payload for another checkout; the helper's own repo stays the default."""
        event: dict[str, object] = {"session_id": "s1", "cwd": str(directory)}

        if command is not None:
            event["tool_input"] = {"command": command}

        if prompt is not None:
            event["prompt"] = prompt

        return event

    def send(self, kind: str, event: dict) -> None:
        push_guard.run(kind, event)

    def prompt(self, text: str = "go") -> None:
        self.send("prompt", self.payload(prompt=text))

    def pre(self, command: str = "git push", **extra: object) -> None:
        self.send("pre", self.payload(command, **extra))

    def post(self, command: str = "git push", **extra: object) -> None:
        self.send("post", self.payload(command, **extra))

    def count(self) -> int:
        files = sorted(self.state.glob("*.json"))

        if not files:
            return 0

        return int(json.loads(files[0].read_text(encoding="utf-8"))["count"])

    def saved_state(self) -> dict:
        """The one state file the session writes, read back for its count and cursors."""
        files = sorted(self.state.glob("*.json"))
        self.assertTrue(files)

        return json.loads(files[0].read_text(encoding="utf-8"))

    def commit(self, name: str, message: str = "change") -> None:
        (self.repo / "src" / name).write_text(f"{message}\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def push(self, *arguments: str) -> None:
        self.git("push", "-q", *arguments)

    def clone(self, branch: str, name: str = "clone") -> Path:
        """A clone of the remote on *branch*, with a local identity so it can commit."""
        clone = self.root / name
        subprocess.run(
            ["git", "clone", "-q", "-b", branch, str(self.remote), str(clone)],
            check=True,
            capture_output=True,
        )
        self.run_git(clone, "config", "user.email", "test@example.com")
        self.run_git(clone, "config", "user.name", "Test")

        return clone

    def sign_tip(self, branch: str) -> None:
        """Rewrite *branch*'s tip with the ``gpgsig`` header a signed commit carries."""
        raw = subprocess.run(
            ["git", "-C", str(self.repo), "cat-file", "commit", branch],
            capture_output=True,
            check=True,
        ).stdout
        headers, _, body = raw.partition(b"\n\n")
        headers += (
            b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n ZmFrZQ==\n"
            b" -----END PGP SIGNATURE-----"
        )
        signed = subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "-t", "commit", "-w", "--stdin"],
            input=headers + b"\n\n" + body,
            capture_output=True,
            check=True,
        ).stdout.strip()

        self.git("update-ref", f"refs/heads/{branch}", signed.decode("ascii"))

    def rebase_onto_a_new_main(self) -> None:
        """Advance main, then replay feat onto it: the clean rebase the count treats as 0."""
        self.git("switch", "-q", "main")
        (self.repo / "src" / "b.txt").write_text("main\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "main change")
        self.git("push", "-q")

        self.git("switch", "-q", "feat")
        self.git("rebase", "-q", "origin/main")

    def rename_a_file_on_main(self) -> None:
        """Rename the file the branch edits, on main, and push it."""
        self.git("switch", "-q", "main")
        self.git("mv", "src/a.txt", "src/renamed.txt")
        self.git("commit", "-q", "-m", "rename a")
        self.git("push", "-q")

        self.git("switch", "-q", "feat")

    def count_one_push(self, action: Callable[[], None], *, expected: int = 1) -> int:
        """Prompt, note the pull requests, run the action and its push, then settle."""
        self.prompt()
        self.pre()
        self.assertEqual(self.count(), 0)

        action()
        self.git("push", "-q", "--force-with-lease")
        self.post()

        return self.count()


class CountTest(GuardCase):
    """What adds one: new commits of the branch's own, one per push."""

    def test_one_push_of_three_commits_counts_one(self) -> None:
        def action() -> None:
            for index in range(3):
                self.commit(f"c{index}.txt", f"change {index}")

        self.assertEqual(self.count_one_push(action), 1)

    def test_a_reword_counts_one(self) -> None:
        def action() -> None:
            self.commit("c1.txt", "first")
            self.push()
            self.post()
            self.git("commit", "-q", "--amend", "-m", "renamed")

        self.assertEqual(self.count_one_push(action), 2)

    def test_a_content_amend_counts_one(self) -> None:
        def action() -> None:
            self.commit("c1.txt", "first")
            self.push()
            self.post()
            (self.repo / "src" / "c1.txt").write_text("other\n", encoding="utf-8")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def test_a_whitespace_only_amend_counts_one(self) -> None:
        def action() -> None:
            self.commit("c1.txt", "first")
            self.push()
            self.post()
            (self.repo / "src" / "c1.txt").write_text("first\n\n", encoding="utf-8")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def test_a_crlf_amend_counts_one(self) -> None:
        def action() -> None:
            target = self.repo / "src" / "crlf.txt"
            target.write_bytes(b"line\n")
            self.git("add", "-A")

            self.git("commit", "-q", "-m", "crlf")
            self.push()
            self.post()
            target.write_bytes(b"line\r\n")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def test_a_non_utf8_amend_counts_one(self) -> None:
        def action() -> None:
            target = self.repo / "src" / "bytes.txt"
            target.write_bytes(b"caf\xe9\n")
            self.git("add", "-A")

            self.git("commit", "-q", "-m", "bytes")
            self.push()
            self.post()
            target.write_bytes(b"caf\xe8\n")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def test_a_binary_amend_counts_one(self) -> None:
        def action() -> None:
            binary = self.repo / "src" / "blob.bin"
            binary.write_bytes(b"\x00\x01\x02")
            self.git("add", "-A")

            self.git("commit", "-q", "-m", "binary")
            self.push()
            self.post()
            binary.write_bytes(b"\x00\x01\x03")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def test_an_empty_commit_counts_one(self) -> None:
        def action() -> None:
            self.git("commit", "-q", "--allow-empty", "-m", "empty")

        self.assertEqual(self.count_one_push(action), 1)

    def test_an_amend_that_only_moves_a_line_counts_one(self) -> None:
        target = self.repo / "src" / "move.txt"
        target.write_text("a\na\na\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "move seed")

        def action() -> None:
            target.write_text("a\nNEW\na\na\n", encoding="utf-8")
            self.git("commit", "-q", "-am", "move")
            self.push()
            self.post()
            target.write_text("a\na\na\nNEW\n", encoding="utf-8")
            self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.assertEqual(self.count_one_push(action), 2)

    def rebase_through_a_conflict(self, resolution: str) -> int:
        """Append on both sides at the same spot, rebase, keep *resolution*, and push."""
        self.git("switch", "-q", "main")
        (self.repo / "src" / "b.txt").write_text("beta\ntheirs\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "theirs")
        self.git("push", "-q")
        self.git("switch", "-q", "feat")

        (self.repo / "src" / "b.txt").write_text("beta\nmine\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "mine")
        self.push()
        self.prompt()
        self.pre()

        conflicted = self.run_git(self.repo, "rebase", "-q", "origin/main")
        self.assertNotEqual(conflicted.returncode, 0)
        (self.repo / "src" / "b.txt").write_text(resolution, encoding="utf-8")
        self.git("add", "-A")

        with mock.patch.dict(os.environ, {"GIT_EDITOR": "true"}):
            self.git("rebase", "--continue")

        self.push("--force-with-lease")
        self.post()

        return self.count()

    def test_a_conflict_that_keeps_the_commits_own_change_counts_zero(self) -> None:
        self.assertEqual(self.rebase_through_a_conflict("beta\ntheirs\nmine\n"), 0)

    def test_a_conflict_that_changes_the_commit_counts_one(self) -> None:
        self.assertEqual(self.rebase_through_a_conflict("beta\ntheirs\nmine, fixed\n"), 1)

    def test_a_clean_rebase_counts_zero(self) -> None:
        def action() -> None:
            self.git("switch", "-q", "main")
            (self.repo / "src" / "b.txt").write_text("main\n", encoding="utf-8")
            self.git("commit", "-q", "-am", "main change")
            self.git("push", "-q")
            self.git("switch", "-q", "feat")
            self.git("rebase", "-q", "origin/main")

        self.assertEqual(self.count_one_push(action), 0)

    def test_a_rebase_over_an_adjacent_upstream_edit_counts_zero(self) -> None:
        def action() -> None:
            self.git("switch", "-q", "main")
            text = (self.repo / "src" / "a.txt").read_text(encoding="utf-8")
            (self.repo / "src" / "a.txt").write_text(f"{text}upstream\n", encoding="utf-8")

            self.git("commit", "-q", "-am", "adjacent edit")
            self.git("push", "-q")
            self.git("switch", "-q", "feat")
            self.git("rebase", "-q", "origin/main")

        self.assertEqual(self.count_one_push(action), 0)

    def test_a_sync_merge_counts_zero(self) -> None:
        def action() -> None:
            self.git("switch", "-q", "main")
            (self.repo / "src" / "b.txt").write_text("main\n", encoding="utf-8")
            self.git("commit", "-q", "-am", "main change")
            self.git("push", "-q")
            self.git("switch", "-q", "feat")
            self.git("merge", "-q", "--no-edit", "origin/main")

        self.assertEqual(self.count_one_push(action), 0)

    def edit_the_file_the_base_will_rename(self) -> None:
        """Commit an edit to the file the base will rename, push it, and count 1."""
        self.prompt()
        self.pre()

        (self.repo / "src" / "a.txt").write_text("feature\nbase\nedit\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "edit a")
        self.push()
        self.post()

        self.assertEqual(self.count(), 1)

    def test_a_clean_rebase_over_an_upstream_rename_counts_one(self) -> None:
        self.edit_the_file_the_base_will_rename()

        self.rename_a_file_on_main()
        self.git("rebase", "-q", "origin/main")
        self.push("origin", "feat", "--force-with-lease")
        self.post()

        self.assertEqual(self.count(), 2)

    def test_a_sync_merge_over_an_upstream_rename_counts_zero(self) -> None:
        self.edit_the_file_the_base_will_rename()

        self.rename_a_file_on_main()
        self.git("merge", "-q", "--no-edit", "origin/main")
        self.push()
        self.post()

        self.assertEqual(self.count(), 1)

    def test_a_push_to_the_pull_request_base_counts_one(self) -> None:
        self.open_pull_requests([("main", "main"), ("feat", "main")])
        self.prompt()
        self.pre()

        self.git("switch", "-q", "main")
        self.commit("trunk.txt", "trunk")
        self.git("push", "-q")
        self.post()

        self.assertEqual(self.count(), 1)

    def test_a_push_to_a_second_remote_counts_one(self) -> None:
        mirror = self.root / "mirror.git"
        self.git_init(mirror, bare=True)
        self.git("remote", "add", "mirror", str(mirror))

        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push("mirror", "feat")
        self.post()

        self.assertEqual(self.count(), 1)

    def test_a_script_push_after_the_pull_request_opens_counts_one(self) -> None:
        self.open_pull_requests([])
        self.prompt()
        self.pre("git push -u origin HEAD")

        self.commit("open.txt", "open")
        self.shell("git push -q -u origin HEAD")
        self.post("git push -u origin HEAD")
        self.assertEqual(self.count(), 0)

        self.open_pull_requests([("feat", "main")])
        script = self.repo / "deploy.sh"
        script.write_text("#!/bin/sh\ngit push -q\n", encoding="utf-8")
        script.chmod(0o755)

        self.pre("./deploy.sh")
        self.commit("after.txt", "after")
        self.shell("./deploy.sh")
        self.post("./deploy.sh")

        self.assertEqual(self.count(), 1)

    def test_a_script_that_pushes_and_opens_the_pull_request_counts_zero(self) -> None:
        self.open_pull_requests([])
        self.git("switch", "-q", "-c", "fresh")
        self.prompt()
        self.pre()
        self.commit("fresh.txt", "fresh")

        self.shell("git push -q -u origin fresh")
        created = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=60)
        self.open_pull_requests([("fresh", "main")], created=created.isoformat())
        self.post()

        self.assertEqual(self.count(), 0)

    def test_a_range_of_more_than_fifty_commits_counts_one(self) -> None:
        self.prompt()
        self.pre()

        for index in range(51):
            self.commit(f"range{index}.txt", f"range {index}")

        self.push()
        self.post()
        self.assertEqual(self.count(), 1)

        self.rebase_onto_a_new_main()
        self.push("origin", "feat", "--force-with-lease")
        self.post()

        self.assertEqual(self.count(), 2)

    def test_a_signed_rebase_counts_zero_with_show_signature(self) -> None:
        self.git("config", "log.showSignature", "true")
        self.prompt()
        self.pre()

        self.commit("signed.txt", "signed change")
        self.sign_tip("feat")
        self.push("origin", "feat", "--force-with-lease")
        self.post()
        self.assertEqual(self.count(), 1)

        self.rebase_onto_a_new_main()
        self.push("origin", "feat", "--force-with-lease")
        self.post()

        self.assertEqual(self.count(), 1)

    def test_a_fresh_clone_counts_only_its_new_commit(self) -> None:
        clone = self.clone("feat")
        self.send("prompt", self.event_at(clone, prompt="go"))
        self.send("pre", self.event_at(clone, "git push"))

        (clone / "src" / "a.txt").write_text("cloned\n", encoding="utf-8")
        self.run_git(clone, "commit", "-q", "-am", "cloned")
        self.run_git(clone, "push", "-q")

        self.send("post", self.event_at(clone, "git push"))
        self.assertEqual(self.count(), 1)

    def test_two_refs_in_one_command_count_two(self) -> None:
        self.open_pull_requests([("feat", "main"), ("second", "main")])
        self.prompt()
        self.pre("git push origin feat second")

        self.commit("one.txt", "one")
        self.git("switch", "-q", "-c", "second")
        self.commit("two.txt", "two")
        self.git("switch", "-q", "feat")
        self.push("origin", "feat", "second")
        self.post("git push origin feat second")

        self.assertEqual(self.count(), 2)

    def test_two_pushes_moving_one_ref_in_one_command_count_two(self) -> None:
        self.prompt()
        self.pre("git push")
        self.commit("one.txt", "one")
        self.shell("git push -q && git commit -q --allow-empty -m again && git push -q")
        self.post("git push")

        self.assertEqual(self.count(), 2)


class CommandShapeTest(GuardCase):
    """A push counts whatever shape the command has; it is never read by a shell parser."""

    def counted_after(self, action: Callable[[], None]) -> int:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        action()
        self.post()

        return self.count()

    def test_a_push_with_dash_u_to_head_counts(self) -> None:
        self.assertEqual(self.counted_after(lambda: self.shell("git push -u origin HEAD")), 1)

    def test_a_piped_push_counts(self) -> None:
        self.assertEqual(self.counted_after(lambda: self.shell("git push 2>&1 | tail -2")), 1)

    def test_a_subshell_push_counts(self) -> None:
        self.assertEqual(self.counted_after(lambda: self.shell("(git push)")), 1)

    def test_a_timeout_prefixed_push_counts(self) -> None:
        self.assertEqual(self.counted_after(lambda: self.shell("timeout 60 git push")), 1)

    def test_a_push_inside_a_script_counts(self) -> None:
        script = self.repo / "deploy.sh"
        script.write_text("#!/bin/sh\ngit push -q\n", encoding="utf-8")
        script.chmod(0o755)

        self.assertEqual(self.counted_after(lambda: self.shell("./deploy.sh")), 1)

    def test_a_push_followed_by_a_failing_command_counts_without_a_post(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")

        completed = subprocess.run(
            "git push -q && false", shell=True, cwd=str(self.repo), capture_output=True
        )
        self.assertNotEqual(completed.returncode, 0)

        self.pre("true")
        self.assertEqual(self.count(), 1)

    def test_a_forced_push_with_a_plus_counts(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push()
        self.post()

        self.commit("c2.txt", "second")
        self.shell("git push --force origin +feat")
        self.post()

        self.assertEqual(self.count(), 2)


class DenyTest(GuardCase):
    """Once the count has reached the limit, a matching command is judged fail-closed."""

    def spent_the_limit(self) -> None:
        """One counted push, so the next matching command is past the limit."""
        self.prompt()
        self.pre("git push")

        self.commit("c1.txt", "first")
        self.shell("git push")
        self.post()

        self.assertEqual(self.count(), 1)

    def run_guard_with(
        self, event_name: str, payload: dict, *arguments: str
    ) -> subprocess.CompletedProcess:
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "src")

        return subprocess.run(
            [
                sys.executable,
                "-m",
                "contour",
                "hook",
                "push-guard",
                "--event",
                event_name,
                *arguments,
            ],
            cwd=str(self.repo),
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )

    def denied(self, command: str) -> dict:
        """Run a pre event through the CLI and assert the refusal, not any output."""
        completed = self.run_guard_with("pre", self.payload(command))
        self.assertEqual(completed.returncode, 0)
        decision = json.loads(completed.stdout)

        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")

        return decision

    def passed(self, command: str) -> None:
        """Run a pre event through the CLI and assert the guard said nothing."""
        completed = self.run_guard_with("pre", self.payload(command))

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), "")

    def test_a_plain_push_is_denied_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.commit("c2.txt", "second")

        self.denied("git push")

    def test_push_all_is_denied_with_another_pull_request_branch_ahead(self) -> None:
        self.open_pull_requests([("feat", "main"), ("second", "main")])
        self.spent_the_limit()

        self.git("switch", "-q", "-c", "second")
        self.commit("s1.txt", "second one")
        self.push("-u", "origin", "second")
        self.post()
        self.assertEqual(self.count(), 2)

        self.git("switch", "-q", "feat")
        self.commit("c2.txt", "second")
        self.denied("git push --all")

    def test_a_forced_push_is_denied_past_the_limit(self) -> None:
        self.spent_the_limit()
        (self.repo / "src" / "c1.txt").write_text("amended\n", encoding="utf-8")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")

        self.denied("git push -f")
        self.denied("git push --force-with-lease")

    def test_commands_around_a_push_are_denied_past_the_limit(self) -> None:
        self.spent_the_limit()

        for command in (
            "cd src && git push",
            "git switch dev && git push",
            "# fix\ngit push",
            "cat <<< x; git push",
            "if true; then git push; fi",
            "{ git push; }",
            "git --git-dir=/x push",
            "git --config-env a=B push",
            'git commit -am "x" && git push',
        ):
            with self.subTest(command=command):
                self.denied(command)

    def test_a_force_push_after_a_clean_rebase_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.rebase_onto_a_new_main()

        self.passed("git push -f")

    def test_a_sync_merge_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.git("switch", "-q", "main")
        (self.repo / "src" / "b.txt").write_text("main\n", encoding="utf-8")

        self.git("commit", "-q", "-am", "main change")
        self.git("push", "-q")
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "origin/main")

        self.passed("git push")

    def test_a_new_branch_without_a_pull_request_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.git("switch", "-q", "-c", "fresh")
        self.commit("f1.txt", "fresh")

        self.passed("git push -u origin fresh")

    def test_a_new_tag_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.git("tag", "v1")

        self.passed("git push --tags")

    def test_follow_tags_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        self.git("tag", "-a", "v1", "-m", "v1")

        self.passed("git push --follow-tags")

    def test_mirroring_a_pull_request_branch_passes_past_the_limit(self) -> None:
        self.spent_the_limit()
        mirror = self.root / "mirror.git"
        self.git_init(mirror, bare=True)
        self.git("remote", "add", "mirror", str(mirror))

        self.passed("git push -u mirror feat")

    def test_deleting_a_remote_branch_passes_past_the_limit(self) -> None:
        self.spent_the_limit()

        self.passed("git push origin :feat")

    def test_a_failed_common_dir_denies_past_the_limit(self) -> None:
        self.spent_the_limit()
        plain = self.root / "plain"
        plain.mkdir()

        completed = self.run_guard_with(
            "pre", {**self.payload("git push"), "cwd": str(plain)}, "--root", str(self.repo)
        )
        self.assertEqual(completed.returncode, 0)
        decision = json.loads(completed.stdout)

        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_string_limit_is_the_default(self) -> None:
        (self.repo / ".contour" / "policy.toml").write_text(
            'contour = 1\n\n[prs]\nmax_pushes_per_request = "1"\n', encoding="utf-8"
        )
        self.spent_the_limit()
        self.commit("c2.txt", "second")

        self.denied("git push")

    def test_the_deprecated_old_key_sets_the_limit(self) -> None:
        (self.repo / ".contour" / "policy.toml").write_text(
            "contour = 1\n\n[prs]\nsingle_attempted_address_max_steps = 2\n", encoding="utf-8"
        )
        self.spent_the_limit()
        self.commit("c2.txt", "second")

        self.passed("git push")
        self.shell("git push")
        self.post()

        self.assertEqual(self.count(), 2)

        self.commit("c3.txt", "third")
        self.denied("git push")

    def test_a_plain_push_is_denied_through_the_bundle_wrapper(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "gate_push_guard_wrapper", ROOT / "tools" / "gate" / "push_guard.py"
        )
        wrapper = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(wrapper)
        self.spent_the_limit()
        self.commit("c2.txt", "second")

        decision = wrapper.guard("pre", self.payload("git push"), self.repo)

        self.assertIsNotNone(decision)
        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_non_utf8_policy_is_the_default(self) -> None:
        (self.repo / ".contour" / "policy.toml").write_bytes(b"contour = \xff\xfe\n")
        self.spent_the_limit()
        self.commit("c2.txt", "second")

        self.denied("git push")

    def test_a_non_utf8_state_file_is_fresh(self) -> None:
        self.spent_the_limit()
        push_guard.state_path(self.state, "s1").write_bytes(b"\xff\xfe not json")

        self.prompt()
        self.assertEqual(self.count(), 0)

        self.pre("git push")
        self.commit("c2.txt", "second")
        self.shell("git push")
        self.post()
        self.assertEqual(self.count(), 1)

    def test_a_read_only_state_directory_still_denies_past_the_limit(self) -> None:
        """A readable directory that refuses writes still refuses the push it stored."""
        self.spent_the_limit()
        os.chmod(self.state, 0o555)
        self.addCleanup(lambda: os.chmod(self.state, 0o755))
        self.commit("c2.txt", "second")

        self.denied("git push")

    def test_a_read_only_state_directory_passes_under_the_limit(self) -> None:
        self.prompt()
        os.chmod(self.state, 0o555)
        self.addCleanup(lambda: os.chmod(self.state, 0o755))

        self.passed("git push")

    def test_a_symlinked_state_directory_is_not_read(self) -> None:
        """A refused directory is never read, even when it holds a count at the limit."""
        self.state.mkdir()
        push_guard.state_path(self.state, "s1").write_text(
            json.dumps({"count": 1, "cursors": {}, "seen": {}}), encoding="utf-8"
        )
        link = self.root / "linked-state"
        link.symlink_to(self.state)

        with mock.patch.dict(os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(link)}):
            self.assertIsNone(push_guard.run("pre", self.payload("git push")))

    def test_another_users_state_directory_is_not_read(self) -> None:
        """The same refusal for a directory the current user does not own."""
        self.state.mkdir()
        push_guard.state_path(self.state, "s1").write_text(
            json.dumps({"count": 1, "cursors": {}, "seen": {}}), encoding="utf-8"
        )

        with mock.patch.object(push_guard, "user_id", return_value=-1):
            self.assertIsNone(push_guard.run("pre", self.payload("git push")))


class CursorTest(GuardCase):
    """The state keeps a cursor, not a memory of every push."""

    def test_a_failed_git_call_leaves_the_cursor(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")

        with mock.patch.object(push_guard, "remote_tips", side_effect=push_guard.GitFailure("no")):
            self.push()
            self.post()

        self.assertEqual(self.count(), 0)
        self.post()
        self.assertEqual(self.count(), 1)

    def test_a_push_without_a_post_is_counted_by_the_next_pre(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push()
        self.pre("true")

        self.assertEqual(self.count(), 1)

    def orphan_tip(self, date: str) -> None:
        """Point `orphan` at a parentless commit of HEAD's tree, committed at *date*."""
        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": date}):
            commit = self.git("commit-tree", "HEAD^{tree}", "-m", "orphan").stdout.strip()

        self.git("update-ref", "refs/heads/orphan", commit)

    def test_a_rewrite_with_no_merge_base_does_not_freeze_the_count(self) -> None:
        self.open_pull_requests([("feat", "main"), ("orphan", "main")])
        self.orphan_tip("2001-01-01T00:00:00Z")
        self.push("origin", "orphan")
        self.prompt()
        self.pre()

        self.orphan_tip("2002-01-01T00:00:00Z")
        self.push("-f", "origin", "orphan")
        self.post()
        self.assertEqual(self.count(), 0)

        self.commit("c1.txt", "first")
        self.push()
        self.post()
        self.assertEqual(self.count(), 1)

    def count_among_many(self, pairs: list[tuple[str, str]]) -> int:
        """Push `feat` with 300 other pull requests listed ahead of *pairs*."""
        others = [(f"other-{index}", "main") for index in range(300)]
        self.open_pull_requests([*others, *pairs])
        self.prompt()
        self.pre()

        self.commit("c1.txt", "first")
        self.push()
        self.post()

        return self.count()

    def test_a_pull_request_past_the_first_page_is_found(self) -> None:
        self.assertEqual(self.count_among_many([("feat", "main")]), 1)

    def test_a_branch_without_a_pull_request_counts_nothing_among_many(self) -> None:
        self.assertEqual(self.count_among_many([]), 0)

    def test_a_hanging_gh_is_asked_once_for_two_branches(self) -> None:
        stub = self.root / "bin" / "gh"
        stub.write_text("#!/bin/sh\nexec sleep 30\n", encoding="utf-8")
        stub.chmod(0o755)
        self.prompt()
        self.pre()

        self.commit("c1.txt", "first")
        started = time.monotonic()
        self.push("origin", "feat", "feat:topic")
        self.post()

        self.assertEqual(self.count(), 2)
        self.assertLess(time.monotonic() - started, push_guard.GH_TIMEOUT_SECONDS + 4)

    def test_a_hanging_gh_still_counts_the_push_and_moves_the_cursor(self) -> None:
        stub = self.root / "bin" / "gh"
        stub.write_text("#!/bin/sh\nexec sleep 30\n", encoding="utf-8")
        stub.chmod(0o755)

        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")

        started = time.monotonic()
        self.push()
        self.post()

        self.assertEqual(self.count(), 1)

        tip = self.git("rev-parse", "refs/remotes/origin/feat").stdout.strip()
        cursors = self.saved_state()["cursors"].values()

        self.assertIn(tip, [value for cursor in cursors for value in cursor.values()])
        self.assertLess(time.monotonic() - started, push_guard.GH_TIMEOUT_SECONDS + 4)

    def test_a_failed_push_counts_nothing(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")

        self.run_git(self.repo, "push", "-q", "origin", "main:feat")

        self.post()
        self.assertEqual(self.count(), 0)

    def test_a_fetch_does_not_count(self) -> None:
        clone = self.clone("feat")
        (clone / "src" / "a.txt").write_text("forward\n", encoding="utf-8")
        self.run_git(clone, "commit", "-q", "-am", "forward")
        self.run_git(clone, "push", "-q")

        self.prompt()
        self.pre()
        self.git("fetch", "-q")
        self.post()

        self.assertEqual(self.count(), 0)

    def test_mirroring_a_pushed_branch_to_a_second_remote_counts_zero(self) -> None:
        mirror = self.root / "mirror.git"
        self.git_init(mirror, bare=True)
        self.git("remote", "add", "mirror", str(mirror))

        self.prompt()
        self.pre()
        self.push("mirror", "feat")
        self.post()

        self.assertEqual(self.count(), 0)

    def test_a_nested_repository_keeps_its_own_cursor(self) -> None:
        nested = self.repo / "nested"
        self.git_init(nested)
        (nested / ".contour").mkdir()

        (nested / ".contour" / "policy.toml").write_text(POLICY, encoding="utf-8")
        (nested / "a.txt").write_text("nested\n", encoding="utf-8")
        self.run_git(nested, "add", "-A")

        self.run_git(nested, "commit", "-q", "-m", "seed")
        nested_remote = self.root / "nested-remote.git"
        self.git_init(nested_remote, bare=True)
        self.run_git(nested, "remote", "add", "origin", str(nested_remote))
        self.run_git(nested, "push", "-q", "-u", "origin", "main")

        self.run_git(nested, "switch", "-q", "-c", "feat")
        (nested / "a.txt").write_text("nested feature\n", encoding="utf-8")
        self.run_git(nested, "commit", "-q", "-am", "feature")
        self.run_git(nested, "push", "-q", "-u", "origin", "feat")

        self.send("prompt", self.event_at(nested, prompt="go"))
        self.send("pre", self.event_at(nested, "git push"))
        (nested / "a.txt").write_text("nested again\n", encoding="utf-8")

        self.run_git(nested, "commit", "-q", "-am", "again")
        self.run_git(nested, "push", "-q")
        self.send("post", self.event_at(nested, "git push"))
        self.assertEqual(self.count(), 1)

        self.pre("git push")
        self.assertEqual(self.count(), 1)

    def test_the_reflog_subject_the_count_rests_on_is_update_by_push(self) -> None:
        log = self.run_git(self.repo, "reflog", "show", "refs/remotes/origin/feat").stdout
        self.assertIn("update by push", log)

        clone = self.clone("main")
        (clone / "a.txt").write_text("forward\n", encoding="utf-8")
        self.run_git(clone, "add", "-A")
        self.run_git(clone, "commit", "-q", "-m", "forward")
        self.run_git(clone, "push", "-q")

        self.git("fetch", "-q")
        fetched = self.run_git(self.repo, "reflog", "show", "refs/remotes/origin/main").stdout
        self.assertIn("fetch", fetched)


class ResetTest(GuardCase):
    """The count belongs to one message, and the gate's own block reason is not one."""

    def counted_session(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push()
        self.post()
        self.assertEqual(self.count(), 1)

    def test_a_message_resets_the_count_and_every_cursor(self) -> None:
        self.counted_session()
        other = self.clone("feat", "other")
        self.send("pre", self.event_at(other, "true"))
        self.assertEqual(len(self.saved_state()["cursors"]), 2)

        self.prompt("next")
        state = self.saved_state()

        self.assertEqual(state["count"], 0)
        self.assertEqual(len(state["cursors"]), 1)

    def test_a_gate_prompt_changes_neither_count_nor_cursor(self) -> None:
        self.counted_session()
        before = self.saved_state()

        self.prompt(f"{push_guard.GATE_PREFIX} The gate fails.")
        after = self.saved_state()

        self.assertEqual(after["count"], 1)
        self.assertEqual(after["cursors"], before["cursors"])

    def test_a_prompt_outside_the_checkout_still_resets(self) -> None:
        self.counted_session()
        outside = self.root / "elsewhere"
        outside.mkdir()

        self.send("prompt", {"session_id": "s1", "cwd": str(outside), "prompt": "away"})
        self.assertEqual(self.count(), 0)

    def test_a_prompt_without_a_policy_still_resets(self) -> None:
        self.counted_session()
        plain = self.root / "plain"
        plain.mkdir()

        self.send("prompt", {"session_id": "s1", "cwd": str(plain), "prompt": "plain"})
        self.assertEqual(self.count(), 0)


class WorkdirTest(GuardCase):
    """`tool_input.workdir` decides which checkout settles, not the event's cwd."""

    def counted_elsewhere(self, workdir: str) -> None:
        other = self.clone("feat", "other")
        self.prompt()
        event = {"session_id": "s1", "cwd": str(self.repo), "workdir": workdir}
        self.send("pre", {**event, "tool_input": {"command": "git push", "workdir": workdir}})

        (other / "src" / "a.txt").write_text("other\n", encoding="utf-8")
        self.run_git(other, "commit", "-q", "-am", "other")
        self.run_git(other, "push", "-q")

        self.send("post", {**event, "tool_input": {"command": "git push", "workdir": workdir}})

    def test_an_absolute_workdir_is_counted_in_that_repository(self) -> None:
        self.counted_elsewhere(str(self.root / "other"))
        self.assertEqual(self.count(), 1)

    def test_a_relative_workdir_is_counted_in_that_repository(self) -> None:
        self.counted_elsewhere("../other")
        self.assertEqual(self.count(), 1)


class EntryPointTest(GuardCase):
    """The CLI exits 0 with no traceback, whatever it is handed."""

    def run_cli(self, *arguments: str, payload: str = "{}") -> subprocess.CompletedProcess:
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "src")

        return subprocess.run(
            [sys.executable, "-m", "contour", *arguments],
            cwd=str(self.repo),
            input=payload,
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )

    def test_a_missing_event_exits_zero(self) -> None:
        completed = self.run_cli("hook", "push-guard")
        self.assertEqual(completed.returncode, 0)

    def test_an_unknown_event_exits_zero(self) -> None:
        completed = self.run_cli("hook", "push-guard", "--event", "nonsense")
        self.assertEqual(completed.returncode, 0)

    def test_a_valueless_event_exits_zero(self) -> None:
        completed = self.run_cli("hook", "push-guard", "--event")
        self.assertEqual(completed.returncode, 0)

    def test_an_extra_argument_exits_zero(self) -> None:
        completed = self.run_cli("hook", "push-guard", "--event", "prompt", "extra")
        self.assertEqual(completed.returncode, 0)

    def test_the_equals_event_form_acts_like_the_space_form(self) -> None:
        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push()

        completed = self.run_cli(
            "hook",
            "push-guard",
            "--event=pre",
            payload=json.dumps(self.payload("git push")),
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(self.count(), 1)

        completed = self.run_cli(
            "hook",
            "push-guard",
            "--event=prompt",
            payload=json.dumps(self.payload(prompt="next")),
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(self.count(), 0)

    def test_the_equals_root_form_acts_like_the_space_form(self) -> None:
        plain = self.clone("feat", "plain")
        self.send("prompt", self.event_at(plain, prompt="go"))
        self.send("pre", self.event_at(plain, "git push"))

        (plain / "src" / "a.txt").write_text("plain\n", encoding="utf-8")
        self.run_git(plain, "commit", "-q", "-am", "plain")
        self.run_git(plain, "push", "-q")
        (plain / ".contour" / "policy.toml").unlink()

        completed = self.run_cli(
            "hook",
            "push-guard",
            "--event=post",
            f"--root={self.repo}",
            payload=json.dumps(self.event_at(plain, "git push")),
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(self.count(), 1)

    def test_a_root_without_a_policy_counts_nothing_where_a_policy_would_count(self) -> None:
        plain = self.root / "plain"
        plain.mkdir()

        self.prompt()
        self.pre()
        self.commit("c1.txt", "first")
        self.push()
        self.post()
        self.assertEqual(self.count(), 1)

        self.prompt()
        payload = json.dumps(self.payload("git push"))
        self.run_cli("hook", "push-guard", "--event", "pre", "--root", str(plain), payload=payload)
        self.commit("c2.txt", "second")
        self.push()
        self.run_cli("hook", "push-guard", "--event", "post", "--root", str(plain), payload=payload)

        self.assertEqual(self.count(), 0)

    def test_the_state_directory_is_private(self) -> None:
        directory = push_guard.state_directory()
        self.assertIsNotNone(directory)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_concurrent_state_checks_do_not_delete_each_other(self) -> None:
        """Hooks of one session run together: a shared probe name would collide."""
        from concurrent.futures import ThreadPoolExecutor

        def probe(_: int) -> bool:
            directory, _reason = push_guard.state_directory_status()

            return directory is not None

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(probe, range(80)))

        self.assertEqual(results.count(True), 80)

    def test_the_state_directory_defaults_to_a_per_user_temp_directory(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CONTOUR_PUSH_GUARD_STATE_DIR", None)

            expected = Path(tempfile.gettempdir()) / push_guard.default_state_base().name

            self.assertEqual(push_guard.state_directory(), expected)
            self.assertIn("contour-push-guard", expected.name)

    def test_the_default_state_name_carries_the_user_id(self) -> None:
        uid = push_guard.user_id()

        if uid is None:
            self.skipTest("this platform has no user ids")

        self.assertTrue(push_guard.default_state_base().name.endswith(f"-{uid}"))

    def test_a_state_directory_owned_by_another_user_is_refused(self) -> None:
        if push_guard.user_id() is None:
            self.skipTest("this platform has no user ids")

        owned = self.root / "owned"
        owned.mkdir()

        with mock.patch.object(
            push_guard, "user_id", return_value=-1
        ), mock.patch.dict(os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(owned)}):
            directory, reason = push_guard.state_directory_status()

        self.assertIsNone(directory)
        self.assertIn("another user", reason)

    def test_an_existing_state_directory_keeps_its_mode(self) -> None:
        self.state.mkdir()
        os.chmod(self.state, 0o755)

        directory = push_guard.state_directory()

        self.assertEqual(directory, self.state)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o755)

    def test_a_state_directory_symlink_is_refused(self) -> None:
        target = self.root / "real-state"
        target.mkdir()
        link = self.root / "linked-state"
        link.symlink_to(target)

        with mock.patch.dict(os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(link)}):
            self.assertIsNone(push_guard.state_directory())

    def test_hook_and_push_guard_as_option_values_do_not_reach_the_guard(self) -> None:
        completed = self.run_cli(
            "check",
            "--branch",
            "hook",
            "--policy-ref",
            "push-guard",
            payload="",
        )

        self.assertNotEqual(completed.returncode, 0)


class UnusableNoticeTest(GuardCase):
    """A prompt or the post event says an unusable state once; a pre never does.

    On DSH the hook bridge drops a PreToolUse context, so a warning earned there would be
    lost while its marker recorded the warning as seen: the pre event stays silent.
    """

    def arm_unusable(self) -> Path:
        """Point the state at an unwritable directory and return it."""
        locked = self.root / "locked"
        locked.mkdir()
        os.chmod(locked, 0o555)
        target = locked / "state"

        patcher = mock.patch.dict(os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(target)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: os.chmod(locked, 0o755))

        return target

    def test_the_first_prompt_says_so(self) -> None:
        self.arm_unusable()

        first = push_guard.run("prompt", self.payload(prompt="go"))

        self.assertIsNotNone(first)

    def test_the_notice_names_the_event_and_is_never_a_block(self) -> None:
        self.arm_unusable()

        notice = push_guard.run("prompt", self.payload(prompt="go"))

        self.assertEqual(notice["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertNotIn("permissionDecision", notice["hookSpecificOutput"])
        self.assertIn(
            "cannot save this session's count",
            notice["hookSpecificOutput"]["additionalContext"],
        )

    def test_a_tool_event_is_silent_when_the_marker_cannot_be_written(self) -> None:
        target = self.arm_unusable()
        os.chmod(target.parent, 0o555)

        self.assertIsNone(push_guard.run("post", self.payload("git push")))

    def test_a_pre_is_silent_and_writes_no_marker(self) -> None:
        """The DSH bridge drops a PreToolUse context: warning there would be lost."""
        self.arm_unusable()

        first = push_guard.run("pre", self.payload("git push"))
        second = push_guard.run("pre", self.payload("git push"))

        self.assertIsNone(first)
        self.assertIsNone(second)

    def test_a_post_says_so_once_per_session(self) -> None:
        """A state name that is a symlink is unusable, and its marker still can be written."""
        real = self.root / "real-state"
        real.mkdir()
        link = self.root / "linked-state"
        link.symlink_to(real)

        with mock.patch.dict(os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(link)}):
            first = push_guard.run("post", self.payload("git push"))
            second = push_guard.run("post", self.payload("git push"))

        self.assertIsNotNone(first)
        self.assertIsNone(second)
        key = hashlib.sha256(b"s1").hexdigest()[:32]
        marker = real / f".{push_guard.WARNING_MARKER_PREFIX}{key}"
        self.assertTrue(marker.exists())

    def test_a_prompt_warns_again_when_the_marker_cannot_be_written(self) -> None:
        target = self.arm_unusable()
        os.chmod(target.parent, 0o555)

        first = push_guard.run("prompt", self.payload(prompt="go"))
        second = push_guard.run("prompt", self.payload(prompt="go"))

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)

    def test_a_prompt_says_so_when_the_state_root_exists_but_is_not_writable(self) -> None:
        """A state name that exists but refuses writes warns once per session, like any."""
        locked = self.root / "locked2"
        (locked / "state").mkdir(parents=True)
        os.chmod(locked / "state", 0o555)

        with mock.patch.dict(
            os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(locked / "state")}
        ):
            try:
                first = push_guard.run("prompt", self.payload(prompt="go"))
                second = push_guard.run("prompt", self.payload(prompt="go again"))

            finally:
                os.chmod(locked / "state", 0o755)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)

    def test_another_session_gets_its_own_notice(self) -> None:
        self.arm_unusable()

        first = push_guard.run("prompt", self.payload(prompt="go", session_id="s1"))
        other = push_guard.run("prompt", self.payload(prompt="go", session_id="s2"))

        self.assertIsNotNone(first)
        self.assertIsNotNone(other)

    def test_an_unknown_event_name_stays_silent(self) -> None:
        self.arm_unusable()

        self.assertIsNone(push_guard.run("nonsense", self.payload(prompt="go")))


class EventStampTest(GuardCase):
    """Every event stamps its repository's common dir, and the doctor reads the age."""

    def test_a_prompt_stamps_the_common_dir(self) -> None:
        self.prompt()

        common = push_guard.git_common_dir(self.repo, time.monotonic() + 20.0)

        self.assertGreater(self.saved_state()["seen"][common], 0)

    def test_a_pre_stamps_the_common_dir(self) -> None:
        self.pre()

        common = push_guard.git_common_dir(self.repo, time.monotonic() + 20.0)

        self.assertIn(common, self.saved_state()["seen"])

    def test_the_age_of_a_stored_event_is_small(self) -> None:
        self.prompt()

        common = push_guard.git_common_dir(self.repo, time.monotonic() + 20.0)
        age = push_guard.latest_event_age(self.state, common)

        self.assertIsNotNone(age)
        self.assertLess(age, 60.0)

    def test_an_unstamped_common_dir_has_no_age(self) -> None:
        self.prompt()

        self.assertIsNone(push_guard.latest_event_age(self.state, "/nowhere/else"))

    def test_a_garbled_state_file_has_no_age_and_no_crash(self) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "garbled.json").write_text("not json", encoding="utf-8")

        self.assertIsNone(push_guard.latest_event_age(self.state, "/nowhere/else"))


class DoctorTest(GuardCase):
    """`hook doctor` says what the guard needs and what it found.

    CI installs no `contour`, so the tests that expect a ready doctor put a stub of a
    working one first on PATH; the doctor runs it and reads its version.
    """

    def setUp(self) -> None:
        super().setUp()

        self.stub_bin = self.root / "stub-bin"
        self.stub_bin.mkdir()
        stub = self.stub_bin / "contour"
        stub.write_text(
            "#!/bin/sh\n"
            f'if [ "$1" = "--version" ]; then echo "contour {push_guard.__version__}"; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)

    def run_doctor(self) -> subprocess.CompletedProcess:
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "src")
        environment["PATH"] = f"{self.stub_bin}:{os.environ['PATH']}"
        environment["CONTOUR_PUSH_GUARD_STATE_DIR"] = str(self.state)

        return subprocess.run(
            [sys.executable, "-m", "contour", "hook", "doctor"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )

    def test_a_ready_repository_exits_zero(self) -> None:
        completed = self.run_doctor()

        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("policy found", completed.stdout)
        self.assertIn("no hook event has arrived", completed.stdout)
        self.assertIn("looked in", completed.stdout)
        self.assertIn("TMPDIR", completed.stdout)

    def test_a_repository_without_a_policy_fails_the_check(self) -> None:
        (self.repo / ".contour" / "policy.toml").unlink()

        completed = self.run_doctor()

        self.assertEqual(completed.returncode, 1)
        self.assertIn("no policy", completed.stdout)

    def test_an_event_just_stored_is_reported_as_fresh(self) -> None:
        self.prompt()

        completed = self.run_doctor()

        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("second(s) ago", completed.stdout)

    def test_a_missing_contour_is_reported(self) -> None:
        empty = self.root / "empty-bin"
        empty.mkdir()

        environment = {
            **os.environ,
            "PATH": str(empty),
            "CONTOUR_PUSH_GUARD_STATE_DIR": str(self.state),
            "PYTHONPATH": str(ROOT / "src"),
        }
        completed = subprocess.run(
            [sys.executable, "-m", "contour", "hook", "doctor"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn("fail  contour on PATH", completed.stdout)


class StateWriteTest(GuardCase):
    """The state file is replaced, not written in place, and a symlink there is not followed."""

    def test_a_state_write_goes_through_os_replace(self) -> None:
        with mock.patch.object(os, "replace", wraps=os.replace) as replaced:
            self.prompt()

        self.assertGreater(replaced.call_count, 0)

    def test_a_symlinked_state_file_is_not_written_through(self) -> None:
        self.prompt()
        victim = self.root / "victim.json"
        victim.write_text("keep\n", encoding="utf-8")
        path = push_guard.state_path(self.state, "s1")
        self.assertTrue(path.is_file())

        path.unlink()
        path.symlink_to(victim)

        self.prompt("again")

        self.assertEqual(victim.read_text(encoding="utf-8"), "keep\n")
        self.assertFalse(path.is_symlink())
        self.assertEqual(self.saved_state()["count"], 0)


if __name__ == "__main__":
    unittest.main()
