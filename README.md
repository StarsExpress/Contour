<p align="center">
  <picture>
    <source srcset="assets/logo.svg" type="image/svg+xml">
    <img src="assets/logo.png" alt="Contour" width="120">
  </picture>
</p>

<h1 align="center">Contour: Version Control Governance</h1>

<p align="center"><em>One file to govern a repository's version control without a gate: commits, pull requests, merges and branches. Read by agents, checked by CI.</em></p>

<p align="center">
  <a href="https://github.com/StarsExpress/Contour#install"><img src="https://img.shields.io/badge/DeepSeek%20Harness-plugin-5364F0?logo=deepseek&logoColor=white&labelColor=1F2328" alt="DeepSeek Harness plugin"></a>
  <a href="https://github.com/StarsExpress/Contour#install"><img src="https://img.shields.io/badge/Claude%20Code-plugin-D97757?logo=claude&logoColor=white&labelColor=1F2328" alt="Claude Code plugin"></a>
  <a href="https://github.com/StarsExpress/Contour#the-skill"><img src="https://img.shields.io/badge/AGENTS.md-supported-2EA043" alt="AGENTS.md supported"></a>
  <a href="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml"><img src="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-3776AB" alt="Python 3.11 to 3.14"></a>
  <a href="https://github.com/StarsExpress/Contour/releases"><img src="https://img.shields.io/badge/version-1.1.0-blue" alt="Version 1.1.0"></a>
</p>

<!-- The version badge moves with src/contour/__init__.py's __version__. -->

> *Contour, little by little, shapes a figure.*  
> *Commits, bit by bit, redraw its outline.*  
> *Merged pull requests, one after another, land on the branch.*

Every stage of a change lives in the same `.contour/policy.toml`:

| Stage of a change | Policy section | Declares | Checked by |
|---|---|---|---|
| Branch | `[branch]` | Trunk name, short- or long-lived work, naming, snapshots, temporary branches | `check --branch`, `check --current` |
| Commit | `[commits]`, `[add_period]` | Format, scope, required body, language, the agent signature | `check --commit`, `check --new`, `check --current` |
| Pull request | `[prs]` | Base, title, body sections, alignment, draft or ready, the agent signature | `check --message --as pr` |
| Merge | `[merges]` | Method, where, the landing message, who may land, squash co-authors | `check --message --as merge` |
| Sync | `[sync]` | Catch-up after a merge, branches left alone on purpose | `check --sync` |
| Workspace & archive | `[work]`, `[archive]` | Detached edits before review, record branches | `contour work status`, `contour archive status` |

Policy and skill are plain files, so any agent that reads `AGENTS.md`, `.agents/skills/` or
`.claude/skills/` can follow them; the DeepSeek Harness and Claude Code plugins only save the
installation. Pull-request and merge procedures use `gh` and assume GitHub; branch, commit and
sync checks work in any clone.

Contour states these decisions where agents read them, and `contour check` reports where a branch, a
commit or the policy departs from them. It never blocks an agent.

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

## Quickstart

