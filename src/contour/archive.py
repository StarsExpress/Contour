"""Mirror the default branch into a local directory, on demand and at milestones.

The archive is a plain copy of ``branch.default`` with no ``.git``: a safe,
readable snapshot someone can open without a repository. Its job is to be the
current copy, so a sync clears the directory first and writes the branch over
whatever is left.

Two things this module refuses to do, because a typo in one path would be
unrecoverable: it never wipes a filesystem root, a home directory or one of its
parents, and it never wipes a directory that contains the repository.
"""

from __future__ import annotations

import io
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path

from .checks import git
from .work import WorkError, ensure_writable, git_bytes, tree_of


@dataclass(frozen=True)
class SyncResult:
    """What a sync wrote, removed and recorded."""

    target: Path
    branch: str
    commit: str
    written: int
    removed: int


@dataclass(frozen=True)
class ArchiveStatus:
    """How the directory compares with the branch it mirrors."""

    target: Path
    branch: str
    commit: str
    missing: int
    modified: int
    extra: int

    @property
    def clean(self) -> bool:
        return not (self.missing or self.modified or self.extra)


def archive_dir(policy: dict) -> Path:
    """The configured directory, expanded but not resolved."""
    return Path(policy["archive"]["dir"]).expanduser()


def require_enabled(policy: dict) -> None:
    if not policy["archive"]["enabled"]:
        raise WorkError(
            "archive.enabled is false; set it to true and name a directory in archive.dir"
        )


def require_branch(root: Path, policy: dict) -> str:
    """The commit the archive mirrors, fetched from the default branch."""
    branch = policy["branch"]["default"]

    try:
        return git(root, "rev-parse", "--verify", f"{branch}^{{commit}}").strip()

    except RuntimeError as error:
        raise WorkError(f"cannot read the default branch {branch!r}: {error}") from error


def guard(root: Path, target: Path) -> None:
    """Refuse the handful of targets where a wipe would destroy more than an archive."""
    resolved = target.resolve()
    home = Path.home().resolve()
    repository = root.resolve()

    if resolved == Path(resolved.anchor):
        raise WorkError(f"refusing to clear {resolved}: it is a filesystem root")

    if resolved == home:
        raise WorkError(f"refusing to clear {resolved}: it is the home directory")

    if home == resolved or home.is_relative_to(resolved):
        raise WorkError(f"refusing to clear {resolved}: it contains the home directory")

    if resolved == repository:
        raise WorkError(f"refusing to clear {resolved}: it is the repository itself")

    if repository.is_relative_to(resolved):
        raise WorkError(f"refusing to clear {resolved}: it contains the repository")


def clear(target: Path) -> int:
    """Remove everything inside the directory, without following symlinks out of it."""
    removed = 0

    for entry in target.iterdir():
        if entry.is_symlink() or entry.is_file():
            entry.unlink()

        else:
            shutil.rmtree(entry)

        removed += 1

    return removed


def sync(root: Path, policy: dict, *, dry_run: bool = False) -> SyncResult:
    """Clear the directory and unpack the default branch into it."""
    require_enabled(policy)
    target = archive_dir(policy)
    guard(root, target)
    commit = require_branch(root, policy)
    branch = policy["branch"]["default"]

    ensure_writable(target)
    present = len(list(target.iterdir()))
    archive = git_bytes(root, "archive", branch)

    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        members = tar.getmembers()
        files = sum(1 for member in members if member.isfile())

        if dry_run:
            return SyncResult(target, branch, commit, files, present)

        removed = clear(target)
        tar.extractall(target, members=members, filter="data")

    return SyncResult(target, branch, commit, files, removed)


def status(root: Path, policy: dict) -> ArchiveStatus:
    """Compare the directory with the default branch it mirrors."""
    require_enabled(policy)
    target = archive_dir(policy)
    branch = policy["branch"]["default"]
    commit = require_branch(root, policy)

    current = tree_of(root, target)
    wanted = _branch_tree(root, branch)

    missing = sum(1 for name in wanted if name not in current)
    modified = sum(1 for name, sha in wanted.items() if current.get(name) not in (None, sha))
    extra = sum(1 for name in current if name not in wanted)
    return ArchiveStatus(target, branch, commit, missing, modified, extra)


def _branch_tree(root: Path, branch: str) -> dict[str, str]:
    raw = git_bytes(root, "ls-tree", "-r", "-z", branch)
    tree: dict[str, str] = {}

    for record in raw.split(b"\x00"):
        if not record:
            continue

        meta, _, name = record.partition(b"\t")
        _mode, _kind, sha = meta.split(b" ")
        tree[name.decode("utf-8", "replace")] = sha.decode()

    return tree
