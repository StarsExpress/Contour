"""Count the pushes one user request spends on one pull request's branch, and refuse the overrun.

A harness hook calls this on every message and around every tool call. It keeps a count per session
and a cursor of the remote-tracking refs, and once the count has reached the limit it denies a
matching push before the command runs. Every entry point exits 0 whatever happens, because a hook
that exits non-zero blocks a tool call; the refusal is a JSON decision, never the exit code.

The count comes from git's remote-tracking reflog, never from the shell. A push that is hidden in a
script, a pipe or a subshell is counted all the same; what decides whether it counts is whether an
open pull request for the branch was created before the push, and whether the push brought a commit
pair the old tip did not have. The refusal reads only a plain ``git push``, and judges it with a
dry run through the same settle code, so a past-limit command it cannot finish judging is denied.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .policy import (
    POLICY_RELATIVE,
    PolicyError,
    build_policy,
    read_raw,
    review_push_limit,
)

GATE_PREFIX = "[contour-gate]"
STATE_VARIABLE = "CONTOUR_PUSH_GUARD_STATE_DIR"
STATE_NAME_PREFIX = "contour-push-guard"
WARNING_MARKER_PREFIX = "contour-push-guard-warned-"
MINIMUM_PYTHON = (3, 11)
LS_REMOTE_SECONDS = 10.0
DEFAULT_BUDGET_SECONDS = 20.0
REFLOG_LIMIT = 200
PAIR_LIMIT = 50
GH_TIMEOUT_SECONDS = 8.0
CLI_CHECK_SECONDS = 10.0
NOTICE_EVENT_NAMES = {"prompt": "UserPromptSubmit", "pre": "PreToolUse", "post": "PostToolUse"}
ALLOWED_PUSH_OPTIONS = frozenset(
    {
        "-u",
        "--set-upstream",
        "-f",
        "--force",
        "--force-with-lease",
        "--force-if-includes",
        "--tags",
        "--follow-tags",
        "--all",
    }
)
DRY_RUN_LINE = re.compile(r"^([*=\+\- ])\t(\S*):(\S+)\t(.*)$")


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


def policy_and_raw(root: Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The effective policy and its raw file, or the defaults when the file cannot be read."""
    try:
        raw = read_raw(root)
        return build_policy(raw), raw

    except (PolicyError, OSError, ValueError):
        return build_policy(None), None


def push_limit(policy: dict[str, Any], raw: dict[str, Any] | None) -> int:
    """The pushes one request may spend; a value that is not a whole number is the default of 1.

    Resolved through ``review_push_limit``, so the deprecated old key still counts until v2.0.0. The
    guard reads an unvalidated policy, so a string or a boolean limit is the default rather than no
    guard.
    """
    value = review_push_limit(policy, raw)

    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value

    return 1


def user_id() -> int | None:
    """The user id where the platform has one, so the state directory is named per user."""
    if os.name != "posix":
        return None

    return os.getuid()


def default_state_base() -> Path:
    """The per-user state directory under the system temporary area.

    The hooks of one session can run under different file-sandbox modes, and the temporary
    area is writable in each of them, so one directory serves them all and one count cannot
    split. The user id in the name separates the state from other users of the same machine;
    a platform without user ids already keeps its temporary area per user.
    """
    uid = user_id()
    suffix = "" if uid is None else f"-{uid}"

    return Path(tempfile.gettempdir()) / f"{STATE_NAME_PREFIX}{suffix}"


def owned_by_current_user(status: os.stat_result) -> bool:
    """Whether the directory belongs to the current user; a platform without ids cannot lie."""
    uid = user_id()

    return True if uid is None else status.st_uid == uid


