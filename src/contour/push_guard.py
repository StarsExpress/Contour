"""Count the pushes one user request spends on one pull request's branch.

A harness hook calls this on every message and around every tool call. It refuses nothing: it keeps
a count per session and a cursor of the remote-tracking refs, so a later part can compare the count
with the limit and decide. Every entry point exits 0 whatever happens, because a hook that exits
non-zero blocks a tool call.

The count comes from git's remote-tracking reflog, never from the shell. A push that is hidden in a
script, a pipe or a subshell is counted all the same; what decides whether it counts is whether the
branch had an open pull request and whether it brought a commit pair the old tip did not have.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .policy import POLICY_RELATIVE, PolicyError, build_policy, read_raw

GATE_PREFIX = "[contour-gate]"
STATE_VARIABLE = "CONTOUR_PUSH_GUARD_STATE_DIR"
DEFAULT_BUDGET_SECONDS = 20.0
REFLOG_LIMIT = 200


class GitFailure(RuntimeError):
    """A git call the guard needs failed or ran out of time."""


def command_directory(event: dict[str, Any]) -> Path:
    """Where the tool call runs: ``tool_input.workdir`` when it has one, else ``cwd``."""
    base = Path(str(event.get("cwd") or Path.cwd()))
    tool_input = event.get("tool_input") or {}

    if isinstance(tool_input, dict) and tool_input.get("workdir"):
        workdir = Path(str(tool_input["workdir"]))

        return workdir if workdir.is_absolute() else (base / workdir)

    return base


def policy_root(start: Path) -> Path | None:
    """The nearest ancestor carrying a policy file, which is where the guard may act."""
    directory = start.expanduser().resolve()
    if directory.is_file():
        directory = directory.parent

    for candidate in (directory, *directory.parents):
        if (candidate / POLICY_RELATIVE).is_file():
            return candidate

    return None


def policy_for(root: Path) -> dict[str, Any]:
    """The policy used for branch names, or the defaults when the file cannot be read."""
    try:
        return build_policy(read_raw(root))

    except (PolicyError, OSError, ValueError):
        return build_policy(None)


def state_directory() -> Path | None:
    """The one state directory for this user, mode 0700; a symlink there is refused."""
    override = os.environ.get(STATE_VARIABLE, "").strip()
    if override:
        base = Path(override).expanduser()

    else:
        state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        base = state_home / "contour" / "push-guard"

    try:
        if base.is_symlink():
            return None

        base.mkdir(parents=True, exist_ok=True, mode=0o700)

        if base.is_symlink() or not stat.S_ISDIR(base.stat().st_mode):
            return None

        os.chmod(base, 0o700)

    except OSError:
        return None

    return base


def state_path(directory: Path, session: str) -> Path:
    """One file per session, named by a hash so no session text reaches the filesystem."""
    key = hashlib.sha256(session.encode("utf-8")).hexdigest()[:32]

    return directory / f"{key}.json"


def empty_state() -> dict[str, Any]:
    return {"count": 0, "cursors": {}, "open": None}


def load_state(directory: Path, session: str) -> dict[str, Any]:
    """The stored state, or a fresh one when the file is missing, unreadable or a symlink."""
    path = state_path(directory, session)

    try:
        if path.is_symlink():
            return empty_state()

        payload = json.loads(path.read_text(encoding="utf-8"))

    except (OSError, json.JSONDecodeError):
        return empty_state()

    if not isinstance(payload, dict):
        return empty_state()

    state = empty_state()
    count = payload.get("count")
    state["count"] = count if isinstance(count, int) and not isinstance(count, bool) else 0

    cursors = payload.get("cursors")
    state["cursors"] = cursors if isinstance(cursors, dict) else {}

    opened = payload.get("open")
    state["open"] = opened if isinstance(opened, dict) else None

    return state


def store_state(directory: Path, session: str, state: dict[str, Any]) -> None:
    """Save the state atomically; a failed write only costs the next event its memory.

    The temporary file is written beside the state file and moved over it, so no reader sees half
    a file and a symlink at that name is replaced rather than written through.
    """
    try:
        descriptor, temporary = tempfile.mkstemp(
            dir=directory, prefix=".push-guard-", suffix=".tmp"
        )

    except OSError:
        return

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle)

        os.replace(temporary, state_path(directory, session))

    except OSError:
        try:
            os.unlink(temporary)

        except OSError:
            pass


def remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()

    if remaining <= 0:
        raise GitFailure("the guard ran out of time")

    return remaining


def execute(directory: Path, arguments: list[str], deadline: float) -> subprocess.CompletedProcess:
    """Run one command without a shell, bounded by the event's single deadline."""
    try:
        return subprocess.run(
            arguments,
            cwd=directory,
            capture_output=True,
            timeout=remaining_seconds(deadline),
            check=False,
        )

    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitFailure(str(error)) from error


