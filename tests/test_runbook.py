"""Every test script has a page in runbook/tests/, and every page has a script.

The routing table, the plan folders and the architecture diagrams are checked too, so a page
nobody links and a plan file that cannot be skimmed fail in the gate instead of in review.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
RUNBOOK = ROOT / "runbook"
PAGES = RUNBOOK / "tests"
TRIGGER = "Add tests here when:"
LOAD_WHEN = "> **Load when:**"
LINK = re.compile(r"\]\(([^)\s]+)\)")
SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:", re.IGNORECASE)
PLAN_DIRECTORIES = ("discussions", "next_steps")
MINIMUM_DIAGRAMS = 3


def scripts() -> list[Path]:
    """Every test script, each of which needs a page."""
    return sorted(TESTS_DIR.glob("*.py"))


def page_name(script: Path) -> str:
    """tests/test_gate.py -> TEST_GATE.md."""
    return f"{script.stem.upper()}.md"


def pages() -> list[Path]:
    """Every page in runbook/tests/, except the table that is not about one script."""
    return sorted(path for path in PAGES.glob("*.md") if path.name != "INDEX.md")


def index_text() -> str:
    """The test routing table."""
    return (PAGES / "INDEX.md").read_text(encoding="utf-8")


class RunbookDocumentTest(unittest.TestCase):
    """The runbook's shape, which is what keeps it readable on demand."""

    def test_every_test_script_has_a_page(self) -> None:
        present = {page.name for page in pages()}
        missing = [
            f"{script.name} -> runbook/tests/{page_name(script)}"
            for script in scripts()
            if page_name(script) not in present
        ]

        self.assertFalse(
            missing,
            "These test scripts have no page in runbook/tests/ (copy an existing page, "
            "then add its row to INDEX.md):\n  " + "\n  ".join(missing),
        )

    def test_every_page_has_a_test_script(self) -> None:
        expected = {page_name(script) for script in scripts()}
        orphans = [page.name for page in pages() if page.name not in expected]

        self.assertFalse(
            orphans,
            "These pages match no test script (delete them, or name the page the upper-case stem "
            "of the script plus .md):\n  " + "\n  ".join(orphans),
        )

    def test_every_page_is_listed_in_the_index(self) -> None:
        text = index_text()
        unlisted = [page.name for page in pages() if f"({page.name})" not in text]

        self.assertFalse(
            unlisted,
            "INDEX.md has no row linking these pages:\n  " + "\n  ".join(unlisted),
        )

    def test_every_index_link_points_at_a_real_page(self) -> None:
        dead = []

        for target in LINK.findall(index_text()):
            if SCHEME.match(target) or target.startswith("#"):
                continue

            path = target.split("#", 1)[0]

            if not (PAGES / path).exists():
                dead.append(target)

        self.assertFalse(
            dead,
            "INDEX.md links to files that do not exist:\n  " + "\n  ".join(dead),
        )

    def test_every_page_opens_with_its_trigger_line(self) -> None:
        wrong = []

        for page in pages():
            lines = page.read_text(encoding="utf-8").splitlines()

            if len(lines) < 3 or TRIGGER not in lines[2]:
                wrong.append(page.name)

        self.assertFalse(
            wrong,
            f'The third line of these pages must hold "{TRIGGER}":\n  ' + "\n  ".join(wrong),
        )

    def test_every_top_level_page_says_when_to_load_it(self) -> None:
        wrong = []

        for page in sorted(RUNBOOK.glob("*.md")):
            opening = "\n".join(page.read_text(encoding="utf-8").splitlines()[:10])

            if LOAD_WHEN not in opening:
                wrong.append(page.name)

        self.assertFalse(
            wrong,
            'These pages must open with a "> **Load when:**" line:\n  ' + "\n  ".join(wrong),
        )

    def test_the_architecture_page_keeps_its_diagrams(self) -> None:
        text = (RUNBOOK / "ARCHITECTURE.md").read_text(encoding="utf-8")
        diagrams = text.count("```mermaid")

        self.assertGreaterEqual(
            diagrams,
            MINIMUM_DIAGRAMS,
            f"ARCHITECTURE.md holds {diagrams} diagrams; the runbook expects the boundaries, "
            "the check pipeline and the gate",
        )

    def test_every_plan_file_opens_with_a_title_and_a_summary(self) -> None:
        wrong = []

        for directory_name in PLAN_DIRECTORIES:
            directory = RUNBOOK / directory_name
            self.assertTrue(directory.is_dir(), f"runbook/{directory_name}/ is missing")

            for path in sorted(directory.glob("*.md")):
                lines = path.read_text(encoding="utf-8").splitlines()
                has_title = bool(lines) and lines[0].startswith("# ")
                has_summary = len(lines) >= 3 and not lines[1].strip() and bool(lines[2].strip())

                if not (has_title and has_summary):
                    wrong.append(f"{directory_name}/{path.name}")

        self.assertFalse(
            wrong,
            "These plan files must open with a title, a blank line and a one-line summary, so that "
            "`head -n 3` says what they are:\n  " + "\n  ".join(wrong),
        )

    def test_the_agents_file_points_at_the_runbook(self) -> None:
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")

        self.assertIn("runbook/INVARIANTS.md", text)
        self.assertIn("runbook/README.md", text)


if __name__ == "__main__":
    unittest.main()
