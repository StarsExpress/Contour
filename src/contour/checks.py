"""Apply the policy to real branches and commit messages."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from .policy import (
    COMMIT_SECTIONS,
    MERGE_SECTIONS,
    Violation,
    branch_pattern,
    parse_template,
)

CONVENTIONAL = re.compile(
    r"^(?P<type>[a-z][a-z0-9]*)(?:\((?P<scope>[^()\s]+)\))?!?: "
    r"(?P<summary>.+)$"
)
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLACEHOLDER_PATTERNS = {
    "source": ".+",
    "target": ".+",
    "pr_number": r"\d+",
    "title": ".+",
}
HEADING_LABEL = re.compile(r"(?im)^#{1,6}[ \t]*([A-Za-z][A-Za-z0-9 _-]*?)[ \t]*$")
HEADING_LINE = re.compile(r"^\s*#{1,6}\s")
FENCE_LINE = re.compile(r"^\s*(?:```|~~~)")
BULLET_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
QUOTE_LINE = re.compile(r"^\s*>\s?(.*)$")
LABEL_SEPARATOR = re.compile(r"[ _-]+")
COAUTHOR_LINE = re.compile(r"^Co-authored-by:\s*(.+?)\s*$", re.IGNORECASE)
PERIOD_ENDINGS = (".", "。")
TITLE_SUFFIX = re.compile(r" \(#\d{1,6}\)$")
HEADING_HEAD = re.compile(r"^\s{0,3}#{1,6}\s+(?P<name>[A-Za-z][A-Za-z0-9 _-]*?)\s*$")
LABEL_HEAD = re.compile(r"^\s*(?P<name>[A-Za-z][A-Za-z0-9 _-]*?)\s*[:：]\s*(?P<rest>.*)$")
SECTION_LABEL = re.compile(
    r"(?im)^[ \t]*(why now|why_now|why|what|verification|risk|refs)[ \t]*[:：]"
)
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
MAX_SLUG_WORDS = 5


def git(root: Path, *args: str) -> str:
    """Run git in *root* and return stdout, raising a readable error otherwise."""
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(detail[0] if detail else f"git {' '.join(args)} failed")

    return result.stdout


def has_head(root: Path) -> bool:
    """Whether the repository has a commit to judge yet."""
    try:
        git(root, "rev-parse", "--verify", "--quiet", "HEAD")

    except RuntimeError:
        return False

    return True


def current_branch(root: Path) -> str:
    return git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()


def commit_message(root: Path, rev: str = "HEAD") -> str:
    return git(root, "log", "-1", "--format=%B", rev).rstrip("\n")


def is_shallow(root: Path) -> bool:
    """Whether the repository is shallow, so an older base commit may be missing."""
    try:
        output = git(root, "rev-parse", "--is-shallow-repository")

    except RuntimeError:
        return False

    return output.strip() == "true"


def range_commits(root: Path, revision: str) -> list[tuple[str, str, bool]]:
    """Every commit *revision* names, oldest first, as (short hash, message, is a merge)."""
    output = git(root, "log", "--reverse", "--format=%h%x00%P%x00%B%x1e", revision)
    entries: list[tuple[str, str, bool]] = []

    for record in output.split("\x1e"):
        record = record.strip("\n")

        if not record:
            continue

        short, parents, message = record.split("\x00", 2)
        entries.append((short, message.rstrip("\n"), len(parents.split()) > 1))

    return entries


def merge_commit(root: Path, rev: str = "HEAD") -> bool:
    """Whether git reports more than one parent for the commit *rev* names."""
    parts = git(root, "rev-list", "--parents", "-n", "1", rev).split()

    return len(parts) > 2


def merge_pattern(policy: dict[str, Any]) -> re.Pattern[str]:
    """Compile the merge subject; the first ``{title}`` is a capture group."""
    template: str = policy["merges"]["message_subject"]
    tokens, _ = parse_template(template)
    parts: list[str] = []
    captured = False

    for kind, value in tokens:
        if kind == "text":
            parts.append(re.escape(value))

        elif value == "title" and not captured:
            parts.append("(?P<title>.+)")
            captured = True

        else:
            parts.append(PLACEHOLDER_PATTERNS[value])

    return re.compile("^" + "".join(parts) + "$")


def check_branch(name: str, policy: dict[str, Any], *, as_current: bool = True) -> list[Violation]:
    """Validate a side-branch name, or reject standing on the trunk."""
    branch = policy["branch"]
    default = branch["default"]

    if name in branch.get("snapshots", []):
        return [
            Violation(
                "error",
                "branch",
                f"{name!r} is a snapshot branch; it accepts no commits or pull requests",
            )
        ]

    if name == default:
        if as_current and not policy["commits"]["allow_direct_to_default"]:
            return [
                Violation(
                    "error",
                    "branch",
                    f"on the trunk branch {default!r}; the policy requires a side branch "
                    "(commits.allow_direct_to_default = false)",
                )
            ]

        return []

    if name in branch.get("long_lived", []):
        return []

    if branch.get("temporary") == "forbid" and branch.get("side") == "long-lived":
        return [
            Violation(
                "error",
                "branch",
                f"{name!r} is a temporary branch and branch.temporary = \"forbid\"",
            )
        ]

    found: list[Violation] = []
    pattern = branch_pattern(policy)
    match = pattern.match(name)
    if not match:
        example = (
            branch["naming"].replace("{type}", branch["types"][0])
            .replace("{slug}", "contour-check")
        )
        found.append(
            Violation(
                "error",
                "branch",
                f"{name!r} does not follow branch.naming {branch['naming']!r} "
                f"(type one of {', '.join(branch['types'])}; e.g. {example!r})",
            )
        )
        return found

    slug = match.groupdict().get("slug")
    if slug and len(slug.split("-")) > MAX_SLUG_WORDS:
        found.append(
            Violation(
                "warning",
                "branch",
                f"slug {slug!r} has more than {MAX_SLUG_WORDS} words; keep it short",
            )
        )

    if slug and any(part.isdigit() for part in slug.split("-")) and len(slug.split("-")) == 1:
        found.append(
            Violation(
                "warning",
                "branch",
                f"slug {slug!r} is a number alone; a branch is read without the tracker",
            )
        )

    return found


def align_state(root: Path, policy: dict[str, Any], branch: str) -> list[Violation]:
    """A pull-request branch that does not contain the default branch's head."""
    prs = policy["prs"]
    branches = policy["branch"]
    default = branches["default"]

    if prs.get("align") != "require":
        return []

    if branch == default or branch in branches.get("snapshots", []):
        return []

    remote = branches.get("remote", "origin")
    reference = _reference(root, default, remote)

    if reference is None:
        return [
            Violation(
                "warning",
                "prs.align",
                f"cannot resolve {remote}/{default}; alignment not checked",
            )
        ]

    result = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", reference, "HEAD"],
        capture_output=True,
        check=False,
    )

    if result.returncode == 0:
        return []

    if result.returncode == 1:
        return [
            Violation(
                "error",
                "prs.align",
                f"{branch!r} does not contain {reference}; align it before opening a "
                "pull request",
            )
        ]

    return [
        Violation(
            "warning",
            "prs.align",
            f"cannot compare {branch!r} with {reference}; alignment not checked",
        )
    ]