def git_text(directory: Path, arguments: list[str], deadline: float) -> str:
    """The standard output of one git call, or GitFailure."""
    completed = execute(directory, ["git", *arguments], deadline)

    if completed.returncode != 0:
        raise GitFailure(completed.stderr.decode("utf-8", "replace").strip())

    return completed.stdout.decode("utf-8", "replace")


def git_bytes(directory: Path, arguments: list[str], deadline: float) -> bytes:
    completed = execute(directory, ["git", *arguments], deadline)

    if completed.returncode != 0:
        raise GitFailure(completed.stderr.decode("utf-8", "replace").strip())

    return completed.stdout


def git_common_dir(directory: Path, deadline: float) -> str | None:
    """The git common directory that identifies the checkout, or None outside one."""
    try:
        text = git_text(directory, ["rev-parse", "--git-common-dir"], deadline).strip()

    except GitFailure:
        return None

    if not text:
        return None

    path = Path(text)
    if not path.is_absolute():
        path = directory / path

    try:
        return str(path.resolve())

    except OSError:
        return None


def remote_tips(directory: Path, deadline: float) -> dict[str, str]:
    """The tip of every remote-tracking ref, for every remote, as the cursor stores it."""
    text = git_text(
        directory,
        ["for-each-ref", "refs/remotes/", "--format=%(refname)%09%(objectname)"],
        deadline,
    )
    tips: dict[str, str] = {}

    for line in text.splitlines():
        name, separator, value = line.partition("\t")

        if separator and name.startswith("refs/remotes/") and value:
            tips[name] = value

    return tips


def branch_of(ref: str) -> str:
    """``refs/remotes/origin/feat/x`` names the branch ``feat/x``."""
    rest = ref.removeprefix("refs/remotes/")

    return rest.partition("/")[2] if "/" in rest else rest


def resolve_ref(directory: Path, name: str, deadline: float) -> str | None:
    """The commit a ref or a git revision names, or None."""
    try:
        text = git_text(
            directory, ["rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"], deadline
        )

    except GitFailure:
        return None

    return text.strip() or None


def lookup_pull_requests(directory: Path, deadline: float) -> dict[str, str] | None:
    """Open pull requests as ``{head: base}``; a failed lookup is None and counts as open."""
    arguments = [
        "gh",
        "pr",
        "list",
        "--state",
        "open",
        "--limit",
        "200",
        "--json",
        "headRefName,baseRefName",
    ]

    try:
        completed = execute(directory, arguments, deadline)

    except GitFailure:
        return None

    if completed.returncode != 0:
        return None

    try:
        payload = json.loads(completed.stdout.decode("utf-8", "replace"))

    except json.JSONDecodeError:
        return None

    if not isinstance(payload, list):
        return None

    found: dict[str, str] = {}

    for item in payload:
        if isinstance(item, dict) and isinstance(item.get("headRefName"), str):
            found[item["headRefName"]] = str(item.get("baseRefName") or "")

    return found


class OpenPullRequests:
    """Open pull requests before the command, from the note the pre-event took or one lookup.

    The note belongs to the git common dir it was taken in: one taken in another repository is
    ignored here rather than judging this one's branches.
    """

    def __init__(
        self, state: dict[str, Any], common: str, directory: Path, deadline: float
    ) -> None:
        note = state.get("open")
        self.note = (
            note.get("heads")
            if isinstance(note, dict) and note.get("common") == common
            else None
        )
        self.directory = directory
        self.deadline = deadline
        self.looked_up = False
        self.listed: dict[str, str] | None = None

    def known(self, branch: str) -> bool:
        """Whether the branch had an open pull request; unknown counts as open."""
        if isinstance(self.note, dict):
            return branch in self.note

        if not self.looked_up:
            self.looked_up = True
            self.listed = lookup_pull_requests(self.directory, self.deadline)

        if self.listed is None:
            return True

        return branch in self.listed

    def base_of(self, branch: str) -> str | None:
        """The pull request's base branch, when the note or a lookup names one."""
        if isinstance(self.note, dict):
            return self.note.get(branch)

        if self.known(branch) and isinstance(self.listed, dict):
            return self.listed.get(branch)

        return None


def base_revision(
    directory: Path,
    policy: dict[str, Any],
    branch: str,
    pull_requests: OpenPullRequests,
    deadline: float,
) -> str | None:
    """The pull request's own base, on ``branch.remote``, else whatever ``prs.base`` names."""
    remote = policy["branch"]["remote"]
    named = pull_requests.base_of(branch)

    if not named:
        declared = policy["prs"]["base"]
        named = policy["branch"]["default"] if declared == "default" else declared

    if not named:
        return None

    for candidate in (f"refs/remotes/{remote}/{named}", f"refs/heads/{named}", named):
        if resolve_ref(directory, candidate, deadline):
            return candidate

    return None


