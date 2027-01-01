"""The push guard for this checkout: the package's count and refusal, wired to a whole profile.

Dev-only. Nothing in ``src/contour/`` imports this file and the wheel does not carry it. The bundle
is mounted on a whole DSH profile, so the guard acts only when the command's directory belongs to
this checkout (the same git common dir), as the gate does; a prompt event is always passed to the
package, whatever its ``cwd``, because a prompt has no command, and a count built up through
``workdir`` must still reset.

The package's state directory defaults to a per-user directory under the temp area, which the
session's file sandbox can write in every mode, so this wrapper does not point it anywhere: the
count it keeps is the count ``contour hook install --push-guard dsh`` would keep in the same
session, and an unusable directory is said by the package itself, once per session.

It exits 0 with no traceback in every case ``contour hook push-guard`` does, and prints the
package's refusal, when there is one, as the one JSON object on stdout.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_event() -> dict:
    """Read the JSON the hook runner sends on stdin; an empty or broken input gives {}."""
    try:
        event = json.load(sys.stdin)

    except (json.JSONDecodeError, OSError):
        return {}

    return event if isinstance(event, dict) else {}


def option_value(arguments: list[str], name: str) -> str | None:
    """The value of *name*, in either ``--name value`` or ``--name=value`` form."""
    for index, argument in enumerate(arguments):
        if argument == name:
            if index + 1 < len(arguments):
                value = arguments[index + 1]
                if not value.startswith("--"):
                    return value

            return None

        if argument.startswith(f"{name}="):
            return argument[len(name) + 1 :] or None

    return None


def guard(event_name: str, event: dict, checkout: Path) -> dict | None:
    """The package's decision for one event, bounded to *checkout*; None means say nothing.

    A prompt is passed through whatever its ``cwd``, so a count built through ``workdir`` still
    resets. A ``pre`` or ``post`` acts only when the command's directory shares *checkout*'s git
    common dir; when that cannot be read the wrapper passes, since it cannot claim the event.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from contour import push_guard

    deadline = time.monotonic() + push_guard.DEFAULT_BUDGET_SECONDS

    if event_name in ("pre", "post"):
        ours = push_guard.git_common_dir(checkout, deadline)
        theirs = push_guard.git_common_dir(push_guard.command_directory(event), deadline)
        if ours is None or theirs != ours:
            return None

    return push_guard.run(event_name, event, budget=deadline - time.monotonic())


def main() -> int:
    """Pass the event to the package for this checkout, and always exit 0."""
    try:
        event_name = option_value(sys.argv[1:], "--event") or ""
        decision = guard(event_name, read_event(), ROOT)

        if decision is not None:
            print(json.dumps(decision))

    except Exception:
        pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