def _coauthor_values(text: str) -> list[str]:
    """The values of every ``Co-authored-by:`` trailer, in order."""
    return [
        match.group(1)
        for line in text.splitlines()
        if (match := COAUTHOR_LINE.match(line))
    ]


def _coauthor_emails(text: str) -> list[str]:
    """The email of every ``Co-authored-by:`` trailer, lowercased."""
    emails: list[str] = []

    for value in _coauthor_values(text):
        email = value.rsplit("<", 1)[-1].rstrip(">") if "<" in value else value
        emails.append(email.strip().lower())

    return emails


def _squash_coauthors(
    body: str, policy: dict[str, Any], authors: list[str] | None
) -> list[Violation]:
    """The ``Co-authored-by`` lines a squash landing carries."""
    rule = policy["merges"].get("coauthors", "allow")

    if rule == "allow":
        return []

    values = _coauthor_values(body)

    if rule == "forbid":
        if values:
            return [
                Violation(
                    "error",
                    "merges.coauthors",
                    "a squash landing must not carry Co-authored-by lines",
                )
            ]

        return []

    if authors is None:
        return [
            Violation(
                "warning",
                "merges.coauthors",
                "cannot verify co-authors without --range A..B",
            )
        ]

    missing = [author for author in authors if author not in values]

    if missing:
        return [
            Violation(
                "error",
                "merges.coauthors",
                f"missing Co-authored-by for: {', '.join(missing)}",
            )
        ]

    return []


