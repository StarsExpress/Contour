# Contour policy reference

The policy is `.contour/policy.toml` at the repository root, written in TOML so it needs no parser beyond the standard library and reads the same for humans, agents and CI. Every key is optional: a missing key takes its default. `contour show` prints the merged result and `contour check` reports what is invalid. `references/policy.toml` is the same defaults as a file you can copy; `contour init` writes exactly that template.

## `contour`

| Key | Default | Meaning |
| --- | --- | --- |
| `contour` | `1` | Schema version. A file with another version is rejected rather than guessed at. |

## `[branch]`

| Key | Default | Meaning |
| --- | --- | --- |
| `default` | `"main"` | The trunk branch name. Repositories name this differently; never assume it. |
| `side` | `"short-lived"` | `short-lived`: one branch per unit of work, deleted after its pull request merges. `long-lived`: side branches persist and are reused, and pull requests come from them repeatedly; `long_lived` then names them. `none`: there is no side branch; it requires `commits.allow_pr_to_default = false` and `commits.allow_direct_to_default = true`. |
| `temporary` | `"allow"` | `allow` or `forbid` a branch outside `long_lived`; meaningful only with `side = "long-lived"`. |
| `snapshots` | `[]` | Branches kept only as records: no commits, no pull requests, and never a pull-request base. Must not name `branch.default` or a `long_lived` branch. A name that matches `branch.naming` warns, because it looks like a short-lived branch and must still never be deleted. |
| `remote` | `"origin"` | The remote the sync check compares against, for a fork or a renamed remote. |
| `long_lived` | `[]` | The long-lived side branches agents may work on, by exact name (`["dev"]`). Required when `side = "long-lived"` and must stay empty otherwise; `contour check --branch <name>` accepts these names in addition to `naming`. |
| `naming` | `"{type}/{slug}"` | Template for side-branch names. Must contain `{type}` and `{slug}`. |
| `types` | `["feat", "fix", "refactor", "chore", "docs", "test", "perf", "build", "ci"]` | Allowed `{type}` values, and therefore also allowed commit types. |

`side` implies branch disposal: `short-lived` means the branch is deleted after merge, and a long-lived policy never asks for deletion. There is deliberately no separate `delete_after_merge` key — two fields describing one fact let a repository contradict itself.

## `[commits]`

| Key | Default | Meaning |
| --- | --- | --- |
| `language` | `"en"` | Language of the subject and body. Must be `en`, `zh-Hant` or `mixed`; another value is an error. |
| `format` | `"conventional"` | `conventional` requires `<type>(<scope>): <summary>`; `free` requires only the subject length. |
| `scope` | `"allow"` | Whether a conventional subject carries `(scope)`: `allow` (optional), `require` (every subject needs one) or `forbid` (no subject may have one). `scopes` lists the accepted values when a scope is present. |
| `subject_max` | `72` | Maximum subject length in characters. For a squash, a trailing ` (#<n>)` (up to six digits) does not count in `check --message --as merge`, or in history once the commit is on the default branch (local or remote-tracking). `--as commit`, which the `commit-msg` hook runs, always counts it, so the hook can refuse a local squash subject that `--as merge` accepted. |
| `agent_coauthor` | `"allow"` | `allow`: only an email in `commits.agents` may appear, and an empty list permits any co-author with a note; `require`: one of them must; `forbid`: no co-author line may appear, and the list is ignored. `prs.agent_coauthor` governs the pull-request body. The signature rules an agent follows are the skill's; `check` reads only the email. |
| `agents` | `[]` | Agent **email addresses** (no names), such as `claude@example.com`. The allowlist for `allow` and the candidate set for `require`; an empty list permits any co-author under `allow` (with a note) and errors under `require`; `forbid` ignores it. An address added to stop the skill's complaint has to reach the base branch first, because a check that reads the base policy, as CI does, keeps reporting work signed with it until then. |
| `body_required` | `["why", "verification"]` | Sections the body must contain, labelled `Why:`, `What:`, `Verification:`, `Risk:` (case-insensitive). An empty list makes the body optional. |
| `scopes` | `[]` | Allowed scopes. Empty means any scope, or none. |
| `allow_direct_to_default` | `false` | Whether commits may land on the trunk without a side branch. |
| `allow_pr_to_default` | `true` | Whether pull requests may target the trunk. `false` means changes land by direct commit, so `allow_direct_to_default` must then be true; `true` means a side branch is required, so `side = "none"` is an error. |

## `[prs]`

