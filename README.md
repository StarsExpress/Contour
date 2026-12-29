<p align="center">
  <picture>
    <source srcset="assets/logo.svg" type="image/svg+xml">
    <img src="assets/logo.png" alt="Contour" width="120">
  </picture>
</p>

<h1 align="center">Contour: Version Control Governance</h1>

<p align="center"><em>One file to govern a repository's version control without a gate: commits, pull requests, merges, branches, and code review follow-ups. Read by agents, checked by CI.</em></p>

<p align="center">
  <a href="https://github.com/StarsExpress/Contour#install"><img src="https://img.shields.io/badge/DeepSeek%20Harness-plugin-5364F0?logo=deepseek&logoColor=white&labelColor=1F2328" alt="DeepSeek Harness plugin"></a>
  <a href="https://github.com/StarsExpress/Contour#install"><img src="https://img.shields.io/badge/Claude%20Code-plugin-D97757?logo=claude&logoColor=white&labelColor=1F2328" alt="Claude Code plugin"></a>
  <a href="https://github.com/StarsExpress/Contour#the-skill"><img src="https://img.shields.io/badge/AGENTS.md-supported-2EA043" alt="AGENTS.md supported"></a>
  <a href="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml"><img src="https://github.com/StarsExpress/Contour/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-3776AB" alt="Python 3.11 to 3.14"></a>
  <a href="https://github.com/StarsExpress/Contour/releases"><img src="https://img.shields.io/badge/version-1.5.0-blue" alt="Version 1.5.0"></a>
  <a href="https://starsexpress.github.io/Contour/"><img src="https://img.shields.io/badge/docs-site-4EC5B1" alt="Documentation site"></a>
</p>

<!-- The version badge moves with src/contour/__init__.py's __version__. -->

> *Contour, little by little, shapes a figure.*  
> *Commits, bit by bit, redraw its outline.*  
> *Merged pull requests, one after another, land on the branch.*

**New in 1.5.0:** `prs.max_pushes_per_request` (default `1`) bounds the pushes one request may spend
answering reviews, `prs.single_attempted_address_max_steps` remains a note until v2.0.0, and a landed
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
| Code review | `[prs]` | Whether an agent addresses review findings, and how many fix-and-push steps one request may take | `contour show` (advisory; not gated) |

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

```text
.contour/
├── .gitignore     # "*": the folder ignores itself.
├── policy.toml    # The project's conventions, as you describe them.
└── FORMATS.md     # Worked examples.
```

No pull-request template, no skill copy, no `AGENTS.md` or `CLAUDE.md` block, and nothing under `.git/`.

