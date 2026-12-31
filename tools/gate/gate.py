"""The repository gate: mid-turn feedback after a write, and the Stop gate for this checkout.

Dev-only. Nothing in ``src/contour/`` imports this file and the wheel does not carry it. The gate is
``scripts/check.py``; this file decides what a hook does with its result.

``--mark`` runs the fast subset (skill copies, unit tests, style) and reports a failure as a
``systemMessage`` while the agent is still working. It never blocks: blocking mid-turn strands work.
The other mode runs the full list. It blocks once per distinct failure signature, warns while the
signature is unchanged, and stops blocking after five blocks until a clean stop resets the count.

The bundle that installs these hooks is profile-wide, so they also load for other repositories. The
hook acts only where the session directory sits inside a checkout that carries
``.contour/policy.toml`` and ``scripts/check.py``; everywhere else it prints nothing and exits 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

GATE_PREFIX_FALLBACK = "[contour-gate]"
STATE_DIRECTORY_VARIABLE = "CONTOUR_GATE_STATE_DIR"
MAXIMUM_BLOCKS_WITHOUT_PASS = 5
MAXIMUM_OUTPUT_LINES = 40
GATE_TIMEOUT_SECONDS = 300
FAST_TIMEOUT_SECONDS = 120
OPT_IN_FILES = (Path(".contour") / "policy.toml", Path("scripts") / "check.py")
STEP_PATTERN = re.compile(r"^-- (.+) failed \(exit \d+\)$")
TEST_PATTERN = re.compile(r"^(FAIL|ERROR): (\S+)")
TOTAL_PATTERN = re.compile(r"^failed: (.+)$")
STYLE_PATTERN = re.compile(r"^(\S+?):\d+:\d+: (\[[a-z-]+\].*)$")


def gate_prefix() -> str:
    """The shared prefix from the package, or the literal when the import fails.

    The gate must still block with the right prefix even if ``contour`` cannot be imported, so a
    broken interpreter or a moved checkout does not turn a block into a count-resetting prompt.
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
        from contour.push_guard import GATE_PREFIX

        return GATE_PREFIX

    except Exception:
        return GATE_PREFIX_FALLBACK


def read_event() -> dict[str, Any]:
    """Read the JSON the hook runner sends on stdin; an empty or broken input gives {}."""
    try:
        event = json.load(sys.stdin)

    except (json.JSONDecodeError, OSError):
        return {}

    return event if isinstance(event, dict) else {}


def find_root(start: Path) -> Path | None:
    """The nearest ancestor that opted in, or None when this session is somewhere else."""
    directory = start.expanduser().resolve()

    for candidate in (directory, *directory.parents):
        if all((candidate / name).is_file() for name in OPT_IN_FILES):
            return candidate

    return None


def state_directory() -> Path:
    """Where the per-session files live; never inside the repository, whose status stays clean."""
    override = os.environ.get(STATE_DIRECTORY_VARIABLE, "").strip()

    if override:
        return Path(override).expanduser()

    return Path(tempfile.gettempdir()) / "contour_gate"


def state_path(root: Path, session_id: str) -> Path:
    """The state file of one repository and one session."""
    root_key = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
    session_key = re.sub(r"[^A-Za-z0-9_-]", "_", session_id or "unknown")[:64]

    return state_directory() / f"{root_key}-{session_key}.json"


def load_state(root: Path, session_id: str) -> dict[str, Any]:
    """The stored state, or an empty one when it is missing or unreadable."""
    try:
        payload = json.loads(state_path(root, session_id).read_text(encoding="utf-8"))

    except (OSError, json.JSONDecodeError):
        return {}

    return payload if isinstance(payload, dict) else {}


def store_state(root: Path, session_id: str, state: dict[str, Any]) -> None:
    """Save the state; a failed write only costs one repeated block."""
    path = state_path(root, session_id)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")

    except OSError:
        return


def forget_state(root: Path, session_id: str) -> None:
    """Forget this session, so the next failure counts as new."""
    try:
        state_path(root, session_id).unlink(missing_ok=True)

    except OSError:
        return


def gate_python(root: Path) -> str:
    """The interpreter the checks run under: the checkout's venv when it has one, else this one."""
    candidate = root / ".venv" / "bin" / "python3"

    return str(candidate) if candidate.exists() else sys.executable


def run_checks(root: Path, *, fast: bool) -> tuple[int, str]:
    """Run ``scripts/check.py`` and return its exit code with its combined output."""
    command = [gate_python(root), str(root / "scripts" / "check.py")]

    if fast:
        command.append("--fast")

    timeout = FAST_TIMEOUT_SECONDS if fast else GATE_TIMEOUT_SECONDS

    try:
        completed = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    except subprocess.TimeoutExpired:
        return 124, f"the gate did not finish within {timeout} seconds"

    except OSError as error:
        return 127, f"the gate could not start: {error}"

    return completed.returncode, "\n".join(
        part for part in (completed.stdout, completed.stderr) if part
    )