def state_directory_status() -> tuple[Path | None, str | None]:
    """The state directory and why it is unusable, or the directory with no reason.

    ``$CONTOUR_PUSH_GUARD_STATE_DIR`` overrides the default; ``$XDG_STATE_HOME`` is not read,
    because a second directory would split one session's count. A symlink there is refused,
    and so is a directory the current user does not own.
    """
    override = os.environ.get(STATE_VARIABLE, "").strip()

    if override:
        base = Path(override).expanduser()

    else:
        base = default_state_base()

    try:
        if base.is_symlink():
            return None, f"{base} is a symlink"

        created = not base.exists()
        base.mkdir(parents=True, exist_ok=True, mode=0o700)

        if base.is_symlink() or not stat.S_ISDIR(base.stat().st_mode):
            return None, f"{base} is not a directory"

        if not owned_by_current_user(base.stat()):
            return None, f"{base} belongs to another user"

        if created:
            os.chmod(base, 0o700)

        descriptor, probe = tempfile.mkstemp(dir=base, prefix=".contour-probe-")
        os.close(descriptor)
        os.unlink(probe)

    except OSError as error:
        return None, f"{base} cannot be used: {error}"

    return base, None


def state_directory() -> Path | None:
    """The state directory, or None when it is unusable; see ``state_directory_status``."""
    directory, _reason = state_directory_status()

    return directory


def readable_state_directory() -> Path | None:
    """The state directory when it is safe to read, even if it cannot be written.

    A read-only directory still holds the count, and the refusal must not depend on being able
    to write it. A symlink, a path that is not a directory, or another user's directory is
    refused exactly as ``state_directory_status`` refuses it, so the guard never reads what it
    would not write.
    """
    override = os.environ.get(STATE_VARIABLE, "").strip()

    if override:
        base = Path(override).expanduser()

    else:
        base = default_state_base()

    try:
        if base.is_symlink():
            return None

        if base.exists():
            status = base.stat()

            if not stat.S_ISDIR(status.st_mode) or not owned_by_current_user(status):
                return None

    except OSError:
        return None

    return base


def warning_marker(session: str) -> Path:
    """The once-per-session marker of an unusable state directory, named by the session's hash.

    The marker lives inside the override directory when one is named, so an override that
    cannot be written warns from a marker that can: they usually fail together, and a
    marker in the system temporary area would otherwise hide the warning.
    """
    key = hashlib.sha256(session.encode("utf-8")).hexdigest()[:32]

    override = os.environ.get(STATE_VARIABLE, "").strip()

    if override:
        return Path(override).expanduser() / f".{WARNING_MARKER_PREFIX}{key}"

    return Path(tempfile.gettempdir()) / f"{WARNING_MARKER_PREFIX}{key}"


def notice_object(event_name: str, reason: str | None) -> dict[str, Any] | None:
    """The notice for one event: context the model reads, never a block."""
    event = NOTICE_EVENT_NAMES.get(event_name)

    if event is None:
        return None

    detail = reason or "it cannot be written"

    return {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": (
                "[contour push-guard] The push guard's state directory cannot be used, so "
                "it cannot save this session's count: "
                f"{detail}. It still refuses a push past a count it can read. "
                f"Set {STATE_VARIABLE} to a directory this user can write, and start a new "
                "request to arm it again."
            ),
        }
    }


def unusable_notice(
    event_name: str, session: str, reason: str | None
) -> dict[str, Any] | None:
    """Say an unusable state directory once per session, and never as a block.

    The once lives in the marker file, so no session text is stored. When even the marker
    cannot be written, prompt events warn every time and tool events stay silent, so one
    command cannot spam the model.
    """
    marker = warning_marker(session)

    try:
        if marker.exists():
            return None

        marker.write_text("", encoding="utf-8")

    except OSError:
        return notice_object("prompt", reason) if event_name == "prompt" else None

    return notice_object(event_name, reason)


def state_path(directory: Path, session: str) -> Path:
    """One file per session, named by a hash so no session text reaches the filesystem."""
    key = hashlib.sha256(session.encode("utf-8")).hexdigest()[:32]

    return directory / f"{key}.json"


def empty_state() -> dict[str, Any]:
    """A fresh state: no pushes, no cursors, no event stamp."""
    return {"count": 0, "cursors": {}, "seen": {}}


