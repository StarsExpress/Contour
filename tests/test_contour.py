"""Tests for Contour's policy model, checks and scaffold."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contour import archive, checks, cli, hooks, policy, scaffold, work  # noqa: E402

VALID_COMMIT = """feat(contour): validate commit messages against the repository policy

Why: agents invented their own style per session.
Verification: python -m unittest -> ok.
"""

VALID_MERGE = """Merge branch 'feat/contour-check' into main

What: adds the checker.
Why now: the branch is green.
"""


def errors(violations: list[policy.Violation]) -> list[str]:
    return [item.message for item in violations if item.level == "error"]


def warnings(violations: list[policy.Violation]) -> list[str]:
    return [item.message for item in violations if item.level == "warning"]


class DefaultPolicyTest(unittest.TestCase):
    def test_defaults_validate_cleanly(self) -> None:
        self.assertEqual(policy.validate(policy.load(Path("/nonexistent"))), [])

    def test_render_round_trips(self) -> None:
        rendered = scaffold.render_policy(policy.load(Path("/nonexistent")))
        parsed = tomllib.loads(rendered)
        self.assertEqual(policy.validate(policy.deep_merge(policy.DEFAULTS, parsed)), [])

    def test_unknown_key_is_rejected(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"commits": {"subjet_max": 10}})
        self.assertTrue(any("subjet_max" in item for item in errors(policy.validate(broken))))

    def test_naming_needs_both_placeholders(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"branch": {"naming": "feature/{slug}"}})
        self.assertTrue(any("{type}" in item for item in errors(policy.validate(broken))))

    def test_squash_with_merge_subject_warns(self) -> None:
        contradictory = policy.deep_merge(policy.DEFAULTS, {"merges": {"method": "squash"}})
        self.assertTrue(warnings(policy.validate(contradictory)))

    def test_a_work_dir_must_not_point_at_the_repository_machinery(self) -> None:
        for value in (".", "./", "~", ".git", ".contour"):
            broken = policy.deep_merge(policy.DEFAULTS, {"work": {"dir": value}})
            self.assertTrue(errors(policy.validate(broken)), value)

    def test_an_archive_dir_must_not_point_at_the_repository_machinery(self) -> None:
        for value in (".", "~", ".git", ".contour"):
            broken = policy.deep_merge(
                policy.DEFAULTS, {"archive": {"enabled": True, "dir": value}}
            )
            self.assertTrue(errors(policy.validate(broken)), value)

    def test_a_scope_rule_must_be_a_tri_state(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"commits": {"scope": "sometimes"}})

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_forbidden_scope_warns_about_the_scope_list(self) -> None:
        contradictory = policy.deep_merge(
            policy.DEFAULTS,
            {"commits": {"scope": "forbid", "scopes": ["api"]}},
        )

        self.assertTrue(
            any(
                item.key == "commits.scopes" and item.level == "warning"
                for item in policy.validate(contradictory)
            )
        )

    def test_squash_on_a_long_lived_side_warns_about_fast_forward(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash"},
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
            },
        )

        self.assertTrue(
            any(
                item.key == "sync.after_merge" and item.level == "warning"
                for item in policy.validate(broken)
            )
        )

    def test_squash_on_a_long_lived_side_accepts_reset(self) -> None:
        fixed = policy.deep_merge(
            policy.DEFAULTS,
            {
                "merges": {"method": "squash"},
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
                "sync": {"after_merge": "reset"},
            },
        )

        self.assertEqual(
            [
                item
                for item in policy.validate(fixed)
                if item.key == "sync.after_merge" and item.level == "warning"
            ],
            [],
        )

    def test_a_repository_must_allow_one_landing_path(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {
                "commits": {
                    "allow_direct_to_default": False,
                    "allow_pr_to_default": False,
                }
            },
        )

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_pull_request_workflow_needs_a_side_branch(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"branch": {"side": "none"}})

        self.assertTrue(errors(policy.validate(broken)))

    def test_a_trunk_only_workflow_skips_the_side_rules(self) -> None:
        trunk_only = policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {"side": "short-lived", "long_lived": ["dev"]},
                "commits": {
                    "allow_direct_to_default": True,
                    "allow_pr_to_default": False,
                },
            },
        )

        self.assertEqual(errors(policy.validate(trunk_only)), [])

    def test_work_dir_cannot_escape_with_a_relative_path(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"work": {"dir": "../outside"}})
        self.assertTrue(errors(policy.validate(broken)))

    def test_work_dir_accepts_an_absolute_external_directory(self) -> None:
        external = policy.deep_merge(policy.DEFAULTS, {"work": {"dir": "/tmp/contour-staging"}})
        self.assertEqual(policy.validate(external), [])

    def test_after_merge_defaults_to_fast_forward(self) -> None:
        self.assertEqual(policy.validate(policy.DEFAULTS), [])
        self.assertEqual(policy.DEFAULTS["sync"]["after_merge"], "fast-forward")

    def test_after_merge_rejects_an_unknown_value(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"sync": {"after_merge": "later"}})
        self.assertTrue(errors(policy.validate(broken)))

    def test_fast_forward_after_merge_is_inert_on_a_short_lived_side(self) -> None:
        short = policy.deep_merge(
            policy.DEFAULTS,
            {"branch": {"side": "short-lived"}, "sync": {"after_merge": "fast-forward"}},
        )
        self.assertEqual(policy.validate(short), [])

    def test_fast_forward_after_merge_is_valid_on_a_long_lived_side(self) -> None:
        valid = policy.deep_merge(
            policy.DEFAULTS,
            {
                "branch": {"side": "long-lived", "long_lived": ["dev"]},
                "sync": {"after_merge": "fast-forward"},
            },
        )
        self.assertEqual(policy.validate(valid), [])

    def test_pr_sections_may_be_any_label(self) -> None:
        custom = policy.deep_merge(
            policy.DEFAULTS,
            {"prs": {"body_sections": ["summary", "changes", "verification"]}},
        )
        self.assertEqual(policy.validate(custom), [])

    def test_pr_sections_must_be_lowercase_labels(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"prs": {"body_sections": ["Summary"]}})
        self.assertTrue(errors(policy.validate(broken)))

    def test_pr_sections_must_not_repeat(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS, {"prs": {"body_sections": ["summary", "summary"]}}
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_long_lived_branches_are_required_when_the_side_is_long_lived(self) -> None:
        policy_without = policy.deep_merge(policy.DEFAULTS, {"branch": {"side": "long-lived"}})
        keys = [item.key for item in policy.validate(policy_without) if item.level == "error"]
        self.assertIn("branch.long_lived", keys)

    def test_long_lived_branches_are_rejected_on_a_short_lived_side(self) -> None:
        policy_with = policy.deep_merge(policy.DEFAULTS, {"branch": {"long_lived": ["dev"]}})
        keys = [item.key for item in policy.validate(policy_with) if item.level == "error"]
        self.assertIn("branch.long_lived", keys)

    def test_long_lived_must_not_repeat_the_trunk(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {"branch": {"side": "long-lived", "long_lived": ["main"]}},
        )
        self.assertTrue(any("branch.default" in item for item in errors(policy.validate(broken))))

    def test_long_lived_must_be_branch_names(self) -> None:
        broken = policy.deep_merge(
            policy.DEFAULTS,
            {"branch": {"side": "long-lived", "long_lived": ["Dev Branch"]}},
        )
        self.assertTrue(errors(policy.validate(broken)))

    def test_agent_may_merge_accepts_the_three_modes(self) -> None:
        for mode in ("never", "on_request", "always"):
            merged = policy.deep_merge(policy.DEFAULTS, {"merges": {"agent_may_merge": mode}})
            self.assertEqual(policy.validate(merged), [], mode)

    def test_agent_may_merge_still_accepts_booleans(self) -> None:
        for legacy in (True, False):
            merged = policy.deep_merge(policy.DEFAULTS, {"merges": {"agent_may_merge": legacy}})
            self.assertEqual(policy.validate(merged), [], legacy)

    def test_agent_may_merge_rejects_other_strings(self) -> None:
        broken = policy.deep_merge(policy.DEFAULTS, {"merges": {"agent_may_merge": "sometimes"}})
        self.assertTrue(errors(policy.validate(broken)))

    def test_rebase_on_long_lived_branch_warns(self) -> None:
        risky = policy.deep_merge(
            policy.DEFAULTS,
            {"branch": {"side": "long-lived"}, "sync": {"strategy": "rebase"}},
        )
        self.assertTrue(warnings(policy.validate(risky)))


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


class InitTest(unittest.TestCase):
    def test_init_writes_the_expected_files_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            reports = scaffold.init(
                root, default_branch="develop", side="long-lived", long_lived=["dev"]
            )
            created = {
                report.path.relative_to(root).as_posix()
                for report in reports
                if report.action == "created"
            }

            self.assertIn(".contour/policy.toml", created)
            self.assertIn(".contour/FORMATS.md", created)

            self.assertIn(".agents/skills/contour/SKILL.md", created)
            self.assertIn(".agents/skills/contour/references/FORMATS.md", created)
            self.assertIn(".agents/skills/contour/references/policy.toml", created)

            self.assertIn(".claude/skills/contour/SKILL.md", created)
            self.assertIn(".github/pull_request_template.md", created)

            self.assertIn("AGENTS.md", created)
            self.assertIn("CLAUDE.md", created)

            effective = policy.load(root)
            self.assertEqual(effective["branch"]["default"], "develop")
            self.assertEqual(effective["branch"]["side"], "long-lived")
            self.assertEqual(effective["branch"]["long_lived"], ["dev"])
            self.assertEqual(policy.validate(effective), [])

            second = scaffold.init(root)
            self.assertFalse(
                [report for report in second if report.action in ("created", "updated")]
            )
            text = (root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(text.count(scaffold.AGENTS_BEGIN), 1)
            claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertEqual(claude.count(scaffold.CLAUDE_BEGIN), 1)

    def test_init_names_an_existing_file_it_appends(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            (root / "AGENTS.md").write_text("# ours\n", encoding="utf-8")
            (root / "CLAUDE.md").write_text("# ours\n", encoding="utf-8")

            reports = scaffold.init(root)
            agents = next(report for report in reports if report.path.name == "AGENTS.md")
            claude = next(report for report in reports if report.path.name == "CLAUDE.md")

            self.assertEqual(agents.action, "updated")
            self.assertIn("existing file, Contour block appended", agents.detail)
            self.assertEqual(claude.action, "updated")
            self.assertIn("existing file, Contour block appended", claude.detail)
            self.assertEqual((root / "AGENTS.md").read_text(encoding="utf-8").count("# ours"), 1)
            self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8").count("# ours"), 1)

    def test_init_reports_updated_files_in_the_closing_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            (root / "AGENTS.md").write_text("# ours\n", encoding="utf-8")
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                code = cli.main(["--root", str(root), "init"])

            self.assertEqual(code, 0)
            self.assertIn("updated 1 existing file(s): AGENTS.md", output.getvalue())

    def test_init_only_policy_writes_nothing_else(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(
                root,
                with_skill=False,
                with_template=False,
                with_formats=False,
                with_agents=False,
            )
            files = sorted(
                path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
            )

            self.assertEqual(files, [".contour/policy.toml"])

    def test_init_no_pr_writes_a_trunk_only_policy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, no_pr=True)
            effective = policy.load(root)
            rendered = (root / ".contour" / "policy.toml").read_text(encoding="utf-8")

            self.assertEqual(effective["branch"]["side"], "none")
            self.assertTrue(effective["commits"]["allow_direct_to_default"])
            self.assertFalse(effective["commits"]["allow_pr_to_default"])

            self.assertEqual(policy.validate(effective), [])
            self.assertNotIn("[prs]", rendered)
            self.assertNotIn("[merges]", rendered)
            self.assertNotIn("[sync]", rendered)

            self.assertFalse((root / ".github" / "pull_request_template.md").exists())
            formats = (root / ".contour" / "FORMATS.md").read_text(encoding="utf-8")
            self.assertNotIn("## Pull request", formats)

    def test_side_none_implies_the_two_switches(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, side="none")
            effective = policy.load(root)

            self.assertTrue(effective["commits"]["allow_direct_to_default"])
            self.assertFalse(effective["commits"]["allow_pr_to_default"])

    def test_a_fresh_init_is_clean_under_strict(self) -> None:
        for options in ({}, {"direct": True}, {"no_pr": True}, {"method": "squash"}):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / ".git").mkdir()
                scaffold.init(root, **options)
                effective = policy.load(root)
                raw = (root / ".contour" / "policy.toml").read_text(encoding="utf-8")

                import tomllib

                self.assertEqual(
                    policy.validate(effective, tomllib.loads(raw)), [], options
                )

    def test_no_pr_conflicts_with_a_side(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            errors_io = io.StringIO()

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                errors_io
            ):
                code = cli.main(
                    ["--root", str(root), "init", "--no-pr", "--side", "short-lived"]
                )

            self.assertEqual(code, 2)
            self.assertIn("--no-pr", errors_io.getvalue())

    def test_a_default_init_matches_the_shared_scaffold(self) -> None:
        assets = ROOT / "skills" / "contour" / "references" / "scaffold"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root)
            pairs = (
                (".contour/policy.toml", "policy.toml"),
                (".contour/FORMATS.md", "FORMATS.md"),
                (".github/pull_request_template.md", "pull_request_template.md"),
            )

            for written, shared in pairs:
                self.assertEqual(
                    (root / written).read_text(encoding="utf-8"),
                    (assets / shared).read_text(encoding="utf-8"),
                )

    def test_the_shared_scaffold_matches_its_renderers(self) -> None:
        assets = ROOT / "skills" / "contour" / "references" / "scaffold"

        self.assertEqual(
            (assets / "policy.toml").read_text(encoding="utf-8"),
            scaffold.render_policy(policy.DEFAULTS),
        )
        self.assertEqual(
            (assets / "FORMATS.md").read_text(encoding="utf-8"),
            scaffold.render_formats(policy.DEFAULTS),
        )
        self.assertEqual(
            (assets / "pull_request_template.md").read_text(encoding="utf-8"),
            scaffold.render_pr_template(policy.DEFAULTS),
        )

    def test_init_keeps_an_existing_formats_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            formats = root / ".contour" / "FORMATS.md"
            formats.parent.mkdir(parents=True)
            formats.write_text("# ours\n", encoding="utf-8")

            scaffold.init(root)

            self.assertEqual(formats.read_text(encoding="utf-8"), "# ours\n")

    def test_the_formats_stub_follows_the_policy_labels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, method="squash")
            text = (root / ".contour" / "FORMATS.md").read_text(encoding="utf-8")

            self.assertIn("### Why", text)
            self.assertIn("### What", text)
            self.assertIn("### Verification", text)
            self.assertIn("### Risk", text)

    def test_init_can_skip_the_template_and_the_agent_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, with_template=False, with_agents=False)

            self.assertTrue((root / ".agents" / "skills" / "contour" / "SKILL.md").is_file())
            self.assertFalse((root / ".github" / "pull_request_template.md").exists())
            self.assertFalse((root / "AGENTS.md").exists())
            self.assertFalse((root / "CLAUDE.md").exists())

    def test_the_shipped_formats_example_passes_the_defaults(self) -> None:
        text = (ROOT / "skills" / "contour" / "references" / "FORMATS.md").read_text(
            encoding="utf-8"
        )
        block = text.split("## Pull request")[1].split("```")[1].strip("\n")
        lines = block.splitlines()
        found = checks.check_pr_text(lines[0], "\n".join(lines[1:]), policy.DEFAULTS)

        self.assertEqual(found, [])

    def test_init_squash_on_a_long_lived_side_resets_after_merge(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, method="squash", side="long-lived", long_lived=["dev"])
            effective = policy.load(root)

            self.assertEqual(effective["sync"]["after_merge"], "reset")
            self.assertEqual(policy.validate(effective), [])

    def test_init_follows_the_github_ruleset_for_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()

            for detected, expected in ((True, "require"), (False, "off"), (None, "require")):
                with mock.patch(
                    "contour.scaffold.requires_up_to_date", return_value=detected
                ):
                    scaffold.init(root, force=True)

                self.assertEqual(policy.load(root)["prs"]["align"], expected)

    def test_init_direct_only_allows_direct_commits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, direct=True)
            effective = policy.load(root)

            self.assertTrue(effective["commits"]["allow_direct_to_default"])
            self.assertEqual(effective["branch"]["side"], "short-lived")
            self.assertTrue(effective["commits"]["allow_pr_to_default"])
            self.assertEqual(policy.validate(effective), [])

    def test_pr_template_follows_the_policy(self) -> None:
        rendered = scaffold.render_pr_template(policy.load(Path("/nonexistent")))
        for title in ("## Why", "## What", "## Verification", "## Risk"):
            self.assertIn(title, rendered)

    def test_pr_template_omits_unlisted_sections(self) -> None:
        trimmed = policy.deep_merge(
            policy.load(Path("/nonexistent")), {"prs": {"body_sections": ["why"]}}
        )
        rendered = scaffold.render_pr_template(trimmed)
        self.assertIn("## Why", rendered)
        self.assertNotIn("## Verification", rendered)

    def test_pr_template_renders_a_custom_label(self) -> None:
        custom = policy.deep_merge(
            policy.load(Path("/nonexistent")),
            {"prs": {"body_sections": ["summary", "changes"]}},
        )
        rendered = scaffold.render_pr_template(custom)
        self.assertIn("## Summary", rendered)
        self.assertIn("## Changes", rendered)


class StealthTest(unittest.TestCase):
    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        (self.root / ".git").mkdir()

    def init(self, *extra: str) -> tuple[int, str]:
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(["--root", str(self.root), "init", "--stealth", *extra])

        return code, output.getvalue()

    def test_stealth_writes_only_the_contour_directory(self) -> None:
        code, _ = self.init()

        self.assertEqual(code, 0)
        files = sorted(
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file() and ".git" not in path.parts
        )

        self.assertEqual(
            files,
            [".contour/.gitignore", ".contour/FORMATS.md", ".contour/policy.toml"],
        )
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertFalse((self.root / "CLAUDE.md").exists())
        self.assertFalse((self.root / ".github").exists())
        self.assertFalse((self.root / ".agents").exists())
        self.assertFalse((self.root / ".claude").exists())

    def test_stealth_hides_the_contour_directory_from_git(self) -> None:
        self.init()
        gitignore = (self.root / ".contour" / ".gitignore").read_text(encoding="utf-8")

        self.assertEqual(gitignore, "*\n")

        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        status = subprocess.run(
            ["git", "-C", str(self.root), "status", "--short"],
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual(status.stdout.strip(), "")

    def test_stealth_is_idempotent(self) -> None:
        self.init()
        code, output = self.init()

        self.assertEqual(code, 0)
        self.assertIn("already ignores everything", output)
        gitignore = (self.root / ".contour" / ".gitignore").read_text(encoding="utf-8")

        self.assertEqual(gitignore.count("*"), 1)

    def test_stealth_dry_run_reports_the_gitignore(self) -> None:
        code, output = self.init("--dry-run")

        self.assertEqual(code, 0)
        self.assertIn(".contour/policy.toml", output)
        self.assertIn(".contour/.gitignore", output)
        self.assertFalse((self.root / ".contour").exists())

    def test_stealth_prints_the_disclosure_reminder(self) -> None:
        code, output = self.init()

        self.assertEqual(code, 0)
        self.assertIn("stays untracked", output)
        self.assertIn("disclosure", output)

    def test_stealth_skips_an_already_tracked_contour_directory(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "t@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "T"], check=True
        )
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text("x\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(self.root), "add", ".contour/policy.toml"], check=True
        )

        code, output = self.init()

        self.assertEqual(code, 0)
        self.assertIn("NOT hidden", output)
        self.assertIn("already tracked", output)
        self.assertNotIn("is ignored by its own .gitignore", output)
        self.assertFalse((self.root / ".contour" / ".gitignore").exists())

    def test_stealth_keeps_an_existing_gitignore(self) -> None:
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / ".gitignore").write_text("*.tmp\n", encoding="utf-8")

        code, output = self.init()

        self.assertEqual(code, 0)
        self.assertIn("NOT hidden", output)
        self.assertIn("existing .gitignore kept", output)
        self.assertNotIn("is ignored by its own .gitignore", output)
        self.assertEqual(
            (self.root / ".contour" / ".gitignore").read_text(encoding="utf-8"),
            "*.tmp\n",
        )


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


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class HookTest(unittest.TestCase):
    """The commit-msg hook is opt-in and never replaces one the repository had."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))

    def test_install_writes_an_executable_hook(self) -> None:
        target = hooks.install(self.root)
        content = target.read_text(encoding="utf-8")

        self.assertTrue(target.is_file())
        self.assertTrue(os.access(target, os.X_OK))
        self.assertIn('contour check --message "$1" --as commit', content)

    def test_install_refuses_an_existing_hook(self) -> None:
        target = hooks.hook_path(self.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#!/bin/sh\n", encoding="utf-8")

        with self.assertRaises(hooks.HookError):
            hooks.install(self.root)

        self.assertEqual(target.read_text(encoding="utf-8"), "#!/bin/sh\n")

    def test_force_replaces_an_existing_hook(self) -> None:
        target = hooks.hook_path(self.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#!/bin/sh\n", encoding="utf-8")

        replaced = hooks.install(self.root, force=True)

        self.assertEqual(replaced, target)
        self.assertIn("contour check", target.read_text(encoding="utf-8"))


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


class FormatsScaffoldTest(unittest.TestCase):
    """The scaffolded examples pass the policy they were rendered from."""

    def render(self, **overrides: dict) -> tuple[str, dict]:
        effective = policy.deep_merge(policy.DEFAULTS, overrides)

        return scaffold.render_formats(effective), effective

    def commit_block(self, text: str) -> str:
        return text.split("## Commit")[1].split("```")[1].strip("\n")

    def pr_block(self, text: str) -> tuple[str, str]:
        block = text.split("## Pull request")[1].split("```")[1].strip("\n")
        lines = block.splitlines()

        return lines[0], "\n".join(lines[1:])

    def test_the_default_examples_pass_their_own_check(self) -> None:
        text, effective = self.render()
        title, body = self.pr_block(text)

        self.assertEqual(checks.check_commit(self.commit_block(text), effective), [])
        self.assertEqual(checks.check_pr_text(title, body, effective), [])

    def test_a_forbidden_period_is_respected(self) -> None:
        text, effective = self.render(add_period={"commit_subject": "forbid"})
        block = self.commit_block(text)

        self.assertFalse(block.splitlines()[0].endswith("."))
        self.assertEqual(checks.check_commit(block, effective), [])

    def test_a_required_scope_is_shown(self) -> None:
        text, effective = self.render(commits={"scope": "require"})

        self.assertIn("feat(scope):", text)
        self.assertEqual(checks.check_commit(self.commit_block(text), effective), [])

    def test_the_named_language_is_used(self) -> None:
        text, effective = self.render(commits={"language": "zh-Hant"})

        self.assertIn("新增一個功能", text)
        self.assertEqual(checks.check_commit(self.commit_block(text), effective), [])

    def test_the_merge_block_follows_the_method(self) -> None:
        merge, _ = self.render()
        self.assertIn("## Merge commit", merge)

        squash, _ = self.render(
            merges={"method": "squash", "message_subject": "{title}"}
        )
        self.assertIn("## Squash landing", squash)
        self.assertNotIn("## Merge commit", squash)

        rebase, _ = self.render(merges={"method": "rebase", "message_subject": ""})
        self.assertNotIn("## Merge commit", rebase)
        self.assertNotIn("## Squash landing", rebase)

    def test_every_language_and_period_passes(self) -> None:
        for language in ("en", "zh-Hant", "mixed"):
            for period in ("allow", "require", "forbid"):
                for method in ("merge", "squash"):
                    overrides = {
                        "merges": {
                            "method": method,
                            "message_subject": "{title}"
                            if method == "squash"
                            else "Merge branch '{source}' into {target}",
                        },
                        "add_period": {
                            key: period
                            for key in (
                                "commit_subject",
                                "merge_subject",
                                "title",
                                "pr_title",
                                "pr_paragraph",
                                "pr_quote",
                                "pr_bullet",
                            )
                        },
                        "commits": {"language": language},
                    }
                    effective = policy.deep_merge(policy.DEFAULTS, overrides)
                    rendered = scaffold.render_formats(effective)
                    heading = (
                        "## Squash landing" if method == "squash" else "## Merge commit"
                    )
                    merge = rendered.split(heading)[1].split("```")[1].strip("\n")
                    title, body = self.pr_block(rendered)

                    context = (language, period, method)

                    self.assertEqual(
                        checks.check_commit(self.commit_block(rendered), effective),
                        [],
                        context,
                    )
                    self.assertEqual(
                        checks.check_pr_text(title, body, effective), [], context
                    )
                    self.assertEqual(
                        checks.check_merge_message(merge, effective), [], context
                    )

    def test_a_full_width_period_satisfies_require(self) -> None:
        effective = policy.deep_merge(
            policy.DEFAULTS,
            {
                "add_period": {"pr_paragraph": "require"},
                "prs": {"body_sections": ["why"]},
            },
        )

        self.assertEqual(
            checks.check_pr_text("feat: x", "### Why\n中文。\n", effective), []
        )

    def test_a_trunk_only_policy_has_no_pr_or_branch_block(self) -> None:
        text, _ = self.render(
            branch={"side": "none"},
            commits={"allow_pr_to_default": False, "allow_direct_to_default": True},
        )

        self.assertNotIn("## Pull request", text)
        self.assertNotIn("## Merge commit", text)
        self.assertNotIn("## Branch names", text)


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


class PolicyValidationTest(unittest.TestCase):
    """An unusable policy ends the run with exit 2, before anything is judged."""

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

        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", "feat: x."],
            check=True,
        )
        (self.root / ".contour").mkdir()

    def write(self, text: str) -> None:
        (self.root / ".contour" / "policy.toml").write_text(text, encoding="utf-8")

    def run_check(self, *extra: str) -> tuple[int, str, str]:
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "check", *extra])

        return code, output.getvalue(), errors.getvalue()

    def test_an_unknown_table_is_an_error(self) -> None:
        self.write("[foo]\nbar = 1\n")
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("unknown table or key", output)

    def test_a_stray_top_level_key_is_an_error(self) -> None:
        self.write("[branch]\ndefault = \"main\"\nstray = 2\n")
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("stray", output)

    def test_a_broken_file_is_one_line_and_exit_two(self) -> None:
        self.write("x = [\n")
        code, _, errors = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("policy.toml", errors)
        self.assertNotIn("Traceback", errors)

    def test_a_wrong_type_stops_before_a_commit_is_judged(self) -> None:
        self.write('[commits]\nsubject_max = "72"\n')
        code, output, _ = self.run_check("--commit", "HEAD")

        self.assertEqual(code, 2)
        self.assertIn("subject_max", output)
        self.assertNotIn("Traceback", output)

    def test_an_unknown_language_is_an_error(self) -> None:
        self.write('[commits]\nlanguage = "klingon"\n')
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("commits.language", output)

    def test_prs_draft_accepts_each_value(self) -> None:
        for value in ("allow", "require", "forbid"):
            with self.subTest(value=value):
                self.write(f'[prs]\ndraft = "{value}"\n')
                code, output, _ = self.run_check()

                self.assertEqual(code, 0, output)
                self.assertNotIn("prs.draft", output)

    def test_prs_agent_may_address_review_accepts_each_value(self) -> None:
        for value in ("never", "on_request", "always"):
            with self.subTest(value=value):
                self.write(f'[prs]\nagent_may_address_review = "{value}"\n')
                code, output, _ = self.run_check()

                self.assertEqual(code, 0, output)
                self.assertNotIn("prs.agent_may_address_review", output)

    def test_the_review_step_limit_accepts_a_positive_integer(self) -> None:
        for value in ("1", "5", "20"):
            with self.subTest(value=value):
                self.write(f"[prs]\nsingle_attempted_address_max_steps = {value}\n")
                code, output, _ = self.run_check()

                self.assertEqual(code, 0, output)
                self.assertNotIn("single_attempted_address_max_steps", output)

    def test_zero_or_a_negative_review_step_limit_is_an_error(self) -> None:
        for value in ("0", "-2"):
            with self.subTest(value=value):
                self.write(f"[prs]\nsingle_attempted_address_max_steps = {value}\n")
                code, output, _ = self.run_check()

                self.assertEqual(code, 2)
                self.assertIn("single_attempted_address_max_steps", output)

    def test_a_string_or_boolean_review_step_limit_is_an_error(self) -> None:
        for value in ('"5"', "true"):
            with self.subTest(value=value):
                self.write(f"[prs]\nsingle_attempted_address_max_steps = {value}\n")
                code, output, _ = self.run_check()

                self.assertEqual(code, 2)
                self.assertIn("single_attempted_address_max_steps", output)

    def test_the_default_review_step_limit_is_five(self) -> None:
        loaded = policy.deep_merge(policy.DEFAULTS, {"prs": {}})

        self.assertEqual(loaded["prs"]["single_attempted_address_max_steps"], 5)

    def test_an_unknown_review_value_is_an_error(self) -> None:
        self.write('[prs]\nagent_may_address_review = "sometimes"\n')
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("prs.agent_may_address_review", output)

    def test_a_missing_review_value_means_on_request(self) -> None:
        loaded = policy.deep_merge(policy.DEFAULTS, {"prs": {}})

        self.assertEqual(loaded["prs"]["agent_may_address_review"], "on_request")

    def test_an_unknown_draft_value_is_an_error(self) -> None:
        self.write('[prs]\ndraft = "someday"\n')
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("prs.draft", output)

    def test_a_missing_draft_means_allow(self) -> None:
        loaded = policy.deep_merge(policy.DEFAULTS, {"prs": {}})

        self.assertEqual(loaded["prs"]["draft"], "allow")

    def test_a_neutral_draft_is_omitted_from_init(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root)
            text = (root / ".contour" / "policy.toml").read_text(encoding="utf-8")

        self.assertNotIn("draft =", text)

    def test_show_refuses_a_policy_with_errors(self) -> None:
        self.write("[foo]\nbar = 1\n")
        errors = io.StringIO()

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "show"])

        self.assertEqual(code, 2)
        self.assertIn("unknown table or key", errors.getvalue())

    def test_a_warning_still_exits_zero(self) -> None:
        self.write(
            '[branch]\nside = "long-lived"\nlong_lived = ["dev"]\n\n[sync]\nstrategy = "rebase"\n'
        )
        code, output, _ = self.run_check()

        self.assertEqual(code, 0)
        self.assertIn("warning", output)


