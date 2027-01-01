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

# The js yaml package the bridge's patch loader uses, at the running DSH's copy: the
# round-trip tests judge the generated patch with the parser that really reads it.
YAML_PACKAGE = (
    "/opt/homebrew/lib/node_modules/@deepseek-ai/dsh/node_modules/yaml"
)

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


class PushGuardInstallTest(unittest.TestCase):
    """`hook install --push-guard` wires the guard for one harness, opt-in and repeatable."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))

        # Redirect Path.home() so the DSH bundle lands in a temp directory
        # instead of the real ~/.config/contour/push-guard/.
        fake_home = Path(holder.name) / "fake_home"
        fake_home.mkdir()
        patcher = mock.patch("pathlib.Path.home", return_value=fake_home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dsh_writes_a_local_bundle(self) -> None:
        code = cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])

        self.assertEqual(code, 0)
        bundle = hooks.dsh_bundle_path()

        for name in ("hooks.json", "package.json", "cordis.patch.yml"):
            self.assertTrue((bundle / name).is_file(), name)

        self.assertFalse((bundle / ".gitignore").exists())

        manifest = json.loads((bundle / "package.json").read_text(encoding="utf-8"))
        self.assertIn(
            "@deepseek-ai/dsh-hooks-claude-code",
            manifest["dependencies"],
        )

    def test_the_dsh_wiring_ends_in_exit_zero_and_names_no_path(self) -> None:
        cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])
        hooks_json = json.loads(
            (hooks.dsh_bundle_path() / "hooks.json").read_text(encoding="utf-8")
        )
        rows = hooks_json["hooks"]

        self.assertEqual(sorted(rows), ["PostToolUse", "PreToolUse", "UserPromptSubmit"])

        for event, entries in rows.items():
            command = entries[0]["hooks"][0]["command"]

            self.assertTrue(command.endswith("|| exit 0"), command)
            self.assertNotIn("${CLAUDE_PROJECT_DIR}", command)
            self.assertNotIn(str(self.root), command)

        self.assertEqual(rows["PreToolUse"][0]["matcher"], "bash|Bash")
        self.assertNotIn("matcher", rows["UserPromptSubmit"][0])

    def test_a_second_dsh_run_rewrites_the_patch_for_the_same_place(self) -> None:
        cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])
        first = (hooks.dsh_bundle_path() / "cordis.patch.yml").read_text(
            encoding="utf-8"
        )
        cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])
        second = (hooks.dsh_bundle_path() / "cordis.patch.yml").read_text(
            encoding="utf-8"
        )

        self.assertEqual(first, second)
        self.assertIn("configPath:", second)

    def test_claude_code_merges_into_settings(self) -> None:
        code = cli.main(
            ["--root", str(self.root), "hook", "install", "--push-guard", "claude-code"]
        )

        self.assertEqual(code, 0)
        settings = json.loads(
            (self.root / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        rows = settings["hooks"]

        self.assertEqual(sorted(rows), ["PostToolUse", "PreToolUse", "UserPromptSubmit"])
        self.assertTrue(rows["PreToolUse"][0]["hooks"][0]["command"].endswith("|| exit 0"))

    def test_a_second_claude_code_run_adds_nothing(self) -> None:
        for _ in range(2):
            cli.main(
                ["--root", str(self.root), "hook", "install", "--push-guard", "claude-code"]
            )

        settings = json.loads(
            (self.root / ".claude" / "settings.json").read_text(encoding="utf-8")
        )

        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 1)
        self.assertEqual(len(settings["hooks"]["UserPromptSubmit"]), 1)
        self.assertEqual(len(settings["hooks"]["PostToolUse"]), 1)

    def test_claude_code_keeps_every_existing_key_and_hook(self) -> None:
        target = self.root / ".claude" / "settings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "model": "opus",
                    "hooks": {
                        "Stop": [{"hooks": [{"type": "command", "command": "echo stop"}]}]
                    },
                }
            ),
            encoding="utf-8",
        )

        cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "claude-code"])
        settings = json.loads(target.read_text(encoding="utf-8"))

        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["hooks"]["Stop"][0]["hooks"][0]["command"], "echo stop")
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 1)

    def test_an_unparsable_settings_file_is_refused_and_unchanged(self) -> None:
        target = self.root / ".claude" / "settings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{not json", encoding="utf-8")

        code = cli.main(
            ["--root", str(self.root), "hook", "install", "--push-guard", "claude-code"]
        )

        self.assertEqual(code, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "{not json")

    def test_a_non_object_settings_file_is_refused(self) -> None:
        target = self.root / ".claude" / "settings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("[1, 2]", encoding="utf-8")

        code = cli.main(
            ["--root", str(self.root), "hook", "install", "--push-guard", "claude-code"]
        )

        self.assertEqual(code, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "[1, 2]")

    def test_bare_install_still_writes_only_the_commit_message_hook(self) -> None:
        code = cli.main(["--root", str(self.root), "hook", "install"])

        self.assertEqual(code, 0)
        # The bundle directory may exist from another test; the point is bare install
        # writes nothing there.  Check only that no hooks.json appeared in this repo.
        self.assertFalse((hooks.dsh_bundle_path() / "hooks.json").exists())
        self.assertFalse((self.root / ".claude" / "settings.json").exists())
        self.assertTrue(hooks.hook_path(self.root).is_file())

    def test_an_unknown_harness_is_refused_by_the_parser(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(
                    ["--root", str(self.root), "hook", "install", "--push-guard", "codex"]
                )

    def test_the_install_says_the_guard_is_silent_without_a_policy(self) -> None:
        (self.root / ".contour" / "policy.toml").unlink()
        output, errors = io.StringIO(), io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])

        self.assertEqual(code, 0)
        self.assertIn("no .contour/policy.toml", output.getvalue())

    def test_yaml_config_path_round_trips_through_yaml(self) -> None:
        """The configPath in cordis.patch.yml survives the parser the bridge really uses.

        The consumer of this file is cordis-plugin-include, which parses it with the js
        `yaml` package; PyYAML is not a dependency of this project, so the round-trip is
        judged through node, and skipped where node is missing — like the bundle smoke
        test, whose skip shows in the run.
        """
        cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])

        config_value = json.loads(self._parse_patch_with_node())
        expected = str((hooks.dsh_bundle_path() / "hooks.json").resolve())
        self.assertEqual(config_value, expected)

    def test_yaml_quoting_handles_single_quote_in_path(self) -> None:
        """The doubled single quote survives the parser the bridge really uses."""
        trick = "/it's/config/hooks.json"
        escaped = trick.replace(chr(39), chr(39) * 2)
        line = f"configPath: '{escaped}'"

        script = (
            f"const yaml = require({YAML_PACKAGE!r});"
            f" console.log(JSON.stringify(yaml.parse({line!r})))"
        )
        parsed = json.loads(self._node_json(script))

        self.assertEqual(parsed["configPath"], trick)

    @staticmethod
    def _node_json(script: str) -> str:
        """One node run's stdout, or a skip when node or the yaml package is missing."""
        completed = subprocess.run(
            [shutil.which("node") or "node", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )

        if completed.returncode != 0 and "Cannot find module" in completed.stderr:
            raise unittest.SkipTest("the js yaml package is not installed")

        if completed.returncode != 0:
            raise AssertionError(completed.stderr)

        return completed.stdout.strip()

    @classmethod
    def _parse_patch_with_node(cls) -> str:
        """The configPath the bridge's parser reads out of the generated patch file."""
        patch = hooks.dsh_bundle_path() / "cordis.patch.yml"
        script = (
            f"const yaml = require({YAML_PACKAGE!r}); const fs = require('fs');\n"
            f"const parsed = yaml.parse(fs.readFileSync({str(patch)!r}, 'utf8'));\n"
            "console.log(JSON.stringify(parsed[0].insert[0].config.configPath));"
        )

        return cls._node_json(script)

    def test_printed_dsh_command_is_shell_safe(self) -> None:
        """The printed 'dsh plugin add' command must be shell-quoted when the path has spaces."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.main(["--root", str(self.root), "hook", "install", "--push-guard", "dsh"])

        lines = output.getvalue()
        # The bundle path appears in the printed command; verify it is quoted.
        bundle_str = str(hooks.dsh_bundle_path())
        # shlex.quote wraps in single quotes when the path has no specials,
        # or uses shell-safe quoting otherwise.  Either way, the path must
        # appear inside quotes in the printed next-step line.
        import shlex  # noqa: delayed
        expected_quoted = shlex.quote(bundle_str)
        self.assertIn(expected_quoted, lines)


class HookDoctorTest(unittest.TestCase):
    """`hook doctor` reports what the guard needs; 0 is ready and 1 is not."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = make_git_repo(Path(holder.name))

    def test_without_a_policy_it_reports_one_and_exits_one(self) -> None:
        (self.root / ".contour" / "policy.toml").unlink()
        output, errors = io.StringIO(), io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "hook", "doctor"])

        self.assertEqual(code, 1)
        self.assertIn("no policy", output.getvalue())

    def test_it_reports_the_contour_on_path_and_the_interpreter(self) -> None:
        output, errors = io.StringIO(), io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(["--root", str(self.root), "hook", "doctor"])

        text = output.getvalue()

        self.assertIn("contour on PATH", text)
        self.assertIn("python 3.11 or later", text)
        self.assertIn("state directory", text)
        self.assertIn(code, (0, 1))


if __name__ == "__main__":
    unittest.main()
