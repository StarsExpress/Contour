"""Tests for the hook, plugin, skill copies, bundle and exit codes."""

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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from contour import cli, hooks  # noqa: E402
from support import make_git_repo  # noqa: E402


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

            with contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["--root", str(root), "check", "--branch", "main"])

        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
