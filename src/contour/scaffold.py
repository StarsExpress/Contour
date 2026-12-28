"""Write a Contour policy and its consumer documents into a repository."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Iterable, Iterator

from .policy import DEFAULTS, deep_merge, default_subject, policy_path

SKILL_DIR = Path(".agents") / "skills" / "contour"
CLAUDE_SKILL_DIR = Path(".claude") / "skills" / "contour"
PR_TEMPLATE = Path(".github") / "pull_request_template.md"
FORMATS_FILE = Path(".contour") / "FORMATS.md"
GITIGNORE_FILE = Path(".contour") / ".gitignore"
AGENTS_FILE = Path("AGENTS.md")
AGENTS_BEGIN = "<!-- contour:begin -->"
AGENTS_END = "<!-- contour:end -->"
CLAUDE_FILE = Path("CLAUDE.md")
CLAUDE_BEGIN = "<!-- contour:begin -->"
CLAUDE_END = "<!-- contour:end -->"

PERIOD_ENDINGS = (".", "。")

SECTION_HINTS = {
    "why": "The problem this solves, in the reader's terms. Not the patch.",
    "what": "Two to four bullets of intent. Skip anything the diff already shows.",
    "verification": "Commands run and their outcome. `none` is honest; invented results are not.",
    "risk": "What could break, and how to undo this.",
    "refs": "Issues, prior art, or related changes.",
    "why_now": "Why this lands now rather than later.",
}


FORMAT_WORDING = {
    "en": {
        "summary": "added a thing",
        "why": "the problem this solves.",
        "what": "the intent, in one line.",
        "verification": "the command run and its outcome.",
        "risk": "what could break, and how to undo it.",
        "merge_body": "the change, in one line.",
        "why_now": "why this lands now.",
        "branch": "describes the change.",
    },
    "zh-Hant": {
        "summary": "新增一個功能",
        "why": "這個改動解決的問題。",
        "what": "這個改動的意圖，一句話。",
        "verification": "跑過的指令與結果。",
        "risk": "可能壞掉的地方，以及如何回復。",
        "merge_body": "這個改動，一句話。",
        "why_now": "為什麼現在合併。",
        "branch": "描述這個改動。",
    },
    "mixed": {
        "summary": "added a thing",
        "why": "這個改動解決的問題。",
        "what": "the intent, in one line.",
        "verification": "跑過的指令與結果。",
        "risk": "可能壞掉的地方，以及如何回復。",
        "merge_body": "the change, in one line.",
        "why_now": "why this lands now.",
        "branch": "describes the change.",
    },
}


@dataclass(frozen=True)
class Report:
    action: str  # one of "created", "updated" or "skipped".
    path: Path
    detail: str = ""

    def render(self) -> str:
        suffix = f" ({self.detail})" if self.detail else ""
        return f"{self.action}: {self.path}{suffix}"


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, int):
        return str(value)

    if isinstance(value, str):
        return json.dumps(value)

    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"

    raise TypeError(f"cannot render {value!r} as TOML")


def render_policy(policy: dict[str, Any]) -> str:
    """Render the effective policy as a commented TOML document."""
    sections = [
        ("branch", "The trunk is named by the repository, never assumed."),
        ("commits", "Subject and body rules. Merge commits use the merge rules below."),
        ("prs", "What a pull request states, and where it targets."),
        ("add_period", "Whether a text ends with a period: allow, forbid or require."),
        ("merges", "How a change lands, and whether an agent may land it."),
        ("sync", "How the trunk re-enters a long-lived side branch."),
        ("work", "Where an agent writes files before a human reviews them."),
        ("archive", "A plain copy of the default branch, refreshed at the moments you choose."),
    ]

    if not policy["commits"].get("allow_pr_to_default", True):
        omitted = ("prs", "merges", "sync")
        sections = [item for item in sections if item[0] not in omitted]

    lines = [
        "# Contour policy - how this repository wants version control done.",
        "#",
        "# Every key is optional: delete a line and the built-in default applies.",
        "# `contour check` validates this file; the `contour` skill explains how to apply it.",
        "",
        f"contour = {policy['contour']}",
        "",
    ]
    for name, blurb in sections:
        lines.append(f"# {blurb}")
        lines.append(f"[{name}]")
        for key, value in policy[name].items():
            if key == "agent_coauthor" and value == "allow":
                continue

            if key == "draft" and value == "allow":
                continue

            if name == "commits" and key == "agents":
                if not value:
                    continue

                lines.append("# Agent emails only, no names.")

            if name == "merges" and key == "message_subject" and value == "":
                continue

            if (
                name == "merges"
                and key == "message_body_required"
                and policy["merges"]["method"] == "squash"
            ):
                continue

            lines.append(f"{key} = {_toml_value(value)}")

        lines.append("")

    return "\n".join(lines)


def _display_label(label: str) -> str:
    """A label as a heading reads, and as the checker normalizes it back."""
    return label.replace("_", " ").replace("-", " ").title()


def _with_period(text: str, rule: str) -> str:
    """Return the text with the period the policy asks for."""
    text = text.rstrip()

    if rule == "forbid":
        return text[:-1] if text.endswith(PERIOD_ENDINGS) else text

    return text if text.endswith(PERIOD_ENDINGS) else text + "."


def _format_text(label: str, language: str) -> str:
    wording = FORMAT_WORDING.get(language, FORMAT_WORDING["en"])

    return wording.get(label, "...")


def _subject(
    policy: dict[str, Any],
    *,
    scope_rule: str,
    period_key: str,
    language: str,
) -> str:
    types = policy["branch"]["types"][0]
    scopes = policy["commits"]["scopes"]
    scope = ""

    if scope_rule == "require":
        scope = "(" + (scopes[0] if scopes else "scope") + ")"

    text = _format_text("summary", language)

    return _with_period(f"{types}{scope}: {text}", policy["add_period"][period_key])


def _merge_subject(policy: dict[str, Any], language: str) -> str:
    branch = policy["branch"]
    naming = branch["naming"]
    sample = naming.replace("{type}", branch["types"][0]).replace("{slug}", "thing")
    title = _subject(
        policy,
        scope_rule=policy["prs"]["scope"],
        period_key="title",
        language=language,
    )
    values = {
        "source": sample,
        "target": branch["default"],
        "pr_number": "42",
        "title": title,
    }
    subject = policy["merges"]["message_subject"]

    for token, value in values.items():
        subject = subject.replace("{" + token + "}", value)

    if policy["merges"]["method"] == "squash":
        return subject

    rule = policy["add_period"]["merge_subject"]

    if rule == "require" and not subject.endswith(PERIOD_ENDINGS):
        return subject + "."

    if rule == "forbid" and subject.endswith(PERIOD_ENDINGS):
        return subject[:-1]

    return subject


def render_formats(policy: dict[str, Any]) -> str:
    """A starting .contour/FORMATS.md that mirrors the policy's own labels."""
    branch = policy["branch"]
    commits = policy["commits"]
    prs = policy["prs"]

    language = commits.get("language", "en")
    allow_pr = commits.get("allow_pr_to_default", True)
    commit_labels = [_display_label(label) for label in commits["body_required"]]
    commit_body = [
        f"{label}: {_format_text(label.replace('-', '_').lower(), language)}"
        for label in commit_labels
    ]
    lines = [
        "<!-- Contour: this file is yours. It overrides the shipped examples in the",
        "skill's references/FORMATS.md; replace these examples with the repository's own. -->",
        "",
        "## Commit",
        "",
        "```",
        _subject(
            policy,
            scope_rule=commits.get("scope", "allow"),
            period_key="commit_subject",
            language=language,
        ),
        "",
        *commit_body,
        "```",
        "",
    ]

    if allow_pr and policy["merges"]["method"] != "rebase":
        merge_body = policy["merges"]["message_body_required"]
        method = policy["merges"]["method"]
        heading = "## Squash landing" if method == "squash" else "## Merge commit"
        lines.extend([heading, "", "```", _merge_subject(policy, language), ""])

        if method == "squash":
            for label in prs["body_sections"]:
                text = _with_period(
                    _format_text(label.replace("-", "_"), language),
                    policy["add_period"]["pr_paragraph"],
                )
                lines.extend([f"### {_display_label(label)}", text, ""])

        else:
            for label in merge_body:
                lines.append(f"{_display_label(label)}: {_format_text(label, language)}")

        lines.extend(["```", ""])

    if allow_pr:
        title = _subject(
            policy,
            scope_rule=prs.get("scope", "allow"),
            period_key="pr_title",
            language=language,
        )
        # Two blocks, so a whole example is never pasted into the body: a squash landing would
        # then carry the title twice, once as the subject and once as the body's first line.
        lines.extend(
            ["## Pull request", "", "Title:", "", "```", title, "```", "", "Body:", "", "```"]
        )

        for label in prs["body_sections"]:
            text = _with_period(
                _format_text(label.replace("-", "_"), language),
                policy["add_period"]["pr_paragraph"],
            )
            lines.extend([f"### {_display_label(label)}", text, ""])

        lines.extend(["```", ""])

    if branch.get("side") != "none":
        naming = branch["naming"]
        sample = naming.replace("{type}", branch["types"][0]).replace("{slug}", "thing")
        names = [branch["default"]]

        for name in [sample, *branch.get("long_lived", [])]:
            if name not in names:
                names.append(name)

        lines.extend(["## Branch names", "", "```", *names, "```", ""])

    return "\n".join(lines)


