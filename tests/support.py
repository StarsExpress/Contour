"""Shared helpers for the test scripts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contour import policy  # noqa: E402


def errors(violations: list[policy.Violation]) -> list[str]:
    return [item.message for item in violations if item.level == "error"]


def warnings(violations: list[policy.Violation]) -> list[str]:
    return [item.message for item in violations if item.level == "warning"]


def make_git_repo(directory: Path, *, mode: str = "detached") -> Path:
    """Create a repository whose policy selects the requested work mode."""
    directory.mkdir(parents=True, exist_ok=True)

    def run(*args: str) -> None:
        subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "Test")

    (directory / "src").mkdir()
    (directory / "src" / "a.txt").write_text("alpha\n", encoding="utf-8")
    (directory / "src" / "b.txt").write_text("beta\n", encoding="utf-8")
    run("add", ".")
    run("commit", "-q", "-m", "seed")

    policy_file = directory / ".contour" / "policy.toml"
    policy_file.parent.mkdir(parents=True, exist_ok=True)
    policy_file.write_text(f'[work]\nmode = "{mode}"\ndir = ".contour/work"\n', encoding="utf-8")
    return directory
