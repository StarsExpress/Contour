"""Tests for the policy model: defaults, validation and templates."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import checks, cli, policy, scaffold  # noqa: E402
from support import errors, warnings  # noqa: E402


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

    def show(self) -> dict:
        output = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", str(self.root), "show", "--json"])

        self.assertEqual(code, 0)
        return json.loads(output.getvalue())["effective"]["prs"]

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

    def test_the_review_push_limit_accepts_a_positive_integer(self) -> None:
        for value in ("1", "5", "20"):
            with self.subTest(key="max_pushes_per_request", value=value):
                self.write(f"[prs]\nmax_pushes_per_request = {value}\n")
                code, output, _ = self.run_check("--strict")

                self.assertEqual(code, 0, output)
                self.assertNotIn("max_pushes_per_request", output)

        for value in ("1", "5", "20"):
            with self.subTest(key="single_attempted_address_max_steps", value=value):
                self.write(f"[prs]\nsingle_attempted_address_max_steps = {value}\n")
                code, output, _ = self.run_check()

                self.assertEqual(code, 0, output)
                self.assertIn("note:", output)
                self.assertNotIn("error:", output)

    def test_zero_or_a_negative_review_push_limit_is_an_error(self) -> None:
        for key in ("max_pushes_per_request", "single_attempted_address_max_steps"):
            for value in ("0", "-2"):
                with self.subTest(key=key, value=value):
                    self.write(f"[prs]\n{key} = {value}\n")
                    code, output, _ = self.run_check()

                    self.assertEqual(code, 2)
                    self.assertIn(key, output)

    def test_a_string_or_boolean_review_push_limit_is_an_error(self) -> None:
        for key in ("max_pushes_per_request", "single_attempted_address_max_steps"):
            for value in ('"5"', "true"):
                with self.subTest(key=key, value=value):
                    self.write(f"[prs]\n{key} = {value}\n")
                    code, output, _ = self.run_check()

                    self.assertEqual(code, 2)
                    self.assertIn(key, output)

    def test_an_invalid_old_key_alone_also_notes_the_rename(self) -> None:
        for value in ("0", "-2", '"5"', "true"):
            with self.subTest(value=value):
                self.write(f"[prs]\nsingle_attempted_address_max_steps = {value}\n")
                code, output, _ = self.run_check()

                self.assertEqual(code, 2, output)
                self.assertIn("error: prs.single_attempted_address_max_steps", output)
                self.assertIn("note: prs.single_attempted_address_max_steps", output)
                self.assertIn("rename it to prs.max_pushes_per_request", output)

    def test_the_default_review_push_limit_is_one(self) -> None:
        shown = self.show()

        self.assertEqual(shown["max_pushes_per_request"], 1)
        self.assertEqual(shown["single_attempted_address_max_steps"], 1)

    def test_the_new_key_sets_the_limit_without_a_finding(self) -> None:
        self.write("[prs]\nmax_pushes_per_request = 3\n")
        code, output, _ = self.run_check("--strict")

        self.assertEqual(code, 0, output)
        self.assertNotIn("max_pushes_per_request", output)
        self.assertEqual(self.show()["max_pushes_per_request"], 3)
        self.assertEqual(self.show()["single_attempted_address_max_steps"], 3)

    def test_the_old_key_sets_the_limit_and_notes_the_rename(self) -> None:
        self.write("[prs]\nsingle_attempted_address_max_steps = 4\n")
        code, output, _ = self.run_check()

        self.assertEqual(code, 0)
        self.assertIn("note: prs.single_attempted_address_max_steps", output)
        self.assertNotIn("warning:", output)
        self.assertIn("prs.max_pushes_per_request", output)
        self.assertIn("v2.0.0", output)
        self.assertIn("deprecated", output)

        shown = self.show()

        self.assertEqual(shown["max_pushes_per_request"], 4)
        self.assertEqual(shown["single_attempted_address_max_steps"], 4)

    def test_the_new_key_wins_when_both_are_set(self) -> None:
        self.write(
            "[prs]\nmax_pushes_per_request = 2\nsingle_attempted_address_max_steps = 9\n"
        )
        code, output, _ = self.run_check()

        self.assertEqual(code, 0)
        self.assertIn("note:", output)
        self.assertIn("ignored", output)
        self.assertIn("takes effect", output)
        self.assertEqual(self.show()["max_pushes_per_request"], 2)
        self.assertEqual(self.show()["single_attempted_address_max_steps"], 2)

    def test_the_old_key_passes_strict(self) -> None:
        self.write("[prs]\nsingle_attempted_address_max_steps = 2\n")
        code, output, _ = self.run_check("--strict")

        self.assertEqual(code, 0, output)
        self.assertIn("note: prs.single_attempted_address_max_steps", output)

    def test_an_old_key_above_the_default_names_its_value(self) -> None:
        self.write("[prs]\nsingle_attempted_address_max_steps = 5\n")
        code, output, _ = self.run_check("--strict")

        self.assertEqual(code, 0, output)
        self.assertIn("it sets 5", output)
        self.assertIn("while the default is 1", output)

    def test_the_old_key_at_the_default_does_not_name_it(self) -> None:
        self.write("[prs]\nsingle_attempted_address_max_steps = 1\n")
        code, output, _ = self.run_check()

        self.assertEqual(code, 0, output)
        self.assertIn("note:", output)
        self.assertNotIn("it sets 1", output)
        self.assertNotIn("the default is now 1", output)

    def test_an_invalid_old_key_beside_a_new_key_is_only_the_note(self) -> None:
        self.write(
            "[prs]\nmax_pushes_per_request = 2\nsingle_attempted_address_max_steps = 0\n"
        )
        code, output, _ = self.run_check()

        self.assertEqual(code, 0, output)
        self.assertIn("note:", output)
        self.assertIn("ignored", output)
        self.assertNotIn("error:", output)

    def test_an_invalid_new_key_is_an_error(self) -> None:
        self.write(
            "[prs]\nmax_pushes_per_request = 0\nsingle_attempted_address_max_steps = 9\n"
        )
        code, output, _ = self.run_check()

        self.assertEqual(code, 2)
        self.assertIn("prs.max_pushes_per_request", output)

    def test_the_plain_show_lists_the_new_key_only(self) -> None:
        self.write("[prs]\nsingle_attempted_address_max_steps = 4\n")
        output = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", str(self.root), "show"])

        text = output.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("prs.max_pushes_per_request = 4", text)
        self.assertNotIn("single_attempted_address_max_steps", text)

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


if __name__ == "__main__":
    unittest.main()