def render_pr_template(policy: dict[str, Any]) -> str:
    sections: Iterable[str] = policy["prs"]["body_sections"]
    base = (
        policy["branch"]["default"]
        if policy["prs"]["base"] == "default"
        else policy["prs"]["base"]
    )
    blocks = []
    for section in sections:
        title = _display_label(section)
        hint = SECTION_HINTS.get(section, "")
        if hint:
            blocks.append(f"## {title}\n\n<!-- {hint} -->\n")

        else:
            blocks.append(f"## {title}\n")

    note = (
        f"<!-- Contour: this template follows .contour/policy.toml. "
        f"Title = the commit subject. Base = {base}. -->"
    )
    return note + "\n\n" + "\n".join(blocks)


def claude_block() -> str:
    return (
        f"{CLAUDE_BEGIN}\n"
        "## Version control\n\n"
        "This repository declares how commits, branches, pull requests and merges are done in\n"
        "`.contour/policy.toml`, and `.claude/skills/contour/SKILL.md` explains how to\n"
        "apply it.\n"
        "Read the policy before the first commit, before opening a pull request, and\n"
        "before merging.\n"
        "Do not substitute general defaults for the values it declares.\n"
        f"{CLAUDE_END}\n"
    )


def agents_block() -> str:
    return (
        f"{AGENTS_BEGIN}\n"
        "## Version control\n\n"
        "This repository declares how commits, branches, pull requests and merges are done in\n"
        "`.contour/policy.toml`, and `.agents/skills/contour/SKILL.md` explains how to apply it.\n"
        "Read the policy before the first commit, before opening a pull request, "
        "and before merging.\n"
        "Do not substitute general defaults for the values it declares.\n"
        f"{AGENTS_END}\n"
    )