class ClaudePluginTest(unittest.TestCase):
    """The Claude Code plugin points at the canonical skill and the product version."""

    def setUp(self) -> None:
        from contour import __version__

        self.version = __version__
        self.plugin = json.loads(
            (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        self.marketplace = json.loads(
            (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
        )

    def test_the_manifest_names_the_product_and_its_version(self) -> None:
        self.assertEqual(self.plugin["name"], "contour")
        self.assertEqual(self.plugin["version"], self.version)

    def test_the_marketplace_ships_this_repository(self) -> None:
        self.assertEqual(self.marketplace["plugins"][0]["name"], "contour")
        self.assertEqual(self.marketplace["plugins"][0]["source"], "./")

    def test_the_skill_sits_where_claude_code_finds_it(self) -> None:
        self.assertTrue((ROOT / "skills" / "contour" / "SKILL.md").is_file())


class SkillSyncTest(unittest.TestCase):
    def test_package_and_bundle_copies_match_the_source(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "sync_skill.py"), "--check"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BundleSmokeTest(unittest.TestCase):
    def test_bundle_registers_the_skill_and_reads_the_canonical_body(self) -> None:
        result = subprocess.run(
            ["node", str(ROOT / "scripts" / "check_plugin.mjs")],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["skill"], "contour")
        self.assertEqual(payload["inject"], ["skills"])
        self.assertGreater(payload["bytes"], 1000)


def make_git_repo(directory: Path, *, mode: str = "detached") -> Path:
    """Create a repository whose policy selects the requested work mode."""
    directory.mkdir(parents=True, exist_ok=True)

    def run(*args: str) -> None:
        subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "Test")

    (directory / "src").mkdir()
    (directory / "src" / "a.txt").write_text("alpha\n", encoding="utf-8")
    (directory / "src" / "b.txt").write_text("beta\n", encoding="utf-8")
    run("add", ".")
    run("commit", "-q", "-m", "seed")

    policy_file = directory / ".contour" / "policy.toml"
    policy_file.parent.mkdir(parents=True, exist_ok=True)
    policy_file.write_text(f'[work]\nmode = "{mode}"\ndir = ".contour/work"\n', encoding="utf-8")
    return directory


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


class DefaultsImmutabilityTest(unittest.TestCase):
    """A default policy is the module's state; nothing may mutate it."""

    def test_init_does_not_mutate_the_defaults(self) -> None:
        before = copy.deepcopy(policy.DEFAULTS)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, default_branch="develop", side="long-lived", long_lived=["dev"])

        self.assertEqual(policy.DEFAULTS, before)

    def test_loading_a_missing_policy_does_not_mutate_the_defaults(self) -> None:
        before = copy.deepcopy(policy.DEFAULTS)
        loaded = policy.load(Path("/nonexistent"))
        loaded["branch"]["default"] = "changed"

        self.assertEqual(policy.DEFAULTS, before)


class TemplateTest(unittest.TestCase):
    """A literal brace is written doubled, and both readers share the tokenizer."""

    def squash(self, template: str) -> dict:
        return policy.deep_merge(
            policy.DEFAULTS,
            {"merges": {"method": "squash", "message_subject": template}},
        )

    def test_a_doubled_brace_is_literal(self) -> None:
        self.assertEqual(policy.validate(self.squash("Land {{wip}} {title}")), [])

    def test_a_doubled_brace_template_matches(self) -> None:
        pattern = checks.merge_pattern(self.squash("Land {{wip}} {title}"))
        match = pattern.match("Land {wip} feat: added x")

        self.assertIsNotNone(match)
        self.assertEqual(match.group("title"), "feat: added x")

    def test_a_stray_open_brace_is_an_error(self) -> None:
        messages = errors(policy.validate(self.squash("Land {title")))

        self.assertTrue(any("{{" in message for message in messages))

    def test_a_stray_close_brace_is_an_error(self) -> None:
        messages = errors(policy.validate(self.squash("Land title}")))

        self.assertTrue(any("}}" in message for message in messages))

    def test_only_doubled_braces_still_needs_a_placeholder(self) -> None:
        self.assertTrue(errors(policy.validate(self.squash("{{wip}}"))))

    def test_a_validated_template_always_compiles(self) -> None:
        templates = (
            "Merge branch '{source}' into {target}",
            "Merged PR #{pr_number} into {target}.",
            "Land {title} into {target}",
        )

        for template in templates:
            merged = policy.deep_merge(
                policy.DEFAULTS, {"merges": {"message_subject": template}}
            )
            self.assertEqual(policy.validate(merged), [], template)
            self.assertIsNotNone(checks.merge_pattern(merged), template)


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


class FormatsCompatTest(unittest.TestCase):
    """The old `.contour/formats.md` name still works, with a warning."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        (self.root / ".contour").mkdir()
        (self.root / ".contour" / "policy.toml").write_text(
            '[branch]\ndefault = "main"\n', encoding="utf-8"
        )

    def check(self, *extra: str) -> tuple[int, str]:
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = cli.main(["--root", str(self.root), "check", *extra])

        return code, output.getvalue()

    def case_insensitive(self) -> bool:
        probe = self.root / "CaseProbe"
        probe.write_text("x", encoding="utf-8")

        try:
            return (self.root / "caseprobe").exists()

        finally:
            probe.unlink()

    def test_the_old_name_is_a_warning(self) -> None:
        (self.root / ".contour" / "formats.md").write_text("examples", encoding="utf-8")
        code, output = self.check()

        self.assertEqual(code, 0)
        self.assertIn(".contour/formats.md", output)

    def test_strict_promotes_the_warning(self) -> None:
        (self.root / ".contour" / "formats.md").write_text("examples", encoding="utf-8")
        code, _ = self.check("--strict")

        self.assertEqual(code, 1)

    def test_the_new_name_is_silent(self) -> None:
        (self.root / ".contour" / "FORMATS.md").write_text("examples", encoding="utf-8")
        code, output = self.check()

        self.assertEqual(code, 0)
        self.assertNotIn("formats.md", output)

    def test_both_names_ask_to_remove_the_old_one(self) -> None:
        if self.case_insensitive():
            self.skipTest("this filesystem cannot hold both names")

        (self.root / ".contour" / "formats.md").write_text("old", encoding="utf-8")
        (self.root / ".contour" / "FORMATS.md").write_text("new", encoding="utf-8")
        _, output = self.check()

        self.assertIn("remove the old one", output)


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


class PolicyTemplateTest(unittest.TestCase):
    """The shipped template is generated from the defaults, so it cannot drift."""

    def test_the_readme_lifecycle_table_names_every_policy_section(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        sections = [
            name for name, value in policy.DEFAULTS.items() if isinstance(value, dict)
        ]
        missing = [name for name in sections if f"[{name}]" not in readme]

        self.assertEqual(missing, [])

    def test_the_shipped_template_matches_the_defaults(self) -> None:
        path = ROOT / "skills" / "contour" / "references" / "policy.toml"
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            scaffold.render_policy(policy.DEFAULTS) + "\n",
        )


class CliExitCodeTest(unittest.TestCase):
    """The exit codes are the contract a caller reads; 2 is never clean."""

    def test_a_missing_policy_exits_two(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", directory, "check"])

        self.assertEqual(code, 2)

    def test_a_violation_exits_one(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".contour").mkdir()
            (root / ".contour" / "policy.toml").write_text("contour = 1\n", encoding="utf-8")

            with contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["--root", str(root), "check", "--branch", "main"])

        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
