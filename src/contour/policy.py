"""Policy model: defaults, loading, merging and validation.

The policy file is TOML so the CLI needs nothing beyond the standard library
and so a reader needs no schema documentation to see what a repository chose.
"""

from __future__ import annotations

import copy
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
POLICY_RELATIVE = Path(".contour") / "policy.toml"

#: The push limit one request may spend answering reviews, and the name it replaces.
REVIEW_PUSH_KEY = "max_pushes_per_request"
OLD_REVIEW_PUSH_KEY = "single_attempted_address_max_steps"
OLD_REVIEW_PUSH_REMOVAL = "2.0.0"
#: Keys still read but on their way out, per section. A note names the replacement.
DEPRECATED_KEYS = {"prs": frozenset({OLD_REVIEW_PUSH_KEY})}

#: Sections a body may name, per context. A pull request cannot ask for
#: ``why_now`` and a merge commit cannot ask for ``what`` from the PR list.
COMMIT_SECTIONS = ("why", "what", "verification", "risk", "refs")
MERGE_SECTIONS = ("what", "why_now", "risk", "refs")

_SLUGISH = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MERGE_PLACEHOLDERS = ("source", "target", "pr_number", "title")
ADD_PERIOD_KEYS = (
    "commit_subject",
    "merge_subject",
    "title",
    "pr_title",
    "pr_paragraph",
    "pr_quote",
    "pr_bullet",
)
PERIOD_VALUES = ("allow", "forbid", "require")
FORBIDDEN_DIRECTORIES = {".", "~", ".git", ".contour"}
LANGUAGES = ("en", "zh-Hant", "mixed")
DEFAULT_SUBJECTS = {
    "merge": "Merge branch '{source}' into {target}",
    "squash": "{title}",
    "rebase": "",
}
BRANCH_NAME = re.compile(r"^[a-z0-9][a-z0-9._/-]*$")
REMOTE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
LABEL_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

DEFAULTS: dict[str, Any] = {
    "contour": SCHEMA_VERSION,
    "branch": {
        "default": "main",
        "remote": "origin",
        "side": "short-lived",
        "long_lived": [],
        "snapshots": [],
        "temporary": "allow",
        "naming": "{type}/{slug}",
        "types": ["feat", "fix", "refactor", "chore", "docs", "test", "perf", "build", "ci"],
    },
    "commits": {
        "language": "en",
        "format": "conventional",
        "subject_max": 72,
        "body_required": ["why", "verification"],
        "scope": "allow",
        "scopes": [],
        "allow_direct_to_default": False,
        "allow_pr_to_default": True,
        "agent_coauthor": "allow",
        "agents": [],
    },
    "prs": {
        "base": "default",
        "title": "commit_subject",
        "scope": "allow",
        "align": "require",
        "agent_coauthor": "allow",
        "agent_may_address_review": "on_request",
        "max_pushes_per_request": 1,
        "draft": "allow",
        "body_sections": ["why", "what", "verification", "risk"],
    },
    "merges": {
        "method": "merge",
        "where": "github",
        "message_subject": "Merge branch '{source}' into {target}",
        "message_body_required": [],
        "coauthors": "allow",
        "agent_coauthor": "allow",
        "agent_may_merge": "never",
    },
    "add_period": {
        "commit_subject": "allow",
        "merge_subject": "allow",
        "title": "allow",
        "pr_title": "allow",
        "pr_paragraph": "allow",
        "pr_quote": "allow",
        "pr_bullet": "allow",
    },
    "sync": {
        "strategy": "merge",
        "cadence": "before_pr",
        "after_merge": "fast-forward",
        "exempt": [],
    },
    "work": {
        "mode": "in-repo",
        "dir": ".contour/work",
    },
    "archive": {
        "enabled": False,
        "dir": "",
        "events": ["commit"],
    },
}

_SECTION_KEYS = {
    section: frozenset(values)
    for section, values in DEFAULTS.items()
    if isinstance(values, dict)
}


def branch_pattern(policy: dict[str, Any]) -> re.Pattern[str]:
    """Compile ``branch.naming`` into a regex that enforces ``branch.types``."""
    naming: str = policy["branch"]["naming"]
    types: list[str] = policy["branch"]["types"]
    parts: list[str] = []

    for chunk in re.split(r"(\{type\}|\{slug\})", naming):
        if chunk == "{type}":
            parts.append("(?:" + "|".join(re.escape(item) for item in types) + ")")

        elif chunk == "{slug}":
            parts.append(r"(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)")

        else:
            parts.append(re.escape(chunk))

    return re.compile("^" + "".join(parts) + "$")


