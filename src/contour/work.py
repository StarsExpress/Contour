"""The detached workspace: start it, inspect it, apply it, discard it.

A repository that sets ``work.mode = "detached"`` asks agents to change files in
``.contour/work`` instead of the tracked tree. The directory has no ``.git``, so
nothing the agent writes is visible to Git until ``apply`` copies it back, which
is the window where a human can edit files first.

``apply`` never overwrites a file the human changed: it compares the repository's
copy with the base commit, skips anything that moved on its own, and reports it.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .checks import git

STATE_FILE = Path(".contour") / "work-state.json"
IGNORED_SUFFIXES = (".pyc", ".pyo")
IGNORED_DIRECTORIES = {"__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}


class WorkError(RuntimeError):
    """The workspace cannot be started, read or applied."""


@dataclass(frozen=True)
class Change:
    """One path whose work-tree content differs from the base commit."""

    path: str
    kind: str  # one of added, modified or deleted.
    conflict: str | None = None

    @property
    def blocked(self) -> bool:
        return self.conflict is not None


@dataclass(frozen=True)
class Plan:
    """Every difference between the workspace and the base commit."""

    changes: list[Change]
    base_commit: str

    @property
    def conflicts(self) -> list[Change]:
        return [change for change in self.changes if change.blocked]

    @property
    def writable(self) -> list[Change]:
        return [change for change in self.changes if not change.blocked]


def work_dir(root: Path, policy: dict) -> Path:
    """The workspace path: relative to the repository, or an absolute external directory."""
    configured = Path(policy["work"]["dir"]).expanduser()

    if configured.is_absolute():
        return configured

    return root / configured


def inside(root: Path, path: Path) -> bool:
    """Whether *path* lives under the repository, which decides whether Git can see it."""
    try:
        path.resolve().relative_to(root.resolve())

    except ValueError:
        return False

    return True


def ensure_writable(target: Path) -> None:
    """Create the workspace, failing with the exact profile fix when the sandbox denies it."""
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".contour-probe"
        probe.write_text("contour\n", encoding="utf-8")
        probe.unlink()

    except OSError as error:
        raise WorkError(_denied(target, error)) from error


def _denied(target: Path, error: OSError) -> str:
    grant = target
    while not grant.exists() and grant != grant.parent:
        grant = grant.parent

    return (
        f"cannot write to {target}: {error}\n"
        "A work.dir outside the session workspace is denied by the sandbox, and a\n"
        "policy file cannot grant itself that access. Ask the user to add this to\n"
        "their profile patch and restart the session:\n\n"
        "  - id: sandbox-policy\n"
        "    name: '@deepseek-ai/dsh-sandbox-policy'\n"
        "    config:\n"
        "      mode: !!js process.env.DSH_PERMISSION_MODE ?? 'workspace-write'\n"
        "      workspaceRoot: !!js process.cwd()\n"
        "      additionalWritableRoots:\n"
        f"        - {grant}\n"
    )


def state_path(root: Path) -> Path:
    return root / STATE_FILE


def read_state(root: Path) -> dict | None:
    path = state_path(root)

    if not path.is_file():
        return None

    return json.loads(path.read_text(encoding="utf-8"))


def require_state(root: Path) -> dict:
    state = read_state(root)

    if state is None:
        raise WorkError("no detached workspace here; run `contour work start` first")

    return state


def git_bytes(root: Path, *args: str) -> bytes:
    """Run git and return raw stdout, for content that is not text."""
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
    )

    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise WorkError(detail[0] if detail else f"git {' '.join(args)} failed")

    return result.stdout


def blob_id(root: Path, path: Path) -> str:
    """The Git blob id of a file on disk, without touching the index."""
    return git_bytes(root, "hash-object", "--", str(path)).decode().strip()


def head_tree(root: Path) -> dict[str, str]:
    """Blob id per path in the base commit."""
    raw = git_bytes(root, "ls-tree", "-r", "-z", "HEAD")
    tree: dict[str, str] = {}

    for record in raw.split(b"\x00"):
        if not record:
            continue

        meta, _, name = record.partition(b"\t")
        _mode, _kind, sha = meta.split(b" ")
        tree[name.decode("utf-8", "replace")] = sha.decode()

    return tree


def tree_of(root: Path, base: Path) -> dict[str, str]:
    """Blob id per file under *base*, ignoring cache and build noise."""
    tree: dict[str, str] = {}

    if not base.is_dir():
        return tree

    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue

        relative = path.relative_to(base)
        if _ignored(relative):
            continue

        tree[relative.as_posix()] = blob_id(root, path)

    return tree


def work_tree(root: Path, policy: dict) -> dict[str, str]:
    """Blob id per file in the workspace."""
    return tree_of(root, work_dir(root, policy))


def _ignored(relative: Path) -> bool:
    if relative.name.startswith(".") and relative.name != ".gitignore":
        return True

    if relative.suffix in IGNORED_SUFFIXES:
        return True

    return any(part in IGNORED_DIRECTORIES for part in relative.parts)


def repo_tree(root: Path, paths: Iterable[str]) -> dict[str, str]:
    """Blob id per tracked path as the repository currently holds it."""
    tree: dict[str, str] = {}

    for name in paths:
        candidate = root / name
        if candidate.is_file():
            tree[name] = blob_id(root, candidate)

    return tree


def untracked(root: Path) -> list[str]:
    """Paths Git reports as untracked, so ``--all`` knows what a mirror would remove."""
    raw = git(root, "status", "--porcelain", "--untracked-files=all")
    found: list[str] = []

    for line in raw.splitlines():
        if line.startswith("?? "):
            found.append(line[3:].strip())

    return sorted(found)


def plan(root: Path, policy: dict) -> Plan:
    """Compare the workspace, the base commit and the repository's current files."""
    state = require_state(root)
    base = state["base_commit"]
    head = head_tree(root)
    work = work_tree(root, policy)
    repo = repo_tree(root, sorted(set(head) | set(work)))

    changes: list[Change] = []
    for name in sorted(set(head) | set(work)):
        kind, conflict = _classify(name, head, work, repo)

        if kind is None:
            continue

        changes.append(Change(path=name, kind=kind, conflict=conflict))

    return Plan(changes=changes, base_commit=base)


