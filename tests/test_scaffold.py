"""Tests for the scaffold: init, stealth and the generated formats."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contour import checks, cli, policy, scaffold  # noqa: E402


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

    def test_init_only_skill_refreshes_the_copies_and_nothing_else(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            scaffold.init(root, with_template=False, with_formats=False, with_agents=False)

            def snapshot() -> dict[str, str]:
                return {
                    path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
                    for path in root.rglob("*")
                    if path.is_file()
                }

            policy_file = root / ".contour" / "policy.toml"
            with policy_file.open("a", encoding="utf-8") as handle:
                handle.write("# mine\n")

            expected = snapshot()
            (root / ".agents/skills/contour/SKILL.md").write_text("stale\n", encoding="utf-8")

            with contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["--root", str(root), "init", "--only-skill", "--force"])

            self.assertEqual(code, 0)
            self.assertEqual(snapshot(), expected)

    def test_init_only_skill_creates_no_copy_the_repository_lacks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            command = ["--root", str(root), "init", "--only-skill", "--force"]

            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(command), 2)

            self.assertEqual([path.name for path in root.iterdir()], [".git"])
            (root / ".agents" / "skills" / "contour").mkdir(parents=True)

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(command), 0)

            self.assertTrue((root / ".agents/skills/contour/SKILL.md").is_file())
            self.assertFalse((root / ".claude").exists())

    def test_init_only_skill_needs_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            (root / ".agents" / "skills" / "contour").mkdir(parents=True)

            with contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", str(root), "init", "--only-skill"])

            self.assertEqual(code, 2)
            self.assertEqual([path for path in root.rglob("*") if path.is_file()], [])

    def test_init_only_skill_rejects_a_contradicting_flag(self) -> None:
        flags = (
            ["--only-policy"],
            ["--no-skill"],
            ["--stealth"],
            ["--default-branch", "trunk"],
            ["--side", "none"],
            ["--long-lived", "dev"],
            ["--method", "squash"],
            ["--direct"],
            ["--no-pr"],
        )
        for flag in flags:
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / ".git").mkdir()

                (root / ".agents" / "skills" / "contour").mkdir(parents=True)
                errors = io.StringIO()

                with contextlib.redirect_stderr(errors):
                    code = cli.main(["--root", str(root), "init", "--only-skill", "--force", *flag])

                self.assertEqual(code, 2)
                self.assertNotIn("no repository skill copy", errors.getvalue())
                self.assertEqual([path for path in root.rglob("*") if path.is_file()], [])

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
        section = text.split("## Pull request")[1]
        parts = section.split("```")
        title = parts[1].strip("\n")
        body = parts[3].strip("\n")
        found = checks.check_pr_text(title, body, policy.DEFAULTS)

        self.assertIn("Title:", parts[0])
        self.assertIn("Body:", parts[2])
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


class FormatsScaffoldTest(unittest.TestCase):
    """The scaffolded examples pass the policy they were rendered from."""

    def render(self, **overrides: dict) -> tuple[str, dict]:
        effective = policy.deep_merge(policy.DEFAULTS, overrides)

        return scaffold.render_formats(effective), effective

    def commit_block(self, text: str) -> str:
        return text.split("## Commit")[1].split("```")[1].strip("\n")

    def pr_block(self, text: str) -> tuple[str, str]:
        parts = text.split("## Pull request")[1].split("```")

        return parts[1].strip("\n"), parts[3].strip("\n")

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


if __name__ == "__main__":
    unittest.main()
