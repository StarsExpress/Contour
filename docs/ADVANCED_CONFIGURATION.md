# Advanced Configuration

The keys a repository sets most often live on [Configure](./configure) page. Everything else is
here, grouped by what you are deciding. Each row says only what the key is for; the exact values,
interactions and defaults are in [Policy](./policy), so this page never repeats that table.

## Shape the branches

What side branches are called, which ones live forever, and which are read-only records.

| Key | What it decides |
|---|---|
| `branch.remote` | Which remote the sync check compares against. |
| `branch.naming` | The template side-branch names must follow. |
| `branch.types` | The allowed `{type}` values, which are also the allowed commit types. |
| `branch.temporary` | Whether a branch outside `long_lived` may exist under `side = "long-lived"`. |
| `branch.snapshots` | Read-only record branches: never committed to, never a base, never deleted. |

## Write the message

How subjects, bodies, languages and signatures are judged.

| Key | What it decides |
|---|---|
| `commits.language` | The language of the subject and body. |
| `commits.format` | Whether subjects follow the conventional form. |
| `commits.scope` and `commits.scopes` | Whether a subject carries `(scope)`, and which ones are accepted. |
| `commits.subject_max` | How long a subject may be. |
| `commits.body_required` | Which labelled sections every commit body must carry. |
| `commits.agents` | The agent emails the signature rules read. The skill has an agent sign with its own model's address, and stop only where the policy permits or requires a trailer and the list is non-empty without the model's address: an empty list under `allow` permits any co-author, so adding one address turns the list into an allowlist that rejects every other co-author, humans included. An address added on a working branch is judged against the base policy, so the change has to reach the base branch before a base-policy check, CI included, accepts work signed with it. |
| `prs.title` and `prs.scope` | How the pull-request title is judged. By default it follows the commit subject rules, so changing those changes titles too; `prs.scope` is set apart from `commits.scope`. |
| `prs.agent_coauthor` | The signature rule for the pull-request body, on its own from `commits.agent_coauthor`. |

## Bound the review work

How far an agent may go on a pull request before coming back to you.

| Key | What it decides |
|---|---|
| `prs.base` | Which branch a pull request targets. |
| `prs.align` | Whether a branch must contain the trunk before it opens. |
| `prs.draft` | Whether pull requests open as drafts, and who marks them ready. |
| `prs.max_pushes_per_request` | Every push that brings new commits of the open pull request's branch counts, whether or not it answers a review. |

## Land the change

What the landing message says and who may press Merge.

| Key | What it decides |
|---|---|
| `merges.where` | Whether merging happens through the pull request or locally. |
| `commits.allow_direct_to_default` | Whether commits may land on the trunk without a side branch. See [Landing and CI](./landing-and-ci). |
| `commits.allow_pr_to_default` | Whether pull requests may target the trunk. |
| `merges.message_subject` | The landing-message subject template. |
| `merges.message_body_required` | Which sections a merge-commit body must carry; a squash body follows `prs.body_sections`. |
| `merges.coauthors` | Whether a squash landing message lists the squashed authors. |
| `merges.agent_coauthor` | The signature rule for the landing message. |

## Punctuate the prose

The `add_period` keys each answer one question about one kind of text: period `allow`, `forbid` or
`require`. They judge commit subjects, merge subjects, landing and pull-request titles, and the
paragraphs, quotes and bullets of a squash body. The per-target list is in the
[Policy](./policy).

## Keep branches in step

How the trunk re-enters a long-lived branch, and what happens the moment a pull request merges.

| Key | What it decides |
|---|---|
| `sync.strategy` | Merge or rebase when the trunk comes in. |
| `sync.cadence` | When to sync: before requesting review, daily, or never. |
| `sync.exempt` | Long-lived branches `check --sync` leaves alone. |
| `sync.after_merge` | What the long-lived branch does the moment a pull request merges. |

## Choose where the agent writes

| Key | What it decides |
|---|---|
| `work.mode` | Direct edits, or a shadow copy applied back after a human has looked. |
| `work.dir` | Where the shadow copy lives. |

## Keep an archive

| Key | What it decides |
|---|---|
| `archive.enabled` | Whether a plain copy of the trunk is kept. |
| `archive.dir` | Where it lives — a directory of its own, because `contour archive sync` clears it. |
| `archive.events` | The moments that refresh it. |

See [Workspace and archive](./workspace-and-archive) for how the workspace and the archive behave.