1. Install a plugin from [Install](#install); no clone is needed.
2. Tell the agent: "set up Contour in this repository". It asks before writing, then copies the shared
   `.contour/policy.toml`, `.contour/FORMATS.md` and the pull-request template.
3. Edit the policy with the agent; `contour check --strict` from the package reports what still departs.

## Install

Three installs are supported, and nothing else. The package, the two plugins and `contour init`
do different jobs:

| You want | Use |
|---|---|
| `contour` command | Python package |
| Policy, the pull-request template and the skill copies in one repository | `contour init`, which needs the package |
| Just the policy for a project you do not own, ignored by its own `.gitignore` | `contour init --stealth`, which needs the package |
| Skill in every repository, without `init` | DeepSeek Harness plugin or Claude Code plugin |
| Command everywhere and the skill everywhere | Package and one plugin |

**As a Python package** — pinned to a tag, so rules change only when you decide. Either `uv` or `pip` works:

```bash
# With uv:
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.1.0"
# Or with pip:
pip install "contour @ git+https://github.com/StarsExpress/Contour@v1.1.0"
```

> [!WARNING]
> Do not `pip install contour` from PyPI: that name belongs to an unrelated project.

**As a DeepSeek Harness plugin** — the skill, globally, without cloning this repository:

```text
# Pin a tag (easy to read):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#v1.1.0&path:/plugin"

# Pin a commit (cannot move):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#<full-40-char-sha>&path:/plugin"
```

Replace the tag or the full commit hash with the release you want. pnpm reads the `plugin/` subdirectory
from its own store, so `git` must be on `PATH`, but no clone or `cd` is needed and nothing is written
into the repository you are working in.

**As a Claude Code plugin** — the same skill, through the marketplace manifest at the repository root.
Type these inside Claude Code, not in a shell:

```text
/plugin marketplace add StarsExpress/Contour
/plugin install contour@contour
```

> [!IMPORTANT]
> A plugin registers the skill and writes nothing into a repository. The policy, `.contour/FORMATS.md`
> and the pull-request template come from `contour init` in the package, or from the skill's fallback,
> which copies the shared scaffold after the user agrees.

## Use

From a repository root:

```bash
contour init                      # Policy + formats + skill + PR template + AGENTS/CLAUDE pointers.
contour init --no-pr              # No pull requests: commit straight to the trunk.
contour init --only-policy        # Policy only, for a repository that keeps its own files.
contour check                     # Validate the policy file.
contour check --branch feat/x     # Validate a branch name.

contour check --current           # Current branch and HEAD commit.
contour check --new               # Commits this branch has that the default branch lacks.
# Every commit in the range, oldest first.
contour check --commit origin/main..HEAD --strict

contour check --sync              # Long-lived branches can fast-forward to the trunk.
contour check --message draft.txt --as commit   # A message with no commit yet.
contour show --json               # Effective policy, defaults resolved.
contour hook install              # Opt in: check the message before a commit exists.
```

In CI, fetch the full history (`fetch-depth: 0` in GitHub Actions); with a shallow clone the base
is missing and the command exits 2.

The command prints one line per finding, then a summary:

```text
error: commit.subject: 78 characters exceeds subject_max 72

1 error(s), 0 warning(s)
```

For a range, every finding starts with the short hash of the commit it belongs to
(`a1b2c3d: error: ...`), and a `checked N commit(s)` line follows the findings.

| Exit code | Meaning |
|---|---|
| 0 | Clean |
| 1 | Violations |
| 2 | Checks could not run: no repository, no readable policy, or a policy that cannot be used |
| 3 | A write that needs `--confirm` was asked for without it |

Exit code 2 is not a clean result. `--strict` promotes warnings, and that is the documented tightening
step; start without it and turn it on once the repository is clean. A `note:` line is informational:
`--strict` never promotes it, and it does not change the exit code.

### How a change lands

Two switches in `[commits]` decide which paths may put a change on the trunk:

| `allow_direct_to_default` | `allow_pr_to_default` | Who may land |
|---|---|---|
| `false` (default) | `true` (default) | Pull requests only: a side branch must exist |
| `true` | `true` | Both direct commits and pull requests |
| `true` | `false` | Direct commits only: a trunk-only repository |
| `false` | `false` | Neither, which `contour check` rejects as an error|

```toml
# Commit straight to main and never open a pull request for it.
[branch]
side = "none"

[commits]
allow_direct_to_default = true
allow_pr_to_default = false
```

`contour init --direct` only flips `allow_direct_to_default`; the side and pull-request settings stay
as given. Under `merges.method = "squash"` with a long-lived branch, `sync.after_merge = "reset"`
points the branch at the trunk after the squash, because a squash makes a fast-forward impossible;
`contour init --method squash --side long-lived ...` writes it for you. Run `contour check --current` on the trunk to confirm the policy agrees with where you are.

### In CI

A pull-request job can judge only what the pull request adds, and read the policy from the base commit
so the branch cannot relax the rule it is judged by:

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- run: |
    printf '%s\n\n%s\n' "$PR_TITLE" "$PR_BODY" > pr.txt
    contour check --policy-ref "$BASE_SHA" --commit "$BASE_SHA..$HEAD_SHA" --strict
    contour check --policy-ref "$BASE_SHA" --branch "$HEAD_REF" --strict
    contour check --policy-ref "$BASE_SHA" --message pr.txt --as pr --strict
  env:
    BASE_SHA: ${{ github.event.pull_request.base.sha }}
    HEAD_SHA: ${{ github.event.pull_request.head.sha }}
    HEAD_REF: ${{ github.head_ref }}
    PR_TITLE: ${{ github.event.pull_request.title }}
    PR_BODY: ${{ github.event.pull_request.body }}
```

If the base commit has no `.contour/policy.toml` yet, `--policy-ref` uses the working tree's policy
for that one adoption pull request, with a warning, so the pull request that adds the policy is judged
by it. When neither side has a policy it uses the built-in defaults; from the second pull request the
base is the authority.

`fetch-depth: 0` is what makes the base commit readable; the title and body go through `env`, never
pasted into a `run:` line, because a pull request title is attacker-controlled text. From a source
checkout, prefix each command with `PYTHONPATH=src`. `.github/workflows/ci.yml` runs this recipe on
every pull request.

### Where an agent works

`work.mode` chooses the surface:

- **`in-repo`** (default) — the agent edits tracked files. Git sees every write.
- **`detached`** — `contour work start` unpacks the base commit into `work.dir` with no `.git`;
  `contour work apply --confirm` copies it back, skipping any file the human changed since the base.
  `contour work status` is the review surface, and `contour work discard` throws the copy away.
  `contour work start` keeps `work.dir` out of `git status` through the clone's `.git/info/exclude`,
  and it clears the directory only when it is empty or already carries Contour's marker.

### Keeping an archive

`archive.enabled = true` asks for a plain copy of `branch.default` in `archive.dir`, refreshed on the
events named by `archive.events` (`commit`, `pr_open`, `pr_merge`). `contour archive sync` clears the
directory and writes the branch over it; `contour archive status` compares the copy with the branch and
exits 1 on drift. A sync refuses to clear a filesystem root, a home directory or a parent of one, or a
directory that contains the repository, anything inside `.git`, and any directory that is not empty
unless Contour wrote its `.contour-managed` marker there. Point `archive.dir` at a directory of its own.

## Configure

Settings live in `.contour/policy.toml` at the repository root. Every key is optional; `contour show`
prints the merged result, and `contour check` reports what is invalid — an unknown key is an error, not
a silent default.

| Key | Default | Meaning |
|---|---|---|
| `branch.default` | `main` | The trunk branch name. Repositories name this differently; never assume it. |
| `branch.side` | `short-lived` | One branch per change, deleted after merge; `long-lived` for branches that persist; `none` for a trunk-only repository. |
| `branch.temporary` | `allow` | `allow` or `forbid` a branch outside `long_lived` when `side = long-lived`. |
| `branch.snapshots` | `[]` | Branches kept as records; commits, pull requests and a pull-request base are refused, and one is never deleted. |
| `branch.remote` | `origin` | The remote the sync check compares against. |
| `branch.long_lived` | `[]` | The long-lived branches agents work on (`["dev"]`). Required with `side = "long-lived"`. |
| `commits.format` | `conventional` | `<type>(<scope>): <summary>`, or `free` for length only. |
| `commits.body_required` | `["why", "verification"]` | Sections the body must contain; extra sections are allowed. |
| `commits.agent_coauthor` | `allow` | `allow` (only listed emails), `require` (one of them) or `forbid` (none); `commits.agents` lists the agent emails. |
| `prs.agent_coauthor` | `allow` | The same rule for the pull-request body, independent of the commit rule. |
| `merges.agent_coauthor` | `allow` | The same rule for the merge or squash landing message; sync merges are exempt. |
| `merges.coauthors` | `allow` | `allow`, `require` or `forbid` co-author lines in a squash landing message. |
| `commits.scope` | `allow` | `allow`, `require` or `forbid`; whether a conventional subject carries `(scope)`. |
| `prs.scope` | `allow` | The same three-way rule for the pull-request title, independent of the commit rule. |
| `prs.align` | `require` | Whether `check --current` requires the branch to contain `<remote>/<default>`. |
| `prs.draft` | `allow` | `require` opens the pull request as a draft, `forbid` opens it ready; the agent never marks it ready. |
| `add_period.commit_subject` | `"allow"` | `allow`, `forbid` or `require`; the same table covers `merge_subject`, `title`, `pr_paragraph`, `pr_quote` and `pr_bullet`. |
| `commits.allow_direct_to_default` | `false` | Whether commits may land on the trunk without a side branch. |
| `commits.allow_pr_to_default` | `true` | Whether pull requests may target the trunk; at least one of the two must be true. |
| `prs.body_sections` | `["why", "what", "verification", "risk"]` | Headings for the generated pull-request template; any lowercase label works. |
| `merges.method` / `merges.where` | `merge` / `github` | How a change lands, and where. |
| `merges.message_subject` | `Merge branch '{source}' into {target}` (squash: `{title}`) | Landing subject; `{source}`, `{target}`, `{pr_number}`, `{title}`. |
| `merges.agent_may_merge` | `"never"` | `never`, `on_request` (only the pull request the user names), or `always`. |
| `sync.after_merge` | `"fast-forward"` | After a merge, fast-forward the long-lived branch to the trunk's new head. |
| `work.mode` | `in-repo` | `in-repo`, or `detached` with `work.dir`. |
| `archive.enabled` | `false` | Mirror the trunk into `archive.dir`. |

`contour init --side long-lived --long-lived dev` writes a policy with a long-lived branch; without
`--long-lived` it exits 2 and writes nothing. `contour init --direct` only sets
`allow_direct_to_default = true` and leaves the side and pull-request settings alone. `merges.message_subject` accepts `{pr_number}`, so
`Merge PR #{pr_number} into {target}.` is a valid template as well as the branch form.

A literal brace in `merges.message_subject` is written `{{` or `}}`; a single unmatched brace is an
error. The full field list, with every default, ships with the skill as `references/POLICY.md`; the same
defaults as a copyable file ship as `references/policy.toml`.

## The skill

1. `contour init` writes `.agents/skills/contour/` and `.claude/skills/contour/` (with a block in
`AGENTS.md` and `CLAUDE.md`).
2. The skill tells an agent to read this repository's `.contour/policy.toml` before the first commit.
3. The starting `.contour/FORMATS.md` which `init` writes — that file holds the repository's own worked examples and wins over the shipped ones. Nothing is carried over from another repository or an earlier session.

An existing `AGENTS.md` or `CLAUDE.md` keeps its text; `init` only appends a marked block between
`<!-- contour:begin -->` and `<!-- contour:end -->`, and its report names every existing file it changed
(`--no-agents` skips both).

> [!IMPORTANT]
> **Why a skill and not a hook: different questions answered.**
> - A hook:
>   - Says whether the last attempt was right.
>   - It therefore runs after the fact.
>   - Sees the command an agent already assembled, **and has to infer the message from it.**
>
> - A skill:
>   - States the rules and how to follow them.
>   - It is therefore read before the agent acts.
>   - Rules are present while the commit subject, the pull-request title and body, or the merge
>     message is being written: **decisions happen here.**
>
> Git hands a hook the message through `commit-msg` when it writes a commit, a local merge included;
> a pull-request title and body have no such channel, and reading them out of `gh` arguments is the
> fragile part.
>
> **So Contour's product is a skill, and the hook stays a supplement:** it catches what the skill
> can't reach — an agent that forgot, or a context that was compacted — and hook speaks only when it can
> judge reliably. `contour hook install` is that supplement, and it is opt-in.

The two rules agents get wrong most often:

- **`long-lived`** means work on a branch named in `branch.long_lived` (the one the user names, when
  several are listed); do not invent another long-lived branch. A branch following `branch.naming` is
  opened only when the user asks for a temporary one.
- **`agent_may_merge = "on_request"`** means stop at the ready pull request. Merge only the pull request
  the user names and explicitly asks for; never merge a different one, never merge unasked.

## Development

```bash
python3 scripts/check.py          # Everything CI runs.
python3 scripts/check.py --fast   # What the mid-turn hook runs.
```

How this repository is organized, the commands worth running, and the rules a change must not break
live in [`runbook/`](runbook/README.md); `AGENTS.md` is the entry point.

## Layout

| Path | What it is |
|---|---|
| `src/contour/` | Product: policy model, checks, scaffold, workspace, archive, CLI |
| `skills/contour/` | Canonical skill text; three generated copies mirror it |
| `plugin/` | DeepSeek Harness bundle that registers the skill globally |
| `assets/` | The vector logo and its PNG fallback; the plugin icon is under `.claude-plugin/` |
| `.claude-plugin/` | Claude Code plugin and marketplace manifests |
| `commands/` | Claude Code slash commands, such as `/contour-init` |
| `runbook/` | How this repository works, read on demand |
| `tools/gate/` | This repository's own PostToolUse loop and Stop gate; never ships |
| `tests/` | Unit suite, one page per script in `runbook/tests/` |

## Design notes

- **One authority, two views.** The policy states parameters; the skill states procedure. Neither
  restates the other, so changing a repository's convention never means rewriting a skill.
- **The product is not a gate.** Blocking an agent mid-task teaches it nothing and strands work. The
  rules are stated where an agent reaches for them, and `check` lets a human or CI hold the line after.
  This repository gates its *own* code with `tools/gate/`; that gate never runs `contour check`.
- **Fail soft without a policy, fail loud with a broken one.** No policy means documented defaults and a
  single mention; a malformed policy means exit 2, because guessing is worse than stopping.
- **No contradictory knobs.** Branch disposal follows `branch.side` rather than a separate
  `delete_after_merge`, because two fields describing one fact eventually disagree.

## Stability

Contour promises these interfaces from 1.0.0 on:

| Interface | Promise |
| --- | --- |
| Policy keys | Every key documented in the skill's `references/POLICY.md`, with the values it lists, stays. A minor release may add a key; removing or renaming one needs a major. |
| CLI | `init`, `check`, `show`, `work` and `archive`, with the flags the README documents. A minor release may add a flag; removing or renaming one needs a major. |
| Exit codes | `0` clean, `1` violations, `2` cannot run, `3` a write that needs `--confirm`. |
| `--json` | The keys of the object a command prints. A minor release may add a key; removing or renaming one needs a major. |

Version numbers follow semver. A removal or a change of meaning starts with a deprecation warning in a
minor release and lands no earlier than the next major. `CHANGELOG.md` records every release.

## License

[MIT.](LICENSE)