def _classify(
    name: str,
    head: dict[str, str],
    work: dict[str, str],
    repo: dict[str, str],
) -> tuple[str | None, str | None]:
    """Return the change kind and, when the repository moved, why it is blocked."""
    in_head, in_work, in_repo = name in head, name in work, name in repo
    head_sha, work_sha, repo_sha = head.get(name), work.get(name), repo.get(name)

    if in_head and in_work and head_sha == work_sha:
        return None, None

    if not in_head and not in_work:
        return None, None

    if not in_work:
        if not in_repo:
            return "deleted", "already gone from the repository"

        if repo_sha != head_sha:
            return "deleted", "changed in the repository since the workspace started"

        return "deleted", None

    if not in_head:
        if in_repo and repo_sha == work_sha:
            return None, None

        if in_repo:
            return "added", "the repository already holds a different file at this path"

        return "added", None

    if repo_sha is not None and repo_sha != head_sha:
        return "modified", "changed in the repository since the workspace started"

    return "modified", None


def start(root: Path, policy: dict, *, force: bool = False) -> Path:
    """Unpack the base commit into the workspace and record what it started from."""
    if policy["work"]["mode"] != "detached":
        raise WorkError('work.mode is "in-repo"; set it to "detached" to use a workspace')

    target = work_dir(root, policy)
    if state_path(root).exists() and not force:
        raise WorkError(
            "a workspace is already recorded for this repository; run `contour work discard` first "
            "(or `contour work start --force` to replace it)"
        )

    ensure_writable(target)

    if target.exists():
        shutil.rmtree(target)

    target.mkdir(parents=True)
    archive = git_bytes(root, "archive", "HEAD")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        tar.extractall(target, filter="data")

    if inside(root, target):
        _ensure_ignored(root, policy)

    state_path(root).parent.mkdir(parents=True, exist_ok=True)
    state = {
        "base_commit": git(root, "rev-parse", "HEAD").strip(),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "dir": policy["work"]["dir"],
        "resolved": str(target),
    }
    state_path(root).write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return target


def _ensure_ignored(root: Path, policy: dict) -> None:
    """Keep the workspace out of `git status` without asking the user to edit .gitignore."""
    entry = "/" + policy["work"]["dir"].strip("/") + "/"
    ignore = root / ".gitignore"
    text = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""

    if entry in text.splitlines():
        return

    separator = "" if not text or text.endswith("\n") else "\n"
    ignore.write_text(text + separator + entry + "\n", encoding="utf-8")


def apply(root: Path, policy: dict, *, mirror: bool = False) -> Plan:
    """Copy the workspace back onto the repository, skipping anything blocked."""
    current = plan(root, policy)

    for change in current.writable:
        target = root / change.path
        source = work_dir(root, policy) / change.path

        if change.kind == "deleted":
            target.unlink(missing_ok=True)
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    if mirror:
        _remove_untracked(root, policy, current)

    return current


def _remove_untracked(root: Path, policy: dict, current: Plan) -> None:
    """Delete repository files the workspace does not carry, never its own state."""
    work = work_tree(root, policy)
    # The workspace, its state, the policy and the ignore file are Contour's own.
    protected = {STATE_FILE.as_posix(), ".gitignore"}
    prefix = policy["work"]["dir"].strip("/") + "/"
    state_prefix = STATE_FILE.parent.as_posix() + "/"
    located = inside(root, work_dir(root, policy))

    for name in untracked(root):
        if name in work or name in protected:
            continue

        if located and name.startswith(prefix):
            continue

        if name.startswith(state_prefix):
            continue

        candidate = root / name

        if candidate.is_dir():
            shutil.rmtree(candidate)
            continue

        candidate.unlink(missing_ok=True)


def discard(root: Path, policy: dict) -> None:
    """Remove the workspace and its state; the repository is untouched."""
    state = read_state(root)
    target = work_dir(root, policy)

    if state and state.get("resolved"):
        target = Path(state["resolved"])

    if target.exists():
        shutil.rmtree(target)

    state_path(root).unlink(missing_ok=True)