def load_state(directory: Path, session: str) -> dict[str, Any]:
    """The stored state, or a fresh one when the file is missing, unreadable or a symlink."""
    path = state_path(directory, session)

    try:
        if path.is_symlink():
            return empty_state()

        payload = json.loads(path.read_text(encoding="utf-8"))

    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return empty_state()

    if not isinstance(payload, dict):
        return empty_state()

    state = empty_state()
    count = payload.get("count")
    state["count"] = count if isinstance(count, int) and not isinstance(count, bool) else 0

    cursors = payload.get("cursors")
    state["cursors"] = cursors if isinstance(cursors, dict) else {}

    seen = payload.get("seen")
    state["seen"] = seen if isinstance(seen, dict) else {}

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


def execute(
    directory: Path,
    arguments: list[str],
    deadline: float,
    limit: float | None = None,
) -> subprocess.CompletedProcess:
    """Run one command without a shell, bounded by the deadline and an optional own limit."""
    wait = remaining_seconds(deadline)

    if limit is not None:
        wait = min(wait, limit)

    try:
        return subprocess.run(
            arguments,
            cwd=directory,
            capture_output=True,
            timeout=wait,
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


@dataclass(frozen=True)
class PullRequest:
    """One open pull request: its base branch, and when GitHub says it was created."""

    base: str | None
    created: float | None


def parse_time(value: Any) -> float | None:
    """A ``gh`` timestamp as unix seconds, or None when it is missing or unreadable."""
    if not isinstance(value, str) or not value:
        return None

    try:
        return datetime.datetime.fromisoformat(value).timestamp()

    except ValueError:
        return None


def lookup_pull_requests(
    directory: Path, branch: str, deadline: float
) -> dict[str, PullRequest] | None:
    """The open pull requests headed by *branch*; a failed lookup is None and counts as open.

    Asking by head keeps the answer complete however many pull requests the repository has open.

    The call keeps its own 8-second limit inside the deadline: a timeout is a failed lookup, so the
    branch counts as open and the ``git`` calls that follow still have time to run.
    """
    arguments = [
        "gh",
        "pr",
        "list",
        "--state",
        "open",
        "--head",
        branch,
        "--json",
        "headRefName,baseRefName,createdAt",
    ]

    try:
        completed = execute(directory, arguments, deadline, limit=GH_TIMEOUT_SECONDS)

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

    found: dict[str, PullRequest] = {}

    for item in payload:
        if isinstance(item, dict) and isinstance(item.get("headRefName"), str):
            found[item["headRefName"]] = PullRequest(
                base=str(item.get("baseRefName") or "") or None,
                created=parse_time(item.get("createdAt")),
            )

    return found


class OpenPullRequests:
    """The open pull requests of one settle: ask ``gh`` once per branch, on the first question.

    After one failed lookup no further call is made, so a ``gh`` that hangs costs its own limit
    once rather than once per branch.
    """

    def __init__(self, directory: Path, deadline: float) -> None:
        self.directory = directory
        self.deadline = deadline
        self.failed = False
        self.listed: dict[str, dict[str, PullRequest]] = {}

    def lookup(self, branch: str) -> dict[str, PullRequest] | None:
        if not self.failed and branch not in self.listed:
            found = lookup_pull_requests(self.directory, branch, self.deadline)

            if found is None:
                self.failed = True

            else:
                self.listed[branch] = found

        return self.listed.get(branch)

    def created_before(self, branch: str, pushed_at: float | None) -> bool:
        """Whether the branch's open pull request predates the push; unknown counts as open."""
        listed = self.lookup(branch)

        if listed is None:
            return True

        pull_request = listed.get(branch)
        if pull_request is None:
            return False

        if pull_request.created is None or pushed_at is None:
            return True

        return pull_request.created < pushed_at

    def base_of(self, branch: str) -> str | None:
        """The pull request's base branch, when the lookup names one."""
        listed = self.lookup(branch)

        if not isinstance(listed, dict):
            return None

        pull_request = listed.get(branch)

        return pull_request.base if pull_request else None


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
    """The full commit message, byte for byte, as the object stores it.

    Read from the object rather than ``git log``, which prepends a signature's report under
    ``log.showSignature`` and so makes a signed commit and its unsigned replay look different.
    """
    raw = git_bytes(directory, ["cat-file", "commit", commit], deadline)
    _headers, separator, message = raw.partition(b"\n\n")

    return message if separator else b""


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

    if len(new_commits) > PAIR_LIMIT or len(old_commits) > PAIR_LIMIT:
        return True

    if commit_pairs(directory, new_commits, deadline) - commit_pairs(
        directory, old_commits, deadline
    ):
        return True

    return amend_moved_a_line(directory, old_tip, new_tip, base, new_commits, deadline)


def merge_base(directory: Path, left: str, right: str, deadline: float) -> str | None:
    """The common ancestor of two commits, or None when they share none.

    git answers that with exit 1: an orphan branch, or shallow history cut above the fork. It is an
    answer, not a failure, so it must not hold the cursor back.
    """
    completed = execute(directory, ["git", "merge-base", left, right], deadline)

    if completed.returncode == 1:
        return None

    if completed.returncode != 0:
        raise GitFailure(completed.stderr.decode("utf-8", "replace").strip())

    return completed.stdout.decode("utf-8", "replace").strip()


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
        old_root = merge_base(directory, old_tip, base, deadline)
        new_root = merge_base(directory, new_tip, base, deadline)

        if old_root is None or new_root is None or old_root != new_root:
            return False

    old_tree = git_text(directory, ["rev-parse", f"{old_tip}^{{tree}}"], deadline)
    new_tree = git_text(directory, ["rev-parse", f"{new_tip}^{{tree}}"], deadline)

    return old_tree != new_tree


def entry_time(selector: str) -> float | None:
    """The unix second inside ``ref@{1650000000}``, or None when it does not carry one."""
    mark = selector.rpartition("@{")[2].rstrip("}")

    try:
        return float(mark)

    except ValueError:
        return None


def reflog_entries(
    directory: Path, ref: str, deadline: float
) -> list[tuple[str, str, float | None]]:
    """(new tip, subject, time) of each reflog entry, newest first."""
    text = git_text(
        directory,
        ["reflog", "show", "--date=unix", "--format=%H%x09%gs%x09%gd", ref],
        deadline,
    )
    entries: list[tuple[str, str, float | None]] = []

    for line in text.splitlines()[:REFLOG_LIMIT]:
        tip, separator, rest = line.partition("\t")
        subject, subject_separator, selector = rest.partition("\t")

        if separator and subject_separator:
            entries.append((tip, subject, entry_time(selector)))

    return entries


def count_ref_push(
    directory: Path,
    policy: dict[str, Any],
    ref: str,
    old_tip: str | None,
    cursor_tips: dict[str, str],
    pull_requests: OpenPullRequests,
    deadline: float,
) -> int:
    """How many pushes this ref's new reflog entries add, each entry 1 or 0."""
    branch = branch_of(ref)
    entries = reflog_entries(directory, ref, deadline)

    if not entries:
        return 0

    if old_tip is None:
        tip, subject, pushed_at = entries[0]

        if subject != "update by push" or not pull_requests.created_before(branch, pushed_at):
            return 0

        return 1 if new_ref_brought_commits(
            directory, policy, branch, tip, cursor_tips, pull_requests, deadline
        ) else 0

    counted = 0

    for index, (entry_tip, subject, pushed_at) in enumerate(entries):
        if entry_tip == old_tip:
            break

        if subject != "update by push":
            continue

        if not pull_requests.created_before(branch, pushed_at):
            continue

        previous = entries[index + 1][0] if index + 1 < len(entries) else old_tip
        arrived = brings_new_commits(
            directory, policy, branch, previous, entry_tip, pull_requests, deadline
        )
        if arrived:
            counted += 1

    return counted


def new_ref_brought_commits(
    directory: Path,
    policy: dict[str, Any],
    branch: str,
    tip: str,
    cursor_tips: dict[str, str],
    pull_requests: OpenPullRequests,
    deadline: float,
) -> bool:
    """Whether a ref the cursor never held brings commits no cursor tip already has.

    Mirroring commits already pushed to a second remote therefore counts 0, not 1.
    """
    base = base_revision(directory, policy, branch, pull_requests, deadline)
    excluded = [f"^{value}" for value in cursor_tips.values() if value]

    if base is not None:
        excluded.append(f"^{base}")

    commits = git_text(directory, ["rev-list", "--no-merges", tip, *excluded], deadline).split()

    return bool(commits)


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

            counted += count_ref_push(
                directory, policy, ref, old_tip, cursor, pull_requests, deadline
            )

    except GitFailure:
        return False

    state["count"] += counted
    state["cursors"][common] = tips

    return True


def push_mentioned(command: str) -> bool:
    """Whether any line names git and then push, after continuations and quotes go."""
    joined = command.replace("\\\r\n", "").replace("\\\n", "")
    text = joined.replace('"', "").replace("'", "").replace("\\", "")

    return any(re.search(r"\bgit\b.*\bpush\b", line) for line in text.splitlines())


def plain_push(command: str) -> list[str] | None:
    """The words after ``git push`` when the whole command is one such line, else None.

    No ``cd``, no second command, no redirection, pipe, comment or option before ``push``: the
    whole of the command is ``git push`` followed by words made of letters, digits and
    ``._/:+=@-``, parted by spaces.
    """
    if "\n" in command or "\r" in command:
        return None

    words = command.split()
    if len(words) < 2 or words[0] != "git" or words[1] != "push":
        return None

    for word in words[2:]:
        if not re.fullmatch(r"[A-Za-z0-9._/:+=@-]+", word):
            return None

    return words[2:]


def configured_remotes(directory: Path, deadline: float) -> set[str]:
    """The remotes the checkout has configured; a URL such as ``ext::`` is not one."""
    return set(git_text(directory, ["remote"], deadline).split())


def dry_run_tips(status: str) -> tuple[str, str] | None:
    """The (old, new) tips of a dry run update line, or None for a status without tips."""
    if status.startswith("["):
        return None

    if status.endswith(" (forced update)"):
        status = status[: -len(" (forced update)")]

    for separator in ("...", ".."):
        if separator in status:
            old, _, new = status.partition(separator)

            if old and new:
                return old, new

    return None


def deny_decision() -> dict[str, Any]:
    """The refusal: nothing in the command ran, and what the agent must do instead."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Nothing in this command ran, a commit included: this request has already spent "
                "its pushes on an open pull request, and this one would count. A push with "
                "nothing to count, or to a branch with no open pull request, passes when run "
                "alone as `git push <remote> <branch>`. Otherwise do not push another way: "
                "report what is left, open review findings included, and stop. A new message "
                "from the user allows another push."
            ),
        }
    }


def deny_push(
    state: dict[str, Any],
    policy: dict[str, Any],
    directory: Path,
    command: str,
    deadline: float,
) -> dict[str, Any] | None:
    """The refusal for a matching command past the limit; every failure inside is a refusal.

    The command is read as a plain ``git push`` with allow-listed options and a configured
    remote, dry run in the command's directory, and judged line by line with the same code that
    settles a push.
    """
    try:
        common = git_common_dir(directory, deadline)
        if common is None:
            return deny_decision()

        words = plain_push(command)
        if words is None:
            return deny_decision()

        if any(word not in ALLOWED_PUSH_OPTIONS for word in words if word.startswith("-")):
            return deny_decision()

        positional = [word for word in words if not word.startswith("-")]
        if positional and not positional[0].startswith(":"):
            if positional[0] not in configured_remotes(directory, deadline):
                return deny_decision()

        pull_requests = OpenPullRequests(directory, deadline)
        pushed_at = time.time()
        cursor = state["cursors"].get(common)
        cursor_tips = cursor if isinstance(cursor, dict) else {}
        completed = execute(
            directory,
            ["git", "push", "--dry-run", "--porcelain", "--no-verify", *words],
            deadline,
        )

        if completed.returncode != 0:
            return deny_decision()

        for line in completed.stdout.decode("utf-8", "replace").splitlines():
            match = DRY_RUN_LINE.match(line)
            if match is None:
                continue

            _flag, local, remote_ref, status = match.groups()

            if not remote_ref.startswith("refs/heads/"):
                continue

            if status in ("[up to date]", "[deleted]"):
                continue

            branch = remote_ref.removeprefix("refs/heads/")
            if not pull_requests.created_before(branch, pushed_at):
                continue

            if status == "[new branch]":
                new_tip = resolve_ref(directory, local, deadline)
                if new_tip is None:
                    return deny_decision()

                if new_ref_brought_commits(
                    directory, policy, branch, new_tip, cursor_tips, pull_requests, deadline
                ):
                    return deny_decision()

                continue

            tips = dry_run_tips(status)
            if tips is None:
                return deny_decision()

            old_tip = resolve_ref(directory, tips[0], deadline)
            new_tip = resolve_ref(directory, tips[1], deadline)
            if old_tip is None or new_tip is None:
                return deny_decision()

            if brings_new_commits(
                directory, policy, branch, old_tip, new_tip, pull_requests, deadline
            ):
                return deny_decision()

        return None

    except Exception:
        return deny_decision()


def handle_prompt(event: dict[str, Any], deadline: float) -> dict[str, Any] | None:
    """Every message resets the count, unless the message is a gate block's own reason.

    An unusable state directory is said once per session here, as context and never a block.
    """
    prompt = str(event.get("prompt") or "")

    if prompt.startswith(GATE_PREFIX):
        return None

    session = str(event.get("session_id") or "unknown")
    directory, state_reason = state_directory_status()

    if directory is None:
        if policy_root(Path(str(event.get("cwd") or Path.cwd()))) is None:
            return None

        return unusable_notice("prompt", session, state_reason)

    state = load_state(directory, session)
    state["count"] = 0
    state["cursors"] = {}
    state["seen"] = {}

    cwd = Path(str(event.get("cwd") or Path.cwd()))
    root = policy_root(cwd)
    if root is not None:
        common = git_common_dir(cwd, deadline)
        if common is not None:
            try:
                state["cursors"][common] = remote_tips(cwd, deadline)
                state["seen"][common] = time.time()

            except GitFailure:
                pass

    store_state(directory, session, state)

    return None


def handle_post(
    event: dict[str, Any],
    *,
    root: Path | None,
    deadline: float,
) -> dict[str, Any] | None:
    """Settle one tool event: judge the refs whose tip changed, then store the new tips.

    A state directory that cannot be used is said once per session here too, so a bundle
    that mounts the events but cannot count is not silent.
    """
    directory = command_directory(event)
    policy_owner = root or policy_root(directory)

    if policy_owner is None or not (policy_owner / POLICY_RELATIVE).is_file():
        return None

    common = git_common_dir(directory, deadline)
    if common is None:
        return None

    session = str(event.get("session_id") or "unknown")
    state_home, state_reason = state_directory_status()

    if state_home is None:
        return unusable_notice("post", session, state_reason)

    state = load_state(state_home, session)
    policy, _raw = policy_and_raw(policy_owner)
    pull_requests = OpenPullRequests(directory, deadline)
    settle(state, common, directory, policy, pull_requests, deadline)
    state["seen"][common] = time.time()
    store_state(state_home, session, state)

    return None


def handle_pre(
    event: dict[str, Any],
    *,
    root: Path | None,
    deadline: float,
) -> dict[str, Any] | None:
    """Settle, and before a matching command past the limit, judge it fail-closed.

    The count is read after the settle, so a push the previous event left unsettled is already
    spent. Once the count has reached the limit and the command matches, every later failure means
    deny, an early return such as a failed ``git rev-parse --git-common-dir`` and any exception
    included.
    """
    directory = command_directory(event)
    command = str((event.get("tool_input") or {}).get("command") or "")
    matched = push_mentioned(command)
    session = str(event.get("session_id") or "unknown")
    state: dict[str, Any] | None = None
    limit = 1

    try:
        policy_owner = root or policy_root(directory)
        if policy_owner is None or not (policy_owner / POLICY_RELATIVE).is_file():
            return None

        state_home, _state_reason = state_directory_status()
        read_home = state_home or readable_state_directory()

        if read_home is None:
            # No notice on pre and no marker written: on DSH the bridge drops a PreToolUse
            # context, so a warning here would be lost while the marker recorded it as seen.
            return None

        state = load_state(read_home, session)
        policy, raw = policy_and_raw(policy_owner)
        limit = push_limit(policy, raw)

        common = git_common_dir(directory, deadline)
        if common is not None:
            pull_requests = OpenPullRequests(directory, deadline)
            settle(state, common, directory, policy, pull_requests, deadline)
            state["seen"][common] = time.time()

            if state_home is not None:
                store_state(state_home, session, state)

        if not matched or state["count"] < limit:
            return None

        return deny_push(state, policy, directory, command, deadline)

    except Exception:
        if matched and state is not None and state["count"] >= limit:
            return deny_decision()

        return None


def run(
    event_name: str,
    event: dict[str, Any],
    *,
    root: Path | None = None,
    budget: float | None = None,
) -> dict[str, Any] | None:
    """Handle one hook event; any failure means no answer, never a traceback.

    The answer is the refusal a ``pre`` event earned, the once-per-session notice an event
    earned, or None.
    """
    try:
        deadline = time.monotonic() + (DEFAULT_BUDGET_SECONDS if budget is None else budget)

        if event_name == "prompt":
            return handle_prompt(event, deadline)

        if event_name == "pre":
            return handle_pre(event, root=root, deadline=deadline)

        if event_name == "post":
            return handle_post(event, root=root, deadline=deadline)

    except Exception:
        return None

    return None


def latest_event_age(directory: Path, common: str) -> float | None:
    """The age in seconds of the newest event any state file recorded for *common*, or None.

    Session ids stay out of the state files, so the age is read across every session's
    stored state: an event the doctor's own session earned answers it, and so would one
    another session of the same harness earned a moment before.
    """
    stamps: list[float] = []

    try:
        for path in directory.glob("*.json"):
            try:
                if path.is_symlink():
                    continue

                payload = json.loads(path.read_text(encoding="utf-8"))

            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue

            if not isinstance(payload, dict) or not isinstance(payload.get("seen"), dict):
                continue

            stamp = payload["seen"].get(common)

            if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
                stamps.append(float(stamp))

    except OSError:
        return None

    if not stamps:
        return None

    return max(0.0, time.time() - max(stamps))


def executable_on_path(name: str) -> bool:
    """Whether *name* resolves on PATH to an executable file."""
    return shutil.which(name) is not None


def parse_version(text: str) -> tuple[int, int, int] | None:
    """The first three-part version in *text*, or None when there is none."""
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text)

    if match is None:
        return None

    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def run_cli(arguments: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """Run one ``contour`` on PATH for the doctor; a failure is the caller's finding."""
    return subprocess.run(
        arguments, capture_output=True, text=True, timeout=timeout, check=False
    )


def contour_cli_checks(executable: str) -> list[tuple[bool, str]]:
    """The PATH contour must run the guard subcommand and be at least this version.

    A wired command ends in ``|| exit 0``, so an older CLI turns the guard off in silence.
    A run that fails or times out, and a version that cannot be read, are failures: the
    doctor cannot promise the guard works.
    """
    checks: list[tuple[bool, str]] = []

    try:
        completed = run_cli([executable, "hook", "push-guard", "--help"], CLI_CHECK_SECONDS)
        help_ok = completed.returncode == 0
        detail = "" if help_ok else f" (exit {completed.returncode})"

    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as error:
        help_ok = False
        detail = f" ({error})"

    checks.append((help_ok, f"contour hook push-guard --help runs{detail}"))

    expected = parse_version(__version__)

    try:
        completed = run_cli([executable, "--version"], CLI_CHECK_SECONDS)

    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as error:
        checks.append(
            (False, f"contour --version >= {__version__} (could not run: {error})")
        )

        return checks

    found = parse_version(completed.stdout) if completed.returncode == 0 else None

    if found is None:
        checks.append((False, f"contour --version >= {__version__} (cannot be read)"))

    elif expected is not None and found < expected:
        found_text = ".".join(map(str, found))
        checks.append(
            (False, f"contour --version >= {__version__} (found {found_text})")
        )

    else:
        checks.append((True, f"contour {__version__} or later on PATH"))

    return checks


def python_ok() -> bool:
    """Whether the hook interpreter would run: this CLI's Python is 3.11 or later."""
    return sys.version_info >= MINIMUM_PYTHON


def remote_reachable(directory: Path, deadline: float) -> bool:
    """Whether the checkout's remote answers inside the hook's own budget."""
    try:
        remotes = sorted(configured_remotes(directory, deadline))

    except GitFailure:
        return False

    if not remotes:
        return False

    try:
        completed = execute(
            directory,
            ["git", "ls-remote", remotes[0], "HEAD"],
            deadline,
            limit=LS_REMOTE_SECONDS,
        )

    except GitFailure:
        return False

    return completed.returncode == 0


def doctor_checks(root: Path) -> list[tuple[bool, str]]:
    """What the doctor reports: (ok, what it found) for each thing the guard needs.

    Every entry is asked the way the hook itself asks it, in the process the hook itself
    would run in, so a doctor call fired by a harness hook answers for the harness.
    """
    checks: list[tuple[bool, str]] = []
    contour = shutil.which("contour")
    checks.append((contour is not None, "contour on PATH"))

    if contour is not None:
        checks.extend(contour_cli_checks(contour))

    checks.append((python_ok(), f"python {'.'.join(map(str, MINIMUM_PYTHON))} or later"))

    directory, reason = state_directory_status()

    if directory is None:
        checks.append((False, f"state directory unusable: {reason}"))

    else:
        checks.append((True, f"state directory {directory}"))

    gh_ok = executable_on_path("gh")
    checks.append((gh_ok, "gh on PATH"))

    if gh_ok:
        try:
            logged = subprocess.run(
                ["gh", "auth", "status"],
                capture_output=True,
                check=False,
                timeout=GH_TIMEOUT_SECONDS,
            )

        except (OSError, subprocess.TimeoutExpired):
            logged = None

        checks.append((logged is not None and logged.returncode == 0, "gh logged in"))

    if (root / POLICY_RELATIVE).is_file():
        checks.append((True, f"policy found at {root / POLICY_RELATIVE}"))

    else:
        checks.append((False, f"no policy at {root / POLICY_RELATIVE}; run `contour init`"))

    deadline = time.monotonic() + DEFAULT_BUDGET_SECONDS
    checks.append((remote_reachable(root, deadline), "remote reachable"))

    return checks


def doctor_report(
    root: Path,
) -> tuple[bool, list[tuple[bool, str]], float | None, Path]:
    """The doctor's verdict: ready, the checks, the latest event's age, and where it looked.

    The checks run once. The fourth answer is the state directory the age was read from —
    the override when one is set, the default otherwise — because a shell inside a sandbox
    can have a different temporary directory from the hooks, and "no event" must say where
    it was not found.
    """
    override = os.environ.get(STATE_VARIABLE, "").strip()
    looked_in = Path(override).expanduser() if override else default_state_base()
    checks = doctor_checks(root)
    common = None

    usable, _reason = state_directory_status()

    if usable is not None:
        try:
            common = git_common_dir(root, time.monotonic() + DEFAULT_BUDGET_SECONDS)

        except Exception:
            common = None

    age = latest_event_age(usable, common) if usable is not None and common else None

    return all(ok for ok, _ in checks), checks, age, looked_in
