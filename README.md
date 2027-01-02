<p align="center">
  <picture>
    <source srcset="assets/logo.svg" type="image/svg+xml">
    <img src="assets/logo.png" alt="Contour" width="120">
  </picture>
</p>

<h1 align="center">Contour: Version Control Governance</h1>

<p align="center"><em>One file to govern a repository's version control: commits, pull requests, merges, branches, and code review follow-ups. Read by agents, checked by CI, and one refusal a wired harness hook makes.</em></p>

<p align="center">
  <a href="https://starsexpress.github.io/Contour/"><img src="https://img.shields.io/badge/docs-site-4EC5B1" alt="Documentation site"></a>
  <a href="https://starsexpress.github.io/Contour/install.html#deepseek-harness-plugin"><img src="https://img.shields.io/badge/DeepSeek%20Harness-plugin-5364F0?logo=deepseek&logoColor=white&labelColor=1F2328" alt="DeepSeek Harness plugin"></a>
  <a href="https://starsexpress.github.io/Contour/install.html#claude-code-plugin"><img src="https://img.shields.io/badge/Claude%20Code-plugin-D97757?logo=claude&logoColor=white&labelColor=1F2328" alt="Claude Code plugin"></a>
  <a href="https://github.com/StarsExpress/Contour#the-skill"><img src="https://img.shields.io/badge/AGENTS.md-supported-2EA043" alt="AGENTS.md supported"></a>
  <a href="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml"><img src="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-3776AB" alt="Python 3.11 to 3.14"></a>
  <a href="https://github.com/StarsExpress/Contour/releases"><img src="https://img.shields.io/badge/version-1.5.0-blue" alt="Version 1.5.0"></a>
</p>

<!-- The version badge moves with src/contour/__init__.py's __version__. -->

> *Contour, little by little, shapes a figure.*  
> *Commits, bit by bit, redraw its outline.*  
> *Merged pull requests, one after another, land on the branch.*

**New in 1.5.0:** `prs.max_pushes_per_request` (default `1`) bounds the pushes one request may spend
on an open pull request — every push that brings new commits of the branch's own counts, whether or
not it answers a review — `prs.single_attempted_address_max_steps` remains a note until v2.0.0, and a landed
squash commit is read by the commit rules with its ` (#<n>)` suffix dropped and `###` headings accepted.

Every stage of a change lives in the same `.contour/policy.toml`:

| Stage of a change | Policy section | Declares | Checked by |
|---|---|---|---|
| Branch | `[branch]` | Trunk name, short- or long-lived work, naming, snapshots, temporary branches | `check --branch`, `check --current` |
| Commit | `[commits]`, `[add_period]` | Format, scope, required body, language, the agent signature | `check --commit`, `check --new`, `check --current` |
| Pull request | `[prs]` | Base, title, body sections, alignment, draft or ready, the agent signature | `check --message --as pr` |
| Merge | `[merges]` | Method, where, the landing message, who may land, squash co-authors | `check --message --as merge` |
| Sync | `[sync]` | Catch-up after a merge, branches left alone on purpose | `check --sync` |
| Workspace & archive | `[work]`, `[archive]` | Detached edits before review, record branches | `contour work status`, `contour archive status` |
| Code review | `[prs]` | Whether an agent addresses review findings, and how many pushes of the branch's own new commits one request may spend | `contour show` (advisory; the count is denied past the limit where `contour hook push-guard` is wired) |

Policy and skill are plain files, so any agent that reads `AGENTS.md`, `.agents/skills/` or
`.claude/skills/` can follow them; the DeepSeek Harness and Claude Code plugins only save the
installation. Pull-request and merge procedures use `gh` and assume GitHub; branch, commit and
sync checks work in any clone.

> [!NOTE]
> **Three readers, one file.** A human before opening a pull request, `contour check` in CI and the
> `contour` skill before an agent's first commit read the same TOML, so they cannot disagree. A linter
> checks a message; it cannot say what this repository calls its trunk, which sections a pull request
> must carry, how a merge lands, or whether an agent may press Merge.