def _agent_coauthor(
    text: str, policy: dict[str, Any], *, rule: str, key: str
) -> list[Violation]:
    """The agent's own co-author trailer, by policy."""
    commits = policy["commits"]
    agents = {value.strip().lower() for value in commits.get("agents", [])}
    emails = _coauthor_emails(text)

    if rule == "allow":
        if agents and any(email not in agents for email in emails):
            return [Violation("error", key, "the co-author is not one of commits.agents")]

        return []

    if rule == "forbid":
        if emails:
            return [Violation("error", key, "a co-author line is forbidden")]

        return []

    if rule == "require" and not any(email in agents for email in emails):
        return [
            Violation(
                "error",
                key,
                'missing a "Co-authored-by:" line for one of the listed agents',
            )
        ]

    if any(email not in agents for email in emails):
        return [
            Violation("error", key, "the co-author is not one of commits.agents")
        ]

    return []


def range_authors(root: Path, rev: str) -> list[str]:
    """``Name <email>`` for each author in a range, without repeating or the committer."""
    raw = git(root, "log", "--format=%aN <%aE>", rev)
    squasher = git(root, "config", "user.email").strip().lower()
    seen: list[str] = []

    for line in raw.splitlines():
        value = line.strip()

        if not value or value in seen:
            continue

        if squasher and "<" in value and value.rsplit("<", 1)[-1].rstrip(">").lower() == squasher:
            continue

        seen.append(value)

    return seen


def new_range(root: Path, policy: dict[str, Any]) -> str | None:
    """The commits on this branch that the default branch lacks."""
    branch = policy["branch"]
    remote = branch.get("remote", "origin")

    for ref in (f"{remote}/{branch['default']}", branch["default"]):
        try:
            git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")

        except RuntimeError:
            continue

        return f"{ref}..HEAD"

    return None


def is_sync_merge(subject: str, policy: dict[str, Any]) -> bool:
    """A merge git generated to bring the default branch into another branch."""
    default = re.escape(policy["branch"]["default"])
    pattern = rf"^Merge (?:remote-tracking )?branch '(?:[^']*/)?{default}' into "

    return bool(re.match(pattern, subject))


