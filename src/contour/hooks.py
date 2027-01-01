"""Install a commit-msg hook that runs the checker before the commit exists.

The same subcommand installs the review push guard with ``--push-guard {dsh,claude-code}``,
opt-in the same way and independent of the commit-msg hook: for Claude Code it merges the
three hook rows into ``.claude/settings.json``, and for DSH it writes a hook bundle of its
own under ``~/.config/contour/push-guard/``. The guard is wired bare, without a checkout path: the
hook payload's own directory decides where it acts.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

from .checks import git
from .policy import POLICY_RELATIVE

HOOK = """#!/bin/sh
# Contour: check this message before the commit exists.
# Installed by `contour hook install`; remove this file to opt out.
command -v contour >/dev/null 2>&1 || exit 0
exec contour check --message "$1" --as commit
"""

# The events the guard answers, and the matcher that bounds the tool events to the shell.
# Every command ends in `|| exit 0`: the guard refuses through JSON, never the exit code,
# so an old or missing `contour`, or a Python it cannot run, blocks nothing.
GUARD_COMMANDS = {
    "prompt": "contour hook push-guard --event prompt || exit 0",
    "pre": "contour hook push-guard --event pre || exit 0",
    "post": "contour hook push-guard --event post || exit 0",
}
GUARD_EVENTS = {
    "prompt": "UserPromptSubmit",
    "pre": "PreToolUse",
    "post": "PostToolUse",
}
GUARD_MATCHER = "bash|Bash"
GUARD_TIMEOUT_SECONDS = 30

CLAUDE_SETTINGS = Path(".claude") / "settings.json"

DSH_BUNDLE_DIR = "push-guard"
DSH_BRIDGE = "@deepseek-ai/dsh-hooks-claude-code"
DSH_PROTOCOL = "@deepseek-ai/dsh-hook-protocol"
DSH_BRIDGE_PIN = "0.3.0-rc.1"
DSH_BUNDLE_ID = "contour-push-guard"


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


def guard_rows() -> dict[str, list[dict[str, Any]]]:
    """The three rows the guard is wired with, shaped as the harness hook configs read."""
    rows: dict[str, list[dict[str, Any]]] = {}

    for event_flag, event_name in GUARD_EVENTS.items():
        row: dict[str, Any] = {
            "hooks": [
                {
                    "type": "command",
                    "command": GUARD_COMMANDS[event_flag],
                    "timeout": GUARD_TIMEOUT_SECONDS,
                }
            ]
        }

        if event_flag != "prompt":
            row["matcher"] = GUARD_MATCHER

        rows[event_name] = [row]

    return rows


def settings_path(root: Path) -> Path:
    """The settings file Claude Code reads for this checkout."""
    return root / CLAUDE_SETTINGS


def _stat(path: Path, *, follow: bool = True) -> os.stat_result | None:
    """The path's stat, or None when it does not exist; any other OSError is a HookError."""
    try:
        return os.stat(path) if follow else os.lstat(path)

    except FileNotFoundError:
        return None

    except OSError as error:
        raise HookError(f"{path} cannot be checked: {error}") from error


def _writable(path: Path) -> bool:
    """Whether the current user may write *path*; an OSError is a HookError."""
    try:
        return os.access(path, os.W_OK)

    except OSError as error:
        raise HookError(f"{path} cannot be checked: {error}") from error


def _refuse_symlink(path: Path) -> None:
    """Refuse *path* when it is a symlink, a broken link included, before it is read or written."""
    status = _stat(path, follow=False)

    if status is not None and stat.S_ISLNK(status.st_mode):
        raise HookError(f"{path} is a symlink; the guard refuses to write through it")


def _refuse_bundle_file(target: Path) -> None:
    """Refuse a bundle file that is a symlink, not a regular file, or not writable."""
    status = _stat(target, follow=False)

    if status is None:
        return

    if stat.S_ISLNK(status.st_mode):
        raise HookError(f"{target} is a symlink; the guard refuses to write through it")

    if not stat.S_ISREG(status.st_mode):
        raise HookError(f"{target} is not a regular file; nothing was written")

    if not _writable(target):
        raise HookError(f"{target} is not writable; nothing was written")


def install_push_guard_claude(root: Path) -> tuple[Path, bool]:
    """Merge the guard into ``.claude/settings.json``, keeping every key and hook already there.

    A file that cannot be parsed is refused with nothing written, so one broken run never
    rewrites a whole settings file. A second run adds nothing: a row that is already present
    is left alone.
    """
    target = settings_path(root)
    settings: dict[str, Any] = {}

    _refuse_symlink(target.parent)

    parent_stat = _stat(target.parent)

    if parent_stat is not None and not stat.S_ISDIR(parent_stat.st_mode):
        raise HookError(f"{target.parent} is not a directory; nothing was written")

    _refuse_symlink(target)

    target_stat = _stat(target)

    if target_stat is not None and not _writable(target):
        raise HookError(f"{target} is not writable; nothing was written")

    try:
        if target_stat is not None:
            loaded = json.loads(target.read_text(encoding="utf-8"))

            if not isinstance(loaded, dict):
                raise ValueError("the file is not a JSON object")

            settings = loaded

    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise HookError(f"{target} cannot be parsed; nothing was written: {error}") from error

    hooks_section = settings.get("hooks")
    if hooks_section is None:
        hooks_section = {}
        settings["hooks"] = hooks_section

    if not isinstance(hooks_section, dict):
        raise HookError(f"{target} has a `hooks` value that is not an object; nothing was written")

    rows = guard_rows()

    for event_name, entries in rows.items():
        existing = hooks_section.get(event_name)
        if existing is None:
            hooks_section[event_name] = []
            existing = hooks_section[event_name]

        if not isinstance(existing, list):
            raise HookError(
                f"{target} has a `hooks.{event_name}` value that is not a list; "
                "nothing was written"
            )

        if not any(entry == entries[0] for entry in existing):
            existing.append(entries[0])

    _atomic_write(target, json.dumps(settings, indent=2) + "\n")

    return target, True


