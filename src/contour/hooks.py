"""Install a commit-msg hook that runs the checker before the commit exists."""

from __future__ import annotations

from pathlib import Path

from .checks import git

HOOK = """#!/bin/sh
# Contour: check this message before the commit exists.
# Installed by `contour hook install`; remove this file to opt out.
command -v contour >/dev/null 2>&1 || exit 0
exec contour check --message "$1" --as commit
"""


class HookError(RuntimeError):
    """The hook cannot be installed where git would read it."""


def hook_path(root: Path) -> Path:
    """The commit-msg path git reads, which honours core.hooksPath and worktrees."""
    raw = git(root, "rev-parse", "--git-path", "hooks").strip()
    hooks = Path(raw)

    if not hooks.is_absolute():
        hooks = root / hooks

    return hooks / "commit-msg"


def install(root: Path, *, force: bool = False) -> Path:
    """Write the hook, refusing to replace one the repository already had."""
    target = hook_path(root)

    if target.exists() and not force:
        raise HookError(
            f"{target} already exists; remove it or run `contour hook install --force`"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(HOOK, encoding="utf-8")
    target.chmod(0o755)

    return target