| Key | Default | Meaning |
| --- | --- | --- |
| `base` | `"default"` | Target branch. `default` resolves to `branch.default`; any other value names a branch literally. |
| `scope` | `"allow"` | The same three-way rule for the pull-request title: `allow`, `require` or `forbid`. Independent of `commits.scope`; ignored under `prs.title = "free"`. A squash landing subject is the pull-request title, so this rule governs its `(scope)` too. |
| `agent_coauthor` | `"allow"` | The same three-way rule for the pull-request body, against the same `commits.agents` list. Independent of `commits.agent_coauthor`. |
| `max_pushes_per_request` | `1` | How many pushes one user request may spend on the open pull request before the agent must come back to the user. After the pull request is open, every push that brings new commits of the branch's own counts, whether or not it answers a review; the push that opens the pull request does not, and a sync merge or a clean rebase that brings nothing new counts 0. A sync merge counts 0. A clean rebase counts 0 too, but 1 when the base renamed a file the commit changed. A rebase that resolves conflicts counts only when it changes a commit's own diff or message. The agent never puts a review fix inside a merge commit; a push that carries one counts all the same. An amend counts, one that only repairs a message included, and why the commit was made does not matter: a second change the user asked for in the same message counts too. A new review gives no new allowance, only a new message from the user does. At the limit it stops and reports what is still open. Where `contour hook push-guard` is wired as a harness hook, a past-limit command that mentions `git` and `push` is denied before it runs; a plain push with nothing to count passes when run alone, and one to a branch with no open pull request passes only where `gh pr list` can answer, since a failed lookup treats the branch as open and denies the push past the limit; the checker itself cannot see whether an agent stopped. |
| `single_attempted_address_max_steps` | — | The old name of the same limit, removed in v2.0.0; rename it to `max_pushes_per_request`, together with the CLI upgrade. It still works until then and is reported as a note, so a `--strict` check does not fail on it; on its own, the note names the value in force while it is above the default of `1`. `show --json` always lists it. When both are set, the new one applies and the old value is not validated. Its value is now read as pushes, which is stricter when an amend is needed. |
| `agent_may_address_review` | `"on_request"` | `never` reports review findings only; `on_request` reports them and stops, changing only what the user names; `always` addresses findings from this repository's review workflow and from people with write access, and reports the rest. A bot comment counts only with a REST `user.login` of `github-actions[bot]` and a `<!-- claude-review -->` body, so any other review bot is report-only; a person's permission is read from `repos/{owner}/{repo}/collaborators/{user}/permission` (`admin` or `write`). Skill-only: the checker cannot see whether an agent waited. |
| `draft` | `"allow"` | `require` opens the pull request as a draft, `forbid` opens it ready; the agent never marks it ready — a human does. `allow` follows the user. The checker cannot see draft state, so this is a skill-only rule. |
| `align` | `"require"` | `require`: `check --current` reports a branch that does not contain `<branch.remote>/<branch.default>`. `off` skips it. `init` writes `require` when the default branch's GitHub ruleset requires branches to be up to date, and `off` when it does not. |
| `title` | `"commit_subject"` | `commit_subject`: the title is the commit subject the change would have and is judged by the `commits` rules; `conventional`: the title always follows the conventional form, whatever `commits.format` says; `free`: the title follows no template and only `add_period.pr_title` applies. |
| `body_sections` | `["why", "what", "verification", "risk"]` | Labels for the generated pull-request template, in order, and the sections a pull request and a squash body must carry. Any lowercase label of letters, digits, hyphens or underscores works; `Why now`, `why_now` and `why-now` are one label, and the heading is the label in title case. A section counts only when text follows it — a fenced block is text, an HTML comment is not. |

## `[add_period]`

Each key is `"allow"` (default), `"forbid"` or `"require"`, and a check reports an error, not a warning.

| Key | Judges |
| --- | --- |
| `commit_subject` | An ordinary commit subject. |
| `merge_subject` | A merge or sync merge subject, on top of its template. |
| `title` | The text `{title}` captured from a landing template; a trailing ` (#<n>)` GitHub adds to a squash subject is ignored. |
| `pr_title` | The pull-request title. |
| `pr_paragraph` | Each prose paragraph of a squash body. |
| `pr_quote` | Each block quote of a squash body. |
| `pr_bullet` | Each list item of a squash body. |

Headings and fenced code inside a squash body are never judged.

A key that is absent takes `"allow"`. `merge_subject` is applied in addition to
`merges.message_subject`: a template that already ends in a period and a `"forbid"` rule here will
disagree, so change both together.

```toml
# Prose ends with a period; bullets do not.
[add_period]
commit_subject = "require"
title = "require"
pr_paragraph = "require"
pr_quote = "allow"
pr_bullet = "forbid"
merge_subject = "allow"
pr_title = "allow"
```


## `[merges]`