def check_commit(
    message: str, policy: dict[str, Any], *, is_merge: bool = False, landed: bool = False
) -> list[Violation]:
    """Validate one commit message; the caller says whether it is a merge and has landed."""
    lines = message.strip("\n").splitlines()

    if not lines or not lines[0].strip():
        return [Violation("error", "commit", "empty commit message")]

    subject = lines[0].strip()
    body = "\n".join(lines[1:]).strip()
    commits = policy["commits"]
    found: list[Violation] = []
    landed_squash = landed and policy["merges"]["method"] == "squash" and not is_merge

    if landed_squash:
        # The hosting service keeps the pull-request title and adds the number, so the
        # suffix is not the author's: drop it before every subject rule. A direct commit on
        # the default branch gets the same treatment; it is not told apart from a landing.
        subject = TITLE_SUFFIX.sub("", subject)

    if not is_merge and len(subject) > commits["subject_max"]:
        found.append(
            Violation(
                "error",
                "commit.subject",
                f"{len(subject)} characters exceeds subject_max {commits['subject_max']}",
            )
        )

    if is_merge:
        found.extend(check_merge_message(message, policy, sync=is_sync_merge(subject, policy)))

    else:
        found.extend(_check_commit_subject(subject, policy))

        if landed_squash:
            # A squash body is the pull-request body, whose sections are `###` headings; the
            # commit shape is still read, and the vocabulary keeps a following label from
            # counting as the previous section's text. The headed reading is stricter than
            # 1.4.0 in one way — a `#` line ends a `Label:` section — so a body the labels
            # alone accept is kept, while one they reject still reports the headed findings.
            headed = _check_sections(
                body,
                commits["body_required"],
                "commit",
                vocabulary=COMMIT_SECTIONS,
            )

            if headed and not _check_body(body, commits["body_required"], "commit"):
                headed = []

            found.extend(headed)

        else:
            found.extend(_check_body(body, commits["body_required"], "commit"))

        found.extend(
            _agent_coauthor(
                body,
                policy,
                rule=commits.get("agent_coauthor", "allow"),
                key="commits.agent_coauthor",
            )
        )

    if not is_merge:
        found.extend(_check_language(subject, body, commits["language"]))

    return found


def _check_commit_subject(
    subject: str,
    policy: dict[str, Any],
    *,
    period_key: str = "commit_subject",
    key: str = "commit.subject",
    format_override: str | None = None,
    scope_override: str | None = None,
) -> list[Violation]:
    """The commit-subject rules, for a commit that is not a merge."""
    commits = policy["commits"]
    commit_format = format_override or commits["format"]
    found: list[Violation] = []
    period = policy["add_period"][period_key]

    if period == "forbid" and subject.endswith(PERIOD_ENDINGS):
        found.append(Violation("error", key, "must not end with a period"))

    elif period == "require" and not subject.endswith(PERIOD_ENDINGS):
        found.append(Violation("error", key, "must end with a period"))

    if commit_format != "conventional":
        return found

    match = CONVENTIONAL.match(subject)

    if not match:
        return [
            Violation(
                "error",
                key,
                'expected "<type>(<scope>): <summary>" '
                + (
                    '(commits.format = "conventional")'
                    if format_override is None
                    else '(prs.title = "conventional")'
                ),
            )
        ]

    if match.group("type") not in policy["branch"]["types"]:
        found.append(
            Violation(
                "error",
                key,
                f"type {match.group('type')!r} is not in branch.types "
                f"({', '.join(policy['branch']['types'])})",
            )
        )

    scopes = commits["scopes"]
    scope = match.group("scope")
    rule = scope_override or commits.get("scope", "allow")
    scope_key = "prs.scope" if scope_override is not None else "commits.scope"

    if rule == "require" and not scope:
        found.append(
            Violation("error", key, f'a scope is required ({scope_key} = "require")')
        )

    elif rule == "forbid" and scope:
        found.append(
            Violation("error", key, f'a scope is not allowed ({scope_key} = "forbid")')
        )

    if scopes and scope and scope not in scopes:
        found.append(Violation("error", key, f"scope {scope!r} is not in commits.scopes"))

    return found


def _period_violations(text: str, rule: str, key: str) -> list[Violation]:
    """One period rule for one piece of text; empty text never violates."""
    stripped = text.strip()

    if not stripped or rule == "allow":
        return []

    ends_with_period = stripped.endswith(PERIOD_ENDINGS)

    if rule == "forbid" and ends_with_period:
        return [Violation("error", key, "must not end with a period")]

    if rule == "require" and not ends_with_period:
        return [Violation("error", key, "must end with a period")]

    return []