def clean_diff_block(block: list[bytes]) -> list[bytes]:
    """One file's diff: ``@@`` lines cut, ``index`` lines dropped unless the file is binary."""
    if not block:
        return []

    binary = any(line.startswith(b"Binary files ") for line in block)
    kept: list[bytes] = []

    for line in block:
        if line.startswith(b"@@"):
            kept.append(b"@@")

        elif line.startswith(b"index ") and not binary:
            continue

        else:
            kept.append(line)

    return kept


def fingerprint(directory: Path, commit: str, deadline: float) -> bytes:
    """The commit's own shape: the raw diff, never decoded as text."""
    raw = git_bytes(
        directory,
        [
            "diff-tree",
            "-p",
            "-U0",
            "--root",
            "--no-commit-id",
            "--full-index",
            "--no-textconv",
            "--no-ext-diff",
            "--no-renames",
            "--inter-hunk-context=0",
            commit,
        ],
        deadline,
    )
    kept: list[bytes] = []
    block: list[bytes] = []

    for line in raw.split(b"\n"):
        if line.startswith(b"diff --git "):
            kept.extend(clean_diff_block(block))
            block = [line]

        else:
            block.append(line)

    kept.extend(clean_diff_block(block))

    return hashlib.sha256(b"\n".join(kept)).digest()


def message_of(directory: Path, commit: str, deadline: float) -> bytes:
    """The full commit message, byte for byte."""
    return git_bytes(directory, ["log", "-1", "--format=%B", commit], deadline)


def commit_pairs(
    directory: Path, commit_list: list[str], deadline: float
) -> Counter[tuple[bytes, bytes]]:
    """The multiset of (fingerprint, full message) for a set of commits."""
    pairs: Counter[tuple[bytes, bytes]] = Counter()

    for commit in commit_list:
        pair = (fingerprint(directory, commit, deadline), message_of(directory, commit, deadline))
        pairs[pair] += 1

    return pairs


def brings_new_commits(
    directory: Path,
    policy: dict[str, Any],
    branch: str,
    old_tip: str,
    new_tip: str,
    pull_requests: OpenPullRequests,
    deadline: float,
) -> bool:
    """Whether the push carries a commit pair the old tip did not have."""
    base = base_revision(directory, policy, branch, pull_requests, deadline)
    if base is not None and resolve_ref(directory, base, deadline) == new_tip:
        base = old_tip

    excluded_new = [f"^{old_tip}"] + ([f"^{base}"] if base else [])
    excluded_old = [f"^{new_tip}"] + ([f"^{base}"] if base else [])
    new_commits = git_text(
        directory, ["rev-list", "--no-merges", new_tip, *excluded_new], deadline
    ).split()
    old_commits = git_text(
        directory, ["rev-list", "--no-merges", old_tip, *excluded_old], deadline
    ).split()

    if commit_pairs(directory, new_commits, deadline) - commit_pairs(
        directory, old_commits, deadline
    ):
        return True

    return amend_moved_a_line(directory, old_tip, new_tip, base, new_commits, deadline)


def amend_moved_a_line(
    directory: Path,
    old_tip: str,
    new_tip: str,
    base: str | None,
    new_commits: list[str],
    deadline: float,
) -> bool:
    """An amend that only moves a line keeps the pair, so compare the merge base and the tree.

    The hunk headers are cut to ``@@``, so an addition at line 2 and the same addition at line 9
    share a fingerprint.  A clean rebase moves the merge base against the pull request's base and
    is told apart here; a commit that only changed a message leaves the tree alone.
    """
    if not new_commits:
        return False

    if base is not None:
        old_root = git_text(directory, ["merge-base", old_tip, base], deadline).strip()
        new_root = git_text(directory, ["merge-base", new_tip, base], deadline).strip()

        if old_root != new_root:
            return False

    old_tree = git_text(directory, ["rev-parse", f"{old_tip}^{{tree}}"], deadline)
    new_tree = git_text(directory, ["rev-parse", f"{new_tip}^{{tree}}"], deadline)

    return old_tree != new_tree


def reflog_entries(directory: Path, ref: str, deadline: float) -> list[tuple[str, str]]:
    """(new tip, subject) of each reflog entry, newest first."""
    text = git_text(directory, ["reflog", "show", "--format=%H%x09%gs", ref], deadline)
    entries: list[tuple[str, str]] = []

    for line in text.splitlines()[:REFLOG_LIMIT]:
        tip, separator, subject = line.partition("\t")

        if separator:
            entries.append((tip, subject))

    return entries


