"""Command line entry point for Contour."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
import os
import shlex
import sys
import tomllib
from pathlib import Path

from . import __version__
from .archive import status as archive_status
from .archive import sync as archive_sync
from .hooks import (
    DSH_BRIDGE_PIN,
    HookError,
    install as install_hook,
    install_push_guard,
    policy_missing_hint,
)
from .push_guard import doctor_report
from .checks import (
    check_branch,
    check_commit,
    check_merge_message,
    check_pr_text,
    align_state,
    commit_message,
    current_branch,
    default_refs,
    has_head,
    git,
    is_shallow,
    is_sync_merge,
    merge_commit,
    new_range,
    on_default,
    range_authors,
    range_commits,
    sync_state,
)
from .policy import (
    OLD_REVIEW_PUSH_KEY,
    POLICY_RELATIVE,
    PolicyError,
    REVIEW_PUSH_KEY,
    Violation,
    build_policy,
    find_repo_root,
    load,
    policy_path,
    read_raw,
    review_push_limit,
    validate,
)
from .scaffold import CLAUDE_SKILL_DIR, GITIGNORE_FILE, SKILL_DIR, init
from .work import Change, Plan, WorkError, apply, discard, plan, start


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contour",
        description=(
            "Declare how this repository wants commits, branches, pull requests "
            "and merges done."
        ),
    )
    parser.add_argument("--version", action="version", version=f"contour {__version__}")
    parser.add_argument(
        "--root",
        type=Path,
        help="repository root (default: detected from the current directory)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scaffold = sub.add_parser(
        "init", help="write the policy, skill, PR template and AGENTS.md pointer"
    )
    scaffold.add_argument("--default-branch", help="name of the trunk branch (default: main)")
    scaffold.add_argument(
        "--side",
        choices=("short-lived", "long-lived", "none"),
        help="side-branch lifecycle",
    )
    scaffold.add_argument(
        "--direct",
        action="store_true",
        help="allow commits straight to the trunk; side and PR settings stay as given",
    )
    scaffold.add_argument(
        "--no-pr",
        action="store_true",
        help="forbid pull requests and commit straight to the trunk",
    )

    scaffold.add_argument(
        "--long-lived",
        action="append",
        metavar="NAME",
        help="long-lived branch agents may work on (repeatable; required with --side long-lived)",
    )
    scaffold.add_argument(
        "--method",
        choices=("merge", "squash", "rebase"),
        help="how a change lands (default: merge)",
    )
    scaffold.add_argument(
        "--force",
        action="store_true",
        help="overwrite the policy, the skill copies and the agent blocks",
    )

    scaffold.add_argument(
        "--no-skill", action="store_true", help="do not write the repository skill copies"
    )
    scaffold.add_argument(
        "--no-template", action="store_true", help="do not write the pull-request template"
    )
    scaffold.add_argument(
        "--no-agents", action="store_true", help="do not touch AGENTS.md or CLAUDE.md"
    )
    scaffold.add_argument(
        "--only-policy", action="store_true", help="write only .contour/policy.toml"
    )

    scaffold.add_argument(
        "--only-skill",
        action="store_true",
        help="with --force, refresh only the skill copies the repository already has",
    )
    scaffold.add_argument(
        "--stealth",
        action="store_true",
        help="write only the .contour/ files and ignore them in this clone",
    )
    scaffold.add_argument(
        "--dry-run", action="store_true", help="report what would change without writing"
    )

    check = sub.add_parser("check", help="validate the policy, a branch name or a commit message")
    check.add_argument("--branch", help="branch name to validate")
    check.add_argument(
        "--commit", metavar="REV", help="commit or range (A..B) whose messages are validated"
    )


    check.add_argument(
        "--current", action="store_true", help="validate the current branch and HEAD"
    )
    check.add_argument(
        "--new",
        action="store_true",
        help="check the commits the default branch lacks",
    )
    check.add_argument(
        "--range",
        metavar="A..B",
        help="the commits a squash landing covers, for merges.coauthors",
    )


    check.add_argument(
        "--policy-ref",
        metavar="REV",
        help="read the policy from this revision instead of the working tree",
    )
    check.add_argument(
        "--message",
        metavar="FILE",
        help="message text to check before it exists; '-' reads stdin",
    )
    check.add_argument(
        "--as",
        dest="kind",
        choices=("commit", "merge", "pr"),
        help="what --message holds: a commit message, a merge message or a pull request text",
    )
    check.add_argument(
        "--sync",
        action="store_true",
        help="check that long-lived branches can fast-forward to the default branch",
    )
    check.add_argument("--strict", action="store_true", help="treat warnings as failures")
    check.add_argument("--json", action="store_true", help="machine-readable output")

    show = sub.add_parser("show", help="print the effective policy")
    show.add_argument("--json", action="store_true", help="print JSON instead of a summary")
    show.add_argument(
        "--policy-ref",
        metavar="REV",
        help="read the policy from this revision instead of the working tree",
    )

    work = sub.add_parser(
        "work",
        help="change files in a detached workspace before a human reviews them",
    )
    actions = work.add_subparsers(dest="work_command", required=True)

    work_start = actions.add_parser("start", help="unpack the base commit into the workspace")
    work_start.add_argument("--force", action="store_true", help="replace an existing workspace")

    work_status = actions.add_parser("status", help="list what apply would do")
    work_status.add_argument("--json", action="store_true")

    work_apply = actions.add_parser("apply", help="copy the workspace back onto the repository")
    work_apply.add_argument(
        "--confirm",
        action="store_true",
        help="write; without it, print the plan and exit 3",
    )
    work_apply.add_argument(
        "--mirror",
        action="store_true",
        help="also delete files the workspace does not carry",
    )
    work_apply.add_argument("--json", action="store_true")

    actions.add_parser("discard", help="delete the workspace; the repository is untouched")

    hook = sub.add_parser(
        "hook", help="install the commit-msg hook, or the review push guard's wiring"
    )
    hook_actions = hook.add_subparsers(dest="hook_command", required=True)
    hook_install = hook_actions.add_parser("install", help="write the commit-msg hook")
    hook_install.add_argument("--force", action="store_true", help="overwrite an existing hook")
    hook_install.add_argument(
        "--push-guard",
        choices=("dsh", "claude-code"),
        help=(
            "install the review push guard's wiring for one harness instead of the "
            "commit-msg hook: dsh writes a hook bundle under ~/.config/contour/push-guard/, "
            "claude-code merges the rows into .claude/settings.json"
        ),
    )

    hook_guard = hook_actions.add_parser(
        "push-guard",
        help="count the pushes one request spends on a pull request's branch",
    )
    hook_guard.add_argument(
        "--event",
        help="the harness event the payload belongs to: prompt, pre or post",
    )
    hook_guard.add_argument(
        "--root",
        type=Path,
        default=argparse.SUPPRESS,
        help="the checkout to count for; defaults to the payload's own directory",
    )
    hook_actions.add_parser(
        "doctor",
        help="say whether the review push guard can work here, and whether events arrive",
    )

    archive = sub.add_parser("archive", help="mirror the default branch into a local directory")
    archive_actions = archive.add_subparsers(dest="archive_command", required=True)
    archive_sync = archive_actions.add_parser(
        "sync",
        help="clear the directory, then copy the branch in",
    )
    archive_sync.add_argument("--dry-run", action="store_true", help="report what would change")
    archive_actions.add_parser("status", help="compare the directory with the default branch")

    return parser


def _policy(root: Path, ref: str | None = None) -> dict | None:
    """Load the policy, printing a broken file instead of raising."""
    try:
        return _load(root, ref)[0]

    except PolicyError as error:
        print(f"contour: {error}", file=sys.stderr)
        return None


def _read_ref(root: Path, ref: str) -> dict | None:
    """Read the policy from a revision, or ``None`` when that revision has no policy file."""
    try:
        git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")

    except RuntimeError as error:
        raise PolicyError(f"unknown revision {ref!r}") from error

    try:
        text = git(root, "show", f"{ref}:{POLICY_RELATIVE.as_posix()}")

    except RuntimeError:
        return None

    try:
        return tomllib.loads(text)

    except tomllib.TOMLDecodeError as error:
        raise PolicyError(f"{ref}:{POLICY_RELATIVE}: {error}") from error


def _load(
    root: Path, ref: str | None = None
) -> tuple[dict, dict | None, bool]:
    """The policy, its raw document, and whether the working tree stood in for a missing one."""
    raw = read_raw(root) if ref is None else _read_ref(root, ref)
    adopted = False

    if ref is not None and raw is None:
        fallback = read_raw(root)

        if fallback is not None:
            print(
                f"warning: {ref} has no {POLICY_RELATIVE}; "
                "using the working tree for this adoption",
                file=sys.stderr,
            )
            raw = fallback
            adopted = True

    return build_policy(raw), raw, adopted


def _root(args: argparse.Namespace) -> Path | None:
    if args.root:
        return args.root.resolve()

    found = find_repo_root()
    if found is not None:
        return found

    # A policy in the current directory is authority enough, even outside git.
    if policy_path(Path.cwd()).is_file():
        return Path.cwd().resolve()

    return None


def _emit(
    violations: list[Violation],
    *,
    strict: bool,
    as_json: bool,
    root: Path,
    extra: dict | None = None,
    checked: int | None = None,
) -> int:
    errors = [item for item in violations if item.level == "error"]
    warnings = [item for item in violations if item.level == "warning"]
    notes = [item for item in violations if item.level == "note"]
    failed = bool(errors) or (strict and bool(warnings))

    if as_json:
        payload = {
            "ok": not failed,
            "root": str(root),
            "errors": len(errors),
            "warnings": len(warnings),
            "notes": len(notes),
            "violations": [item.__dict__ for item in violations],
        }
        if checked is not None:
            payload["checked"] = checked

        if extra:
            payload.update(extra)

        print(json.dumps(payload, indent=2))

    else:
        for item in violations:
            print(item.render())

        if checked is not None:
            print(f"checked {checked} commit(s)")

        if violations:
            summary = f"\n{len(errors)} error(s), {len(warnings)} warning(s)"
            if notes:
                summary += f", {len(notes)} note(s)"

            print(summary)

        else:
            print("no violations")

    return 1 if failed else 0


def cmd_init(args: argparse.Namespace) -> int:
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    if args.no_pr and (args.side in ("short-lived", "long-lived") or args.long_lived):
        print(
            "contour: --no-pr has no pull requests; drop --side and --long-lived",
            file=sys.stderr,
        )
        return 2

    if args.side == "long-lived" and not args.long_lived:
        print(
            "contour: --side long-lived needs at least one --long-lived NAME",
            file=sys.stderr,
        )
        return 2

    if args.only_skill and (args.only_policy or args.no_skill or args.stealth):
        print(
            "contour: --only-skill cannot be combined with --only-policy, --no-skill or --stealth",
            file=sys.stderr,
        )
        return 2

    shapes_policy = (
        args.default_branch,
        args.side,
        args.long_lived,
        args.method,
        args.direct,
        args.no_pr,
    )
    if args.only_skill and any(shapes_policy):
        print(
            "contour: --only-skill writes no policy; drop --default-branch, --side, "
            "--long-lived, --method, --direct and --no-pr",
            file=sys.stderr,
        )
        return 2

    if args.only_skill and not args.force:
        print(
            "contour: --only-skill needs --force, so a copy never mixes two versions",
            file=sys.stderr,
        )
        return 2

    skill_dirs = (SKILL_DIR, CLAUDE_SKILL_DIR)
    if args.only_skill and not any((root / path).is_dir() for path in skill_dirs):
        print(
            "contour: --only-skill found no repository skill copy to refresh; "
            "a plugin install is updated through its pin",
            file=sys.stderr,
        )
        return 2

    reports = init(
        root,
        default_branch=args.default_branch,
        side=args.side,
        long_lived=args.long_lived,
        method=args.method,
        direct=args.direct,
        no_pr=args.no_pr,
        stealth=args.stealth,
        force=args.force,
        with_skill=not (args.no_skill or args.only_policy or args.stealth),
        with_policy=not args.only_skill,
        only_existing_skills=args.only_skill,
        with_template=not (args.no_template or args.only_policy or args.only_skill or args.stealth),
        with_formats=not (args.only_policy or args.only_skill),
        with_agents=not (args.no_agents or args.only_policy or args.only_skill or args.stealth),
        dry_run=args.dry_run,
    )
    for report in reports:
        print(report.render())

    created = sum(1 for report in reports if report.action in ("created", "would create"))
    print(f"\n{created} file(s) created under {root}")
    updated = [
        report.path.relative_to(root).as_posix()
        for report in reports
        if report.action in ("updated", "would update")
    ]
    if updated:
        print(f"updated {len(updated)} existing file(s): " + ", ".join(updated))

    if not (args.dry_run or args.only_skill):
        print("next: edit .contour/policy.toml and .contour/FORMATS.md, then run `contour check`")

    if args.stealth:
        hide = next(
            (report for report in reports if report.path == root / GITIGNORE_FILE),
            None,
        )
        hidden = hide is not None and (
            hide.action in ("created", "would create")
            or "already ignores everything" in hide.detail
        )

        if hidden and args.dry_run:
            print(
                "stealth: .contour/ would be ignored by its own .gitignore and stay untracked"
            )

        elif hidden:
            print("stealth: .contour/ is ignored by its own .gitignore and stays untracked")

        else:
            reason = hide.detail if hide is not None else "no hide report"
            print(f"stealth: .contour/ is NOT hidden: {reason}")
            print(
                "stealth: add a `*` line to .contour/.gitignore, or untrack the "
                "folder; nothing was pushed"
            )

        print(
            "mirror the project's own conventions in the policy, and follow "
            "its disclosure rules for AI help"
        )

    return 0


def _check_policy(root: Path, args: argparse.Namespace) -> tuple[dict, dict | None] | None:
    """Load the policy for a check, printing what makes it unusable."""
    try:
        policy, raw, _ = _load(root, args.policy_ref)

    except PolicyError as error:
        print(f"contour: {error}", file=sys.stderr)
        return None

    if raw is None and args.policy_ref is None:
        print(
            f"contour: no policy at {policy_path(root)}; run `contour init` to create one",
            file=sys.stderr,
        )
        return None

    if raw is None:
        print(
            f"warning: {args.policy_ref} has no {POLICY_RELATIVE}; using built-in defaults",
            file=sys.stderr,
        )

    return policy, raw


def _policy_warnings(root: Path, policy: dict, raw: dict | None) -> list[Violation]:
    """Warnings about the file itself, before any commit is judged."""
    declared = (raw or {}).get("merges") or {}
    contoured = root / ".contour"
    found: list[Violation] = []

    if contoured.is_dir():
        entries = {entry.name for entry in contoured.iterdir()}

        if "formats.md" in entries:
            detail = (
                "FORMATS.md and formats.md both exist; merge them and remove the old one"
                if "FORMATS.md" in entries
                else "the file is now FORMATS.md; rename it (on a case-insensitive "
                "filesystem, git mv through a temporary name)"
            )
            found.append(Violation("warning", ".contour/formats.md", detail))

    if policy["merges"]["method"] == "squash" and "message_body_required" in declared:
        found.append(
            Violation(
                "warning",
                "merges.message_body_required",
                "does not shape the squash body, which follows prs.body_sections",
            )
        )

    if policy["merges"]["method"] == "rebase" and "message_subject" in declared:
        found.append(
            Violation(
                "warning",
                "merges.message_subject",
                'merges.message_subject has no effect under method = "rebase"',
            )
        )

    return found


def _message_findings(
    root: Path, args: argparse.Namespace, policy: dict
) -> tuple[list[Violation], int | None]:
    """Judge a message that has no commit yet; an exit code means it cannot be read."""
    if args.range and args.kind != "merge":
        print("contour: --range needs --message --as merge", file=sys.stderr)
        return [], 2

    if args.branch or args.commit or args.current:
        print(
            "contour: --message combines with none of --branch, --commit, --current",
            file=sys.stderr,
        )
        return [], 2

    if not args.kind:
        print("contour: --message needs --as commit, merge or pr", file=sys.stderr)
        return [], 2

    try:
        text = (
            sys.stdin.read()
            if args.message == "-"
            else Path(args.message).read_text(encoding="utf-8")
        )

    except OSError as error:
        print(f"contour: cannot read {args.message}: {error}", file=sys.stderr)
        return [], 2

    if args.kind == "commit":
        return check_commit(text, policy, is_merge=False), None

    if args.kind == "pr":
        lines = text.strip("\n").splitlines()
        title = lines[0].strip() if lines else ""
        body = "\n".join(lines[1:]).strip()

        return check_pr_text(title, body, policy), None

    if policy["merges"]["method"] == "rebase":
        print('contour: merges.method is "rebase"; there is no merge message', file=sys.stderr)
        return [], 2

    subject = text.strip("\n").splitlines()[0].strip() if text.strip() else ""
    authors = None

    if args.range:
        try:
            authors = range_authors(root, args.range)

        except RuntimeError as error:
            print(f"contour: cannot read {args.range}: {error}", file=sys.stderr)
            return [], 2

    return (
        check_merge_message(
            text, policy, sync=is_sync_merge(subject, policy), authors=authors
        ),
        None,
    )


def _revision_findings(
    root: Path, policy: dict, rev: str
) -> tuple[list[Violation], int | None, int | None]:
    """Judge one commit or a range; an exit code means the revision cannot be read."""
    if "..." in rev:
        print(
            "contour: --commit takes A..B, not A...B; pass merge-base(A,B)..B explicitly",
            file=sys.stderr,
        )
        return [], 2, None

    try:
        if ".." in rev:
            entries = range_commits(root, rev)
            found: list[Violation] = []
            references = default_refs(root, policy)

            for short, message, merged in entries:
                landed = on_default(root, short, references)
                hits = check_commit(message, policy, is_merge=merged, landed=landed)
                found.extend(replace(item, commit=short) for item in hits)

            return found, None, len(entries)

        message = commit_message(root, rev)
        found = check_commit(
            message,
            policy,
            is_merge=merge_commit(root, rev),
            landed=on_default(root, rev, default_refs(root, policy)),
        )

        return found, None, 1

    except RuntimeError as error:
        print(f"contour: cannot read {rev}: {error}", file=sys.stderr)

        if is_shallow(root):
            print(
                "contour: this clone is shallow, so the range base may be missing; "
                "in GitHub Actions set fetch-depth: 0 on actions/checkout",
                file=sys.stderr,
            )

        return [], 2, None


def _print_policy_hint(root: Path) -> None:
    """Say when a checkout carries no policy, since the guard is silent there."""
    hint = policy_missing_hint(root)

    if hint is not None:
        print(f"note: {hint}")


def cmd_hook(args: argparse.Namespace) -> int:
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    if args.hook_command == "install" and args.push_guard:
        try:
            target = install_push_guard(root, harness=args.push_guard)

        except HookError as error:
            print(f"contour: {error}", file=sys.stderr)
            return 2

        if args.push_guard == "dsh":
            print(f"push guard bundle written: {target}")
            print(f"next: dsh plugin --profile <name> add {shlex.quote(str(target))}")
            print(
                "the bundle lives outside any checkout (under ~/.config/contour/); "
                "install it on every machine that runs sessions"
            )
            print(
                f"the bridge is pinned at {DSH_BRIDGE_PIN}; a reinstall writes the same pin, "
                "so a newer DSH needs a Contour release carrying a newer pin, or a manual "
                f"edit of {target / 'package.json'}"
            )
            print("a reinstall overwrites a hand-edited package.json")

        else:
            print(f"push guard rows merged into {target}")
            print("second run adds nothing; remove the `contour hook push-guard` rows to opt out")

        _print_policy_hint(root)
        print("check it from inside a harness: contour hook doctor (exit 0 ready, 1 not ready)")
        return 0

    if args.hook_command == "install":
        try:
            target = install_hook(root, force=args.force)

        except HookError as error:
            print(f"contour: {error}", file=sys.stderr)
            return 2

        print(f"hook installed: {target}")
        print('it runs `contour check --message "$1" --as commit`; remove the file to opt out')
        return 0

    if args.hook_command == "doctor":
        return _hook_doctor(root)

    return 2


def _hook_doctor(root: Path) -> int:
    """Say what the guard needs here, and whether any event has arrived for this repository.

    Run it from inside a harness session, in the checkout it should guard: the call itself
    fires the harness's `PreToolUse` hook, so its own answer stamps the state, and an age of
    seconds means events arrive. Exit 0 means everything the guard needs is here; 1 names
    what is missing; 2 means the doctor could not run.
    """
    try:
        ready, checks, age, looked_in = doctor_report(root)

    except Exception as error:  # noqa: BLE001
        print(f"contour: the doctor could not run: {error}", file=sys.stderr)
        return 2

    for ok, finding in checks:
        print(f"{'ok  ' if ok else 'fail'}  {finding}")

    if age is None:
        print("no hook event has arrived for this repository's state yet")
        print(f"      looked in {looked_in}")
        print(
            "      a shell inside a sandbox can have a different TMPDIR from the hooks; "
            "run any command in a session and check again"
        )

    else:
        print(f"latest event: {age:.0f} second(s) ago")

    if not ready:
        return 1

    return 0


def _option_value(arguments: list[str], name: str) -> str | None:
    """The value of *name*, in either ``--name value`` or ``--name=value`` form.

    A form that is silently ignored turns the guard off, so both are read here rather than left to
    ``argparse``; a missing or valueless option is None and the caller decides.
    """
    for index, argument in enumerate(arguments):
        if argument == name:
            if index + 1 >= len(arguments):
                return None

            value = arguments[index + 1]

            return None if value.startswith("--") else value

        if argument.startswith(f"{name}="):
            return argument[len(name) + 1 :] or None

    return None


def cmd_push_guard(arguments: list[str]) -> int:
    """The hook's entry point: never exits non-zero, whatever the arguments are.

    ``argparse`` would exit 2 on a missing or unknown ``--event``, and a harness reads that as a
    block, so this subcommand parses its own two options and treats every problem as no answer.
    The answer, when the guard earns one, is one JSON object on stdout: the exit code is never
    the signal.
    """
    try:
        from .push_guard import run

        event_name = _option_value(arguments, "--event") or ""
        root_value = _option_value(arguments, "--root")
        root = Path(root_value).expanduser() if root_value else None

        try:
            payload = json.load(sys.stdin)

        except (json.JSONDecodeError, OSError):
            payload = {}

        if not isinstance(payload, dict):
            payload = {}

        decision = run(event_name, payload, root=root)

        if decision is not None:
            print(json.dumps(decision))

    except Exception:
        return 0

    return 0


def _hook_push_guard(arguments: list[str]) -> bool:
    """Whether *arguments* carry the subcommand, as the adjacent pair ``hook push-guard``.

    The two words somewhere else in the line, or as option values, must not turn the guard on: it
    would swallow the command it was passed to.
    """
    return any(
        arguments[index] == "hook" and arguments[index + 1] == "push-guard"
        for index in range(len(arguments) - 1)
    )


def skill_version_notice() -> str:
    """The one line a parsed check names, so a stale skill pin stops being silent.

    The CLI cannot see which skill an agent loaded, so this is a notice rather than a finding: an
    error would fail every run, CI included.
    """
    return (
        f"contour {__version__}: the loaded contour skill must be {__version__} or later; "
        "one without a version line is older. If yours is older, stop and ask the user to "
        "update it; do not run an update unprompted. The user can run contour init --only-skill "
        "--force for skills/contour copies in the repository (this overwrites them), and update "
        "any installed plugin pin."
    )


def cmd_check(args: argparse.Namespace) -> int:
    print(skill_version_notice(), file=sys.stderr)
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    loaded = _check_policy(root, args)
    if loaded is None:
        return 2

    policy, raw = loaded
    findings = validate(policy, raw)
    errors = [item for item in findings if item.level == "error"]

    if errors:
        for item in findings:
            print(item.render())

        warnings = [item for item in findings if item.level == "warning"]
        notes = [item for item in findings if item.level == "note"]
        summary = f"\n{len(errors)} error(s), {len(warnings)} warning(s)"
        if notes:
            summary += f", {len(notes)} note(s)"

        print(summary)
        return 2

    violations = findings + _policy_warnings(root, policy, raw)

    if args.kind and not args.message:
        print("contour: --as needs --message", file=sys.stderr)
        return 2

    if args.range and not args.message:
        print("contour: --range needs --message --as merge", file=sys.stderr)
        return 2

    if args.message:
        found, code = _message_findings(root, args, policy)

        if code is not None:
            return code

        violations.extend(found)

    branch = args.branch
    rev = args.commit
    checked: int | None = None
    unborn = args.current and not has_head(root)

    if args.new:
        if args.commit or args.message:
            print(
                "contour: --new combines with neither --commit nor --message",
                file=sys.stderr,
            )
            return 2

        rev = new_range(root, policy)

        if rev is None:
            print(
                f"contour: cannot resolve {policy['branch']['default']!r} or its remote; "
                "pass --commit A..B",
                file=sys.stderr,
            )
            return 2

    if args.current and not unborn:
        if branch is None:
            branch = current_branch(root)

        if rev is None:
            rev = "HEAD"

    elif unborn:
        checked = 0

    if branch:
        violations.extend(check_branch(branch, policy))

        if args.current and not unborn:
            violations.extend(align_state(root, policy, branch))

    if rev:
        found, code, checked = _revision_findings(root, policy, rev)

        if code is not None:
            return code

        violations.extend(found)

    if args.sync:
        violations.extend(sync_state(root, policy))

    return _emit(
        violations,
        strict=args.strict,
        as_json=args.json,
        root=root,
        extra={"policy": str(policy_path(root))},
        checked=checked,
    )


def cmd_show(args: argparse.Namespace) -> int:
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    try:
        policy, raw, adopted = _load(root, args.policy_ref)

    except PolicyError as error:
        print(f"contour: {error}", file=sys.stderr)
        return 2

    if args.policy_ref is not None and raw is None:
        print(
            f"warning: {args.policy_ref} has no {POLICY_RELATIVE}; using built-in defaults",
            file=sys.stderr,
        )

    findings = validate(policy, raw)
    errors = [item for item in findings if item.level == "error"]

    if errors:
        for item in findings:
            print(item.render(), file=sys.stderr)

        return 2

    # Both names report the limit in force in `--json`, so the object never contradicts itself: the
    # old key because README "Stability" promises the keys `--json` prints, the new one because it
    # is the name a reader should act on. The plain output lists the new name only.
    limit = review_push_limit(policy, raw)
    effective = dict(policy)
    effective["prs"] = {
        **policy["prs"],
        REVIEW_PUSH_KEY: limit,
        OLD_REVIEW_PUSH_KEY: limit,
    }
    listed = dict(policy)
    listed["prs"] = {
        key: value for key, value in effective["prs"].items() if key != OLD_REVIEW_PUSH_KEY
    }

    if args.json:
        payload = {
            "root": str(root),
            "policy": str(policy_path(root)),
            "declared": raw is not None,
            "effective": effective,
        }
        print(json.dumps(payload, indent=2))
        return 0

    source = (
        policy_path(root)
        if args.policy_ref is None
        else Path(f"{args.policy_ref}:{POLICY_RELATIVE.as_posix()}")
    )
    if adopted:
        suffix = " (missing; the working tree was used for this adoption)"

    else:
        suffix = "" if raw is not None else " (missing; defaults applied)"

    print(f"root:   {root}")
    print(f"policy: {source}{suffix}")
    print()
    for section, values in listed.items():
        if isinstance(values, dict):
            for key, value in values.items():
                print(f"{section}.{key} = {value}")

        else:
            print(f"{section} = {values}")

    return 0


def _render_plan(current: Plan) -> None:
    for change in current.changes:
        label = "conflict" if change.blocked else change.kind
        print(f"{label:<9} {change.path}")
        if change.conflict:
            print(f"          {change.conflict}")

    writable = len(current.writable)
    blocked = len(current.conflicts)
    base = current.base_commit[:12]
    print(f"\n{writable} change(s) to apply, {blocked} conflict(s), base {base}")


def _plan_payload(current: Plan) -> dict:
    return {
        "base_commit": current.base_commit,
        "changes": [
            {"path": change.path, "kind": change.kind, "conflict": change.conflict}
            for change in current.changes
        ],
        "conflicts": len(current.conflicts),
    }


def cmd_work(args: argparse.Namespace) -> int:
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    policy = _policy(root)
    if policy is None:
        return 2

    try:
        return _work_action(args, root, policy)

    except WorkError as error:
        print(f"contour: {error}", file=sys.stderr)
        return 2


def _start_workspace(args: argparse.Namespace, root: Path, policy: dict) -> int:
    target = start(root, policy, force=args.force)
    print(f"workspace ready: {target}")
    print("work only inside it; it has no .git, so `contour work apply` is how files land")
    return 0


def _show_plan(current: Plan, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(_plan_payload(current), indent=2))
        return

    _render_plan(current)


def _write_plan(root: Path, policy: dict, *, mirror: bool) -> Plan:
    applied = apply(root, policy, mirror=mirror)

    for change in applied.writable:
        print(f"{change.kind:<9} {change.path}")

    for change in applied.conflicts:
        print(f"skipped   {change.path}: {change.conflict}")

    print(f"\n{len(applied.writable)} applied, {len(applied.conflicts)} skipped")
    return applied


def _work_action(args: argparse.Namespace, root: Path, policy: dict) -> int:
    if args.work_command == "start":
        return _start_workspace(args, root, policy)

    if args.work_command == "discard":
        discard(root, policy)
        print("workspace removed; the repository was not touched")
        return 0

    if args.work_command == "status":
        _show_plan(plan(root, policy), as_json=args.json)
        return 0

    current = plan(root, policy, mirror=args.mirror)

    if not args.confirm:
        _show_plan(current, as_json=args.json)
        print("nothing written; re-run with --confirm once the user approves")
        return 3

    applied = _write_plan(root, policy, mirror=args.mirror)
    return 1 if applied.conflicts else 0


def cmd_archive(args: argparse.Namespace) -> int:
    root = _root(args)
    if root is None:
        print("contour: not inside a git repository; pass --root", file=sys.stderr)
        return 2

    policy = _policy(root)
    if policy is None:
        return 2

    try:
        return _archive_action(args, root, policy)

    except WorkError as error:
        print(f"contour: {error}", file=sys.stderr)
        return 2


def _archive_status(root: Path, policy: dict) -> int:
    current = archive_status(root, policy)
    print(f"archive: {current.target}")
    print(f"mirrors: {current.branch} @ {current.commit[:12]}")

    if current.clean:
        print("in sync")
        return 0

    print(f"{current.missing} missing, {current.modified} modified, {current.extra} extra")
    return 1


def _archive_sync(args: argparse.Namespace, root: Path, policy: dict) -> int:
    result = archive_sync(root, policy, dry_run=args.dry_run)
    verb = "would clear" if args.dry_run else "cleared"
    written = "would write" if args.dry_run else "wrote"

    print(f"{verb} {result.removed} entr(ies) in {result.target}")
    print(f"{written} {result.written} file(s) from {result.branch} @ {result.commit[:12]}")
    return 0


def _archive_action(args: argparse.Namespace, root: Path, policy: dict) -> int:
    if args.archive_command == "status":
        return _archive_status(root, policy)

    return _archive_sync(args, root, policy)


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)

    if not ({"-h", "--help"} & set(arguments)) and _hook_push_guard(arguments):
        return cmd_push_guard(arguments)

    parser = build_parser()
    args = parser.parse_args(arguments)
    handlers = {
        "init": cmd_init,
        "check": cmd_check,
        "show": cmd_show,
        "work": cmd_work,
        "archive": cmd_archive,
        "hook": cmd_hook,
    }
    try:
        return handlers[args.command](args)

    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 0

    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
