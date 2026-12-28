"""Tests for commit text, trailers and punctuation."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import checks, cli, policy  # noqa: E402
from support import errors, warnings  # noqa: E402

VALID_COMMIT = """feat(contour): validate commit messages against the repository policy

Why: agents invented their own style per session.
Verification: python -m unittest -> ok.
"""

VALID_MERGE = """Merge branch 'feat/contour-check' into main

What: adds the checker.
Why now: the branch is green.
"""


class CommitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = policy.load(Path("/nonexistent"))

    def test_valid_commit(self) -> None:
        self.assertEqual(checks.check_commit(VALID_COMMIT, self.policy), [])

    def test_valid_merge_commit_uses_merge_sections(self) -> None:
        self.assertEqual(checks.check_commit(VALID_MERGE, self.policy, is_merge=True), [])

    def test_a_scope_is_optional_by_default(self) -> None:
        plain = "feat: x.\n\nWhy: y.\nVerification: z.\n"
        scoped = "feat(api): x.\n\nWhy: y.\nVerification: z.\n"

        self.assertEqual(checks.check_commit(plain, self.policy), [])
        self.assertEqual(checks.check_commit(scoped, self.policy), [])

    def test_a_required_scope_is_enforced(self) -> None:
        required = policy.deep_merge(self.policy, {"commits": {"scope": "require"}})
        plain = "feat: x.\n\nWhy: y.\nVerification: z.\n"
        scoped = "feat(api): x.\n\nWhy: y.\nVerification: z.\n"

        self.assertTrue(errors(checks.check_commit(plain, required)))
        self.assertEqual(checks.check_commit(scoped, required), [])

    def test_a_forbidden_scope_is_enforced(self) -> None:
        forbidden = policy.deep_merge(self.policy, {"commits": {"scope": "forbid"}})
        plain = "feat: x.\n\nWhy: y.\nVerification: z.\n"
        scoped = "feat(api): x.\n\nWhy: y.\nVerification: z.\n"

        self.assertTrue(errors(checks.check_commit(scoped, forbidden)))
        self.assertEqual(checks.check_commit(plain, forbidden), [])

    def test_a_merge_body_is_optional_by_default(self) -> None:
        message = "Merge branch 'feat/x' into main"

        self.assertEqual(checks.check_commit(message, self.policy, is_merge=True), [])

    def test_a_merge_body_is_required_when_the_policy_names_sections(self) -> None:
        with_body = policy.deep_merge(
            self.policy, {"merges": {"message_body_required": ["what"]}}
        )
        message = "Merge branch 'feat/x' into main"

        self.assertTrue(errors(checks.check_commit(message, with_body, is_merge=True)))

    def test_missing_body_is_an_error(self) -> None:
        self.assertTrue(errors(checks.check_commit("feat(contour): add a checker", self.policy)))

    def test_missing_section_is_named(self) -> None:
        message = "feat(contour): add a checker\n\nWhy: because.\n"
        violations = checks.check_commit(message, self.policy)
        self.assertTrue(any("verification" in item for item in errors(violations)))

    def test_unknown_type_is_an_error(self) -> None:
        message = VALID_COMMIT.replace("feat(", "wip(", 1)
        self.assertTrue(errors(checks.check_commit(message, self.policy)))

    def test_non_conventional_subject_is_an_error(self) -> None:
        message = "Add a checker\n\nWhy: because.\nVerification: none.\n"
        self.assertTrue(errors(checks.check_commit(message, self.policy)))

    def test_free_format_allows_plain_subject(self) -> None:
        free = policy.deep_merge(self.policy, {"commits": {"format": "free"}})
        message = "Add a checker\n\nWhy: because.\nVerification: none.\n"
        self.assertEqual(errors(checks.check_commit(message, free)), [])

    def test_long_subject_is_an_error(self) -> None:
        message = "feat(contour): " + "a" * 70 + "\n\nWhy: x.\nVerification: y.\n"
        violations = checks.check_commit(message, self.policy)
        self.assertTrue(any("subject_max" in item for item in errors(violations)))

    def test_a_merge_subject_may_use_the_pr_number(self) -> None:
        with_pr = policy.deep_merge(
            self.policy,
            {"merges": {"message_subject": "Merge PR #{pr_number} into {target}."}},
        )
        message = "Merge PR #42 into main.\n\nWhat: x.\nWhy now: y.\n"
        self.assertEqual(checks.check_merge_message(message, with_pr), [])

    def test_a_merge_subject_over_the_limit_is_reported(self) -> None:
        message = "Merge branch '" + "x" * 80 + "' into main"
        found = checks.check_merge_message(message, self.policy)

        self.assertTrue(any(item.key == "commit.subject" for item in found))

    def test_a_merge_subject_over_the_limit_is_not_reported_twice(self) -> None:
        message = "Merge branch '" + "x" * 80 + "' into main"
        found = checks.check_commit(message, self.policy, is_merge=True)

        self.assertEqual(
            len([item for item in found if item.key == "commit.subject"]), 1
        )

    def test_a_merge_message_applies_the_language_rule(self) -> None:
        message = "Merge 分支 into main"
        found = checks.check_merge_message(message, self.policy)

        self.assertTrue(any(item.key == "commit.language" for item in found))

    def test_a_rebase_merge_commit_keeps_the_length_and_language_checks(self) -> None:
        rebase = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"method": "rebase", "message_subject": ""}}
        )
        long = "Merge branch '" + "x" * 80 + "' into main"

        self.assertTrue(
            any(
                item.key == "commit.subject"
                for item in checks.check_commit(long, rebase, is_merge=True)
            )
        )
        self.assertTrue(
            any(
                item.key == "commit.language"
                for item in checks.check_commit("Merge 分支 into main", rebase, is_merge=True)
            )
        )

    def test_a_squash_suffix_does_not_count_toward_the_length(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "commits": {"subject_max": 20, "body_required": []},
                "prs": {"body_sections": []},
            },
        )
        ok = "feat: " + "a" * 13 + ". (#12)"
        over = "feat: " + "a" * 14 + ". (#12)"

        self.assertFalse(
            any(
                item.key == "commit.subject"
                for item in checks.check_merge_message(ok, squash)
            )
        )
        self.assertFalse(
            any(
                item.key == "commit.subject"
                for item in checks.check_commit(ok, squash, landed=True)
            )
        )
        self.assertTrue(
            any(
                item.key == "commit.subject"
                for item in checks.check_merge_message(over, squash)
            )
        )
        self.assertTrue(
            any(
                item.key == "commit.subject"
                for item in checks.check_commit(over, squash, landed=True)
            )
        )

    def test_a_squash_suffix_counts_before_the_commit_lands(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {"merges": {"method": "squash"}, "commits": {"subject_max": 20}},
        )
        subject = "feat: " + "a" * 13 + ". (#12)"

        self.assertTrue(
            any(item.key == "commit.subject" for item in checks.check_commit(subject, squash))
        )

    def test_a_squash_suffix_has_a_bounded_length(self) -> None:
        squash = policy.deep_merge(policy.DEFAULTS, {"merges": {"method": "squash"}})
        subject = "feat: a (#" + "1" * 80 + ")"

        self.assertTrue(
            any(
                item.key == "commit.subject"
                for item in checks.check_commit(subject, squash, landed=True)
            )
        )

    def test_a_merge_subject_rejects_an_unknown_placeholder(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"message_subject": "Merge {pr} into {target}"}}
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_a_title_placeholder_is_accepted(self) -> None:
        with_title = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"message_subject": "Land {title} into {target}"}}
        )
        self.assertEqual(policy.validate(with_title), [])

    def test_a_squash_subject_needs_a_placeholder(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {"merges": {"method": "squash", "message_subject": "Release"}},
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_a_merge_subject_needs_a_target(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"message_subject": "Merge {source}"}}
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_a_merge_subject_needs_a_source_or_pr_number(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"message_subject": "Merge into {target}"}}
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_a_merge_template_may_avoid_the_merge_prefix(self) -> None:
        with_pr = policy.deep_merge(
            self.policy,
            {"merges": {"message_subject": "Merged PR #{pr_number} into {target}."}},
        )
        message = "Merged PR #42 into main.\n\nWhat: x.\nWhy now: y.\n"

        self.assertEqual(checks.check_commit(message, with_pr, is_merge=True), [])

    def test_a_merge_message_is_not_guessed_without_a_kind(self) -> None:
        with_pr = policy.deep_merge(
            self.policy,
            {"merges": {"message_subject": "Merged PR #{pr_number} into {target}."}},
        )
        message = "Merged PR #42 into main.\n\nWhat: x.\nWhy now: y.\n"

        self.assertTrue(errors(checks.check_commit(message, with_pr)))

    def test_a_single_parent_commit_that_reads_like_a_merge_stays_a_commit(self) -> None:
        message = "Merge branch 'main' into feat/x\n\nWhy: x.\nVerification: y.\n"
        violations = checks.check_commit(message, self.policy, is_merge=False)

        self.assertTrue(
            any(item.key == "commit.subject" and item.level == "error" for item in violations)
        )

    def test_a_sync_merge_skips_the_subject_template(self) -> None:
        message = "Merge branch 'main' into dev\n\nWhat: x.\nWhy now: y.\n"

        self.assertEqual(checks.check_commit(message, self.policy, is_merge=True), [])

    def test_a_remote_sync_merge_is_recognized(self) -> None:
        message = "Merge remote-tracking branch 'origin/main' into dev\n"

        self.assertEqual(checks.check_commit(message, self.policy, is_merge=True), [])

    def test_a_squash_subject_follows_the_pull_request_scope(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "prs": {"scope": "forbid", "body_sections": []},
            },
        )

        self.assertTrue(errors(checks.check_merge_message("feat(api): x. (#12)\n", squash)))
        self.assertEqual(checks.check_merge_message("feat: x. (#12)\n", squash), [])

    def test_a_squash_subject_ignores_the_commit_scope(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "commits": {"scope": "forbid"},
                "prs": {"scope": "allow", "body_sections": []},
            },
        )

        self.assertEqual(checks.check_merge_message("feat(api): x. (#12)\n", squash), [])

    def test_a_squash_title_ignores_the_github_suffix(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "prs": {"body_sections": []},
                "add_period": {"title": "require"},
            },
        )

        self.assertEqual(checks.check_merge_message("feat: added a thing. (#12)\n", squash), [])
        self.assertTrue(errors(checks.check_merge_message("feat: added a thing (#12)\n", squash)))

    def test_a_sync_merge_owes_no_body(self) -> None:
        message = "Merge branch 'main' into dev\n"

        self.assertEqual(checks.check_commit(message, self.policy, is_merge=True), [])

    def test_past_tense_is_accepted(self) -> None:
        message = VALID_COMMIT.replace("validate commit messages", "validated commit messages", 1)
        self.assertEqual(checks.check_commit(message, self.policy), [])

    def test_a_trailing_period_is_accepted(self) -> None:
        message = VALID_COMMIT.replace("policy\n", "policy.\n", 1)
        self.assertEqual(checks.check_commit(message, self.policy), [])

    def test_english_policy_warns_on_cjk(self) -> None:
        message = "feat(contour): 新增檢查器\n\nWhy: x.\nVerification: y.\n"
        self.assertTrue(warnings(checks.check_commit(message, self.policy)))

    def test_zh_policy_accepts_cjk(self) -> None:
        localised = policy.deep_merge(self.policy, {"commits": {"language": "zh-Hant"}})
        message = "feat(contour): 新增檢查器\n\nWhy: 因為。\nVerification: 通過。\n"
        self.assertEqual(checks.check_commit(message, localised), [])


class SquashLandingTest(unittest.TestCase):
    """A landed squash commit keeps the commits rules, with two allowances."""

    def setUp(self) -> None:
        self.policy = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "commits": {"body_required": ["why", "verification"]},
                "prs": {"body_sections": ["why", "verification"]},
            },
        )
        self.message = (
            "feat: a squash landing (#12)\n\n"
            "### Why\n\nBecause the body uses headings.\n\n"
            "### Verification\n\nRan the gate.\n"
        )

    def test_a_landed_squash_message_with_headings_passes(self) -> None:
        self.assertEqual(checks.check_commit(self.message, self.policy, landed=True), [])

    def test_the_suffix_is_dropped_before_the_period_rule(self) -> None:
        required = policy.deep_merge(
            self.policy, {"add_period": {"commit_subject": "require"}}
        )
        message = self.message.replace("landing (#12)", "landing. (#12)")

        self.assertEqual(checks.check_commit(message, required, landed=True), [])

    def test_a_required_squash_coauthor_does_not_block_the_landing(self) -> None:
        coauthors = policy.deep_merge(self.policy, {"merges": {"coauthors": "require"}})
        message = self.message + "Co-authored-by: A <a@b.c>\n"

        self.assertEqual(checks.check_commit(message, coauthors, landed=True), [])

    def test_a_landed_commit_in_the_label_shape_passes(self) -> None:
        labelled = (
            "feat: a squash landing.\n\nWhy: it fixes the shape.\nVerification: ran the gate.\n"
        )

        self.assertEqual(checks.check_commit(labelled, self.policy, landed=True), [])

    def test_the_same_message_not_landed_fails(self) -> None:
        self.assertTrue(errors(checks.check_commit(self.message, self.policy)))

    def test_a_free_subject_under_a_titleless_template_fails(self) -> None:
        titleless = policy.deep_merge(
            self.policy, {"merges": {"message_subject": "{source}"}}
        )
        message = self.message.replace("feat: a squash landing", "some free-form subject")

        self.assertTrue(errors(checks.check_commit(message, titleless, landed=True)))

    def test_an_opposing_agent_coauthor_rule_fails(self) -> None:
        trailer = "Co-authored-by: DeepSeek <noreply@deepseek.com>\n"

        for commits_rule, merges_rule, body in (
            ("forbid", "require", trailer),
            ("require", "forbid", ""),
        ):
            with self.subTest(commits=commits_rule, merges=merges_rule):
                local = policy.deep_merge(
                    self.policy, {"commits": {"agent_coauthor": commits_rule}}
                )
                local["merges"]["agent_coauthor"] = merges_rule
                local["commits"]["agents"] = ["noreply@deepseek.com"]

                self.assertTrue(
                    errors(checks.check_commit(self.message + body, local, landed=True))
                )

    def test_a_label_section_with_a_subheading_still_passes(self) -> None:
        local = policy.deep_merge(self.policy, {"commits": {"body_required": ["why"]}})
        message = "feat: a landing.\n\nWhy:\n### Context\nbecause it does.\n"

        self.assertEqual(checks.check_commit(message, local, landed=True), [])

    def test_a_section_ended_by_another_label_is_empty(self) -> None:
        local = policy.deep_merge(self.policy, {"commits": {"body_required": ["why"]}})
        message = "feat: a landing.\n\nWhy:\nRisk: x.\n"

        found = checks.check_commit(message, local, landed=True)

        self.assertEqual(errors(found), ['section "why" is empty'])

    def test_a_required_scope_still_fails(self) -> None:
        scoped = policy.deep_merge(self.policy, {"commits": {"scope": "require"}})

        self.assertTrue(errors(checks.check_commit(self.message, scoped, landed=True)))

    def test_a_missing_section_still_fails(self) -> None:
        message = "feat: a squash landing (#12)\n\n### Why\n\nx\n"

        self.assertTrue(errors(checks.check_commit(message, self.policy, landed=True)))

    def test_a_commit_that_fails_both_reports_the_commits_findings(self) -> None:
        message = "feat: a squash landing (#12)\n\n### Why\n\n"
        found = checks.check_commit(message, self.policy, landed=True)

        self.assertEqual(
            errors(found),
            ['section "why" is empty', 'missing required section "verification"'],
        )

    def test_a_matching_merge_template_does_not_exempt_the_subject(self) -> None:
        merged = policy.deep_merge(
            self.policy,
            {"merges": {"message_subject": "Merge branch '{source}' into {target}"}},
        )
        message = self.message.replace(
            "feat: a squash landing", "Merge branch 'some free words' into main"
        )

        self.assertTrue(errors(checks.check_commit(message, merged, landed=True)))

    def test_a_merge_method_is_unchanged(self) -> None:
        merged = policy.deep_merge(self.policy, {"merges": {"method": "merge"}})

        self.assertTrue(errors(checks.check_commit(self.message, merged, landed=True)))


class CoauthorTest(unittest.TestCase):
    """Agent and squash co-author trailers."""

    AGENT_EMAIL = "claude@example.com"
    AGENT = f"Claude <{AGENT_EMAIL}>"

    def agent_policy(self, rule: str) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {"commits": {"agent_coauthor": rule, "agents": [self.AGENT_EMAIL]}},
        )

    def body(self, trailer: str | None = None) -> str:
        text = "Why: y.\nVerification: z."

        return text + (f"\n\nCo-authored-by: {trailer}" if trailer else "")

    def test_require_needs_the_agent_line(self) -> None:
        required = self.agent_policy("require")
        message = "feat: x.\n\n" + self.body()

        self.assertTrue(errors(checks.check_commit(message, required)))
        self.assertEqual(
            checks.check_commit(message + f"\n\nCo-authored-by: {self.AGENT}", required),
            [],
        )

    def test_forbid_rejects_every_coauthor(self) -> None:
        forbidden = self.agent_policy("forbid")
        human = "A Person <a@example.com>"

        self.assertTrue(
            errors(
                checks.check_commit(
                    "feat: x.\n\n" + self.body(self.AGENT), forbidden
                )
            )
        )
        self.assertTrue(
            errors(checks.check_commit("feat: x.\n\n" + self.body(human), forbidden))
        )
        self.assertEqual(checks.check_commit("feat: x.\n\n" + self.body(), forbidden), [])

    def test_allow_accepts_a_listed_agent(self) -> None:
        allowed = self.agent_policy("allow")

        self.assertEqual(
            checks.check_commit("feat: x.\n\n" + self.body(self.AGENT), allowed), []
        )

    def test_allow_rejects_an_unlisted_agent(self) -> None:
        allowed = self.agent_policy("allow")
        human = "A Person <a@example.com>"

        self.assertTrue(
            errors(checks.check_commit("feat: x.\n\n" + self.body(human), allowed))
        )

    def test_a_pull_request_body_has_its_own_rule(self) -> None:
        required = policy.deep_merge(
            policy.DEFAULTS,
            {
                "commits": {"agents": [self.AGENT_EMAIL]},
                "prs": {"agent_coauthor": "require", "body_sections": []},
            },
        )

        self.assertTrue(errors(checks.check_pr_text("feat: x.", self.body(), required)))
        self.assertEqual(
            checks.check_pr_text("feat: x.", self.body(self.AGENT), required), []
        )

    def test_the_pull_request_rule_is_independent_of_the_commit_rule(self) -> None:
        commits_forbid = policy.deep_merge(
            self.agent_policy("forbid"),
            {"prs": {"agent_coauthor": "allow", "body_sections": []}},
        )

        self.assertEqual(
            checks.check_pr_text("feat: x.", self.body(self.AGENT), commits_forbid), []
        )

    def test_the_agent_list_is_a_candidate_set(self) -> None:
        candidates = policy.deep_merge(
            policy.DEFAULTS,
            {
                "commits": {
                    "agent_coauthor": "require",
                    "agents": ["one@example.com", self.AGENT_EMAIL],
                }
            },
        )

        self.assertEqual(
            checks.check_commit("feat: x.\n\n" + self.body(self.AGENT), candidates), []
        )

    def test_agents_must_be_emails(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {"commits": {"agent_coauthor": "require", "agents": ["Claude"]}},
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_an_empty_list_with_allow_is_a_note(self) -> None:
        empty = policy.deep_merge(
            policy.DEFAULTS,
            {"commits": {"agent_coauthor": "allow", "agents": []}},
        )

        found = policy.validate(empty, {"commits": {"agent_coauthor": "allow"}})

        self.assertTrue(
            any(item.key == "commits.agent_coauthor" for item in found if item.level == "note")
        )
        self.assertEqual(
            checks.check_commit("feat: x.\n\n" + self.body(self.AGENT), empty), []
        )

    def test_a_note_does_not_fail_strict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            (root / ".contour").mkdir()
            (root / ".contour" / "policy.toml").write_text(
                '[commits]\nagent_coauthor = "allow"\n', encoding="utf-8"
            )
            output = io.StringIO()

            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(
                io.StringIO()
            ):
                code = cli.main(["--root", str(root), "check", "--strict"])

            self.assertEqual(code, 0)
            self.assertIn("note:", output.getvalue())
            self.assertIn("1 note(s)", output.getvalue())

    def test_a_note_appears_in_the_json_counts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            (root / ".contour").mkdir()
            (root / ".contour" / "policy.toml").write_text(
                '[commits]\nagent_coauthor = "allow"\n', encoding="utf-8"
            )
            output = io.StringIO()

            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(
                io.StringIO()
            ):
                code = cli.main(["--root", str(root), "check", "--json"])

            payload = json.loads(output.getvalue())

            self.assertEqual(code, 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["notes"], 1)

    def test_forbid_ignores_the_list(self) -> None:
        empty = policy.deep_merge(
            policy.DEFAULTS,
            {"commits": {"agent_coauthor": "forbid", "agents": []}},
        )

        self.assertTrue(
            errors(checks.check_commit("feat: x.\n\n" + self.body(self.AGENT), empty))
        )
        self.assertEqual(policy.validate(empty), [])

    def test_a_required_pr_rule_needs_the_agent_list(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"prs": {"agent_coauthor": "require"}}
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_squash_landing_requires_its_authors(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {
                    "method": "squash",
                    "message_subject": "{title}",
                    "coauthors": "require",
                },
                "prs": {"body_sections": []},
            },
        )
        message = "feat: x.\n\nCo-authored-by: A Person <a@e>"

        self.assertEqual(
            checks.check_merge_message(message, squash, authors=["A Person <a@e>"]), []
        )
        self.assertTrue(
            errors(
                checks.check_merge_message("feat: x.", squash, authors=["A Person <a@e>"])
            )
        )
        self.assertTrue(warnings(checks.check_merge_message("feat: x.", squash)))

    def test_a_forbidden_squash_coauthor_is_rejected(self) -> None:
        squash = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {
                    "method": "squash",
                    "message_subject": "{title}",
                    "coauthors": "forbid",
                },
                "prs": {"body_sections": []},
            },
        )
        message = "feat: x.\n\nCo-authored-by: A Person <a@e>"

        self.assertTrue(errors(checks.check_merge_message(message, squash)))

    def merge_policy(self, rule: str) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"agent_coauthor": rule},
                "commits": {"agents": [self.AGENT_EMAIL]},
            },
        )

    def test_a_merge_message_follows_the_merge_rule(self) -> None:
        required = self.merge_policy("require")
        message = "Merge branch 'feat/x' into main\n\nWhat: x."

        self.assertTrue(errors(checks.check_commit(message, required, is_merge=True)))
        self.assertEqual(
            checks.check_commit(
                message + f"\n\nCo-authored-by: {self.AGENT}", required, is_merge=True
            ),
            [],
        )

    def test_a_sync_merge_skips_the_merge_rule(self) -> None:
        required = self.merge_policy("require")

        self.assertEqual(
            checks.check_commit("Merge branch 'main' into dev", required, is_merge=True), []
        )

    def test_a_squash_landing_follows_the_merge_rule(self) -> None:
        squash = policy.deep_merge(
            self.merge_policy("require"),
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "prs": {"body_sections": []},
            },
        )

        self.assertTrue(errors(checks.check_merge_message("feat: x.", squash)))
        self.assertEqual(
            checks.check_merge_message(
                f"feat: x.\n\nCo-authored-by: {self.AGENT}", squash
            ),
            [],
        )

    def test_merge_agent_requires_the_list(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"agent_coauthor": "require"}}
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_agent_coauthor_requires_a_list_of_agents(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"commits": {"agent_coauthor": "require"}}
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_coauthors_warns_outside_squash(self) -> None:
        warned = policy.deep_merge(
            policy.DEFAULTS, {"merges": {"coauthors": "require"}}
        )

        self.assertTrue(
            any(
                item.key == "merges.coauthors" and item.level == "warning"
                for item in policy.validate(warned)
            )
        )


class AddPeriodTest(unittest.TestCase):
    """`[add_period]` decides the punctuation of each kind of text."""

    def policy_for(self, **rules: str) -> dict:
        return policy.deep_merge(policy.DEFAULTS, {"add_period": rules})

    def message(self, subject: str) -> str:
        return f"{subject}\n\nWhy: x.\nVerification: y.\n"

    def problems(self, found: list) -> list:
        return [item for item in found if item.level == "error"]

    def squash_with(self, **rules: str) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash", "message_subject": "{title}"},
                "prs": {"body_sections": []},
                "add_period": dict(rules),
            },
        )

    def test_commit_subject_require_rejects_a_missing_period(self) -> None:
        found = checks.check_commit(
            self.message("feat: added a thing"), self.policy_for(commit_subject="require")
        )

        self.assertTrue(any(item.key == "commit.subject" for item in self.problems(found)))

    def test_commit_subject_require_accepts_a_period(self) -> None:
        found = checks.check_commit(
            self.message("feat: added a thing."), self.policy_for(commit_subject="require")
        )

        self.assertEqual(found, [])

    def test_commit_subject_forbid_rejects_a_period(self) -> None:
        found = checks.check_commit(
            self.message("feat: added a thing."), self.policy_for(commit_subject="forbid")
        )

        self.assertTrue(any(item.key == "commit.subject" for item in self.problems(found)))

    def test_commit_subject_allow_accepts_both(self) -> None:
        for subject in ("feat: added a thing", "feat: added a thing."):
            found = checks.check_commit(self.message(subject), self.policy_for())

            self.assertEqual(found, [])

    def test_a_free_subject_still_obeys_the_period_rule(self) -> None:
        found = checks.check_commit(
            self.message("a free subject"),
            policy.deep_merge(
                policy.DEFAULTS,
                {"commits": {"format": "free"}, "add_period": {"commit_subject": "require"}},
            ),
        )

        self.assertTrue(any("period" in item.message for item in self.problems(found)))

    def test_merge_subject_follows_its_rule(self) -> None:
        merged = self.policy_for(merge_subject="forbid")
        message = "Merge branch 'feat/x' into main.\n\nWhat: x.\nWhy now: y.\n"
        found = checks.check_merge_message(message, merged)

        self.assertTrue(any(item.key == "merge.subject" for item in self.problems(found)))

    def test_title_follows_its_rule(self) -> None:
        squash = self.squash_with(title="require")
        found = checks.check_merge_message("feat: added a thing\n", squash)

        self.assertTrue(any(item.key == "commit.subject" for item in self.problems(found)))
        self.assertEqual(checks.check_merge_message("feat: added a thing.\n", squash), [])

    def test_a_paragraph_quote_and_bullet_follow_their_rules(self) -> None:
        squash = self.squash_with(pr_paragraph="require", pr_quote="require", pr_bullet="forbid")
        message = (
            "feat: added a thing.\n\n"
            "A paragraph without a period\n\n"
            "- a bullet with a period.\n\n"
            "> a quote without a period\n"
        )
        found = checks.check_merge_message(message, squash)
        keys = {item.key for item in self.problems(found)}

        self.assertEqual(keys, {"prs.paragraph", "prs.bullet", "prs.quote"})

    def test_headings_and_code_are_skipped(self) -> None:
        squash = self.squash_with(pr_paragraph="require", pr_bullet="require")
        message = (
            "feat: added a thing.\n\n"
            "### Summary without a period\n\n"
            "```\ncode without a period\n```\n"
        )

        self.assertEqual(checks.check_merge_message(message, squash), [])

    def test_pr_title_is_accepted_and_not_read(self) -> None:
        periods = self.policy_for(pr_title="require")
        found = checks.check_commit(self.message("feat: added a thing"), periods)

        self.assertEqual(found, [])

    def test_an_unknown_value_is_an_error(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"add_period": {"commit_subject": "always"}}
        )

        self.assertTrue(errors(policy.validate(broken)))


class MergeDetectionCliTest(unittest.TestCase):
    """The CLI asks git before it guesses a merge from the text."""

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

        self.git("switch", "-q", "-c", "feat/x")
        (self.root / "b.txt").write_text("b", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat: work")
        self.git("switch", "-q", "main")
        self.git(
            "merge",
            "--no-ff",
            "feat/x",
            "-m",
            "Merged PR #7 into main.",
            "-m",
            "What: lands the work.",
        )

        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            '[merges]\nmessage_subject = "Merged PR #{pr_number} into {target}."\n'
            'message_body_required = ["what"]\n',
            encoding="utf-8",
        )

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def test_the_cli_reads_the_parent_count(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--root", str(self.root), "check", "--commit", "HEAD"])

        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
