"""Run Blusher's Stop hook and put the gate prefix in front of its block reason.

Blusher needs no change: this wrapper passes stdin to ``python -m blusher hook``, returns its
output and exit code unchanged, and only rewrites the one field the push guard reads — a
``"decision": "block"`` reason gets ``contour.push_guard.GATE_PREFIX`` in front, so the steered
message does not reset the review push count. If anything in the wrapper's own rewriting fails,
the block still goes through as Blusher wrote it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def gate_prefix() -> str:
    """The constant from the package; an import failure means no rewriting, never a crash here."""
    sys.path.insert(0, str(ROOT / "src"))
    from contour.push_guard import GATE_PREFIX

    return GATE_PREFIX


def prefix_block(stdout: bytes, prefix: str) -> bytes:
    """The same output with a block reason prefixed; anything else returned untouched."""
    try:
        decision = json.loads(stdout.decode("utf-8"))

        if (
            isinstance(decision, dict)
            and decision.get("decision") == "block"
            and isinstance(decision.get("reason"), str)
            and not decision["reason"].startswith(prefix)
        ):
            decision["reason"] = f"{prefix} {decision['reason']}"
            return (json.dumps(decision) + "\n").encode("utf-8")

    except Exception:
        pass

    return stdout


def main() -> int:
    """Run Blusher's hook, prefix its block, and pass output, stderr and exit code through."""
    payload = sys.stdin.buffer.read()

    try:
        completed = subprocess.run(
            [sys.executable, "-m", "blusher", "hook"],
            input=payload,
            capture_output=True,
            check=False,
        )

    except OSError as error:
        print(f"blusher stop wrapper: {error}", file=sys.stderr)
        return 0

    out: bytes = completed.stdout
    try:
        out = prefix_block(out, gate_prefix())

    except Exception:
        pass

    sys.stdout.buffer.write(out)
    sys.stderr.buffer.write(completed.stderr)

    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