def _skill_documents() -> Iterator[tuple[str, str]]:
    """Yield (relative path, text) for every file of the shipped skill."""
    root = files("contour") / "data" / "skill" / "contour"
    yield from _walk(root, "")


def _api(command: list[str], cwd: Path) -> Any | None:
    """Run a gh api command and parse JSON, or None when it does not answer."""
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)

    if result.returncode != 0:
        return None

    try:
        return json.loads(result.stdout)

    except json.JSONDecodeError:
        return None


def requires_up_to_date(root: Path, default: str) -> bool | None:
    """Whether GitHub requires a branch to be up to date, or None when it cannot be read."""
    remote = subprocess.run(
        ["git", "-C", str(root), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
    )

    if remote.returncode != 0 or "github.com" not in remote.stdout:
        return None

    if shutil.which("gh") is None:
        return None

    name = subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        cwd=root,
        capture_output=True,
        text=True,
    )

    if name.returncode != 0:
        return None

    nwo = name.stdout.strip()
    answers: list[bool] = []
    rulesets = _api(["gh", "api", f"repos/{nwo}/rulesets"], root)

    if rulesets is None:
        return None

    for entry in rulesets:
        if entry.get("target") != "branch":
            continue

        detail = _api(["gh", "api", f"repos/{nwo}/rulesets/{entry.get('id')}"], root)

        if detail is None:
            continue

        for rule in detail.get("rules", []):
            if rule.get("type") == "required_status_checks":
                parameters = rule.get("parameters") or {}
                answers.append(parameters.get("strict_required_status_checks_policy") is True)

    protection = _api(["gh", "api", f"repos/{nwo}/branches/{default}/protection"], root)

    if protection is not None:
        checks = protection.get("required_status_checks") or {}
        answers.append(checks.get("strict") is True)

    return any(answers)


def _walk(node: Any, prefix: str) -> Iterator[tuple[str, str]]:
    for child in sorted(node.iterdir(), key=lambda item: item.name):
        relative = f"{prefix}{child.name}"
        if child.is_dir():
            yield from _walk(child, relative + "/")

        elif child.name.endswith((".md", ".toml")):
            yield relative, child.read_text(encoding="utf-8")