def _body_period(body: str, periods: dict[str, str]) -> list[Violation]:
    """The period rules for a body's prose; headings and fenced code are skipped."""
    found: list[Violation] = []
    paragraph: list[str] = []
    quote: list[str] = []
    fenced = False
    commented = False

    def flush_paragraph() -> None:
        if paragraph:
            key = "prs.paragraph"
            found.extend(_period_violations(paragraph[-1], periods["pr_paragraph"], key))
            paragraph.clear()

    def flush_quote() -> None:
        if quote:
            found.extend(_period_violations(quote[-1], periods["pr_quote"], "prs.quote"))
            quote.clear()

    for line in body.splitlines():
        stripped = line.strip()

        if commented:
            if "-->" in stripped:
                commented = False

            continue

        if COAUTHOR_LINE.match(stripped):
            flush_paragraph()
            flush_quote()
            continue

        if stripped.startswith("<!--"):
            if "-->" not in stripped:
                commented = True

            continue

        if FENCE_LINE.match(line):
            flush_paragraph()
            flush_quote()
            fenced = not fenced
            continue

        if fenced:
            continue

        if not stripped or HEADING_LINE.match(line):
            flush_paragraph()
            flush_quote()
            continue

        bullet = BULLET_LINE.match(line)

        if bullet:
            flush_paragraph()
            flush_quote()
            found.extend(_period_violations(bullet.group(1), periods["pr_bullet"], "prs.bullet"))
            continue

        quoted = QUOTE_LINE.match(line)

        if quoted:
            flush_paragraph()
            quote.append(quoted.group(1))
            continue

        flush_quote()
        paragraph.append(stripped)

    flush_paragraph()
    flush_quote()

    return found


def _normalize_label(label: str) -> str:
    """A section name in one spelling: lowercase, spaces and underscores joined to hyphens."""
    return LABEL_SEPARATOR.sub("-", label.strip().lower())


def _section_contents(
    body: str,
    labels: list[str],
    *,
    headings: bool = True,
    vocabulary: tuple[str, ...] | None = None,
) -> dict[str, list[str]]:
    """The lines under each required section; a fenced block never opens one."""
    wanted = {_normalize_label(label) for label in labels}
    known = {_normalize_label(label) for label in (vocabulary or labels)}
    contents: dict[str, list[str]] = {}
    current: str | None = None
    fenced = False

    for line in body.splitlines():
        if FENCE_LINE.match(line):
            fenced = not fenced

            if current is not None:
                contents[current].append(line)

            continue

        if fenced:
            if current is not None:
                contents[current].append(line)

            continue

        heading = HEADING_HEAD.match(line) if headings else None

        if heading:
            key = _normalize_label(heading.group("name"))
            current = key if key in wanted else None

            if current is not None:
                contents.setdefault(current, [])

            continue

        label = LABEL_HEAD.match(line)

        if label:
            key = _normalize_label(label.group("name"))

            if key in known:
                current = key if key in wanted else None

                if current is not None:
                    contents.setdefault(current, []).append(label.group("rest"))

                continue

        if current is not None:
            contents[current].append(line)

    return contents


def _has_text(lines: list[str]) -> bool:
    """Whether a section holds something a reader can see, past blanks and HTML comments."""
    in_comment = False

    for line in lines:
        text = line.strip()

        if not text:
            continue

        if in_comment:
            if "-->" in text:
                in_comment = False

            continue

        if text.startswith("<!--"):
            if "-->" not in text:
                in_comment = True

            continue

        return True

    return False


def _check_sections(
    body: str,
    labels: list[str],
    where: str,
    *,
    headings: bool = True,
    vocabulary: tuple[str, ...] | None = None,
) -> list[Violation]:
    """Required sections, each written as a heading or ``Label:`` and holding text."""
    if not labels:
        return []

    if not body:
        return [
            Violation(
                "error",
                f"{where}.body",
                f"missing body; required sections: {', '.join(labels)}",
            )
        ]

    contents = _section_contents(body, labels, headings=headings, vocabulary=vocabulary)
    found: list[Violation] = []

    for label in labels:
        key = _normalize_label(label)

        if key not in contents:
            found.append(
                Violation("error", f"{where}.body", f'missing required section "{label}"')
            )

        elif not _has_text(contents[key]):
            found.append(Violation("error", f"{where}.body", f'section "{label}" is empty'))

    return found