Contour is used in [Primer](https://github.com/StarsExpress/Primer),
[Blusher](https://github.com/StarsExpress/Blusher), [Eyeliner](https://github.com/StarsExpress/Eyeliner),
[LinesShines](https://github.com/StarsExpress/LinesShines) and
[Faraway's Way](https://github.com/StarsExpress/Faraway-s-Way) — every combination of short- or
long-lived branches with merge or squash.

A policy, and what `check` says about it:

```toml
[commits]
agents = ["noreply@deepseek.com"]
agent_coauthor = "require"

[prs]
agent_coauthor = "require"
body_sections = ["why", "what", "verification", "risk"]
```

```text
$ contour check --message pr.md --as pr
error: prs.body: missing required section "risk"
error: prs.agent_coauthor: missing a "Co-authored-by:" line for one of the listed agents

2 error(s), 0 warning(s)
```

## Stealth mode: a repository you do not own

Follow a project's conventions without adding a tracked file to it. From your clone:

```console
$ contour init --stealth
$ git status --porcelain
$
```

Only `.contour/` is written, and its own `.gitignore` hides it: no pull-request template, no skill
copy, no pointer block, nothing under `.git/`. The full route — what to match, the disclosure note and
the good-to-know table — lives on the
[Stealth mode page](https://starsexpress.github.io/Contour/stealth.html).

## Install

```bash
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

> [!WARNING]
> Do not `pip install contour` from PyPI: that name belongs to an unrelated project.

Please visit [Install page](https://starsexpress.github.io/Contour/install.html) of [Contour's documentation site](https://starsexpress.github.io/Contour/) for:
- `pip` variant.
- DeepSeek Harness plugin.
- Claude Code plugin.
- What to do after installing a plugin.

## Quick start

From a repository root:

```bash
contour init           # Policy + formats + skill + PR template + AGENTS/CLAUDE pointers.

# Edit `.contour/policy.toml` until it matches how the repository really works.
contour check          # Validate the policy file.

# The default policy refuses work on the trunk, so switch to a side branch and commit there.
git switch -c feat/try-contour
git add .  # Review `git status` first: this stages everything.
git commit -m "chore: adopted contour" -m "Why: record how changes are made here." -m "Verification: contour check passed."
contour check --current  # Judges the branch and its newest commit.
```

Start without `--strict`, gate CI with it once the repository is clean, and read what each exit code
means on the [CLI page](https://starsexpress.github.io/Contour/cli.html).

## Documentation

[Contour's documentation site](https://starsexpress.github.io/Contour/) carries the user guides; their
sources live in `docs/`, which the package does not carry, and the site deploys on a release tag. The
same pull request that changes behavior edits the page. `runbook/` stays for contributors.

| Page | What it covers |
|---|---|
| [Getting Started](https://starsexpress.github.io/Contour/getting-started.html) | The first run: `init`, edit the policy, `check`. |
| [Install](https://starsexpress.github.io/Contour/install.html) | All three installs. |
| [Stealth mode](https://starsexpress.github.io/Contour/stealth.html) | Conventions for a repository you do not own, with no tracked file. |
| [Hooks](https://starsexpress.github.io/Contour/hooks.html) | The review push guard: when it refuses, the wiring per harness, and its known limits. |
| [CLI](https://starsexpress.github.io/Contour/cli.html) | Every command, the exit codes, `--strict`, the version notice. |
| [Landing and CI](https://starsexpress.github.io/Contour/landing-and-ci.html) | How a change lands, and the CI example. |
| [Workspace and archive](https://starsexpress.github.io/Contour/workspace-and-archive.html) | Detached mode and the archive, with the warning that `archive sync` clears its directory. |
| [Configure](https://starsexpress.github.io/Contour/configure.html) | The common keys and the `init` variants. |
| [Advanced configuration](https://starsexpress.github.io/Contour/advanced-configuration.html) | The other keys, grouped by what you are deciding. |
| [Policy](https://starsexpress.github.io/Contour/policy.html) | Every field, its default, and what it constrains. |
| [Upgrading](https://starsexpress.github.io/Contour/upgrading.html) | Moving from 1.4.0 or 1.5.0. |

## The skill

`contour init` writes `.agents/skills/contour/` and `.claude/skills/contour/`, plus a marked block in
`AGENTS.md` and `CLAUDE.md` (`--no-agents` skips both; an existing file keeps its text and gets the
block appended). To refresh a stale copy the repository already has, run `contour init --only-skill --force`,
which rewrites the `skills/contour/` folders that exist and nothing else; `--force` alone also overwrites
`.contour/policy.toml`. Do this even when a plugin is installed, and move its pin too: a repository copy
can take precedence over the plugin's skill. A plugin-only or stealth setup has no copy to refresh. The skill tells an agent to read `.contour/policy.toml` before the first commit, then
the repository's `.contour/FORMATS.md`, which holds its own worked examples and wins over the shipped
ones.

Contour's product is a skill, not a hook: a hook runs after the fact and has to infer the message from
the command it sees, while a skill states the rules before the agent acts. `contour hook install` is
the opt-in supplement for the commit a skill cannot reach, and `--push-guard {dsh,claude-code}` wires
the review push guard into a harness the same opt-in way; `contour hook doctor` tells a session
whether the guard can work where it runs. The guard itself needs Contour 1.6.0 or later — 1.5.0
counts nothing — and the [Hooks page](https://starsexpress.github.io/Contour/hooks.html) has the
wiring, its reach per harness and its known limits.

## Development

Contributors: how this repository is organized and what to run live in [`runbook/`](runbook/README.md),
entered through `AGENTS.md`; `python3 scripts/check.py --fast` is the mid-turn check.

## Design notes

- **One authority, two views.** The policy states parameters; the skill states procedure. Neither
  restates the other, so changing a repository's convention never means rewriting a skill.
- **The product is not a general gate.** Blocking an agent mid-task teaches it nothing and strands
  work, so the rules are stated where an agent reaches for them, and `check` lets a human or CI hold
  the line after. Inside the agent harness the one refusal the product makes is
  `contour hook push-guard`: past `prs.max_pushes_per_request`, it denies a push before the command
  runs, and only where the hook is wired. The other refusal is opt-in at the Git level: the
  `commit-msg` hook from `contour hook install` rejects a message that breaks the policy before the
  commit exists. This repository gates its *own* code with `tools/gate/`; that gate never runs
  `contour check`.
- **Fail soft without a policy, fail loud with a broken one.** No policy means documented defaults and a
  single mention; a malformed policy means exit 2, because guessing is worse than stopping.
- **No contradictory knobs.** Branch disposal follows `branch.side` rather than a separate
  `delete_after_merge`, because two fields describing one fact eventually disagree.

## Stability

Contour promises these interfaces from 1.0.0 on:

| Interface | Promise |
| --- | --- |
| Policy keys | Every key documented in the skill's `references/POLICY.md`, with the values it lists, stays. A minor release may add a key; removing or renaming one needs a major. |
| CLI | `init`, `check`, `show`, `work` and `archive`, with the flags this README and the [documentation site](https://starsexpress.github.io/Contour/) document. A minor release may add a flag; removing or renaming one needs a major. |
| Exit codes | `0` clean, `1` violations, `2` cannot run, `3` a write that needs `--confirm`. |
| `--json` | The keys of the object a command prints. A minor release may add a key; removing or renaming one needs a major. |

Version numbers follow semver. A removal or a change of meaning starts with a deprecation notice in a
minor release and lands no earlier than the next major. `CHANGELOG.md` records every release.

Three exceptions are recorded, approved by the owner. In 1.3.1, `prs.agent_may_address_review = "always"`
narrowed what it acts on in a patch release, without the deprecation step, as security hardening. The
review push limit's default moves from `5` to `1` and its count from fixes to pushes without that step,
because the old default allowed the review loop the key name promised to stop; the rename itself keeps
the usual path, `prs.single_attempted_address_max_steps` still working with a deprecation notice until
it is removed no earlier than v2.0.0. In 1.6.0 the same limit's count changes again
without that step. 1.5.0 counted the pushes made to answer a review. 1.6.0 counts every push after
the pull request is open that brings new commits of the branch's own, whether or not it answers a
review, so some pushes that counted are now free and some that were free now count. Any next message
from the user, a question included, resets the count.

## License

[MIT.](LICENSE)
