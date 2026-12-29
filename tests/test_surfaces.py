"""Tests for the hook, plugin, skill copies, bundle and exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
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

from contour import __version__, cli, hooks  # noqa: E402
from support import make_git_repo  # noqa: E402


def version_notice() -> str:
    """The exact line every check prints, written out so a wording change is deliberate."""
    return (
        f"contour {__version__}: the loaded contour skill must be {__version__} or later; "
        "one without a version line is older. If yours is older, stop and ask the user to "
        "update it; do not run an update unprompted. The user can run contour init --only-skill "
        "--force for skills/contour copies in the repository (this overwrites them), and update "
        "any installed plugin pin."
    )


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


class SkillVersionTest(unittest.TestCase):
    """The canonical skill names the version the CLI expects, so the two can be compared."""

    def test_the_version_line_sits_directly_under_the_title(self) -> None:
        skill = (ROOT / "skills" / "contour" / "SKILL.md").read_text(encoding="utf-8")
        lines = skill.splitlines()
        title = lines.index("# Contour")

        self.assertEqual(lines[title + 2], f"Contour skill version: {__version__}")


class InstallPinTest(unittest.TestCase):
    """The install commands users copy pin the product version, and nothing bumps them."""

    PIN = re.compile(r"Contour(?:\.git#|@)v(\d+\.\d+\.\d+)")

    def test_every_pin_in_the_readme_and_the_site_names_the_product_version(self) -> None:
        pages = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
        pins = [
            (f"{page.relative_to(ROOT).as_posix()}:{number}", version)
            for page in pages
            for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1)
            for version in self.PIN.findall(line)
        ]

        self.assertTrue(pins, "no install pin was found, so the pattern no longer matches")
        self.assertEqual([pin for pin in pins if pin[1] != __version__], [])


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

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                code = cli.main(["--root", str(root), "check", "--branch", "main"])

        self.assertEqual(code, 1)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class VersionNoticeTest(unittest.TestCase):
    """`check` names the skill version it expects on stderr, and changes nothing else."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))

    def _check(self, *arguments: str) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "check", *arguments])

        return code, output.getvalue(), errors.getvalue()

    def test_a_passing_run_names_the_version_on_stderr(self) -> None:
        code, output, errors = self._check()

        self.assertEqual(code, 0)
        self.assertEqual(errors, version_notice() + "\n")
        self.assertEqual(output, "no violations\n")

    def test_a_failing_run_keeps_stdout_and_the_exit_code(self) -> None:
        code, output, errors = self._check("--branch", "not-a-branch")

        self.assertEqual(code, 1)
        self.assertEqual(errors, version_notice() + "\n")
        self.assertIn("1 error(s)", output)
        self.assertNotIn(version_notice(), output)

    def test_a_json_run_keeps_the_object_on_stdout(self) -> None:
        code, output, errors = self._check("--branch", "not-a-branch", "--json")
        payload = json.loads(output)

        self.assertEqual(code, 1)
        self.assertEqual(errors, version_notice() + "\n")
        self.assertEqual(payload["errors"], 1)
        self.assertFalse(payload["ok"])

    def test_the_notice_moves_no_exit_code_and_no_stdout_byte(self) -> None:
        message = self.root / "message.txt"
        message.write_text("not a conventional subject\n", encoding="utf-8")
        cases = (
            (),
            ("--strict",),
            ("--branch", "not-a-branch"),
            ("--branch", "not-a-branch", "--json"),
            ("--message", str(message), "--as", "commit"),
            ("--message", str(message), "--as", "commit", "--strict", "--json"),
        )

        for arguments in cases:
            with self.subTest(arguments=arguments):
                code, output, _ = self._check(*arguments)

                with mock.patch.object(cli, "skill_version_notice", return_value=""):
                    silent_code, silent_output, silent_errors = self._check(*arguments)

                self.assertEqual(silent_errors, "\n")
                self.assertEqual((code, output), (silent_code, silent_output))

    def test_a_run_that_cannot_start_still_names_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output, errors = io.StringIO(), io.StringIO()

            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = cli.main(["--root", directory, "check"])

        self.assertEqual(code, 2)
        self.assertTrue(errors.getvalue().startswith(version_notice() + "\n"))
        self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