def _check_body(body: str, required: list[str], where: str) -> list[Violation]:
    """Required commit or merge sections, written as ``Label:`` and holding text."""
    vocabulary = MERGE_SECTIONS if where == "merge" else COMMIT_SECTIONS

    return _check_sections(body, required, where, headings=False, vocabulary=vocabulary)


def _check_language(subject: str, body: str, language: str) -> list[Violation]:
    if language != "en":
        return []

    text = subject + "\n" + body
    if CJK.search(text):
        return [
            Violation(
                "warning",
                "commit.language",
                'commits.language is "en" but the message contains CJK text; '
                'set language = "zh-Hant" or "mixed" if that is intended',
            )
        ]

    return []


def _reference(root: Path, name: str, remote: str = "origin") -> str | None:
    """The ref to compare: the remote-tracking copy when present, else the local branch."""
    for candidate in (f"{remote}/{name}", name):
        try:
            git(root, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}")

        except RuntimeError:
            continue

        return candidate

    return None


def default_refs(root: Path, policy: dict[str, Any]) -> list[str]:
    """The default branch's refs that can show a squash landed; none under other methods."""
    if policy["merges"]["method"] != "squash":
        return []

    branch = policy["branch"]
    default = branch["default"]
    found: list[str] = []

    for candidate in (f"{branch.get('remote', 'origin')}/{default}", default):
        try:
            git(root, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}")

        except RuntimeError:
            continue

        found.append(candidate)

    return found


def on_default(root: Path, rev: str, references: list[str]) -> bool:
    """Whether any of *references* already contains *rev*, so the commit has landed."""
    for reference in references:
        try:
            git(root, "merge-base", "--is-ancestor", rev, reference)

        except RuntimeError:
            continue

        return True

    return False


def _same_tree(root: Path, left: str, right: str) -> bool:
    """Whether two revisions hold the same content, whatever their history."""
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--quiet", left, right],
        capture_output=True,
        check=False,
    )

    return result.returncode == 0


def _ahead_behind(root: Path, reference: str, base: str) -> tuple[int, int] | None:
    """Commits only in *reference* and only in *base*, or None when git cannot compare them."""
    try:
        output = git(root, "rev-list", "--left-right", "--count", f"{reference}...{base}")

    except RuntimeError:
        return None

    parts = output.split()

    if len(parts) != 2:
        return None

    return int(parts[0]), int(parts[1])


def sync_state(root: Path, policy: dict[str, Any]) -> list[Violation]:
    """Long-lived branches that lag or diverge from the default branch, after a merge.

    Enforced only when ``sync.after_merge = "fast-forward"``: the branch catches up the moment the
    pull request merges, so a branch the default branch is strictly ahead of is a finding rather
    than a normal state. A branch that is ahead is work in progress; a branch that is both ahead
    and behind has diverged and needs a sync before the next pull request.
    """
    branch = policy["branch"]
    sync = policy["sync"]

    after_merge = sync.get("after_merge")

    if after_merge not in ("fast-forward", "reset") or branch.get("side") != "long-lived":
        return []

    remote = branch.get("remote", "origin")
    default_ref = _reference(root, branch["default"], remote)

    if default_ref is None:
        return []

    found: list[Violation] = []

    for name in branch.get("long_lived", []):
        if name in sync.get("exempt", []):
            continue

        reference = _reference(root, name, remote)

        if reference is None or reference == default_ref:
            continue

        counts = _ahead_behind(root, reference, default_ref)

        if counts is None:
            continue

        ahead, behind = counts

        if behind and ahead:
            if after_merge == "reset" and not _same_tree(root, reference, default_ref):
                remedy = (
                    f"{name!r} holds content that {branch['default']!r} does not; "
                    "inspect before resetting it"
                )

            elif after_merge == "reset":
                remedy = f"reset {name!r} to {branch['default']!r}"

            else:
                remedy = "sync before the next pull request"

            found.append(
                Violation(
                    "error",
                    "sync",
                    f"{name!r} and {branch['default']!r} diverged; {remedy}",
                )
            )

        elif behind:
            remedy = (
                f"reset it to {branch['default']!r} now"
                if after_merge == "reset"
                else "fast-forward it now"
            )
            found.append(
                Violation(
                    "error",
                    "sync",
                    f"{name!r} is {behind} commit(s) behind {branch['default']!r}; {remedy}",
                )
            )

    return found