def count_ref_push(
    directory: Path,
    policy: dict[str, Any],
    ref: str,
    old_tip: str | None,
    pull_requests: OpenPullRequests,
    deadline: float,
) -> int:
    """How many pushes this ref's new reflog entries add, each entry 1 or 0."""
    branch = branch_of(ref)
    entries = reflog_entries(directory, ref, deadline)
    counted = 0

    for index, (entry_tip, subject) in enumerate(entries):
        if old_tip and entry_tip == old_tip:
            break

        if subject != "update by push":
            continue

        if not pull_requests.known(branch):
            continue

        if old_tip is None:
            counted += 1

            continue

        previous = entries[index + 1][0] if index + 1 < len(entries) else old_tip
        arrived = brings_new_commits(
            directory, policy, branch, previous, entry_tip, pull_requests, deadline
        )
        if arrived:
            counted += 1

    return counted


def settle(
    state: dict[str, Any],
    common: str,
    directory: Path,
    policy: dict[str, Any],
    pull_requests: OpenPullRequests,
    deadline: float,
) -> bool:
    """Judge the refs whose tip changed since the cursor, then store the new tips."""
    tips = remote_tips(directory, deadline)
    cursor = state["cursors"].get(common)

    if not isinstance(cursor, dict):
        state["cursors"][common] = tips

        return True

    counted = 0

    try:
        for ref, tip in tips.items():
            old_tip = cursor.get(ref)

            if old_tip == tip:
                continue

            counted += count_ref_push(directory, policy, ref, old_tip, pull_requests, deadline)

    except GitFailure:
        return False

    state["count"] += counted
    state["cursors"][common] = tips
    forget_note(state, common)

    return True


def forget_note(state: dict[str, Any], common: str) -> None:
    """Drop the note this common dir's settle just used, so a later push is looked up again."""
    note = state.get("open")

    if isinstance(note, dict) and note.get("common") == common:
        state["open"] = None


def note_pull_requests(
    state: dict[str, Any], common: str, directory: Path, deadline: float
) -> None:
    """Take the open pull requests after settling, before a command that may push runs."""
    state["open"] = {
        "common": common,
        "heads": lookup_pull_requests(directory, deadline),
    }


def push_mentioned(command: str) -> bool:
    """Whether any line names git and then push, after continuations and quotes go."""
    joined = command.replace("\\\r\n", "").replace("\\\n", "")
    text = joined.replace('"', "").replace("'", "").replace("\\", "")

    return any(re.search(r"\bgit\b.*\bpush\b", line) for line in text.splitlines())


def handle_prompt(event: dict[str, Any], deadline: float) -> None:
    """Every message resets the count, unless the message is a gate block's own reason."""
    prompt = str(event.get("prompt") or "")

    if prompt.startswith(GATE_PREFIX):
        return

    directory = state_directory()
    if directory is None:
        return

    session = str(event.get("session_id") or "unknown")
    state = load_state(directory, session)
    state["count"] = 0
    state["cursors"] = {}
    state["open"] = None

    cwd = Path(str(event.get("cwd") or Path.cwd()))
    root = policy_root(cwd)
    if root is not None:
        common = git_common_dir(cwd, deadline)
        if common is not None:
            try:
                state["cursors"][common] = remote_tips(cwd, deadline)

            except GitFailure:
                pass

    store_state(directory, session, state)


def handle_tool(
    event_name: str,
    event: dict[str, Any],
    *,
    root: Path | None,
    deadline: float,
) -> None:
    """Settle, and before a command that may push, note the open pull requests."""
    directory = command_directory(event)
    policy_owner = root or policy_root(directory)

    if policy_owner is None or not (policy_owner / POLICY_RELATIVE).is_file():
        return

    common = git_common_dir(directory, deadline)
    if common is None:
        return

    state_home = state_directory()
    if state_home is None:
        return

    session = str(event.get("session_id") or "unknown")
    state = load_state(state_home, session)
    policy = policy_for(policy_owner)
    pull_requests = OpenPullRequests(state, common, directory, deadline)
    settled = settle(state, common, directory, policy, pull_requests, deadline)
    store_state(state_home, session, state)

    if event_name != "pre" or not settled:
        return

    command = str((event.get("tool_input") or {}).get("command") or "")

    if not push_mentioned(command):
        return

    note_pull_requests(state, common, directory, deadline)
    store_state(state_home, session, state)


def run(
    event_name: str,
    event: dict[str, Any],
    *,
    root: Path | None = None,
    budget: float | None = None,
) -> None:
    """Handle one hook event; any failure means no answer, never a traceback."""
    try:
        deadline = time.monotonic() + (budget or DEFAULT_BUDGET_SECONDS)

        if event_name == "prompt":
            handle_prompt(event, deadline)

        elif event_name in ("pre", "post"):
            handle_tool(event_name, event, root=root, deadline=deadline)

    except Exception:
        return
