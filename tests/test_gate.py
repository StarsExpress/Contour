"""Tests for the gate hook: the stop decision, its state and its JSON.

The gate itself is development tooling, so it is tested here like any other script: the decision
functions directly, and the command line through a real subprocess with the JSON the bridge sends.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contour import push_guard  # noqa: E402

GATE_PATH = ROOT / "tools" / "gate" / "gate.py"
GUARD_PATH = ROOT / "tools" / "gate" / "push_guard.py"
STOP_PATH = ROOT / "tools" / "blusher-hooks" / "stop.py"
STUB = '''"""A stand-in for scripts/check.py, driven by two files beside it."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
print(ROOT.joinpath("message").read_text(encoding="utf-8"))
sys.exit(int(ROOT.joinpath("exit_code").read_text(encoding="utf-8").strip()))
'''


def load_gate() -> types.ModuleType:
    """Import tools/gate/gate.py without turning tools/ into a package."""
    return load_script("contour_gate", GATE_PATH)


def load_script(name: str, path: Path) -> types.ModuleType:
    """Import one dev-only script by path, the way the bridge runs it."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    return module


def make_checkout(directory: Path) -> Path:
    """Create the opt-in files and a stub check script under directory."""
    (directory / ".contour").mkdir(parents=True)
    (directory / ".contour" / "policy.toml").write_text("contour = 1\n", encoding="utf-8")
    (directory / "scripts").mkdir()

    (directory / "scripts" / "check.py").write_text(STUB, encoding="utf-8")
    (directory / "exit_code").write_text("0", encoding="utf-8")
    (directory / "message").write_text("all checks passed", encoding="utf-8")

    return directory


class GateDecisionTest(unittest.TestCase):
    """The state machine behind one Stop: clean, block, warn, cap, reset."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = make_checkout(Path(workspace.name).resolve())

        environment = mock.patch.dict(
            os.environ, {"CONTOUR_GATE_STATE_DIR": str(self.root / "state")}
        )
        environment.start()
        self.addCleanup(environment.stop)

        self.gate = load_gate()

    def fail_with(self, message: str, code: int = 1) -> None:
        """Make the stub check fail with this output."""
        (self.root / "message").write_text(message, encoding="utf-8")
        (self.root / "exit_code").write_text(str(code), encoding="utf-8")

    def stop(self, session: str = "session") -> dict | None:
        """Run the stub gate and decide, as one Stop would."""
        code, output = self.gate.run_checks(self.root, fast=False)

        return self.gate.decide(self.root, session, code, output)

    def test_a_clean_stop_has_no_decision(self) -> None:
        self.assertIsNone(self.stop())

    def test_a_failure_blocks_and_shows_the_output(self) -> None:
        self.fail_with("== unit tests\nFAIL: test_a (module.Case.test_a)")

        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("test_a", decision["reason"])
        self.assertIn(str(self.root), decision["reason"])

    def test_a_block_reason_starts_with_the_guard_prefix_constant(self) -> None:
        self.fail_with("FAIL: test_a (module.Case.test_a)")

        decision = self.stop()

        self.assertTrue(decision["reason"].startswith(push_guard.GATE_PREFIX))

    def test_a_failing_import_falls_back_to_the_literal_prefix(self) -> None:
        self.fail_with("FAIL: test_a (module.Case.test_a)")

        with mock.patch.dict(sys.modules, {"contour.push_guard": None}):
            decision = self.stop()

        self.assertEqual(self.gate.gate_prefix(), self.gate.GATE_PREFIX_FALLBACK)
        self.assertTrue(decision["reason"].startswith(f"{self.gate.GATE_PREFIX_FALLBACK} "))

    def test_the_same_failure_only_warns(self) -> None:
        self.fail_with("FAIL: test_a (module.Case.test_a)")
        self.stop()

        self.assertIn("systemMessage", self.stop())

    def test_a_different_failure_blocks_again(self) -> None:
        self.fail_with("FAIL: test_a (module.Case.test_a)")
        self.stop()

        self.fail_with("FAIL: test_b (module.Case.test_b)")
        self.assertEqual(self.stop()["decision"], "block")

    def test_the_cap_stops_the_sixth_block(self) -> None:
        decisions = []

        for attempt in range(6):
            self.fail_with(f"FAIL: test_{attempt} (module.Case.test_{attempt})")
            decisions.append(self.stop())

        self.assertEqual([item.get("decision") for item in decisions[:5]], ["block"] * 5)
        self.assertIn("systemMessage", decisions[5])
        self.assertIn("blocked 5 times", decisions[5]["systemMessage"])

    def test_a_clean_stop_forgets_the_failure(self) -> None:
        self.fail_with("FAIL: test_a (module.Case.test_a)")
        self.stop()
        (self.root / "exit_code").write_text("0", encoding="utf-8")
        self.assertIsNone(self.stop())

        (self.root / "exit_code").write_text("1", encoding="utf-8")
        self.assertEqual(self.stop()["decision"], "block")

    def test_line_numbers_do_not_change_the_signature(self) -> None:
        self.fail_with("src/a.py:10:5: [names:abbreviation] spell `cfg` out in full")
        first = self.gate.signature((self.root / "message").read_text(encoding="utf-8"))

        self.fail_with("src/a.py:99:2: [names:abbreviation] spell `cfg` out in full")
        second = self.gate.signature((self.root / "message").read_text(encoding="utf-8"))

        self.assertEqual(first, second)

    def test_a_stop_from_a_subdirectory_finds_the_root(self) -> None:
        self.assertEqual(self.gate.find_root(self.root / "scripts"), self.root)

    def test_a_directory_without_the_opt_in_is_left_alone(self) -> None:
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)

        self.assertIsNone(self.gate.find_root(Path(plain.name).resolve()))


class GateCommandTest(unittest.TestCase):
    """The part the bridge sees: one JSON object on stdout, and exit code 0 either way."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = make_checkout(Path(workspace.name).resolve())
        environment = mock.patch.dict(
            os.environ, {"CONTOUR_GATE_STATE_DIR": str(self.root / "state")}
        )
        environment.start()
        self.addCleanup(environment.stop)

    def run_gate(self, *arguments: str) -> subprocess.CompletedProcess:
        """Run the hook the way the bridge does: JSON on stdin, JSON on stdout."""
        payload = json.dumps(
            {
                "session_id": "subprocess",
                "cwd": str(self.root),
                "hook_event_name": "Stop",
                "tool_name": "write",
                "tool_input": {"file_path": str(self.root / "a.py")},
            }
        )

        return subprocess.run(
            [sys.executable, str(GATE_PATH), *arguments],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_mid_turn_failure_warns_and_never_blocks(self) -> None:
        (self.root / "message").write_text("FAIL: test_a (module.Case.test_a)", encoding="utf-8")
        (self.root / "exit_code").write_text("1", encoding="utf-8")

        completed = self.run_gate("--mark")
        payload = json.loads(completed.stdout)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("test_a", payload["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("decision", payload)

    def test_a_stop_that_fails_blocks_and_exits_zero(self) -> None:
        (self.root / "message").write_text("FAIL: test_a (module.Case.test_a)", encoding="utf-8")
        (self.root / "exit_code").write_text("1", encoding="utf-8")

        completed = self.run_gate()
        payload = json.loads(completed.stdout)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(payload["decision"], "block")

    def test_a_clean_stop_prints_nothing_and_exits_zero(self) -> None:
        completed = self.run_gate()

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), "")

    def test_outside_a_checkout_the_hook_is_silent(self) -> None:
        outside = Path(self.root) / "elsewhere"
        outside.mkdir()

        completed = subprocess.run(
            [sys.executable, str(GATE_PATH)],
            input=json.dumps({"session_id": "outside", "cwd": str(outside)}),
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), "")


class HookWiringTest(unittest.TestCase):
    """The tracked config must stay portable; only the generated patch may carry paths."""

    def setUp(self) -> None:
        self.document = json.loads(
            (ROOT / "tools" / "gate" / "hooks.json").read_text(encoding="utf-8")
        )["hooks"]

    def rows(self) -> list[tuple[str, str, str, int]]:
        """(event, matcher, command, timeout) for every hook the tracked config registers."""
        return [
            (event, entry.get("matcher", ""), hook["command"], hook["timeout"])
            for event, entries in self.document.items()
            for entry in entries
            for hook in entry["hooks"]
        ]

    def test_the_hook_config_uses_the_project_dir_and_no_absolute_path(self) -> None:
        for _event, _matcher, command, _timeout in self.rows():
            self.assertIn("${CLAUDE_PROJECT_DIR}", command)
            self.assertNotIn(str(ROOT), command)

    def test_each_event_carries_its_full_command_and_matcher(self) -> None:
        guard = "${CLAUDE_PROJECT_DIR}/tools/gate/push_guard.py"
        gate = "${CLAUDE_PROJECT_DIR}/tools/gate/gate.py"

        self.assertEqual(
            sorted(self.rows()),
            sorted(
                [
                    ("Stop", "", f"python3 {gate}", 300),
                    (
                        "PostToolUse",
                        "write|edit|Write|Edit|MultiEdit",
                        f"python3 {gate} --mark",
                        60,
                    ),
                    ("PostToolUse", "bash|Bash", f"python3 {guard} --event post", 30),
                    ("PreToolUse", "bash|Bash", f"python3 {guard} --event pre", 30),
                    ("UserPromptSubmit", "", f"python3 {guard} --event prompt", 30),
                ]
            ),
        )


class PushGuardWrapperTest(unittest.TestCase):
    """The bundle's wrapper: bounded to this checkout, silent elsewhere, exit 0 in every case."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        environment = mock.patch.dict(
            os.environ, {"CONTOUR_PUSH_GUARD_STATE_DIR": str(self.root / "state")}
        )
        environment.start()
        self.addCleanup(environment.stop)

    def run_wrapper(self, event: dict, *arguments: str) -> subprocess.CompletedProcess:
        return self.run_wrapper_with(event, None, *arguments)

    def run_wrapper_with(
        self,
        event: dict,
        environment: dict[str, str] | None,
        *arguments: str,
    ) -> subprocess.CompletedProcess:
        """One wrapper run, optionally with an exact environment instead of the inherited one."""
        options = {} if environment is None else {"env": environment}

        return subprocess.run(
            [sys.executable, str(GUARD_PATH), *arguments],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            check=False,
            **options,
        )

    def other_checkout(self) -> Path:
        """A throwaway repository that carries a policy of its own."""
        other = self.root / "other"
        (other / ".contour").mkdir(parents=True)
        (other / ".contour" / "policy.toml").write_text("contour = 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)

        return other

    def test_the_wrapper_is_silent_in_another_repository_with_a_policy(self) -> None:
        other = self.other_checkout()

        completed = self.run_wrapper(
            {"session_id": "w", "cwd": str(other), "tool_input": {"command": "git push"}},
            "--event",
            "pre",
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), "")

    def test_a_missing_unknown_or_valueless_event_exits_zero_through_the_wrapper(self) -> None:
        event = {"session_id": "w", "cwd": str(ROOT), "tool_input": {"command": "true"}}

        for arguments in ((), ("--event", "nonsense"), ("--event",), ("--event=prompt", "extra")):
            with self.subTest(arguments=arguments):
                completed = self.run_wrapper(event, *arguments)
                self.assertEqual(completed.returncode, 0)

    def test_a_prompt_from_outside_this_checkout_resets_a_counted_session(self) -> None:
        directory = push_guard.state_directory()
        assert directory is not None
        push_guard.store_state(directory, "w", {"count": 1, "cursors": {"x": {"y": "z"}}})
        outside = self.root / "elsewhere"
        outside.mkdir()

        completed = self.run_wrapper(
            {"session_id": "w", "cwd": str(outside), "prompt": "next"}, "--event", "prompt"
        )

        self.assertEqual(completed.returncode, 0)
        state = push_guard.load_state(directory, "w")
        self.assertEqual(state["count"], 0)
        self.assertEqual(state["cursors"], {})

    def test_an_unset_state_variable_falls_back_to_the_temp_area(self) -> None:
        """The sandbox lesson: no state variable means the temp area, not silence."""
        session = self.id()
        fallback = Path(tempfile.gettempdir()) / "contour_push_guard"
        path = push_guard.state_path(fallback, session)
        self.addCleanup(path.unlink, missing_ok=True)
        environment = {
            name: value
            for name, value in os.environ.items()
            if name != "CONTOUR_PUSH_GUARD_STATE_DIR"
        }

        completed = self.run_wrapper_with(
            {"session_id": session, "cwd": str(ROOT), "prompt": "next"},
            environment,
            "--event",
            "prompt",
        )

        self.assertEqual(completed.returncode, 0)
        self.assertTrue(path.is_file(), "the wrapper wrote no state under the temp area")
        self.assertEqual(push_guard.load_state(fallback, session)["count"], 0)

    def test_a_blank_state_variable_falls_back_to_the_temp_area_too(self) -> None:
        """A set-but-blank variable is the package's unset: the wrapper still falls back."""
        session = self.id()
        fallback = Path(tempfile.gettempdir()) / "contour_push_guard"
        path = push_guard.state_path(fallback, session)
        self.addCleanup(path.unlink, missing_ok=True)

        completed = self.run_wrapper_with(
            {"session_id": session, "cwd": str(ROOT), "prompt": "next"},
            {**os.environ, "CONTOUR_PUSH_GUARD_STATE_DIR": "   "},
            "--event",
            "prompt",
        )

        self.assertEqual(completed.returncode, 0)
        self.assertTrue(path.is_file(), "the wrapper wrote no state under the temp area")
        self.assertEqual(push_guard.load_state(fallback, session)["count"], 0)


class BlusherStopWrapperTest(unittest.TestCase):
    """The Blusher wrapper: a block reason gets the prefix, everything else passes through."""

    def setUp(self) -> None:
        self.stop = load_script("contour_blusher_stop", STOP_PATH)

    def test_a_block_reason_starts_with_the_prefix(self) -> None:
        block = json.dumps({"decision": "block", "reason": "Blusher finds 2 issues"}).encode()

        out = self.stop.prefix_block(block + b"\n", push_guard.GATE_PREFIX)
        decision = json.loads(out)

        self.assertEqual(decision["decision"], "block")
        self.assertTrue(decision["reason"].startswith(f"{push_guard.GATE_PREFIX} Blusher"))

    def test_a_warning_and_a_clean_stop_pass_through_unchanged(self) -> None:
        warning = json.dumps({"systemMessage": "same findings"}).encode() + b"\n"

        self.assertEqual(self.stop.prefix_block(warning, push_guard.GATE_PREFIX), warning)
        self.assertEqual(self.stop.prefix_block(b"", push_guard.GATE_PREFIX), b"")
        self.assertEqual(self.stop.prefix_block(b"not json", push_guard.GATE_PREFIX), b"not json")

    def test_the_exit_code_and_stderr_pass_through(self) -> None:
        block = json.dumps({"decision": "block", "reason": "Blusher finds 2 issues"}).encode()
        fake = subprocess.CompletedProcess(["blusher"], 1, block + b"\n", b"a warning\n")

        with (
            mock.patch.object(self.stop.subprocess, "run", return_value=fake),
            mock.patch.object(self.stop, "gate_prefix", return_value=push_guard.GATE_PREFIX),
        ):
            stdout = io.BytesIO()
            stderr = io.BytesIO()
            with (
                mock.patch.object(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b"{}"))),
                mock.patch.object(sys, "stdout", types.SimpleNamespace(buffer=stdout)),
                mock.patch.object(sys, "stderr", types.SimpleNamespace(buffer=stderr)),
            ):
                code = self.stop.main()

        self.assertEqual(code, 1)
        self.assertTrue(json.loads(stdout.getvalue())["reason"].startswith(push_guard.GATE_PREFIX))
        self.assertEqual(stderr.getvalue(), b"a warning\n")

    def test_a_failed_rewrite_still_delivers_the_block(self) -> None:
        block = json.dumps({"decision": "block", "reason": "Blusher finds 2 issues"}).encode()
        fake = subprocess.CompletedProcess(["blusher"], 1, block + b"\n", b"")

        with (
            mock.patch.object(self.stop.subprocess, "run", return_value=fake),
            mock.patch.object(self.stop, "gate_prefix", side_effect=RuntimeError("no import")),
        ):
            stdout = io.BytesIO()
            with (
                mock.patch.object(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b"{}"))),
                mock.patch.object(sys, "stdout", types.SimpleNamespace(buffer=stdout)),
                mock.patch.object(sys, "stderr", types.SimpleNamespace(buffer=io.BytesIO())),
            ):
                code = self.stop.main()

        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), block + b"\n")


class GateDefinitionTest(unittest.TestCase):
    """The mid-turn loop must be a subset of the gate, never a different list."""

    def test_the_fast_subset_is_part_of_the_full_gate(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "contour_check", ROOT / "scripts" / "check.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertTrue(set(module.FAST_STEPS).issubset(module.FULL_STEPS))
        self.assertGreater(len(module.FULL_STEPS), len(module.FAST_STEPS))
        self.assertNotIn(module.build_wheel, module.FAST_STEPS)


if __name__ == "__main__":
    unittest.main()
