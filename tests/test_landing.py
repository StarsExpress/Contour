"""Tests for pull-request and merge text, judged before it exists."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import checks, cli, policy, scaffold  # noqa: E402
from support import errors  # noqa: E402


class PullRequestTextTest(unittest.TestCase):
    """A pull request's title and body are checked before it opens."""

    def policy_for(self, **periods: str) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {
                "prs": {"body_sections": ["summary", "changes"]},
                "add_period": periods,
            },
        )

    def body(self) -> str:
        return "### Summary\nDid it.\n\n### Changes\n- one.\n"

    def test_a_pr_title_scope_is_independent_of_the_commit_scope(self) -> None:
        independent = policy.deep_merge(
            self.policy_for(),
            {"commits": {"scope": "forbid"}, "prs": {"scope": "allow"}},
        )

        self.assertEqual(
            checks.check_pr_text("feat(api): added a thing.", self.body(), independent), []
        )

    def test_a_forbidden_pr_title_scope_is_enforced(self) -> None:
        forbidden = policy.deep_merge(self.policy_for(), {"prs": {"scope": "forbid"}})

        self.assertTrue(
            errors(checks.check_pr_text("feat(api): added a thing.", self.body(), forbidden))
        )
        self.assertEqual(
            checks.check_pr_text("feat: added a thing.", self.body(), forbidden), []
        )

    def test_a_required_pr_title_scope_is_enforced(self) -> None:
        required = policy.deep_merge(self.policy_for(), {"prs": {"scope": "require"}})

        self.assertTrue(
            errors(checks.check_pr_text("feat: added a thing.", self.body(), required))
        )
        self.assertEqual(
            checks.check_pr_text("feat(api): added a thing.", self.body(), required), []
        )

    def test_a_conventional_title_survives_a_free_commit_policy(self) -> None:
        free = policy.deep_merge(
            self.policy_for(),
            {"commits": {"format": "free"}, "prs": {"title": "conventional"}},
        )

        self.assertTrue(errors(checks.check_pr_text("whatever title", self.body(), free)))
        self.assertEqual(checks.check_pr_text("feat: added a thing.", self.body(), free), [])

    def test_a_free_title_stays_free_under_a_conventional_policy(self) -> None:
        free_title = policy.deep_merge(self.policy_for(), {"prs": {"title": "free"}})

        self.assertEqual(checks.check_pr_text("whatever title", self.body(), free_title), [])

    def test_pr_title_may_be_conventional(self) -> None:
        with_title = policy.deep_merge(policy.DEFAULTS, {"prs": {"title": "conventional"}})

        self.assertEqual(errors(policy.validate(with_title)), [])

    def test_a_filled_body_passes(self) -> None:
        found = checks.check_pr_text("feat: added a thing.", self.body(), self.policy_for())

        self.assertEqual(found, [])

    def test_an_untouched_template_is_empty(self) -> None:
        template = "### Summary\n\n### Changes\n"
        found = checks.check_pr_text("feat: added a thing.", template, self.policy_for())

        self.assertEqual({item.message for item in found}, {
            'section "summary" is empty',
            'section "changes" is empty',
        })

    def test_a_heading_with_only_a_comment_is_empty(self) -> None:
        template = "### Summary\n<!-- what this solves -->\n\n### Changes\n- one.\n"
        found = checks.check_pr_text("feat: added a thing.", template, self.policy_for())

        self.assertTrue(any('"summary" is empty' in item.message for item in found))

    def test_a_fenced_block_counts_as_text(self) -> None:
        body = "### Summary\n```\ncontour check\n```\n\n### Changes\n- one.\n"

        self.assertEqual(checks.check_pr_text("feat: added a thing.", body, self.policy_for()), [])

    def test_a_missing_heading_is_named(self) -> None:
        body = "### Summary\nDid it.\n"
        found = checks.check_pr_text("feat: added a thing.", body, self.policy_for())

        self.assertTrue(any('missing required section "changes"' in item.message for item in found))

    def test_a_label_form_counts(self) -> None:
        body = "Summary: Did it.\n\nChanges: - one.\n"

        self.assertEqual(checks.check_pr_text("feat: added a thing.", body, self.policy_for()), [])

    def test_a_commit_subject_title_follows_the_commits_rules(self) -> None:
        found = checks.check_pr_text("added a thing.", self.body(), self.policy_for())

        self.assertTrue(any(item.key == "prs.title" for item in found))

    def test_a_free_title_only_follows_the_period_rule(self) -> None:
        free = policy.deep_merge(
            self.policy_for(pr_title="require"),
            {"prs": {"title": "free", "body_sections": ["summary", "changes"]}},
        )

        self.assertEqual(checks.check_pr_text("a free title.", self.body(), free), [])
        found = checks.check_pr_text("a free title", self.body(), free)
        self.assertTrue(any(item.key == "prs.title" for item in found))

    def test_a_body_follows_its_period_rules(self) -> None:
        body = "### Summary\nDid it\n\n### Changes\n- one.\n"
        found = checks.check_pr_text(
            "feat: added a thing.",
            body,
            self.policy_for(pr_paragraph="require", pr_bullet="forbid"),
        )

        self.assertEqual({item.key for item in found}, {"prs.paragraph", "prs.bullet"})

    def test_a_pr_text_is_not_gated_on_the_merge_method(self) -> None:
        rebase = policy.deep_merge(
            self.policy_for(), {"merges": {"method": "rebase"}}
        )

        self.assertEqual(checks.check_pr_text("feat: added a thing.", self.body(), rebase), [])