1. **Install a plugin** ([Install](#install)). Stealth writes no pointer into the repository, so the
   globally installed skill is what tells your agent to read the policy.
2. **Match the project.** The starting policy holds Contour's defaults, not theirs. Ask your agent:
   "Edit `.contour/policy.toml` to match this project's `CONTRIBUTING.md`, pull-request template and
   recent history."
3. **Check your own work** with `contour check --current`. Their CI never sees your policy.

> [!IMPORTANT]
> Stealth keeps Contour's files out of the project. It does not replace the project's disclosure rules
> for AI help. Follow them.

| Good to know | |
|---|---|
| New clone or `git worktree` | Starts without `.contour/`: run `init --stealth` again, or copy the folder |
| `git clean -x` | Deletes `.contour/`, your edits included |
| `git add -f` | Still stages the files |
| Project already tracks `.contour/` | Nothing can be hidden; the command says `NOT hidden` |
| `.contour/.gitignore` already exists | It is kept; if it does not contain `*`, the command says `NOT hidden` |

## Install

Three installs are supported, and nothing else. The package is the CLI and the checker; the plugins
register the skill globally. A plugin writes nothing into a repository: the policy, `.contour/FORMATS.md`
and the pull-request template come from `contour init`, or from the skill's fallback, which copies the
shared scaffold after the user agrees.

**As a Python package** — pinned to a tag, so rules change only when you decide:

```bash
# With uv:
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
# Or with pip:
pip install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

> [!WARNING]
> Do not `pip install contour` from PyPI: that name belongs to an unrelated project.

**As a DeepSeek Harness plugin** — the skill, globally, without cloning this repository:

```text
# Pin a tag (easy to read):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#v1.5.0&path:/plugin"

# Pin a commit (cannot move):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#<full-40-char-sha>&path:/plugin"
```

Replace the tag or the full commit hash with the release you want. pnpm reads the `plugin/` subdirectory
from its own store, so `git` must be on `PATH`, but no clone or `cd` is needed.

**As a Claude Code plugin** — the same skill, through the marketplace manifest at the repository root.
Type these inside Claude Code, not in a shell:

```text
/plugin marketplace add StarsExpress/Contour
/plugin install contour@contour
```

After installing a plugin, tell your agent "set up Contour in this repository": it asks before writing,
copies the shared `.contour/policy.toml`, `.contour/FORMATS.md` and pull-request template, then you edit
the policy together and `contour check --strict` reports what still departs.

## Use

From a repository root:

```bash
contour init                      # Policy + formats + skill + PR template + AGENTS/CLAUDE pointers.
contour init --no-pr              # No pull requests: commit straight to the trunk.
contour init --only-policy        # Policy only, for a repository that keeps its own files.
contour init --only-skill --force # Refresh the repository skill copies, nothing else.
contour init --stealth            # Only .contour/, ignored by its own .gitignore; for projects you don't own.
contour check                     # Validate the policy file.
contour check --branch feat/x     # Validate a branch name.
contour check --current           # Current branch and HEAD commit.
contour check --new               # Commits this branch has that the default branch lacks.
contour check --commit origin/main..HEAD --strict   # Every commit in the range, oldest first.
contour check --sync              # Long-lived branches can fast-forward to the trunk.
contour check --message draft.txt --as commit       # A message with no commit yet.
contour show --json               # Effective policy, defaults resolved.
contour hook install              # Opt in: check the message before a commit exists.
```

In CI, fetch the full history (`fetch-depth: 0` in GitHub Actions); with a shallow clone the base is
missing and the command exits 2.

| Exit code | Meaning |
|---|---|
| 0 | Clean |
| 1 | Violations |
| 2 | Checks could not run: no repository, no readable policy, or a policy that cannot be used |
| 3 | A write that needs `--confirm` was asked for without it |

Exit code 2 is not a clean result. `--strict` promotes warnings, and that is the documented tightening
step; start without it and turn it on once the repository is clean. A `note:` line is informational:
`--strict` never promotes it, and it does not change the exit code.

`contour check` also prints one line to stderr at the start of every run whose arguments parse, naming the
skill version it expects. An installed skill cannot learn a new rule, but it does run the check, so that line is how a
pin left behind the CLI becomes visible; it is a notice, not a finding, so the exit code and stdout do
not change.

### How a change lands

Two switches in `[commits]` decide which paths may put a change on the trunk:

| `allow_direct_to_default` | `allow_pr_to_default` | Who may land |
|---|---|---|
| `false` (default) | `true` (default) | Pull requests only: a side branch must exist |
| `true` | `true` | Both direct commits and pull requests |
| `true` | `false` | Direct commits only: a trunk-only repository |
| `false` | `false` | Neither, which `contour check` rejects as an error|

GitHub's button and `gh pr merge` without `--subject` use GitHub's own wording by default; to control
the message, use `gh pr merge --subject --body`. `check --message --as merge` applies the subject
limit and the language rule, and does not count a squash's trailing ` (#<n>)`.

`contour init --direct` flips only `allow_direct_to_default`; the side and pull-request settings stay
as given.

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

`--policy-ref "$BASE_SHA"` reads the policy from the base commit, and the title and body arrive through
`env` rather than a `run:` line because a pull-request title is attacker-controlled text. On the pull
request that first adds the policy, the base has none, so `--policy-ref` judges by the working tree's
copy and warns.

### Where an agent works

`work.mode` is `in-repo` (default, every write is tracked) or `detached`, where `contour work start`
unpacks the base commit into `work.dir`, `contour work apply --confirm` copies it back, and `contour
work discard` throws the copy away.

### Keeping an archive

`archive.enabled = true` mirrors `branch.default` into `archive.dir`. **`contour archive sync` clears
the directory and writes the branch over it**, so point `archive.dir` at a directory of its own.

## Configure

Settings live in `.contour/policy.toml` at the repository root. Every key is optional, an unknown key is
an error, and `contour show` prints the merged result. The keys a repository sets most often:

| Key | Default | Meaning |
|---|---|---|
| `branch.default` | `main` | The trunk branch name; never assume it. |
| `branch.side` | `short-lived` | `short-lived` (one branch per change), `long-lived`, or `none` (trunk-only). |
| `branch.long_lived` | `[]` | The long-lived branches agents work on; required with `side = "long-lived"`. |
| `commits.agent_coauthor` | `allow` | `allow` (only listed emails), `require` (one of them) or `forbid` (none); `commits.agents` lists the emails. |
| `prs.body_sections` | `["why", "what", "verification", "risk"]` | Headings for the generated pull-request template. |
| `merges.method` | `merge` | `merge`, `squash` or `rebase`. |
| `merges.agent_may_merge` | `"never"` | `never`, `on_request` (only the pull request the user names), or `always`. |
| `prs.max_pushes_per_request` | `1` | Pushes one user request may spend answering reviews; the push that opens the pull request does not count. |
| `prs.single_attempted_address_max_steps` | — | The old name of the same limit, removed in v2.0.0; it still works and is reported as a note. |
| `prs.agent_may_address_review` | `"on_request"` | `never` reports review findings only; `on_request` stops after reporting and changes only what the user names; `always` addresses them. |

A repository upgrading from 1.4.0 changes the CLI pin and the key in the same pull request: `--strict`
judges the pull request with the base commit's policy, where the old key is only a note, so it does not
fail; add `prs.max_pushes_per_request` only when the limit should differ from `1`. The new key needs a
CLI that knows it: 1.4.0 and older reject it and exit 2, so upgrade every local CLI and the commit-msg
hook with the pin, not only CI's. A scaffold from 1.3.0 through 1.4.0 wrote the old key at `5`; the
value keeps working, and a rename carries the number over, while deleting the line or setting the
number to `1` returns the limit to the default; the note names it while it stands alone above the
default.

The full field list, with every default, ships with the skill as `references/POLICY.md`; the same
defaults as a copyable file ship as `references/policy.toml`. Common init variants: `contour init
--side long-lived --long-lived dev`, `contour init --method squash`, `contour init --direct`.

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
the opt-in supplement for the commit a skill cannot reach.

## Development

Contributors: how this repository is organized and what to run live in [`runbook/`](runbook/README.md),
entered through `AGENTS.md`; `python3 scripts/check.py --fast` is the mid-turn check.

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

Version numbers follow semver. A removal or a change of meaning starts with a deprecation notice in a
minor release and lands no earlier than the next major. `CHANGELOG.md` records every release.

Two exceptions are recorded, approved by the owner. In 1.3.1, `prs.agent_may_address_review = "always"`
narrowed what it acts on in a patch release, without the deprecation step, as security hardening. The
review push limit's default moves from `5` to `1` and its count from fixes to pushes without that step,
because the old default allowed the review loop the key name promised to stop; the rename itself keeps
the usual path, `prs.single_attempted_address_max_steps` still working with a deprecation notice until
it is removed no earlier than v2.0.0.

## License

[MIT.](LICENSE)
