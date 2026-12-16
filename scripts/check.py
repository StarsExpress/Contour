"""Run every check this repository asks for, in the order CI runs them.

``--fast`` runs the subset that is cheap enough to report while an agent is still writing: the skill
copies, the unit tests and the style check. The gate hook uses it; the Stop hook and CI run the
whole list.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SKILL_IN_WHEEL = (
    "contour/data/skill/contour/SKILL.md",
    "contour/data/skill/contour/references/POLICY.md",
    "contour/data/skill/contour/references/FORMATS.md",
    "contour/data/skill/contour/references/policy.toml",
)
DEV_ONLY_IN_WHEEL = ("tools/", "runbook/")


def _python() -> str:
    """The interpreter running this script."""
    return sys.executable


def _env() -> dict[str, str]:
    """Environment with the package importable from ``src/``."""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(ROOT / "src")
    return environment


def _run(
    label: str,
    command: list[str],
    *,
    env: dict[str, str] | None = None,
    cwd: Path = ROOT,
) -> bool:
    print(f"\n== {label}\n$ {' '.join(command)}")
    result = subprocess.run(command, cwd=cwd, env=env, check=False)

    if result.returncode != 0:
        print(f"-- {label} failed (exit {result.returncode})")
        return False

    return True


def check_skill_sync() -> bool:
    return _run("skill copies", [_python(), "scripts/sync_skill.py", "--check"])


def check_unit_tests() -> bool:
    return _run("unit tests", [_python(), "-m", "unittest", "discover", "-s", "tests"], env=_env())


def blusher_importable() -> bool:
    """Whether the interpreter running this script can import Blusher."""
    probe = subprocess.run(
        [_python(), "-c", "import blusher"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )

    return probe.returncode == 0


def check_style() -> bool:
    if not blusher_importable():
        print("\n== style\nmissing: blusher (python3 -m pip install -r requirements-dev.txt)")
        return False

    return _run("style", [_python(), "-m", "blusher", "check", "."])


def check_bundle() -> bool:
    node = shutil.which("node")

    if node is None:
        print("\n== bundle\nskipped: node is not installed")
        return True

    return _run("bundle", [node, "scripts/check_plugin.mjs"])


def wheel_carries_skill(wheel: Path) -> bool:
    """Fail when package data is absent, or when a dev-only folder travelled with it."""
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())

    missing = sorted(name for name in SKILL_IN_WHEEL if name not in names)

    if missing:
        print(f"\n== wheel\n{wheel.name} is missing: {', '.join(missing)}")
        return False

    dev_only = sorted(name for name in names if name.startswith(DEV_ONLY_IN_WHEEL))

    if dev_only:
        print(f"\n== wheel\n{wheel.name} carries dev-only paths: {', '.join(dev_only[:5])}")
        return False

    print(f"wheel: {wheel.name} carries the skill and no dev-only folder")
    return True


def copy_build_source(destination: Path) -> Path:
    """Copy what the wheel reads, so the build never writes into the checkout."""
    destination.mkdir(parents=True)

    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(ROOT / name, destination / name)

    shutil.copytree(
        ROOT / "src",
        destination / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )

    return destination


def build_wheel() -> bool:
    """Build the wheel from a copy, so the gate also runs in a read-only checkout."""
    with tempfile.TemporaryDirectory(prefix="contour-wheel-") as directory:
        workspace = Path(directory)
        source = copy_build_source(workspace / "source")
        destination = workspace / "dist"
        command = [
            _python(),
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--no-cache-dir",
            "--wheel-dir",
            str(destination),
            ".",
        ]
        built = _run("wheel", command, cwd=source)

        if not built:
            return False

        wheels = sorted(destination.glob("*.whl"))

        if not wheels:
            print("\n== wheel\nno wheel was built")

            return False

        return wheel_carries_skill(wheels[-1])


FAST_STEPS: tuple[Callable[[], bool], ...] = (
    check_skill_sync,
    check_unit_tests,
    check_style,
)
FULL_STEPS: tuple[Callable[[], bool], ...] = (*FAST_STEPS, check_bundle, build_wheel)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run every check this repository asks for.")
    parser.add_argument(
        "--fast",
        action="store_true",
        help=(
            "run skill copies, unit tests and style only, which is what a mid-turn hook can afford"
        ),
    )
    options = parser.parse_args(arguments)
    steps = FAST_STEPS if options.fast else FULL_STEPS
    failed = [step.__name__ for step in steps if not step()]

    print()

    if failed:
        print(f"failed: {', '.join(failed)}")
        return 1

    print("fast checks passed" if options.fast else "all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
