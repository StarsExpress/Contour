"""Tests for the gate hook: the stop decision, its state and its JSON.

The gate itself is development tooling, so it is tested here like any other script: the decision
functions directly, and the command line through a real subprocess with the JSON the bridge sends.
"""

from __future__ import annotations

import importlib.util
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
GATE_PATH = ROOT / "tools" / "gate" / "gate.py"
STUB = '''"""A stand-in for scripts/check.py, driven by two files beside it."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
print(ROOT.joinpath("message").read_text(encoding="utf-8"))
sys.exit(int(ROOT.joinpath("exit_code").read_text(encoding="utf-8").strip()))
'''


def load_gate() -> types.ModuleType:
    """Import tools/gate/gate.py without turning tools/ into a package."""
    spec = importlib.util.spec_from_file_location("contour_gate", GATE_PATH)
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

    def test_the_hook_config_uses_the_project_dir_and_no_absolute_path(self) -> None:
        document = json.loads((ROOT / "tools" / "gate" / "hooks.json").read_text(encoding="utf-8"))
        commands = [
            hook["command"]
            for entries in document["hooks"].values()
            for entry in entries
            for hook in entry["hooks"]
        ]

        self.assertEqual(len(commands), 2)

        for command in commands:
            self.assertIn("${CLAUDE_PROJECT_DIR}/tools/gate/gate.py", command)
            self.assertNotIn(str(ROOT), command)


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