class PullRequestCliTest(unittest.TestCase):
    """`--as pr` reads the title from the first line and the body from the rest."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            '[prs]\nbody_sections = ["summary", "changes"]\n', encoding="utf-8"
        )

    def check(self, text: str) -> tuple[int, str]:
        path = self.root / "pr.txt"
        path.write_text(text, encoding="utf-8")
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(
                ["--root", str(self.root), "check", "--message", str(path), "--as", "pr"]
            )

        return code, output.getvalue()

    def test_a_filled_text_passes(self) -> None:
        message = "feat: added a thing.\n\n### Summary\nDid it.\n\n### Changes\n- one.\n"
        code, output = self.check(message)

        self.assertEqual(code, 0, output)

    def test_an_empty_template_exits_one(self) -> None:
        code, output = self.check("feat: added a thing.\n\n### Summary\n\n### Changes\n")

        self.assertEqual(code, 1)
        self.assertIn("empty", output)


class LandingMessageTest(unittest.TestCase):
    """A message is judged by the kind the caller names, before a commit exists."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()

        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.git("commit", "-q", "--allow-empty", "-m", "feat: initial")
        (self.root / ".contour").mkdir()
        self.write_policy(
            '[merges]\nmethod = "squash"\n\n'
            '[prs]\nbody_sections = ["summary", "changes", "verification"]\n'
        )

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def write_policy(self, text: str) -> None:
        (self.root / ".contour" / "policy.toml").write_text(text, encoding="utf-8")

    def check(self, message: str, *extra: str) -> tuple[int, str, str]:
        path = self.root / "message.txt"
        path.write_text(message, encoding="utf-8")
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(
                ["--root", str(self.root), "check", "--message", str(path), *extra]
            )

        return code, output.getvalue(), errors.getvalue()

    def squash_message(self) -> str:
        return (
            "feat: added the checker\n\n"
            "### Summary\nDid it.\n\n"
            "### Changes\n- one\n\n"
            "### Verification\n- tests\n"
        )

    def test_a_squash_message_passes(self) -> None:
        code, output, _ = self.check(self.squash_message(), "--as", "merge")

        self.assertEqual(code, 0, output)

    def test_a_squash_message_rejects_a_bad_title(self) -> None:
        message = self.squash_message().replace("feat: added the checker", "added the checker")
        code, output, _ = self.check(message, "--as", "merge")

        self.assertEqual(code, 1)
        self.assertIn("commit.subject", output)

    def test_a_squash_message_needs_its_sections(self) -> None:
        message = "feat: added the checker\n\n### Summary\nDone.\n"
        code, output, _ = self.check(message, "--as", "merge")

        self.assertEqual(code, 1)
        self.assertIn("squash.body", output)

    def test_a_commit_draft_uses_the_commit_rules(self) -> None:
        message = "feat: added a thing\n\nWhy: because.\nVerification: tests.\n"
        code, output, _ = self.check(message, "--as", "commit")

        self.assertEqual(code, 0, output)

    def test_a_kind_is_required(self) -> None:
        code, _, errors = self.check("feat: added a thing\n")

        self.assertEqual(code, 2)
        self.assertIn("--as", errors)

    def test_a_message_cannot_combine_with_a_commit(self) -> None:
        code, _, _ = self.check("feat: added a thing\n", "--as", "commit", "--commit", "HEAD")

        self.assertEqual(code, 2)

    def test_stdin_is_read(self) -> None:
        with mock.patch.object(sys, "stdin", io.StringIO(self.squash_message())):
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                code = cli.main(
                    ["--root", str(self.root), "check", "--message", "-", "--as", "merge"]
                )

        self.assertEqual(code, 0, output.getvalue())

    def test_a_rebase_message_exits_two(self) -> None:
        self.write_policy('[merges]\nmethod = "rebase"\n')
        code, _, errors = self.check(self.squash_message(), "--as", "merge")

        self.assertEqual(code, 2)
        self.assertIn("rebase", errors)

    def test_a_squash_policy_warns_about_the_body_key(self) -> None:
        self.write_policy(
            '[merges]\nmethod = "squash"\nmessage_body_required = ["what"]\n'
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(["--root", str(self.root), "check", "--strict"])

        self.assertEqual(code, 1)
        self.assertIn("merges.message_body_required", output.getvalue())

    def test_a_merge_policy_does_not_warn_about_the_body_key(self) -> None:
        self.write_policy(
            '[merges]\nmethod = "merge"\nmessage_body_required = ["what"]\n'
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(["--root", str(self.root), "check"])

        self.assertEqual(code, 0)
        self.assertNotIn("merges.message_body_required", output.getvalue())

    def test_a_squash_init_does_not_warn(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, method="squash")
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                code = cli.main(["--root", str(root), "check"])

        self.assertEqual(code, 0)
        self.assertNotIn("merges.message_body_required", output.getvalue())

    def test_a_rebase_policy_warns_about_the_subject(self) -> None:
        self.write_policy(
            '[merges]\nmethod = "rebase"\nmessage_subject = "Land {title}"\n'
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(["--root", str(self.root), "check"])

        self.assertEqual(code, 0)
        self.assertIn("merges.message_subject", output.getvalue())

    def test_the_subject_default_follows_the_method(self) -> None:
        self.assertEqual(policy.load(self.root)["merges"]["message_subject"], "{title}")

        self.write_policy('[merges]\nmethod = "rebase"\n')
        self.assertEqual(policy.load(self.root)["merges"]["message_subject"], "")

    def test_a_rebase_init_omits_the_subject(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, method="rebase")
            text = (root / ".contour" / "policy.toml").read_text(encoding="utf-8")
            loaded = policy.load(root)
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                code = cli.main(["--root", str(root), "check"])

        self.assertNotIn("message_subject", text)
        self.assertEqual(policy.validate(loaded), [])
        self.assertEqual(code, 0)
        self.assertNotIn("merges.message_subject", output.getvalue())

    def test_init_writes_the_method_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, method="squash")
            text = (root / ".contour" / "policy.toml").read_text(encoding="utf-8")

        self.assertIn('message_subject = "{title}"', text)


class SectionLabelTest(unittest.TestCase):
    """A heading, a label and the policy spelling meet through one normalizer."""

    def test_a_hyphenated_label_matches_a_natural_heading(self) -> None:
        labelled = policy.deep_merge(
            policy.DEFAULTS, {"prs": {"body_sections": ["test-plan"]}}
        )

        self.assertEqual(
            checks.check_pr_text("feat: x.", "### Test Plan\nDone.\n", labelled), []
        )

    def test_the_policy_accepts_underscore_and_hyphen_labels(self) -> None:
        labelled = policy.deep_merge(
            policy.DEFAULTS, {"prs": {"body_sections": ["why_now", "test-plan"]}}
        )

        self.assertEqual(policy.validate(labelled), [])

    def test_an_empty_commit_section_fails(self) -> None:
        found = checks.check_commit(
            "feat: x\n\nWhy:\n\nVerification: y.\n", policy.DEFAULTS
        )

        self.assertTrue(any('section "why" is empty' in item.message for item in found))

    def test_a_label_inside_a_fence_does_not_count(self) -> None:
        body = "feat: x\n\n```\nWhy: hidden\n```\n\nVerification: y.\n"
        found = checks.check_commit(body, policy.DEFAULTS)

        self.assertTrue(any('missing required section "why"' in item.message for item in found))

    def test_the_generated_template_passes_its_own_check(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root)
            template = (root / ".github" / "pull_request_template.md").read_text(
                encoding="utf-8"
            )
            filled: list[str] = []

            for line in template.splitlines():
                filled.append(line)

                if line.startswith("#"):
                    filled.append("Some text.")

            found = checks.check_pr_text(
                "feat: x.", "\n".join(filled), policy.load(root)
            )

        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
