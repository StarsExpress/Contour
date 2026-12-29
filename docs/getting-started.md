# Getting Started

Contour governs how a repository wants commits, branches, pull requests, and merges done. The rules live in a single TOML file that humans, agents, and CI all read.

## Installation

Install Contour as a command-line tool. Pinning to a tag means rules change only when you decide.

**With uv:**

```bash
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

**With pip:**

```bash
pip install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

> [!WARNING]
> Do not `pip install contour` from PyPI: that name belongs to an unrelated project.

## Initialize a Repository

From a repository root, run `contour init`. It writes:

- `.contour/policy.toml` — the project's conventions.
- `.contour/FORMATS.md` — worked examples.
- A pull-request template under `.github/` or the equivalent.
- Skill copies under `.agents/skills/contour/` and `.claude/skills/contour/`.
- Pointers in `AGENTS.md` and `CLAUDE.md` so agents know to read the policy.

```bash
contour init
```

Common variants:

| Variant | What it sets |
|---|---|
| `contour init --no-pr` | No pull requests; commit straight to the trunk. |
| `contour init --only-policy` | Policy only, for a repository that keeps its own files. |
| `contour init --stealth` | Only `.contour/`, ignored by its own `.gitignore`; for projects you do not own. |
| `contour init --side long-lived --long-lived dev` | Long-lived side branches instead of short-lived ones. |
| `contour init --method squash` | Squash merging instead of merge commits. |
| `contour init --direct` | Allow direct commits to the trunk in addition to pull requests. |

## Check Your Work

`contour check` validates the policy file itself:

```bash
contour check
```

Check the current branch and its newest commit:

```bash
contour check --current
```

Check a branch name against the policy:

```bash
contour check --branch feat/my-change
```

Check every commit in a range:

```bash
contour check --commit origin/main..HEAD --strict
```

Check a pull-request text before it exists:

```bash
printf 'feat: add search\n\nWhy: users need to find documents.\n' > pr.txt
contour check --message pr.txt --as pr --strict
```

## Read the Effective Policy

`contour show` prints the merged policy with defaults filled in:

```bash
contour show
```

Add `--json` for machine-readable output:

```bash
contour show --json
```

## Opt-In Hook

The skill states the rules before an agent acts, but it cannot reach every commit. For the commits it cannot reach, install the commit-msg hook:

```bash
contour hook install
```

The hook checks the message before the commit is created. It exits 0 and prints at most one JSON object; the exit code is never the signal.

## Next Steps

- Read the [Policy Reference](./policy-reference) for every key and default.
- Open `.contour/policy.toml` in your editor and adjust it to match your team's conventions.
- Run `contour check --strict` in CI to hold the line after humans and agents.
