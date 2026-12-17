#!/usr/bin/env python3
"""Copy the canonical skill into the Python package and the DSH bundle.

`skills/contour/` is the single source of truth. Both consumers need real files
inside their own package, so this script mirrors the tree and fails loudly when
a copy has drifted. Run with ``--check`` in CI.
"""

from __future__ import annotations

import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "contour"
TARGETS = (
    ROOT / "src" / "contour" / "data" / "skill" / "contour",
    ROOT / "plugin" / "assets" / "skill" / "contour",
    ROOT / ".agents" / "skills" / "contour",
)


def files_under(root: Path) -> list[Path]:
    return sorted(path.relative_to(root) for path in root.rglob("*") if path.is_file())


def stale(target: Path) -> list[str]:
    """Return a description of each difference between SOURCE and *target*."""
    problems: list[str] = []
    if not target.is_dir():
        return [f"{target.relative_to(ROOT)} is missing"]

    source_files = files_under(SOURCE)
    target_files = files_under(target)
    for relative in source_files:
        if relative not in target_files:
            problems.append(f"{relative}: missing in {target.relative_to(ROOT)}")

        elif not filecmp.cmp(SOURCE / relative, target / relative, shallow=False):
            problems.append(f"{relative}: differs in {target.relative_to(ROOT)}")

    for relative in target_files:
        if relative not in source_files:
            problems.append(f"{relative}: extra file in {target.relative_to(ROOT)}")

    return problems


def sync(target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)

    shutil.copytree(SOURCE, target)


def main(argv: list[str]) -> int:
    check = "--check" in argv
    failed = False
    for target in TARGETS:
        problems = stale(target)
        if check:
            for problem in problems:
                print(f"drift: {problem}")

            failed = failed or bool(problems)
            continue

        sync(target)
        print(f"synced: {target.relative_to(ROOT)}")

    if check:
        print(
            "skill copies are in sync"
            if not failed
            else "skill copies are stale; run scripts/sync_skill.py"
        )
        return 1 if failed else 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