def _atomic_write(target: Path, payload: str) -> None:
    """Write *payload* atomically, keeping *target*'s mode; any write error is a HookError."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = _file_mode(target)
        descriptor, temporary = tempfile.mkstemp(
            dir=target.parent, prefix=f".{target.name}-", suffix=".tmp",
        )

    except OSError as error:
        raise HookError(f"{target} cannot be written: {error}") from error

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)

        os.chmod(temporary, mode)
        os.replace(temporary, target)

    except OSError as error:
        _remove(temporary)
        raise HookError(f"{target} cannot be written: {error}") from error

    except BaseException:
        _remove(temporary)
        raise


def _remove(path: Path) -> None:
    """Remove a temporary file; a missing file is fine."""
    try:
        os.unlink(path)

    except OSError:
        pass


def _file_mode(target: Path) -> int:
    """The mode a rewrite of *target* keeps, or the one a plain write would create it with."""
    if target.exists():
        return stat.S_IMODE(target.stat().st_mode)

    mask = os.umask(0)
    os.umask(mask)

    return 0o666 & ~mask


def dsh_bundle_path() -> Path:
    """The hook bundle's directory, under the user's config area and outside any checkout.

    A bundle inside a working tree can be overwritten by a branch that force-adds the
    ignored path; ``~/.config/contour/push-guard/`` keeps the wiring out of reach.
    """
    return Path.home() / ".config" / "contour" / DSH_BUNDLE_DIR


def write_dsh_bundle() -> Path:
    """Write the DSH hook bundle and return its directory.

    The portable half is ``hooks.json`` — it names no path and the bridge resolves
    ``CLAUDE_PROJECT_DIR`` from the session. The machine-specific half is ``cordis.patch.yml``,
    generated every run, whose one absolute path is the ``configPath`` the bridge
    reads. The bundle is deliberately apart from ``plugin/``: the bridge pins one DSH version
    and a mismatch must not take the skill down.
    """
    bundle = dsh_bundle_path()
    hooks_file = bundle / "hooks.json"
    manifest_file = bundle / "package.json"
    patch = bundle / "cordis.patch.yml"

    for target in (hooks_file, manifest_file, patch):
        _refuse_bundle_file(target)

    try:
        bundle.mkdir(parents=True, exist_ok=True)

    except OSError as error:
        raise HookError(f"{bundle} cannot be written: {error}") from error

    hooks_document = {"hooks": guard_rows()}
    _atomic_write(hooks_file, json.dumps(hooks_document, indent=2) + "\n")

    manifest = {
        "name": "@contour/push-guard",
        "version": "0.1.0",
        "private": True,
        "type": "module",
        "description": (
            "Contour's review push guard, wired for DeepSeek Harness hook events. "
            "Install with `dsh plugin --profile <name> add ~/.config/contour/push-guard`."
        ),
        "files": ["cordis.patch.yml", "hooks.json", "package.json"],
        "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
        "dependencies": {DSH_BRIDGE: DSH_BRIDGE_PIN, DSH_PROTOCOL: DSH_BRIDGE_PIN},
    }
    _atomic_write(manifest_file, json.dumps(manifest, indent=2) + "\n")

    config_path = hooks_file.resolve()
    _atomic_write(
        patch,
        "# Generated by `contour hook install --push-guard dsh`; do not edit.\n"
        "- insert:\n"
        f"    - id: {DSH_BUNDLE_ID}\n"
        f"      name: '{DSH_BRIDGE}'\n"
        "      config:\n"
        f"        configPath: '{str(config_path).replace(chr(39), chr(39)*2)}'\n",
    )

    return bundle


def install_push_guard(root: Path, *, harness: str) -> Path:
    """Install the guard for one harness and return where its wiring landed."""
    if harness == "claude-code":
        target, _updated = install_push_guard_claude(root)
        return target

    if harness == "dsh":
        return write_dsh_bundle()

    raise HookError(f"unknown harness {harness!r}; expected dsh or claude-code")


def policy_missing_hint(root: Path) -> str | None:
    """What to say when the checkout carries no policy, since the guard stays silent there."""
    if (root / POLICY_RELATIVE).is_file():
        return None

    return (
        f"no {POLICY_RELATIVE} at {root}; the guard counts nothing and refuses nothing "
        "until one exists — `contour init` writes one"
    )