def check_pr_text(title: str, body: str, policy: dict[str, Any]) -> list[Violation]:
    """Validate a pull request title and body before it opens."""
    prs = policy["prs"]
    periods = policy["add_period"]
    found: list[Violation] = []

    if not title.strip():
        found.append(Violation("error", "prs.title", "the pull request needs a title"))

    elif prs["title"] == "conventional":
        found.extend(
            _check_commit_subject(
                title,
                policy,
                period_key="pr_title",
                key="prs.title",
                format_override="conventional",
                scope_override=prs.get("scope"),
            )
        )

    elif prs["title"] == "commit_subject":
        found.extend(
            _check_commit_subject(
                title,
                policy,
                period_key="pr_title",
                key="prs.title",
                scope_override=prs.get("scope"),
            )
        )

    else:
        found.extend(_period_violations(title, periods["pr_title"], "prs.title"))

    found.extend(_check_sections(body, prs["body_sections"], "prs"))
    found.extend(_body_period(body, periods))
    found.extend(
        _agent_coauthor(
            body,
            policy,
            rule=prs.get("agent_coauthor", "allow"),
            key="prs.agent_coauthor",
        )
    )

    return found


def check_merge_message(
    message: str,
    policy: dict[str, Any],
    *,
    sync: bool = False,
    authors: list[str] | None = None,
) -> list[Violation]:
    """Validate a merge message: the subject for its method, then the body that method owes."""
    merges = policy["merges"]
    method = merges["method"]

    lines = message.strip("\n").splitlines()
    subject = lines[0].strip() if lines else ""
    body = "\n".join(lines[1:]).strip()

    commits = policy["commits"]
    found: list[Violation] = []
    measured = TITLE_SUFFIX.sub("", subject) if method == "squash" else subject

    if len(measured) > commits["subject_max"]:
        found.append(
            Violation(
                "error",
                "commit.subject",
                f"{len(measured)} characters exceeds subject_max {commits['subject_max']}",
            )
        )

    found.extend(_check_language(subject, body, commits["language"]))

    if method == "rebase":
        return found

    pattern = merge_pattern(policy)

    if not sync:
        match = pattern.match(subject)

        if not match:
            found.append(
                Violation(
                    "warning",
                    "merge.subject",
                    f"does not follow {merges['message_subject']!r}",
                )
            )

        elif "title" in pattern.groupindex:
            title = TITLE_SUFFIX.sub("", match.group("title"))
            found.extend(
                _check_commit_subject(
                    title,
                    policy,
                    period_key="title",
                    scope_override=policy["prs"].get("scope"),
                )
            )

    periods = policy["add_period"]

    if method == "merge" or sync:
        found.extend(_period_violations(subject, periods["merge_subject"], "merge.subject"))

    if sync:
        return found

    if method == "squash":
        found.extend(_check_sections(body, policy["prs"]["body_sections"], "squash"))
        found.extend(_body_period(body, periods))
        found.extend(_squash_coauthors(body, policy, authors))

    else:
        found.extend(_check_body(body, merges["message_body_required"], "merge"))

    found.extend(
        _agent_coauthor(
            body,
            policy,
            rule=merges.get("agent_coauthor", "allow"),
            key="merges.agent_coauthor",
        )
    )

    return found
