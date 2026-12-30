# This repository's formats

Worked examples for Contour itself: `main` is the trunk, and three long-lived branches carry the work —
`src-dev` for the core logic, `ci-dev` for the GitHub Actions and `frontend-dev` for the VitePress site
— each landing as a pull request into `main`. The shapes below are the ones `contour check` accepts
here; `.contour/policy.toml` is still the authority.

## Commit

```
feat: validated commit messages against the repository policy.

Why: agents were inventing their own commit style per session, so history read
differently depending on who wrote it.

Verification: python3 scripts/check.py -> all checks passed; contour check ->
no violations.

Co-authored-by: DeepSeek <noreply@deepseek.com>
```

A subject ends in a period, and the summary may read as past tense; this repository's policy does
not require the imperative mood. `Why` explains the problem, not the patch. `Verification` names the
command and its outcome. An agent's commit, pull request and merge message end with its
`Co-authored-by:` line, the full trailer naming the model that did the work: the name and the
address are the signing model's own, never the harness's. These examples were written by DeepSeek
sessions and carry DeepSeek's, and a model whose address is not in `commits.agents` stops rather
than borrowing another's.

## Merge commit

```
Merged PR #42 into main.

What: lands the runbook, the gate and the policy model.

Co-authored-by: DeepSeek <noreply@deepseek.com>
```

`merges.method = "merge"` and the subject follows `merges.message_subject` exactly: `{pr_number}` is the pull request's number, not the branch's, and the period is part of the template.
`What` is the only required section here; add `Why now` only when the timing needs explaining.

## Sync merge

```
Merge branch 'main' into src-dev.
```

A sync merge subject ends with a period too, which git's default does not: pass it yourself with
`git merge -m "Merge branch 'main' into src-dev." origin/main`.

## Pull request

Title:

```
feat: validated commit messages against the repository policy.
```

Body:

```
### Summary
Agents were inventing their own commit style per session, so history read
differently depending on who wrote it.

### Changes
- Add the runbook, the gate and the policy model.
- Give `contour check` the long-lived branch list.

### Verification
- `python3 scripts/check.py` -> all checks passed.
- `contour check --branch src-dev` -> no violations.

### Caveats
The date check accepts an invalid day such as 31 April, which is left for a later change.

Co-authored-by: DeepSeek <noreply@deepseek.com>
```

`Title` is the pull-request title, and `Body` starts at its first section heading; `contour check
--message <file> --as pr` still reads one file with the title on line 1. The headings are this
repository's `prs.body_sections`: Summary, Changes, Verification, Caveats. `###` is this repository's own
choice — the shipped template writes `##`, and a repository is free to edit its copy. The pull request
comes from its long-lived branch into `main`; `agent_may_merge = "on_request"` means an agent merges only the pull
request the user names and asks for.

## Branches

```
src-dev
ci-dev
frontend-dev
feat/contour-check
fix/sync-duplicate-rebase
chore/upgrade-pytest
```

`src-dev`, `ci-dev` and `frontend-dev` are declared in `branch.long_lived`: the core logic and the
`docs/` pages that describe its behavior ride `src-dev`, the GitHub Actions ride `ci-dev`, and the
VitePress machinery of the site — theme, config, styles — rides `frontend-dev`. Anything else follows
`branch.naming`; a short-lived branch is still allowed for work that is not ready to share.