def failure_label(text: str) -> str:
    """One stable line for a failure, with line and column numbers dropped."""
    step = STEP_PATTERN.match(text)

    if step:
        return f"step: {step.group(1)}"

    test = TEST_PATTERN.match(text)

    if test:
        return f"{test.group(1)}: {test.group(2)}"

    total = TOTAL_PATTERN.match(text)

    if total:
        return f"failed: {total.group(1)}"

    style = STYLE_PATTERN.match(text)

    if style:
        return f"{style.group(1)}: {style.group(2)}"

    return ""


def fallback_labels(output: str) -> list[str]:
    """The tail of an unrecognized output, with digits blanked so line numbers do not drift."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]

    return [re.sub(r"\d+", "#", line) for line in lines[-10:]]


def signature(output: str) -> str:
    """A stable hash of what failed, so a fixed failure that uncovers a new one counts as new."""
    labels = [
        label for label in (failure_label(line.strip()) for line in output.splitlines()) if label
    ]

    if not labels:
        labels = fallback_labels(output)

    return hashlib.sha256("\n".join(sorted(set(labels))).encode("utf-8")).hexdigest()


def tail(output: str) -> list[str]:
    """The last lines of the output, which is where the failing assertion lives."""
    lines = output.strip().splitlines()

    if len(lines) <= MAXIMUM_OUTPUT_LINES:
        return lines

    return ["..."] + lines[-MAXIMUM_OUTPUT_LINES:]


def report(root: Path, code: int, output: str, mode: str) -> str:
    """What the model or the user reads: the failure, then what the hook will do next."""
    headers = {
        "loop": f"The gate fails under {root}; fix this before going further.",
        "block": f"The gate fails under {root} (exit {code}).",
        "same": f"The gate still fails under {root} with the same failure; not blocking again.",
        "cap": (
            f"The gate has blocked {MAXIMUM_BLOCKS_WITHOUT_PASS} times since the last clean stop "
            f"and still fails under {root}; not blocking again."
        ),
    }
    lines = [headers[mode], ""]
    lines.extend(tail(output))

    if mode != "loop":
        lines.extend(
            [
                "",
                "Fix these, then stop again. The gate blocks once per distinct failure, at most "
                f"{MAXIMUM_BLOCKS_WITHOUT_PASS} times before a clean stop resets the count.",
            ]
        )

    return "\n".join(lines)


def decide(
    root: Path, session_id: str, code: int, output: str
) -> dict[str, Any] | None:
    """One stop's decision: none when clean, a block for a new failure, a warning otherwise."""
    if code == 0:
        forget_state(root, session_id)

        return None

    state = load_state(root, session_id)
    digest = signature(output)
    blocks = int(state.get("blocks") or 0)

    if state.get("signature") == digest:
        return {"systemMessage": report(root, code, output, "same")}

    if blocks >= MAXIMUM_BLOCKS_WITHOUT_PASS:
        return {"systemMessage": report(root, code, output, "cap")}

    state.update({"signature": digest, "blocks": blocks + 1, "root": str(root)})
    store_state(root, session_id, state)

    return {
        "decision": "block",
        "reason": f"{gate_prefix()} {report(root, code, output, 'block')}",
    }


def parse_arguments(arguments: list[str] | None) -> argparse.Namespace:
    """The hook's two modes and the root a test may name."""
    parser = argparse.ArgumentParser(
        description="Run this repository's gate after a write, or block a stop while it fails."
    )
    parser.add_argument(
        "--mark",
        action="store_true",
        help="report the fast checks after a write and never block",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="the checkout to gate; default is the nearest opted-in ancestor of the session",
    )

    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> int:
    """Read the event, gate the checkout when there is one, and always exit 0."""
    options = parse_arguments(arguments)
    event = read_event()
    start = Path(str(event.get("cwd") or Path.cwd()))
    root = options.root or find_root(start)

    if root is None:
        return 0

    root = root.resolve()
    session_id = str(event.get("session_id") or "unknown")

    if options.mark:
        code, output = run_checks(root, fast=True)

        if code != 0:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PostToolUse",
                            "additionalContext": report(root, code, output, "loop"),
                        }
                    }
                )
            )

        return 0

    code, output = run_checks(root, fast=False)
    decision = decide(root, session_id, code, output)

    if decision:
        print(json.dumps(decision))

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except SystemExit:
        raise

    except Exception as error:  # A hook must never crash the session.
        print(json.dumps({"systemMessage": f"The Contour gate crashed: {error}"}))
        raise SystemExit(0) from error
