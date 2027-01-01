# CLI

All commands run from the repository root.

## `init`

| Command | Comment |
|---|---|
| `contour init` | Policy + formats + skill + PR template + `AGENTS.md`/`CLAUDE.md` pointers. |
| `contour init --no-pr` | No pull requests: commit straight to the trunk. |
| `contour init --only-policy` | Policy only, for a repository that keeps its own files. |
| `contour init --only-skill --force` | Refresh the repository skill copies, nothing else. |
| `contour init --stealth` | Only `.contour/`, ignored by its own `.gitignore`; for projects you don't own. |

## `check`

| Command | Comment |
|---|---|
| `contour check` | Validate the policy file. |
| `contour check --branch feat/x` | Validate a branch name. |
| `contour check --current` | Current branch and HEAD commit. |
| `contour check --new` | Commits this branch has that the default branch lacks. |
| `contour check --commit origin/main..HEAD --strict` | Every commit in the range, oldest first. |
| `contour check --sync` | Long-lived branches that lag or diverge from the trunk. |
| `contour check --message draft.txt --as commit` | A message with no commit yet. |

> [!IMPORTANT]
> - A squash merge rules out a fast-forward. The equivalent is a `git reset --hard` of the long-lived branch to the default branch's head.
> - With `sync.after_merge = "reset"`, the agent does this right after the merge, only when the branch holds nothing but the commits just squashed, and pushes with `--force-with-lease`. **No content is lost, only the branch's separate commits.**
> - `contour check --sync` reports a branch that has not been reset yet. It moves nothing.

## `show` and `hook install`

| Command | Comment |
|---|---|
| `contour show` | Effective policy, defaults resolved. |
| `contour show --json` | The same, machine-readable. |
| `contour hook install` | Opt in: check the message before a commit exists. |
| `contour hook install --push-guard {dsh,claude-code}` | Opt in: wire the review push guard's three hook events for one harness. Independent of the commit-msg hook; [Hooks](./hooks) has the details. |
| `contour hook doctor` | Say whether the push guard can work where it runs, and whether any hook event has arrived for this repository. Run it from inside a harness session. Exit 0 ready, 1 not ready, 2 could not run. |

In CI, fetch the full history (`fetch-depth: 0` in GitHub Actions); with a shallow clone the base is
missing and the command exits 2.

## `work` and `archive`

| Command | Comment |
|---|---|
| `contour work start` | Unpack `HEAD` into the detached workspace. |
| `contour work status` | List what `apply` would do. |
| `contour work apply --confirm` | Copy the workspace back; without `--confirm`, only the plan. |
| `contour work discard` | Delete the workspace; the repository is untouched. |
| `contour archive sync` | **Clear `archive.dir`**, then copy the default branch in. |
| `contour archive status` | Compare the copy with the branch. |

See [Workspace and Archive](./workspace-and-archive) before using either.

## Draft a pull request before it exists

Write the title on the first line and the body under it. Under the default policy, `--as pr` requires
the `Why:`, `What:`, `Verification:` and `Risk:` sections. With `prs.agent_coauthor = "require"`, it
also requires a `Co-authored-by:` line naming one of `commits.agents`.

```bash
cat > pr.txt <<'EOF'
feat: add a search command

Why: users need to find documents by title.

What: Add a search entry to the command list.

Verification: ran the unit tests and the full repository check.

Risk: none; a new command cannot change what already lands.
EOF

contour check --message pr.txt --as pr --strict
```

The run prints `no violations` when every required section has text under it. A section with a heading
and nothing under it fails, and the template's HTML comments do not count as text.

## Exit codes

| Exit code | Meaning |
|---|---|
| 0 | Clean |
| 1 | Violations |
| 2 | Checks could not run: no repository, no readable policy, or an unusable policy |
| 3 | A write that needs `--confirm` was asked for without it |

> [!IMPORTANT]
> - Exit code 2 is not a clean result.
> - `--strict` promotes warnings, and that is the documented tightening step; start without it and turn it on once the repository is clean.
> - A `note:` line is informational: `--strict` never promotes it, and it doesn't change exit code.

## The version notice

`contour check` also prints one line to stderr at the start of every run whose arguments parse, naming
the skill version it expects. An installed skill cannot learn a new rule, but it does run the check,
so that line is how a pin left behind the CLI becomes visible; **it is a notice, not a finding, so the
exit code and stdout do not change.**