def init(
    root: Path,
    *,
    default_branch: str | None = None,
    side: str | None = None,
    long_lived: list[str] | None = None,
    method: str | None = None,
    direct: bool = False,
    force: bool = False,
    no_pr: bool = False,
    stealth: bool = False,
    with_policy: bool = True,
    only_existing_skills: bool = False,
    with_skill: bool = True,
    with_template: bool = True,
    with_formats: bool = True,
    with_agents: bool = True,
    dry_run: bool = False,
) -> list[Report]:
    """Create the policy, the formats stub, the skill copies, the template and the pointers."""
    if side == "long-lived" and not long_lived:
        raise ValueError("a long-lived side needs at least one long-lived branch name")

    policy = deep_merge(DEFAULTS, {})
    if default_branch:
        policy["branch"]["default"] = default_branch

    if side:
        policy["branch"]["side"] = side

    if long_lived:
        policy["branch"]["long_lived"] = list(long_lived)

    if method:
        policy["merges"]["method"] = method
        policy["merges"]["message_subject"] = default_subject(method)

    if no_pr:
        policy["branch"]["side"] = "none"
        policy["commits"]["allow_direct_to_default"] = True
        policy["commits"]["allow_pr_to_default"] = False

    if policy["branch"]["side"] == "none":
        policy["commits"]["allow_direct_to_default"] = True
        policy["commits"]["allow_pr_to_default"] = False

    if not policy["commits"]["allow_pr_to_default"]:
        with_template = False

    if policy["merges"]["method"] == "squash" and policy["branch"]["side"] == "long-lived":
        policy["sync"]["after_merge"] = "reset"

    if direct:
        policy["commits"]["allow_direct_to_default"] = True

    if stealth:
        with_skill = False
        with_template = False
        with_agents = False

    up_to_date = requires_up_to_date(root, policy["branch"]["default"]) if with_policy else None

    if up_to_date is not None:
        policy["prs"]["align"] = "require" if up_to_date else "off"

    reports: list[Report] = []
    if with_policy:
        reports.append(
            _write(
                policy_path(root),
                render_policy(policy),
                force=force,
                dry_run=dry_run,
                detail="edit this file; it is the authority",
            )
        )

    if with_skill:
        skill_dirs = [
            path
            for path in (SKILL_DIR, CLAUDE_SKILL_DIR)
            if not only_existing_skills or (root / path).is_dir()
        ]

        for relative, text in _skill_documents():
            for path in skill_dirs:
                reports.append(_write(root / path / relative, text, force=force, dry_run=dry_run))

    if with_template:
        reports.append(
            _write(
                root / PR_TEMPLATE,
                render_pr_template(policy),
                force=False,
                dry_run=dry_run,
                detail="existing template kept" if (root / PR_TEMPLATE).exists() else "",
            )
        )

    if with_formats:
        reports.append(
            _write(
                root / FORMATS_FILE,
                render_formats(policy),
                force=False,
                dry_run=dry_run,
                detail="existing formats kept" if (root / FORMATS_FILE).exists() else "",
            )
        )

    if with_agents:
        reports.append(
            _block_report(
                root / AGENTS_FILE, agents_block(), AGENTS_BEGIN, dry_run=dry_run
            )
        )
        reports.append(
            _block_report(
                root / CLAUDE_FILE, claude_block(), CLAUDE_BEGIN, dry_run=dry_run
            )
        )

    if stealth:
        reports.append(_hide_contour(root, dry_run=dry_run))

    return reports


def _hide_contour(root: Path, *, dry_run: bool) -> Report:
    """Ignore .contour/ with its own .gitignore, leaving the clone's .git alone."""
    gitignore = root / GITIGNORE_FILE

    tracked = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", ".contour/"],
        capture_output=True,
        text=True,
    )

    if tracked.returncode == 0 and tracked.stdout.strip():
        return Report(
            "skipped", gitignore, ".contour/ is already tracked; the ignore rule has no effect"
        )

    if gitignore.is_file():
        existing = gitignore.read_text(encoding="utf-8")

        if any(line.strip() == "*" for line in existing.splitlines()):
            return Report("skipped", gitignore, "already ignores everything")

        return Report(
            "skipped",
            gitignore,
            "existing .gitignore kept; it does not ignore everything",
        )

    if dry_run:
        return Report("would create", gitignore, "ignores .contour/ in this clone")

    gitignore.parent.mkdir(parents=True, exist_ok=True)
    gitignore.write_text("*\n", encoding="utf-8")
    return Report("created", gitignore, "ignores .contour/ in this clone")


def _block_report(path: Path, block: str, begin: str, *, dry_run: bool) -> Report:
    """Append a generated block once, keeping whatever the file already holds."""
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""

    if begin in existing:
        return Report("skipped", path, "Contour block already present")

    separator = "" if not existing or existing.endswith("\n\n") else "\n\n"
    detail = "existing file, Contour block appended" if existing else ""
    return _write(
        path, existing + separator + block, force=True, dry_run=dry_run, detail=detail
    )


def _write(path: Path, text: str, *, force: bool, dry_run: bool, detail: str = "") -> Report:
    existed = path.exists()
    if existed and not force:
        return Report("skipped", path, detail or "already exists; use --force to overwrite")

    if dry_run:
        return Report("would update" if existed else "would create", path, detail)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return Report("updated" if existed else "created", path, detail)