| Key | Default | Meaning |
| --- | --- | --- |
| `method` | `"merge"` | `merge` keeps a merge commit, `squash` collapses the branch into one commit, `rebase` replays commits with no merge commit. |
| `where` | `"github"` | `github`: merging happens through the pull request; `local`: merging happens with `git merge --no-ff` and a push. |
| `message_subject` | `merge`: `"Merge branch '{source}' into {target}"`; `squash`: `"{title}"`; `rebase`: empty | Subject template for the landing message, with placeholders `{source}`, `{target}`, `{pr_number}` (digits) and `{title}`. An unknown token is an error, and a template needs at least one placeholder; `merge` also needs `{target}`. `{title}` is judged by the `commits` subject rules. The GitHub button uses its own wording; use `gh pr merge --subject` to control the message. `check --message --as merge` applies `subject_max` and the language rule; a CJK finding is a warning. A literal brace is written `{{` or `}}`; a single unmatched brace is an error. |
| `agent_coauthor` | `"allow"` | The same three-way rule for the landing message body (merge commit or squash), against `commits.agents`; sync merges are exempt. |
| `coauthors` | `"allow"` | `allow`, `require` or `forbid` `Co-authored-by:` lines in a squash landing message. `require` needs `--range A..B`. |
| `message_body_required` | `[]` | Sections a merge-commit body must contain; empty by default, because the button's default body is the pull-request title, which has no sections. List sections when the body matters, such as `["what"]`; a squash body is the pull-request body and follows `prs.body_sections` instead. |
| `agent_may_merge` | `"never"` | `"never"`: agent work stops at a ready pull request. `"on_request"`: it also stops, but may merge the pull request the user names and asks for. `"always"`: it merges when the checks are green. `true`/`false` are still read as `"always"`/`"never"`. |

Under `squash`, a commit the default branch already contains keeps the `commits` rules, after its
trailing ` (#<n>)` is dropped before every subject rule and each required section is read as a `###`
heading or a `Label:`. Every other `commits` rule still applies, so a landing written under different
`prs` settings can still be reported.

## `[sync]`

| Key | Default | Meaning |
| --- | --- | --- |
| `strategy` | `"merge"` | How `branch.default` enters a long-lived side branch: `merge` or `rebase`. |
| `cadence` | `"before_pr"` | When to sync: `before_pr` (before requesting review), `daily`, or `never`. |
| `exempt` | `[]` | Long-lived branches `check --sync` does not report; each must be named in `branch.long_lived`. |
| `after_merge` | `"fast-forward"` | `fast-forward`: the moment a pull request merges, fast-forward the long-lived branch to the default branch's new HEAD; `contour check --sync` reports a branch that still lags. `reset`: after a squash landing, point the branch at the trunk with `git reset --hard` and `--force-with-lease`, because a squash makes a fast-forward impossible. `none` leaves the branch where it is. Ignored when `branch.side = "short-lived"`. |

## `[work]`

| Key | Default | Meaning |
| --- | --- | --- |
| `mode` | `"in-repo"` | `in-repo`: the agent edits tracked files directly. `detached`: it edits a shadow copy in `dir`, and `contour work apply` copies the result back after a human has had a chance to edit first. |
| `dir` | `".contour/work"` | Where the shadow copy lives: a path relative to the repository root, or an absolute directory outside it. A relative path may not use `..`, and the value may not be `.`, `~`, `.git` or `.contour`. `work start` keeps an inside-the-repository path out of `git status` through `.git/info/exclude`. |

An absolute `dir` outside the session workspace needs the sandbox's permission, which a policy file cannot grant itself: `contour work start` probes the directory and, when the write is denied, prints the `additionalWritableRoots` entry the human must add to their profile patch. Never work around that denial by choosing another directory.

The shadow copy is unpacked from `HEAD` with no `.git`, so nothing in it is visible to Git until `contour work apply --confirm`. `apply` never overwrites a file whose repository copy has moved since the workspace started; it skips and reports it. `--mirror` additionally deletes untracked files the workspace does not carry, which Git cannot restore; Git-ignored files and dot-named files are left alone, but the protection reads the file's own name, so a file inside a dot-named folder such as `.vscode/settings.json` is deleted too.

## `[archive]`

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Whether the repository keeps a plain local copy of the default branch. |
| `dir` | `""` | Where that copy lives. Required when `enabled` is true; may be relative to the repository or absolute. |
| `events` | `["commit"]` | When to refresh it: any of `commit`, `pr_open`, `pr_merge`. At least one is required. |

`contour archive sync` clears `dir` and unpacks `branch.default` into it, so `dir` must hold nothing else. The copy always mirrors the default branch at its current commit, which is why a commit on a side branch leaves it unchanged. `contour archive status` compares the directory with the branch and exits `1` on drift.

A sync refuses to clear a filesystem root, the home directory or the repository, any directory containing either, anything inside the Git directory, and a non-empty directory that has no `.contour-managed` marker.

## Validation

`contour check` fails on an unknown table or key, an unknown enum value, a `naming` template missing a placeholder, a `{type}` outside `types`, a `work.dir` that escapes the repository, an enabled `archive` without a directory, an unknown `archive.events` entry, and out-of-range `subject_max`. A policy with an error ends the run with exit 2 before a branch, commit or range is judged; a file that is not valid TOML is one line on stderr and exit 2, never a traceback.

It warns on contradictions, for example:

- A `squash` method with a `Merge …` subject template.
- `sync.strategy = "rebase"` on a shared branch.
- A squash policy that sets `merges.message_body_required`.
- A rebase policy that sets `merges.message_subject`.

`contour check --commit <rev>` and `contour check --branch <name>` apply the policy to real history, so a repository can gate CI on the same rules an agent reads.