@dataclass(frozen=True)
class Violation:
    """One policy or history finding."""

    level: str  # one of "error", "warning" or "note".
    key: str
    message: str
    commit: str | None = None

    def render(self) -> str:
        prefix = f"{self.commit}: " if self.commit else ""

        return f"{prefix}{self.level}: {self.key}: {self.message}"


def find_repo_root(start: Path | None = None) -> Path | None:
    """Return the nearest ancestor of *start* containing ``.git``."""
    current = (start or Path.cwd()).resolve()
    if current.is_file():
        current = current.parent

    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate

    return None


def policy_path(root: Path) -> Path:
    return root / POLICY_RELATIVE


class PolicyError(RuntimeError):
    """The policy file cannot be read or parsed."""


def read_raw(root: Path) -> dict[str, Any] | None:
    """Read the policy file, or ``None`` when the repository has no policy."""
    path = policy_path(root)
    if not path.is_file():
        return None

    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)

    except tomllib.TOMLDecodeError as error:
        raise PolicyError(f"{path}: {error}") from error

    except OSError as error:
        raise PolicyError(f"{path}: {error}") from error


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)

        else:
            merged[key] = value

    return merged


def parse_template(template: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Read a subject template into (kind, value) tokens and error messages.

    A doubled brace is the brace itself; ``{name}`` is a placeholder when the name is one of
    ``MERGE_PLACEHOLDERS``. Any other ``{...}`` and a brace that is neither doubled nor a
    placeholder is an error. Parsing continues after an error so matching still has a usable
    pattern.
    """
    tokens: list[tuple[str, str]] = []
    errors: list[str] = []
    literal: list[str] = []
    index = 0

    while index < len(template):
        character = template[index]

        if template.startswith("{{", index):
            literal.append("{")
            index += 2

        elif template.startswith("}}", index):
            literal.append("}")
            index += 2

        elif character == "{":
            end = template.find("}", index + 1)

            if end == -1:
                errors.append("a '{' outside a placeholder must be written '{{'")
                literal.append("{")
                index += 1
                continue

            name = template[index + 1 : end]

            if name not in MERGE_PLACEHOLDERS:
                accepted = ", ".join("{" + known + "}" for known in MERGE_PLACEHOLDERS)
                errors.append(f"unknown placeholder {{{name}}}; accepted: {accepted}")
                literal.append(template[index : end + 1])
                index = end + 1
                continue

            if literal:
                tokens.append(("text", "".join(literal)))
                literal.clear()

            tokens.append(("placeholder", name))
            index = end + 1

        elif character == "}":
            errors.append("a '}' outside a placeholder must be written '}}'")
            literal.append("}")
            index += 1

        else:
            literal.append(character)
            index += 1

    if literal:
        tokens.append(("text", "".join(literal)))

    return tokens, errors


def default_subject(method: str) -> str:
    """The merge subject a method gets when the file does not name one."""
    return DEFAULT_SUBJECTS.get(method, DEFAULT_SUBJECTS["merge"])


def build_policy(raw: dict[str, Any] | None) -> dict[str, Any]:
    """The effective policy for one document: defaults, the file, then the method default."""
    merged = deep_merge(DEFAULTS, raw or {})
    declared = (raw or {}).get("merges") or {}

    if "message_subject" not in declared:
        merged["merges"]["message_subject"] = default_subject(merged["merges"]["method"])

    return merged


def load(root: Path) -> dict[str, Any]:
    """Return the effective policy: file values merged over defaults."""
    return build_policy(read_raw(root))


def review_push_limit(policy: dict[str, Any], raw: dict[str, Any] | None = None) -> int:
    """The pushes one request may spend answering reviews, from whichever key declares it.

    The new key wins when both are set, the old name still counts until it is removed in v2.0.0,
    and with neither declared the built-in default applies. Call it on a validated policy: a value
    that is not a positive integer is a validation error, not something this resolves.
    """
    declared = (raw or {}).get("prs") or {}

    for key in (REVIEW_PUSH_KEY, OLD_REVIEW_PUSH_KEY):
        if key in declared:
            return declared[key]

    return policy["prs"][REVIEW_PUSH_KEY]


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def validate(policy: dict[str, Any], raw: dict[str, Any] | None = None) -> list[Violation]:
    """Return every structural and semantic problem in *policy*."""
    found: list[Violation] = []
    expected = {"contour", *_SECTION_KEYS}

    for key in policy:
        if key not in expected:
            found.append(
                Violation(
                    "error",
                    key,
                    "unknown table or key; accepted: " + ", ".join(sorted(expected)),
                )
            )

    version = policy.get("contour")
    if version != SCHEMA_VERSION:
        found.append(
            Violation(
                "error",
                "contour",
                f"unsupported schema version {version!r}; this build reads "
                f"version {SCHEMA_VERSION}",
            )
        )

    for section, allowed in _SECTION_KEYS.items():
        value = policy.get(section)
        if not isinstance(value, dict):
            found.append(Violation("error", section, "must be a table"))
            continue

        for key in value:
            if key not in allowed and key not in DEPRECATED_KEYS.get(section, ()):
                found.append(
                    Violation(
                        "error",
                        f"{section}.{key}",
                        f'unknown key "{key}"; accepted keys: {", ".join(allowed)}',
                    )
                )

    branch = policy.get("branch") or {}
    commit_rules = policy.get("commits") or {}
    side = branch.get("side")
    allows_direct = commit_rules.get("allow_direct_to_default")
    allows_pr = commit_rules.get("allow_pr_to_default", True)

    if not allows_pr and not allows_direct:
        found.append(
            Violation(
                "error",
                "commits.allow_pr_to_default",
                "a repository must allow direct commits or pull requests to the default branch",
            )
        )

    if side not in ("short-lived", "long-lived", "none"):
        found.append(
            Violation(
                "error",
                "branch.side",
                'must be "short-lived", "long-lived" or "none"',
            )
        )

    if branch.get("temporary") not in ("allow", "forbid"):
        found.append(Violation("error", "branch.temporary", 'must be "allow" or "forbid"'))

    elif branch.get("side") != "long-lived" and branch.get("temporary") == "forbid":
        found.append(
            Violation(
                "warning",
                "branch.temporary",
                'has no effect unless branch.side = "long-lived"',
            )
        )

    exempt = (policy.get("sync") or {}).get("exempt", [])

    if not _is_str_list(exempt):
        found.append(Violation("error", "sync.exempt", "must be a list of branch names"))

    else:
        if len(set(exempt)) != len(exempt):
            found.append(Violation("error", "sync.exempt", "must not repeat the same branch"))

        for name in exempt:
            if not isinstance(name, str) or not BRANCH_NAME.match(name):
                found.append(
                    Violation("error", "sync.exempt", f"{name!r} is not a branch name")
                )

            elif name not in (branch.get("long_lived") or []):
                found.append(
                    Violation(
                        "error",
                        "sync.exempt",
                        "must name a branch in branch.long_lived",
                    )
                )

    if not isinstance(branch.get("remote"), str) or not REMOTE_NAME.match(
        branch.get("remote", "")
    ):
        found.append(
            Violation("error", "branch.remote", "must be a remote name such as origin")
        )

    long_lived = branch.get("long_lived", [])

    if not _is_str_list(long_lived):
        found.append(Violation("error", "branch.long_lived", "must be a list of strings"))

    else:
        if allows_pr:
            if side == "none":
                found.append(
                    Violation(
                        "error",
                        "branch.side",
                        'a pull-request workflow needs a side branch; set '
                        "commits.allow_pr_to_default = false for a trunk-only policy",
                    )
                )

            if side == "long-lived" and not long_lived:
                found.append(
                    Violation(
                        "error",
                        "branch.long_lived",
                        'must name the branches agents work on when side = "long-lived"',
                    )
                )

            if side == "short-lived" and long_lived:
                found.append(
                    Violation(
                        "error",
                        "branch.long_lived",
                        'only applies when side = "long-lived"',
                    )
                )


        for name in long_lived:
            if not isinstance(name, str) or not BRANCH_NAME.match(name):
                found.append(
                    Violation("error", "branch.long_lived", f"{name!r} is not a branch name")
                )

            elif name == branch.get("default"):
                found.append(
                    Violation("error", "branch.long_lived", "must not repeat branch.default")
                )

        if len(set(long_lived)) != len(long_lived):
            found.append(
                Violation("error", "branch.long_lived", "must not repeat the same branch")
            )

    snapshots = branch.get("snapshots", [])

    if not _is_str_list(snapshots):
        found.append(Violation("error", "branch.snapshots", "must be a list of branch names"))

    else:
        if len(set(snapshots)) != len(snapshots):
            found.append(
                Violation("error", "branch.snapshots", "must not repeat the same branch")
            )

        if branch.get("default") in snapshots:
            found.append(
                Violation("error", "branch.snapshots", "must not contain branch.default")
            )

        if set(snapshots) & set(long_lived):
            found.append(
                Violation(
                    "error",
                    "branch.snapshots",
                    "must not name a branch that is also in branch.long_lived",
                )
            )

        for name in snapshots:
            if not isinstance(name, str) or not BRANCH_NAME.match(name):
                found.append(
                    Violation(
                        "error", "branch.snapshots", f"{name!r} is not a branch name"
                    )
                )

    snapshot_names = {name for name in snapshots if isinstance(name, str)}
    naming = branch.get("naming")
    types = branch.get("types")

    if snapshot_names and isinstance(naming, str) and _is_str_list(types) and types:
        pattern = branch_pattern(policy)

        for name in sorted(snapshot_names):
            if pattern.match(name):
                found.append(
                    Violation(
                        "warning",
                        "branch.snapshots",
                        f"{name!r} looks like a short-lived branch but is a snapshot; "
                        "never delete it",
                    )
                )

    if not isinstance(naming, str):
        found.append(Violation("error", "branch.naming", "must be a string"))

    else:
        placeholders = _placeholders(naming)
        for required in ("type", "slug"):
            if required not in placeholders:
                found.append(Violation("error", "branch.naming", f'must contain "{{{required}}}"'))

        for unknown in sorted(placeholders - {"type", "slug"}):
            found.append(
                Violation("error", "branch.naming", f'unknown placeholder "{{{unknown}}}"')
            )

    types = branch.get("types")
    if not _is_str_list(types) or not types:
        found.append(Violation("error", "branch.types", "must be a non-empty list of strings"))

    elif any(not _SLUGISH.match(item) for item in types):
        found.append(
            Violation(
                "error", "branch.types", "each type must be lowercase letters, digits or hyphens"
            )
        )

    commits = policy.get("commits") or {}
    if commits.get("format") not in ("conventional", "free"):
        found.append(Violation("error", "commits.format", 'must be "conventional" or "free"'))

    subject_max = commits.get("subject_max")
    if not isinstance(subject_max, int) or not 20 <= subject_max <= 200:
        found.append(
            Violation("error", "commits.subject_max", "must be an integer between 20 and 200")
        )

    scopes = commits.get("scopes")
    if scopes is not None and not _is_str_list(scopes):
        found.append(Violation("error", "commits.scopes", "must be a list of strings"))

    if commits.get("scope") not in ("allow", "require", "forbid"):
        found.append(
            Violation("error", "commits.scope", 'must be "allow", "require" or "forbid"')
        )

    if commits.get("scope") == "forbid" and commits.get("scopes"):
        found.append(
            Violation(
                "warning",
                "commits.scopes",
                "has no effect when commits.scope = \"forbid\"",
            )
        )

    if commits.get("format") == "free" and commits.get("scope", "allow") != "allow":
        found.append(
            Violation(
                "warning",
                "commits.scope",
                "has no effect when commits.format = \"free\"",
            )
        )

    if commits.get("language") not in LANGUAGES:
        found.append(
            Violation(
                "error",
                "commits.language",
                'must be "en", "zh-Hant" or "mixed"',
            )
        )

    if not isinstance(commits.get("allow_direct_to_default"), bool):
        found.append(Violation("error", "commits.allow_direct_to_default", "must be true or false"))

    raw_commits = (raw or {}).get("commits") or {}

    if commits.get("agent_coauthor") not in ("allow", "require", "forbid"):
        found.append(
            Violation(
                "error",
                "commits.agent_coauthor",
                'must be "allow", "require" or "forbid"',
            )
        )

    agents = commits.get("agents")
    if not _is_str_list(agents):
        found.append(Violation("error", "commits.agents", "must be a list of strings"))

    elif any("@" not in value or " " in value for value in agents):
        found.append(
            Violation("error", "commits.agents", "must hold email addresses, not names")
        )

    elif commits.get("agent_coauthor") == "require" and not agents:
        found.append(
            Violation(
                "error",
                "commits.agents",
                'must name the agent co-author when agent_coauthor = "require"',
            )
        )

    if (
        commits.get("agent_coauthor") == "allow"
        and not agents
        and ("agent_coauthor" in raw_commits or "agents" in raw_commits)
    ):
        found.append(
            Violation(
                "note",
                "commits.agent_coauthor",
                "commits.agents is empty, so allow does not restrict the co-author",
            )
        )

    if not isinstance(commits.get("allow_pr_to_default"), bool):
        found.append(Violation("error", "commits.allow_pr_to_default", "must be true or false"))

    prs = policy.get("prs") or {}
    if isinstance(prs.get("base"), str) and prs["base"] in snapshot_names:
        found.append(
            Violation(
                "error",
                "prs.base",
                "must not be a snapshot branch; snapshot branches accept no pull requests",
            )
        )

    if prs.get("agent_coauthor") not in ("allow", "require", "forbid"):
        found.append(
            Violation(
                "error",
                "prs.agent_coauthor",
                'must be "allow", "require" or "forbid"',
            )
        )

    if (
        prs.get("agent_coauthor") == "allow"
        and not (policy.get("commits") or {}).get("agents")
        and "agent_coauthor" in ((raw or {}).get("prs") or {})
    ):
        found.append(
            Violation(
                "note",
                "prs.agent_coauthor",
                "commits.agents is empty, so allow does not restrict the co-author",
            )
        )

    if (
        prs.get("agent_coauthor") == "require"
        and not (policy.get("commits") or {}).get("agents")
    ):
        found.append(
            Violation(
                "error",
                "prs.agent_coauthor",
                'needs commits.agents when set to "require"',
            )
        )

    if prs.get("align") not in ("off", "require"):
        found.append(Violation("error", "prs.align", 'must be "off" or "require"'))

    declared_prs = (raw or {}).get("prs") or {}
    renamed = OLD_REVIEW_PUSH_KEY in declared_prs
    new_key_declared = REVIEW_PUSH_KEY in declared_prs

    limit = prs.get(REVIEW_PUSH_KEY)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        found.append(
            Violation("error", f"prs.{REVIEW_PUSH_KEY}", "must be an integer of at least 1")
        )

    if renamed and new_key_declared:
        # The old key is ignored, so it is not validated either: a finding on a key with no
        # effect would block the rename for nothing.
        found.append(
            Violation(
                "note",
                f"prs.{OLD_REVIEW_PUSH_KEY}",
                f"ignored because prs.{REVIEW_PUSH_KEY} is set and takes effect; this name is "
                f"removed in v{OLD_REVIEW_PUSH_REMOVAL}",
            )
        )

    elif renamed:
        note = (
            f"deprecated; rename it to prs.{REVIEW_PUSH_KEY}; this name is removed in "
            f"v{OLD_REVIEW_PUSH_REMOVAL}"
        )
        old_limit = prs.get(OLD_REVIEW_PUSH_KEY)

        if isinstance(old_limit, bool) or not isinstance(old_limit, int) or old_limit < 1:
            found.append(
                Violation(
                    "error",
                    f"prs.{OLD_REVIEW_PUSH_KEY}",
                    "must be an integer of at least 1",
                )
            )

            found.append(
                Violation("note", f"prs.{OLD_REVIEW_PUSH_KEY}", note)
            )

        elif old_limit > DEFAULTS["prs"][REVIEW_PUSH_KEY]:
            # A scaffold from 1.3.0 through 1.4.0 wrote the old key at 5; name the value in
            # force so the owner can delete the line or choose a number.
            found.append(
                Violation(
                    "note",
                    f"prs.{OLD_REVIEW_PUSH_KEY}",
                    f"{note}; it sets {old_limit}, while the default is "
                    f"{DEFAULTS['prs'][REVIEW_PUSH_KEY]}",
                )
            )

        else:
            found.append(Violation("note", f"prs.{OLD_REVIEW_PUSH_KEY}", note))

    if prs.get("agent_may_address_review") not in ("never", "on_request", "always"):
        found.append(
            Violation(
                "error",
                "prs.agent_may_address_review",
                'must be "never", "on_request" or "always"',
            )
        )

    if prs.get("draft") not in ("allow", "require", "forbid"):
        found.append(
            Violation("error", "prs.draft", 'must be "allow", "require" or "forbid"')
        )

    if prs.get("scope") not in ("allow", "require", "forbid"):
        found.append(
            Violation("error", "prs.scope", 'must be "allow", "require" or "forbid"')
        )

    if prs.get("title") == "free" and prs.get("scope") != "allow":
        found.append(
            Violation(
                "warning",
                "prs.scope",
                'has no effect when prs.title = "free"',
            )
        )

    if prs.get("title") not in ("commit_subject", "conventional", "free"):
        found.append(
            Violation(
                "error",
                "prs.title",
                'must be "commit_subject", "conventional" or "free"',
            )
        )

    if not isinstance(prs.get("base"), str):
        found.append(Violation("error", "prs.base", 'must be "default" or a branch name'))

    sections = prs.get("body_sections")

    if sections is not None:
        if not _is_str_list(sections):
            found.append(Violation("error", "prs.body_sections", "must be a list of strings"))

        else:
            for section in sections:
                if not LABEL_NAME.match(section):
                    found.append(
                        Violation(
                            "error",
                            "prs.body_sections",
                            f"{section!r} is not a label (lowercase letters, digits, "
                            "hyphens or underscores)",
                        )
                    )

            if len(set(sections)) != len(sections):
                found.append(
                    Violation("error", "prs.body_sections", "must not repeat a section")
                )

    periods = policy.get("add_period") or {}

    for key, value in periods.items():
        if value not in PERIOD_VALUES:
            found.append(
                Violation(
                    "error",
                    f"add_period.{key}",
                    'must be "allow", "forbid" or "require"',
                )
            )

    merges = policy.get("merges") or {}
    method = merges.get("method")
    if method not in ("merge", "squash", "rebase"):
        found.append(Violation("error", "merges.method", 'must be "merge", "squash" or "rebase"'))

    if merges.get("where") not in ("github", "local"):
        found.append(Violation("error", "merges.where", 'must be "github" or "local"'))

    template = merges.get("message_subject")

    if not isinstance(template, str):
        found.append(Violation("error", "merges.message_subject", "must be a string"))

    else:
        tokens, template_errors = parse_template(template)

        if method != "rebase":
            for message in template_errors:
                found.append(Violation("error", "merges.message_subject", message))

        placeholders = {value for kind, value in tokens if kind == "placeholder"}

        if not template_errors and method == "merge":
            if "target" not in placeholders:
                found.append(
                    Violation("error", "merges.message_subject", 'must contain "{target}"')
                )

            if not placeholders & {"source", "pr_number", "title"}:
                found.append(
                    Violation(
                        "error",
                        "merges.message_subject",
                        'must contain "{source}", "{pr_number}" or "{title}"',
                    )
                )

        elif not template_errors and method == "squash" and not placeholders:
            found.append(
                Violation(
                    "error",
                    "merges.message_subject",
                    "must contain at least one placeholder",
                )
            )

    agent_may_merge = merges.get("agent_may_merge")
    if not isinstance(agent_may_merge, bool) and agent_may_merge not in (
        "never",
        "on_request",
        "always",
    ):
        found.append(
            Violation(
                "error",
                "merges.agent_may_merge",
                'must be "never", "on_request" or "always" (true/false still accepted)',
            )
        )

    for values, key, allowed in (
        (commits.get("body_required"), "commits.body_required", COMMIT_SECTIONS),
        (merges.get("message_body_required"), "merges.message_body_required", MERGE_SECTIONS),
    ):
        if values is None:
            continue

        if not _is_str_list(values):
            found.append(Violation("error", key, "must be a list of strings"))
            continue

        for value in values:
            if value not in allowed:
                found.append(
                    Violation(
                        "error",
                        key,
                        f'unknown section "{value}"; accepted: {", ".join(allowed)}',
                    )
                )

    if merges.get("agent_coauthor") not in ("allow", "require", "forbid"):
        found.append(
            Violation(
                "error",
                "merges.agent_coauthor",
                'must be "allow", "require" or "forbid"',
            )
        )

    elif (
        merges.get("agent_coauthor") == "require"
        and not (policy.get("commits") or {}).get("agents")
    ):
        found.append(
            Violation(
                "error",
                "merges.agent_coauthor",
                'needs commits.agents when set to "require"',
            )
        )

    elif (
        merges.get("agent_coauthor") == "allow"
        and not (policy.get("commits") or {}).get("agents")
        and "agent_coauthor" in ((raw or {}).get("merges") or {})
    ):
        found.append(
            Violation(
                "note",
                "merges.agent_coauthor",
                "commits.agents is empty, so allow does not restrict the co-author",
            )
        )

    if merges.get("coauthors") not in ("allow", "require", "forbid"):
        found.append(
            Violation(
                "error",
                "merges.coauthors",
                'must be "allow", "require" or "forbid"',
            )
        )

    elif method != "squash" and merges.get("coauthors") != "allow":
        found.append(
            Violation(
                "warning",
                "merges.coauthors",
                'has no effect when merges.method is not "squash"',
            )
        )

    if (
        method == "squash"
        and isinstance(merges.get("message_subject"), str)
        and merges["message_subject"].startswith("Merge ")
    ):
        found.append(
            Violation(
                "warning",
                "merges.message_subject",
                'a squash lands one commit per change, so a "Merge ..." subject '
                "describes history that will not exist",
            )
        )

    sync = policy.get("sync") or {}
    if sync.get("strategy") not in ("merge", "rebase"):
        found.append(Violation("error", "sync.strategy", 'must be "merge" or "rebase"'))

    if sync.get("cadence") not in ("before_pr", "daily", "never"):
        found.append(Violation("error", "sync.cadence", 'must be "before_pr", "daily" or "never"'))

    if sync.get("after_merge") not in ("fast-forward", "reset", "none"):
        found.append(
            Violation(
                "error",
                "sync.after_merge",
                'must be "fast-forward", "reset" or "none"',
            )
        )

    if (
        method == "squash"
        and branch.get("side") == "long-lived"
        and sync.get("after_merge") == "fast-forward"
    ):
        found.append(
            Violation(
                "warning",
                "sync.after_merge",
                'a squash landing cannot fast-forward the long-lived branch; use "reset"',
            )
        )


    work = policy.get("work") or {}

    if work.get("mode") not in ("in-repo", "detached"):
        found.append(Violation("error", "work.mode", 'must be "in-repo" or "detached"'))

    directory = work.get("dir")
    if not isinstance(directory, str) or not directory.strip("/"):
        found.append(Violation("error", "work.dir", "must be a non-empty path"))

    elif ".." in Path(directory).parts:
        found.append(
            Violation(
                "error",
                "work.dir",
                "must be relative with no '..', or an absolute external directory",
            )
        )

    elif _forbidden_directory(directory):
        found.append(
            Violation(
                "error",
                "work.dir",
                "must not be the repository root, the home directory, .git or .contour",
            )
        )

    archive = policy.get("archive") or {}
    if not isinstance(archive.get("enabled"), bool):
        found.append(Violation("error", "archive.enabled", "must be true or false"))

    if archive.get("enabled") and not isinstance(archive.get("dir"), str):
        found.append(Violation("error", "archive.dir", "must name a directory when enabled"))

    elif archive.get("enabled") and not str(archive.get("dir")).strip():
        found.append(Violation("error", "archive.dir", "must name a directory when enabled"))

    elif archive.get("enabled") and _forbidden_directory(str(archive.get("dir"))):
        found.append(
            Violation(
                "error",
                "archive.dir",
                "must not be the repository root, the home directory, .git or .contour",
            )
        )

    events = archive.get("events")
    if not _is_str_list(events) or not events:
        found.append(Violation("error", "archive.events", "must be a non-empty list"))

    else:
        for event in events:
            if event not in ("commit", "pr_open", "pr_merge"):
                found.append(
                    Violation(
                        "error",
                        "archive.events",
                        f'unknown event "{event}"; accepted: commit, pr_open, pr_merge',
                    )
                )

    if sync.get("strategy") == "rebase" and branch.get("side") == "long-lived":
        found.append(
            Violation(
                "warning",
                "sync.strategy",
                "rebasing a long-lived branch rewrites commits other people may have "
                "based work on; merge instead",
            )
        )

    return found


def _forbidden_directory(value: str) -> bool:
    """Whether a configured directory is one a wipe must never aim at."""
    return (value.strip().rstrip("/") or ".") in FORBIDDEN_DIRECTORIES


def _placeholders(template: str) -> set[str]:
    found: set[str] = set()
    cursor = 0
    while True:
        start = template.find("{", cursor)
        if start == -1:
            return found

        end = template.find("}", start)
        if end == -1:
            return found

        found.add(template[start + 1 : end])
        cursor = end + 1
